"""Confirm discovered patterns on the full table and list the rows that break them."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .discover import TargetPatterns
from .engine import Dataset, qi, ROW
from .profile import is_numeric_type
from .rules import Rule


@dataclass
class AuditResult:
    target: str
    rows: int                    # rows where the target has a value
    zero_rows: int
    pattern_rows: list[int]      # rows explained by each pattern, in order
    unexplained: int
    uncheckable: int = 0         # an operand is empty, so no pattern can be checked
    exceptions: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def consistent(self) -> bool:
        return len(self.pattern_rows) == 1 and self.unexplained == 0


def _match_sql(rule: Rule, dec) -> str:
    pred, tol = rule.sql(dec)
    return f"coalesce(abs(({pred}) - CAST({qi(rule.target)} AS DOUBLE)) <= {tol}, false)"


def _checkable_sql(tp: TargetPatterns) -> str:
    parts = ["(" + " AND ".join(f"{qi(c)} IS NOT NULL" for c in p.rule.operands) + ")" for p in tp.patterns]
    return "(" + " OR ".join(parts) + ")" if parts else "true"


def audit_patterns(ds: Dataset, tp: TargetPatterns, decimals: dict, max_exceptions: int = 200) -> AuditResult:
    dec = decimals.get
    y = qi(tp.target)
    ms = [_match_sql(p.rule, dec) for p in tp.patterns]
    chk = _checkable_sql(tp)
    nz = f"({y} IS NOT NULL AND {y} <> 0)"
    sel = [f"count({y})", f"count(*) FILTER (WHERE {y} = 0)"]
    prev = []
    for m in ms:
        cond = " AND ".join([nz] + [f"NOT {x}" for x in prev] + [m])
        sel.append(f"count(*) FILTER (WHERE {cond})")
        prev.append(m)
    unexpl = " AND ".join([nz, chk] + [f"NOT {x}" for x in ms])
    sel.append(f"count(*) FILTER (WHERE {unexpl})")
    sel.append(f"count(*) FILTER (WHERE {nz} AND NOT {chk})")
    row = ds.con.execute(f"SELECT {', '.join(sel)} FROM {ds.table}").fetchone()
    res = AuditResult(target=tp.target, rows=int(row[0]), zero_rows=int(row[1]),
                      pattern_rows=[int(x) for x in row[2:-2]], unexplained=int(row[-2]), uncheckable=int(row[-1]))
    for p, n in zip(tp.patterns, res.pattern_rows):
        p.rule.full_matches = n
        p.rule.full_rows = res.rows
    if res.unexplained and tp.patterns:
        main = tp.patterns[0].rule
        pred, _ = main.sql(dec)
        cols = ", ".join(qi(c) for c in dict.fromkeys(c for p in tp.patterns for c in p.rule.columns))
        res.exceptions = ds.sql(
            f"SELECT {qi(ROW)}, {cols}, ({pred}) AS expected, CAST({y} AS DOUBLE) - ({pred}) AS delta "
            f"FROM {ds.table} WHERE {unexpl} ORDER BY abs(delta) DESC NULLS LAST, {qi(ROW)} LIMIT {int(max_exceptions)}")
    return res


def exception_condition(tp: TargetPatterns, decimals: dict) -> str:
    """SQL condition that is true on exactly the rows no pattern of this target explains."""
    y = qi(tp.target)
    ms = [_match_sql(p.rule, decimals.get) for p in tp.patterns]
    return " AND ".join([f"({y} IS NOT NULL AND {y} <> 0)", _checkable_sql(tp)] + [f"NOT {m}" for m in ms])


def exception_row_ids(ds: Dataset, tp: TargetPatterns, decimals: dict) -> list[int]:
    """All rows (by row number) not explained by any pattern of this target."""
    cond = exception_condition(tp, decimals)
    return [int(r[0]) for r in ds.con.execute(f"SELECT {qi(ROW)} FROM {ds.table} WHERE {cond}").fetchall()]


def rule_match_sql(target: str, expected: str, tolerance: float, numeric: bool = True) -> str:
    """SQL that is true where the target equals the expected value, within the tolerance for numbers."""
    if not numeric:
        return f"coalesce(CAST({target} AS VARCHAR) = CAST({expected} AS VARCHAR), false)"
    y = f"CAST({target} AS DOUBLE)"
    return f"coalesce(abs(CAST({expected} AS DOUBLE) - {y}) <= {float(tolerance)!r} + 1e-7 * abs({y}), false)"


def check_rule(ds: Dataset, target: str, sql_expr: str, tolerance: float = 0.005, max_exceptions: int = 200) -> dict:
    """Test a rule the user typed (already compiled to SQL by moceg.expr) on every row.

    Rows where the rule gives no value (an input is empty, or a division by zero) are counted as
    `uncheckable`, not as violations. Rows where the target itself is empty are left out.
    """
    y = qi(target)
    numeric = is_numeric_type(ds.types.get(target, ""))
    m = rule_match_sql("actual", "expected", tolerance, numeric)
    # A subquery, because the formula may look at other rows (PREV, SUM) and that must see the whole table.
    src = f"(SELECT {qi(ROW)}, {y} AS actual, ({sql_expr}) AS expected FROM {ds.table})"
    total, ok, blank = ds.con.execute(
        f"SELECT count(actual), count(*) FILTER (WHERE {m}), count(actual) FILTER (WHERE expected IS NULL) FROM {src}").fetchone()
    delta = "CAST(actual AS DOUBLE) - CAST(expected AS DOUBLE)" if numeric else "NULL::DOUBLE"
    ex = ds.sql(f"SELECT {qi(ROW)}, actual, expected, {delta} AS delta FROM {src} WHERE actual IS NOT NULL "
                f"AND expected IS NOT NULL AND NOT {m} ORDER BY abs(delta) DESC NULLS LAST, {qi(ROW)} LIMIT {int(max_exceptions)}")
    return {"rows": int(total), "matching": int(ok), "violations": int(total - ok - blank), "uncheckable": int(blank),
            "coverage_pct": round(100 * ok / max(total, 1), 3), "exceptions": ex}
