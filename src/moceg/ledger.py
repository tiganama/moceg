"""Single-ledger analysis: one account's statement, journal or stock card.

Runs when rows carry a direction of money (or stock) without two party columns:
  * a debit column and a credit column (exactly one is non-zero per row), or
  * one amount column plus a direction column (CR/DB, D/C, K/D, IN/OUT, +/-), or
  * one signed amount column.

What it reports, all as exact counts and sums:
  * totals in and out, and the in/out fingerprint of every learned text template
  * counterparties pulled out of free text (see textprint): how many transfers from and to each
  * running balance reconciliation: the column that carries the balance, and every row that breaks it
  * in-to-out pairing: each inflow matched to the earliest later outflow of the same amount,
    with holding time, who it came from and who it went to, and unmatched inflows
  * peak outstanding funds (paired inflows received but not yet paid out)
"""
from __future__ import annotations

from collections import Counter, deque

import numpy as np
import pandas as pd

from .engine import Dataset, qi, ROW
from .profile import ColumnProfile, tokens

IN_TOK = {"credit", "cr", "kredit", "deposit", "deposits", "in", "inflow", "masuk", "receipt", "received", "income"}
OUT_TOK = {"debit", "db", "dr", "withdrawal", "withdrawals", "out", "outflow", "keluar", "paid", "expense", "spent"}
IN_VAL = {"CR", "C", "K", "CREDIT", "KREDIT", "IN", "DEPOSIT", "+", "CRDT", "CREDITED", "INFLOW", "MASUK", "RECEIVED"}
OUT_VAL = {"DB", "D", "DR", "DEBIT", "OUT", "WITHDRAWAL", "-", "DBIT", "DEBITED", "OUTFLOW", "KELUAR", "PAID"}
AMOUNT = {"amount", "amt", "value", "nominal", "jumlah", "sum", "mutasi", "transaction", "qty", "quantity"}
BALANCE = {"balance", "saldo", "bal", "running", "stock", "onhand", "remaining", "cumulative", "total"}


def _nonneg_measures(profiles):
    return [p for p in profiles if p.role == "measure" and (p.min is not None and p.min >= 0)]


def detect(ds: Dataset, profiles: list[ColumnProfile], sample: pd.DataFrame) -> dict | None:
    prof = {p.name: p for p in profiles}
    ts = next((p.name for p in profiles if p.role == "datetime"), None)
    found = None
    # 1. debit + credit columns: exactly one non-zero per row
    nn = _nonneg_measures(profiles)
    best = None
    for i, a in enumerate(nn):
        for b in nn[i + 1:]:
            x = pd.to_numeric(sample[a.name], errors="coerce").fillna(0).to_numpy()
            y = pd.to_numeric(sample[b.name], errors="coerce").fillna(0).to_numpy()
            ax, by = x != 0, y != 0
            both, either = np.mean(ax & by), np.mean(ax | by)
            if both > 0.02 or either < 0.9 or ax.mean() < 0.02 or by.mean() < 0.02:
                continue
            ta, tb = tokens(a.name), tokens(b.name)
            name = (bool(ta & IN_TOK) + bool(tb & OUT_TOK)) - (bool(ta & OUT_TOK) + bool(tb & IN_TOK))
            score = (abs(name), either - both)
            if best is None or score > best[0]:
                best = (score, a.name, b.name, name)
    if best:
        _, a, b, name = best
        inc, out = (a, b) if name >= 0 else (b, a)
        found = {"mode": "debit_credit", "in_column": inc, "out_column": out,
                 "orientation_from": "column names" if name else "unknown"}
    # 2. amount + direction column
    if found is None:
        for p in profiles:
            if p.role not in ("flag", "category") or not p.top_values or len(p.top_values) > 6:
                continue
            vals = {str(v).strip().upper(): n for v, n in p.top_values}
            cin = sum(n for v, n in vals.items() if v in IN_VAL)
            cout = sum(n for v, n in vals.items() if v in OUT_VAL)
            if cin and cout and cin + cout >= 0.95 * p.non_null:
                amt = _amount_column(profiles, exclude=set())
                if amt:
                    found = {"mode": "direction", "amount": amt, "direction": p.name,
                             "in_values": sorted(v for v in vals if v in IN_VAL),
                             "out_values": sorted(v for v in vals if v in OUT_VAL), "orientation_from": "direction values"}
                    break
    # 3. signed amount
    if found is None:
        for p in profiles:
            if p.role != "measure" or not p.negatives:
                continue
            nonzero = max(p.non_null - (p.zeros or 0), 1)
            share = p.negatives / nonzero
            if 0.03 <= share <= 0.97 and tokens(p.name) & AMOUNT and not tokens(p.name) & BALANCE:
                found = {"mode": "signed", "amount": p.name, "orientation_from": "sign"}
                break
    if found is None:
        return None
    found["time"] = ts
    used = {found.get("in_column"), found.get("out_column"), found.get("amount")}
    found["balance_candidates"] = [p.name for p in profiles if p.role == "measure" and p.name not in used]
    found["partition_candidates"] = [p.name for p in profiles if p.role in ("account", "id", "category", "flag")
                                     and 2 <= p.distinct <= max(2, ds.n_rows // 5) and p.name not in used]
    found["decimals"] = max([prof[c].decimals or 0 for c in used if c and c in prof] or [0])
    return found


def _amount_column(profiles, exclude):
    ms = [p for p in profiles if p.role == "measure" and p.name not in exclude]
    named = [p for p in ms if tokens(p.name) & AMOUNT and not tokens(p.name) & BALANCE]
    if named:
        return named[0].name
    return max(ms, key=lambda p: abs(p.mean or 0)).name if ms else None


def signed_sql(roles: dict, p: str = "") -> str:
    """Signed movement: positive = money in. p is an optional table alias prefix like 'x.'."""
    if roles["mode"] == "debit_credit":
        return (f"(coalesce(CAST({p}{qi(roles['in_column'])} AS DOUBLE), 0) - "
                f"coalesce(CAST({p}{qi(roles['out_column'])} AS DOUBLE), 0))")
    a = f"CAST({p}{qi(roles['amount'])} AS DOUBLE)"
    if roles["mode"] == "direction":
        ins = ", ".join("'" + v.replace("'", "''") + "'" for v in roles["in_values"])
        return (f"(CASE WHEN upper(trim(CAST({p}{qi(roles['direction'])} AS VARCHAR))) IN ({ins}) THEN abs({a}) "
                f"ELSE -abs({a}) END)")
    return a


def _balance(ds: Dataset, roles: dict, sx: str, tol: float, top: int) -> dict | None:
    con = ds.con
    t = qi(roles["time"]) if roles.get("time") else None
    orders = ([(f"{t}, {qi(ROW)}", "time, then file order")] if t else []) + \
             [(qi(ROW), "file order"), (f"{qi(ROW)} DESC", "reverse file order")]
    def rate(c, order, part):
        bb = f"CAST({qi(c)} AS DOUBLE)"
        w = f"OVER ({'PARTITION BY ' + qi(part) + ' ' if part else ''}ORDER BY {order})"
        okp, okm, n = con.execute(f"""SELECT count(*) FILTER (WHERE abs(b - pb - s) <= {tol} + 1e-14 * abs(b)),
            count(*) FILTER (WHERE abs(b - pb + s) <= {tol} + 1e-14 * abs(b)), count(pb) FROM (
            SELECT {bb} b, lag({bb}) {w} pb, {sx} s FROM {ds.table})""").fetchone()
        n = int(n or 0)
        return [(okp / n, c, order, oname_of[order], 1, n, part), (okm / n, c, order, oname_of[order], -1, n, part)] if n else []
    oname_of = dict(orders)
    tried = []
    for c in roles["balance_candidates"][:8]:
        for order, _ in orders:
            tried += rate(c, order, None)
    tried.sort(key=lambda x: -x[0])
    # Several accounts in one file: the balance runs per account.
    if tried and tried[0][0] < 0.999:
        for r0 in tried[:2]:
            for part in roles.get("partition_candidates", [])[:4]:
                tried += rate(r0[1], r0[2], part)
        tried.sort(key=lambda x: -x[0])
    best = tried[0] if tried else None
    if not best or best[0] < 0.9:
        return None
    _, c, order, oname, sign, n, part = best
    b = f"CAST({qi(c)} AS DOUBLE)"
    if part:
        oname += f", per {part}"
    pby = f"PARTITION BY {qi(part)} " if part else ""
    tsel = f", CAST({t} AS VARCHAR) AS at_time" if t else ""
    con.execute(f"""CREATE OR REPLACE TEMP TABLE __bal AS SELECT {qi(ROW)} AS "row"{tsel},
        lag({b}) OVER ({pby}ORDER BY {order}) AS previous_balance, ({sign}) * {sx} AS movement,
        lag({b}) OVER ({pby}ORDER BY {order}) + ({sign}) * {sx} AS expected_balance, {b} AS balance,
        row_number() OVER (ORDER BY {(qi(part) + ', ') if part else ''}{order}) AS seq{(', ' + qi(part) + ' AS part') if part else ''}
        FROM {ds.table}""")
    breaks = con.execute(f"SELECT count(*) FROM __bal WHERE abs(balance - expected_balance) > {tol} + 1e-14 * abs(balance)").fetchone()[0]
    sample = con.execute(f"""SELECT * EXCLUDE (seq), balance - expected_balance AS delta FROM __bal
        WHERE abs(balance - expected_balance) > {tol} + 1e-14 * abs(balance) ORDER BY seq LIMIT {top}""").df()
    # A single mistyped balance breaks twice (into the row and out of it, deltas cancel);
    # a missing or extra movement breaks once and shifts every later balance.
    kinds = con.execute(f"""WITH b AS (SELECT seq, balance - expected_balance d FROM __bal
            WHERE abs(balance - expected_balance) > {tol} + 1e-14 * abs(balance)),
        l AS (SELECT seq, d, lead(seq) OVER (ORDER BY seq) nseq, lead(d) OVER (ORDER BY seq) nd,
                     lag(seq) OVER (ORDER BY seq) pseq, lag(d) OVER (ORDER BY seq) pd FROM b)
        SELECT count(*) FILTER (WHERE nseq = seq + 1 AND abs(d + nd) <= 2 * {tol}),
               count(*) FILTER (WHERE NOT coalesce(nseq = seq + 1 AND abs(d + nd) <= 2 * {tol}, false)
                                  AND NOT coalesce(pseq = seq - 1 AND abs(d + pd) <= 2 * {tol}, false)) FROM l""").fetchone()
    ends = con.execute("SELECT first(coalesce(balance - movement, balance) ORDER BY seq), last(balance ORDER BY seq) FROM __bal"
                       + (" WHERE part = (SELECT first(part ORDER BY seq) FROM __bal)" if part else "")).fetchone()
    ids = [int(r) for r in con.execute(f"SELECT \"row\" FROM __bal WHERE abs(balance - expected_balance) > {tol} + 1e-14 * abs(balance) ORDER BY seq").fetchall() for r in r]
    con.execute("DROP TABLE IF EXISTS __bal")
    return {"column": c, "row_order": oname, "per": part, "rule": f"{c} = previous {c} {'+' if sign > 0 else '-'} movement",
            "rows_checked": n, "consistent_pct": round(100 * (n - breaks) / max(n, 1), 4), "breaks": int(breaks),
            "wrong_balance_rows": int(kinds[0] or 0), "balance_jumps": int(kinds[1] or 0),
            "opening_balance": ends[0], "closing_balance": ends[1], "break_sample": sample.to_dict("records"),
            "break_row_ids": ids, "sign": sign}


def analyze_ledger(ds: Dataset, roles: dict, text: dict | None = None, top: int = 15) -> dict:
    con = ds.con
    dec = int(roles.get("decimals") or 0)
    # A stored balance may be rounded from an unrounded running total: allow one unit of its last decimal.
    tol = 1.001 * 10 ** (-dec)
    sx = signed_sql(roles)
    out: dict = {"roles": {k: v for k, v in roles.items() if k not in ("balance_candidates", "partition_candidates")}}
    bal = _balance(ds, roles, sx, tol, top)
    if bal and bal.pop("sign") < 0 and roles.get("orientation_from") == "unknown":
        # The balance tells which side is money in.
        roles["in_column"], roles["out_column"] = roles["out_column"], roles["in_column"]
        roles["orientation_from"] = "running balance"
        sx = signed_sql(roles)
        out["roles"] = {k: v for k, v in roles.items() if k not in ("balance_candidates", "partition_candidates")}
    if roles.get("orientation_from") == "unknown" and not bal:
        return None  # two exclusive columns with no names and no balance: not evidence of a ledger
    out["balance"] = bal
    tcol = f"CAST(x.{qi(roles['time'])} AS TIMESTAMP)" if roles.get("time") else "NULL::TIMESTAMP"
    sxx = signed_sql(roles, "x.")
    join, tsel, psel = "", "NULL::INTEGER", "NULL::VARCHAR"
    if text:
        join = (f"LEFT JOIN {text['_table']} f ON f.v = upper(trim(CAST(x.{qi(text['column'])} AS VARCHAR)))")
        tsel, psel = "f.t", "f.party"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE __led AS
        SELECT x.{qi(ROW)} AS rid, {tcol} AS t, {sxx} AS s, {tsel} AS tmpl, {psel} AS party
        FROM {ds.table} x {join} WHERE {sxx} IS NOT NULL""")
    r = con.execute("""SELECT count(*) FILTER (WHERE s > 0), coalesce(sum(s) FILTER (WHERE s > 0), 0),
        count(*) FILTER (WHERE s < 0), coalesce(-sum(s) FILTER (WHERE s < 0), 0), count(*) FILTER (WHERE s = 0),
        min(t)::VARCHAR, max(t)::VARCHAR FROM __led""").fetchone()
    out.update({"in_rows": int(r[0]), "in_amount": float(r[1]), "out_rows": int(r[2]), "out_amount": float(r[3]),
                "zero_rows": int(r[4]), "net": float(r[1] - r[3]), "first": r[5], "last": r[6]})
    labels = {t["id"]: t["template"] for t in (text or {}).get("templates", [])}
    if text:
        bt = con.execute(f"""SELECT tmpl, count(*) FILTER (WHERE s > 0) in_n, coalesce(sum(s) FILTER (WHERE s > 0), 0) in_amt,
            count(*) FILTER (WHERE s < 0) out_n, coalesce(-sum(s) FILTER (WHERE s < 0), 0) out_amt,
            count(DISTINCT party) parties FROM __led GROUP BY 1 ORDER BY count(*) DESC LIMIT {top * 2}""").df()
        bt.insert(0, "template", [labels.get(int(t), "(unmatched text)") if pd.notna(t) and t else "(unmatched text)"
                                  for t in bt["tmpl"]])
        out["by_template"] = bt.drop(columns=["tmpl"]).to_dict("records")
        con.execute("""CREATE OR REPLACE TEMP TABLE __pty AS SELECT party,
            count(*) FILTER (WHERE s > 0) in_n, coalesce(sum(s) FILTER (WHERE s > 0), 0) in_amt,
            count(*) FILTER (WHERE s < 0) out_n, coalesce(-sum(s) FILTER (WHERE s < 0), 0) out_amt,
            min(t)::VARCHAR first_seen, max(t)::VARCHAR last_seen FROM __led WHERE party IS NOT NULL GROUP BY 1""")
        pc = con.execute("""SELECT count(*), count(*) FILTER (WHERE in_n > 0 AND out_n = 0),
            count(*) FILTER (WHERE out_n > 0 AND in_n = 0), count(*) FILTER (WHERE in_n > 0 AND out_n > 0) FROM __pty""").fetchone()
        out["parties"] = {"total": int(pc[0]), "only_send_in": int(pc[1]), "only_receive_out": int(pc[2]),
                          "both_directions": int(pc[3])}
        out["top_parties"] = con.execute(f"""SELECT *, in_amt - out_amt AS net FROM __pty
            ORDER BY in_amt + out_amt DESC, party LIMIT {top}""").df().to_dict("records")
        out["two_way_parties"] = con.execute(f"""SELECT *, in_amt - out_amt AS net FROM __pty WHERE in_n > 0 AND out_n > 0
            ORDER BY least(in_amt, out_amt) DESC, party LIMIT {top}""").df().to_dict("records")
        con.execute("DROP TABLE IF EXISTS __pty")
    out["pairing"] = _pairing(con, dec, labels, top, has_time=bool(roles.get("time")))
    con.execute("DROP TABLE IF EXISTS __led")
    return out


def _pairing(con, dec: int, labels: dict, top: int, has_time: bool) -> dict:
    """Pair outflows with inflows of exactly the same amount.

    Each outflow takes the most recent earlier inflow of that amount that is still unpaired
    (last in, first out). That gives the shortest holding times, which is what a pass-through
    or a reversal looks like; first-in-first-out would pair new payments with stale receipts.
    """
    scale = 10 ** dec
    df = con.execute(f"""WITH k AS (SELECT *, CAST(round(abs(s) * {scale}) AS BIGINT) AS key FROM __led WHERE s <> 0),
        two_sided AS (SELECT key FROM k GROUP BY key HAVING bool_or(s > 0) AND bool_or(s < 0))
        SELECT rid, epoch(t) AS ts, s > 0 AS is_in, key, abs(s) AS amt, tmpl, party FROM k
        WHERE key IN (SELECT key FROM two_sided) ORDER BY key, t NULLS LAST, rid""").df()
    n_in = int(con.execute("SELECT count(*) FROM __led WHERE s > 0").fetchone()[0])
    pairs = []
    if len(df):
        keys, ts, is_in = df["key"].to_numpy(), df["ts"].to_numpy(dtype=float), df["is_in"].to_numpy()
        q: deque = deque()
        cur = None
        for i in range(len(df)):
            if keys[i] != cur:
                cur = keys[i]
                q.clear()
            if is_in[i]:
                q.append(i)
            elif q:
                pairs.append((q.pop(), i))
    out = {"inflows": n_in, "matched": len(pairs), "unmatched": n_in - len(pairs),
           "matched_pct": round(100 * len(pairs) / max(n_in, 1), 2)}
    if not pairs:
        return out
    a = np.array([p[0] for p in pairs])
    b = np.array([p[1] for p in pairs])
    amt = df["amt"].to_numpy()[a]
    out["matched_amount"] = float(amt.sum())
    tm = np.array([None if pd.isna(x) or not x else int(x) for x in df["tmpl"]], dtype=object)
    pt = np.array([None if pd.isna(x) else x for x in df["party"]], dtype=object)
    same_source = np.array([(pt[i] is not None and pt[i] == pt[j]) or
                            (pt[i] is None and pt[j] is None and tm[i] is not None and tm[i] == tm[j]) for i, j in pairs])
    if has_time:
        hold = (ts[b] - ts[a]) / 86400.0
        bins = [(-1e-9, 1, "under 1 day"), (1, 2, "1 to 2 days"), (2, 3, "2 to 3 days"), (3, 7, "3 to 7 days"),
                (7, 30, "7 to 30 days"), (30, 1e12, "over 30 days")]
        out["holding_time"] = [{"held": lbl, "pairs": int(((hold > lo) & (hold <= hi)).sum()) if lo >= 0 else
                                int((hold <= hi).sum())} for lo, hi, lbl in bins]
        out["median_hold_days"] = round(float(np.median(hold)), 3)
        quick = same_source & (hold <= 1)
        out["returned_to_same_source_within_1_day"] = int(quick.sum())
    out["returned_to_same_source"] = int(same_source.sum())

    def lab(x):
        return labels.get(int(x), "(unmatched text)") if x is not None and pd.notna(x) and x else "(no template)"
    route = Counter()
    route_amt = Counter()
    for (i, j), v in zip(pairs, amt):
        route[(lab(tm[i]), lab(tm[j]))] += 1
        route_amt[(lab(tm[i]), lab(tm[j]))] += v
    out["routes"] = [{"in_via": k[0], "out_via": k[1], "pairs": n, "amount": float(route_amt[k])}
                     for k, n in route.most_common(top)]
    pp = Counter()
    for i, j in pairs:
        if pt[i] is not None and pt[j] is not None and pt[i] != pt[j]:
            pp[(pt[i], pt[j])] += 1
    out["party_to_party_top"] = [{"from": k[0], "to": k[1], "pairs": n} for k, n in pp.most_common(top)]
    out["_party_edges"] = [(k[0], k[1], n) for k, n in pp.items()]
    matched_in = set(df["rid"].to_numpy()[a].tolist())
    un = con.execute(f"SELECT rid AS \"row\", t::VARCHAR AS at_time, s AS amount, tmpl, party FROM __led WHERE s > 0 "
                     f"ORDER BY s DESC, rid LIMIT {top * 4}").df()
    un = un[~un["row"].isin(matched_in)].head(top)
    un["tmpl"] = [lab(x) for x in un["tmpl"]]
    out["largest_unmatched_inflows"] = un.rename(columns={"tmpl": "template"}).to_dict("records")
    if has_time:
        # Peak outstanding: paired inflows received but not yet paid out.
        ev = np.concatenate([np.stack([ts[a], amt], 1), np.stack([ts[b], -amt], 1)])
        ev = ev[np.lexsort((-ev[:, 1], ev[:, 0]))]
        run = np.cumsum(ev[:, 1])
        k = int(np.argmax(run))
        out["peak_outstanding"] = {"amount": float(run[k]), "at": str(pd.Timestamp(ev[k, 0], unit="s"))}
    return out
