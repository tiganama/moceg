"""Classic audit tests (CAATs) that auditors and forensic accountants run on every ledger.

benford          first-digit and first-two-digit distribution against Benford's law, with
                 Nigrini's mean-absolute-deviation conformity levels
duplicates       rows that repeat on chosen columns (same amount, same day, same party)
sequence_gaps    missing and repeated numbers in a document sequence (invoice or cheque numbers)
round_numbers    amounts that are suspiciously round (multiples of 1,000, 100, 10)
timing           activity on weekends and outside office hours
All are plain SQL counts on the full table, so they are exact and explainable.
"""
from __future__ import annotations

import math

from .engine import Dataset, qi, ROW

# Nigrini (2012) MAD thresholds
_MAD1 = [(0.006, "close conformity"), (0.012, "acceptable conformity"), (0.015, "marginal conformity")]
_MAD2 = [(0.0012, "close conformity"), (0.0018, "acceptable conformity"), (0.0022, "marginal conformity")]


def _conformity(mad: float, table) -> str:
    for thr, name in table:
        if mad <= thr:
            return name
    return "nonconformity"


def benford(ds: Dataset, column: str, min_value: float = 10.0) -> dict:
    """First and first-two digits of |value| >= min_value (Nigrini's usual cut-off is 10)."""
    c = f"abs(CAST({qi(column)} AS DOUBLE))"
    base = f"SELECT {c} v FROM {ds.table} WHERE {qi(column)} IS NOT NULL AND {c} >= {float(min_value)}"
    # first two significant digits via log10, robust for any magnitude
    lead2 = "CAST(floor(v / power(10, floor(log10(v)) - 1)) AS INTEGER)"
    rows = ds.con.execute(f"SELECT {lead2} d2, count(*) n FROM ({base}) GROUP BY 1 ORDER BY 1").fetchall()
    n = sum(r[1] for r in rows)
    if n == 0:
        return {"column": column, "rows": 0}
    d2 = {int(d): int(k) for d, k in rows if 10 <= d <= 99}
    d1 = {}
    for d, k in d2.items():
        d1[d // 10] = d1.get(d // 10, 0) + k
    first = []
    for d in range(1, 10):
        exp = math.log10(1 + 1 / d)
        obs = d1.get(d, 0) / n
        z = (abs(obs - exp) - 1 / (2 * n)) / math.sqrt(exp * (1 - exp) / n)
        first.append({"digit": d, "count": d1.get(d, 0), "observed_pct": round(100 * obs, 3),
                      "expected_pct": round(100 * exp, 3), "z": round(max(z, 0), 2)})
    two = []
    for d in range(10, 100):
        exp = math.log10(1 + 1 / d)
        obs = d2.get(d, 0) / n
        z = (abs(obs - exp) - 1 / (2 * n)) / math.sqrt(exp * (1 - exp) / n)
        two.append({"digits": d, "count": d2.get(d, 0), "observed_pct": round(100 * obs, 3),
                    "expected_pct": round(100 * exp, 3), "z": round(max(z, 0), 2)})
    mad1 = sum(abs(r["observed_pct"] - r["expected_pct"]) for r in first) / 900
    mad2 = sum(abs(r["observed_pct"] - r["expected_pct"]) for r in two) / 9000
    chi2 = sum((r["count"] - n * r["expected_pct"] / 100) ** 2 / (n * r["expected_pct"] / 100) for r in first)
    spikes = sorted([r for r in two if r["z"] > 3 and r["observed_pct"] > r["expected_pct"]], key=lambda r: -r["z"])[:10]
    return {"column": column, "rows": n, "min_value": min_value, "first_digit": first, "first_two_digits": two,
            "mad_first": round(mad1, 5), "mad_first_two": round(mad2, 5),
            "conformity_first": _conformity(mad1, _MAD1), "conformity_first_two": _conformity(mad2, _MAD2),
            "chi_square_first": round(chi2, 2), "chi_square_critical_5pct": 15.51,
            "spikes": spikes, "enough_data": n >= 1000}


def benford_condition(column: str, digits: int) -> str:
    """SQL condition selecting rows whose first two digits (10-99) or first digit (1-9) equal `digits`."""
    c = f"abs(CAST({qi(column)} AS DOUBLE))"
    k = 1 if digits < 10 else 2
    return (f"({c} >= 10 AND CAST(floor({c} / power(10, floor(log10({c})) - {k - 1})) AS INTEGER) = {int(digits)})")


def _filled(ds: Dataset, columns: list[str]) -> str:
    """Rows where every chosen column has a value; a zero amount is no value (a debit of 0 is a credit row)."""
    num = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "FLOAT", "DOUBLE", "REAL", "DECIMAL")
    parts = []
    for c in columns:
        parts.append(f"{qi(c)} IS NOT NULL")
        if str(ds.types.get(c, "")).upper().split("(")[0] in num:
            parts.append(f"{qi(c)} <> 0")
    return " AND ".join(parts)


def duplicates(ds: Dataset, columns: list[str], top: int = 50) -> dict:
    """Groups of rows that share the same values in `columns` (empty values and zero amounts never match)."""
    cols = ", ".join(qi(c) for c in columns)
    nn = _filled(ds, columns)
    groups, rows = ds.con.execute(
        f"SELECT count(*), coalesce(sum(n), 0) FROM (SELECT count(*) n FROM {ds.table} WHERE {nn} GROUP BY {cols} HAVING count(*) > 1)").fetchone()
    top_df = ds.sql(f"SELECT {cols}, count(*) AS copies, list({qi(ROW)} ORDER BY {qi(ROW)})[1:20] AS row_numbers "
                    f"FROM {ds.table} WHERE {nn} GROUP BY {cols} HAVING count(*) > 1 ORDER BY copies DESC LIMIT {int(top)}")
    top_df["row_numbers"] = top_df["row_numbers"].apply(lambda v: [int(x) for x in v])
    return {"columns": columns, "duplicate_groups": int(groups), "rows_in_duplicates": int(rows),
            "extra_copies": int(rows - groups), "top": top_df.to_dict("records")}


def duplicates_condition(ds: Dataset, columns: list[str]) -> str:
    cols = ", ".join(qi(c) for c in columns)
    nn = _filled(ds, columns)
    return (f"({qi(ROW)} IN (SELECT {qi(ROW)} FROM (SELECT {qi(ROW)}, count(*) OVER (PARTITION BY {cols}) k "
            f"FROM {ds.table} WHERE {nn}) WHERE k > 1))")


def sequence_gaps(ds: Dataset, column: str, top: int = 50) -> dict:
    """Missing numbers between the smallest and largest value, and numbers used more than once."""
    v = f"TRY_CAST(regexp_extract(CAST({qi(column)} AS VARCHAR), '(\\d+)\\s*$', 1) AS BIGINT)"
    lo, hi, n, d = ds.con.execute(f"SELECT min({v}), max({v}), count({v}), count(DISTINCT {v}) FROM {ds.table}").fetchone()
    if n is None or n == 0 or lo is None:
        return {"column": column, "numbers": 0}
    gaps = ds.sql(f"""WITH s AS (SELECT DISTINCT {v} x FROM {ds.table} WHERE {v} IS NOT NULL),
        g AS (SELECT x, lead(x) OVER (ORDER BY x) nx FROM s)
        SELECT x + 1 AS gap_from, nx - 1 AS gap_to, nx - x - 1 AS missing FROM g WHERE nx - x > 1 ORDER BY missing DESC, x LIMIT {int(top)}""")
    missing = ds.scalar(f"""WITH s AS (SELECT DISTINCT {v} x FROM {ds.table} WHERE {v} IS NOT NULL),
        g AS (SELECT x, lead(x) OVER (ORDER BY x) nx FROM s) SELECT coalesce(sum(nx - x - 1), 0) FROM g WHERE nx - x > 1""")
    reused = ds.sql(f"SELECT {v} AS number, count(*) AS times FROM {ds.table} WHERE {v} IS NOT NULL GROUP BY 1 "
                    f"HAVING count(*) > 1 ORDER BY times DESC, number LIMIT {int(top)}")
    return {"column": column, "numbers": int(n), "distinct": int(d), "first": int(lo), "last": int(hi),
            "expected_in_range": int(hi - lo + 1), "missing_numbers": int(missing or 0),
            "gap_ranges": len(gaps) if len(gaps) < top else None, "gaps_top": gaps.to_dict("records"),
            "numbers_used_twice_or_more": int(n - d), "reused_top": reused.to_dict("records")}


def round_numbers(ds: Dataset, column: str) -> dict:
    c = f"CAST({qi(column)} AS DOUBLE)"
    q = (f"SELECT count(*) FILTER (WHERE {c} IS NOT NULL AND {c} <> 0), "
         + ", ".join(f"count(*) FILTER (WHERE {c} <> 0 AND abs({c}) % {m} = 0)" for m in (1_000_000, 100_000, 10_000, 1000, 100, 10))
         + f" FROM {ds.table}")
    r = ds.con.execute(q).fetchone()
    n = int(r[0] or 0)
    levels = [{"multiple_of": m, "rows": int(k), "pct": round(100 * k / max(n, 1), 2)}
              for m, k in zip((1_000_000, 100_000, 10_000, 1000, 100, 10), r[1:])]
    return {"column": column, "rows": n, "levels": levels}


def round_condition(column: str, multiple: float) -> str:
    c = f"CAST({qi(column)} AS DOUBLE)"
    return f"({c} <> 0 AND abs({c}) % {float(multiple)} = 0)"


def timing(ds: Dataset, column: str, day_start: int = 7, day_end: int = 19) -> dict:
    t = f"CAST({qi(column)} AS TIMESTAMP)"
    has_time = ds.scalar(f"SELECT count(*) FILTER (WHERE hour({t}) <> 0 OR minute({t}) <> 0) > 0 FROM {ds.table}")
    n, wk = ds.con.execute(f"SELECT count({t}), count(*) FILTER (WHERE isodow({t}) IN (6, 7)) FROM {ds.table}").fetchone()
    out = {"column": column, "rows": int(n or 0), "weekend_rows": int(wk or 0),
           "weekend_pct": round(100 * (wk or 0) / max(n or 1, 1), 2), "has_time_of_day": bool(has_time)}
    if has_time:
        ah = ds.scalar(f"SELECT count(*) FILTER (WHERE hour({t}) < {int(day_start)} OR hour({t}) >= {int(day_end)}) FROM {ds.table}")
        out.update(after_hours_rows=int(ah or 0), after_hours_pct=round(100 * (ah or 0) / max(n or 1, 1), 2),
                   office_hours=f"{day_start:02d}:00-{day_end:02d}:00")
        grid = ds.sql(f"SELECT isodow({t}) AS weekday, hour({t}) AS hour, count(*) AS n FROM {ds.table} "
                      f"WHERE {t} IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2")
        out["weekday_hour"] = grid.to_dict("records")
    return out


def timing_condition(column: str, which: str, day_start: int = 7, day_end: int = 19) -> str:
    t = f"CAST({qi(column)} AS TIMESTAMP)"
    if which == "weekend":
        return f"(isodow({t}) IN (6, 7))"
    return f"(hour({t}) < {int(day_start)} OR hour({t}) >= {int(day_end)})"


def suggest(report: dict) -> dict:
    """Which columns each test should run on, from an analysis report."""
    prof = report.get("profile") or []
    # Benford and round-amount tests need many different amounts; a year or a code column has few.
    measures = [p for p in prof if p["role"] == "measure" and (p.get("max") or 0) >= 100 and p["non_null"] >= 300
                and (p.get("distinct") or 0) >= 100]
    benf = [p["name"] for p in sorted(measures, key=lambda p: -(p["non_null"] or 0))
            if (p.get("max") or 0) / max(abs(p.get("median") or 1), 1) >= 10 or (p.get("max") or 0) >= 1000][:4]
    seq = [p["name"] for p in prof if p["role"] == "id" and p["dtype"] in ("BIGINT", "INTEGER", "HUGEINT", "VARCHAR")
           and (p.get("distinct_pct") or 0) > 80][:2]
    times = [p["name"] for p in prof if p["role"] == "datetime"][:1]
    cat = [p["name"] for p in prof if p["role"] in ("account", "category") and p["distinct"] > 1][:1]
    dup = []
    if benf:
        dup = [benf[0]] + times + cat
    return {"benford": benf, "sequence": seq, "round": benf[:2], "timing": times,
            "duplicates": dup if len(dup) >= 2 else []}
