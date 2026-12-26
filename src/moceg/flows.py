"""Flow analysis for transfer data (escrow, payments, ledgers).

Runs when two identifier columns share the same kind of values (sender and receiver)
plus, optionally, an amount and a time. Rows become a graph of accounts; every
finding is a count or a sum, so it is exact and explainable.
"""
from __future__ import annotations

from .engine import Dataset, qi
from .profile import ColumnProfile, tokens

SRC = {"orig", "origin", "src", "source", "sender", "payer", "from", "debtor", "remitter", "originator"}
DST = {"dest", "destination", "dst", "receiver", "recipient", "payee", "to", "creditor", "beneficiary"}
AMOUNT = {"amount", "amt", "value", "sum", "total", "transfer", "transaction", "payment"}


def detect(ds: Dataset, profiles: list[ColumnProfile]) -> dict | None:
    ids = [p.name for p in profiles if p.role in ("account", "id", "category") and p.distinct >= 10
           and not (tokens(p.name) & {"ip", "port"})]
    best = None
    for a in ids:
        for b in ids:
            if a == b:
                continue
            ta, tb = tokens(a), tokens(b)
            name_score = (1 if ta & SRC else 0) + (1 if tb & DST else 0) - (1 if ta & DST else 0) - (1 if tb & SRC else 0)
            if name_score < 1:
                continue
            ov = ds.scalar(
                f"WITH x AS (SELECT DISTINCT CAST({qi(a)} AS VARCHAR) v FROM (SELECT {qi(a)} FROM {ds.table} LIMIT 200000)), "
                f"y AS (SELECT DISTINCT CAST({qi(b)} AS VARCHAR) v FROM (SELECT {qi(b)} FROM {ds.table} LIMIT 200000)) "
                f"SELECT count(*) FROM x JOIN y USING (v)")
            if not ov and name_score < 2:
                continue  # sender and receiver must share accounts, or both be named as such
            score = name_score + (1 if ov and ov > 0 else 0)
            if best is None or score > best[0]:
                best = (score, a, b, int(ov or 0))
    if best is None:
        return None
    _, src, dst, overlap = best
    measures = [p for p in profiles if p.role == "measure"]
    amount = next((p.name for p in measures if tokens(p.name) & AMOUNT), None)
    if amount is None and measures:
        amount = max(measures, key=lambda p: abs(p.mean or 0)).name
    ts = next((p.name for p in profiles if p.role == "datetime"), None)
    step = next((p.name for p in profiles if p.role in ("measure", "category") and tokens(p.name) & {"step", "hour", "period"}), None)
    return {"source": src, "destination": dst, "amount": amount, "time": ts or step,
            "time_is_timestamp": ts is not None, "shared_accounts": overlap}


def analyze_flows(ds: Dataset, roles: dict, top: int = 15) -> dict:
    s, d = qi(roles["source"]), qi(roles["destination"])
    amt = f"CAST({qi(roles['amount'])} AS DOUBLE)" if roles.get("amount") else "1.0"
    con = ds.con
    con.execute(f"CREATE OR REPLACE TEMP VIEW __edges AS SELECT CAST({s} AS VARCHAR) src, CAST({d} AS VARCHAR) dst, "
                f"{amt} amt FROM {ds.table} WHERE {s} IS NOT NULL AND {d} IS NOT NULL")
    con.execute("""CREATE OR REPLACE TEMP TABLE __acct AS
        WITH o AS (SELECT src a, count(*) out_n, sum(amt) out_amt, count(DISTINCT dst) out_cp FROM __edges GROUP BY 1),
             i AS (SELECT dst a, count(*) in_n, sum(amt) in_amt, count(DISTINCT src) in_cp FROM __edges GROUP BY 1)
        SELECT coalesce(o.a, i.a) account, coalesce(out_n,0) out_n, coalesce(out_amt,0) out_amt, coalesce(out_cp,0) out_cp,
               coalesce(in_n,0) in_n, coalesce(in_amt,0) in_amt, coalesce(in_cp,0) in_cp,
               coalesce(in_amt,0) - coalesce(out_amt,0) net
        FROM o FULL OUTER JOIN i ON o.a = i.a""")
    q = lambda sql: con.execute(sql).df()
    summ = con.execute("""SELECT (SELECT count(*) FROM __edges), (SELECT count(*) FROM __acct),
        (SELECT sum(amt) FROM __edges), (SELECT count(*) FROM __edges WHERE src = dst),
        (SELECT count(*) FROM __acct WHERE out_n > 0 AND in_n = 0), (SELECT count(*) FROM __acct WHERE in_n > 0 AND out_n = 0),
        (SELECT count(*) FROM __acct WHERE in_n > 0 AND out_n > 0),
        (SELECT count(*) FROM (SELECT DISTINCT src, dst FROM __edges))""").fetchone()
    out = {
        "roles": roles,
        "transfers": int(summ[0]), "accounts": int(summ[1]), "total_amount": float(summ[2] or 0),
        "self_transfers": int(summ[3]), "only_send": int(summ[4]), "only_receive": int(summ[5]),
        "send_and_receive": int(summ[6]), "distinct_links": int(summ[7]),
    }
    out["degree_fingerprint"] = q("""SELECT CASE WHEN n = 1 THEN '1' WHEN n <= 5 THEN '2-5' WHEN n <= 20 THEN '6-20'
        WHEN n <= 100 THEN '21-100' ELSE '>100' END AS transfers_per_account, count(*) accounts
        FROM (SELECT out_n + in_n n FROM __acct) GROUP BY 1 ORDER BY min(n)""").to_dict("records")
    out["top_accounts"] = q(f"SELECT * FROM __acct ORDER BY in_amt + out_amt DESC, account LIMIT {top}").to_dict("records")
    # Pass-through: money comes in and (almost) all of it goes out again.
    pt = q("""SELECT account, in_n, in_amt, out_n, out_amt, net FROM __acct
        WHERE in_n > 0 AND out_n > 0 AND in_amt > 0 AND abs(in_amt - out_amt) <= 0.02 * in_amt
        ORDER BY in_amt DESC, account""")
    out["pass_through_accounts"] = int(len(pt))
    out["pass_through_top"] = pt.head(top).to_dict("records")
    out["pass_through_ids"] = pt["account"].tolist()
    if roles.get("time"):
        tcol = qi(roles["time"])
        tt = f"CAST({tcol} AS TIMESTAMP)" if roles.get("time_is_timestamp", True) else f"CAST({tcol} AS DOUBLE)"
        win = "INTERVAL 48 HOUR" if roles.get("time_is_timestamp", True) else "48"
        rp = q(f"""WITH e AS (SELECT CAST({s} AS VARCHAR) src, CAST({d} AS VARCHAR) dst, {amt} amt, {tt} t
                   FROM {ds.table} WHERE {s} IS NOT NULL AND {d} IS NOT NULL)
            SELECT i.dst account, count(*) hops, sum(i.amt) amount_in, sum(o.amt) amount_out
            FROM e i JOIN e o ON o.src = i.dst AND o.t >= i.t AND o.t <= i.t + {win}
                 AND o.amt BETWEEN 0.9 * i.amt AND i.amt AND o.dst <> i.src
            GROUP BY 1 ORDER BY 2 DESC, 3 DESC, 1""")
        out["rapid_pass_through_accounts"] = int(len(rp))
        out["rapid_pass_through_top"] = rp.head(top).to_dict("records")
        out["rapid_pass_through_ids"] = rp["account"].tolist()
    # Round trips: A pays B and B pays A. "Matched" = both directions within 10% in amount.
    rt = q("""WITH e AS (SELECT src, dst, sum(amt) amt, count(*) n FROM __edges WHERE src <> dst GROUP BY 1, 2)
        SELECT e1.src a, e1.dst b, e1.n a_to_b, e1.amt a_to_b_amt, e2.n b_to_a, e2.amt b_to_a_amt,
               greatest(e1.amt, e2.amt) <= 1.1 * least(e1.amt, e2.amt) AS is_matched
        FROM e e1 JOIN e e2 ON e1.src = e2.dst AND e1.dst = e2.src WHERE e1.src < e1.dst
        ORDER BY is_matched DESC, e1.amt + e2.amt DESC, a, b""")
    out["round_trips"] = int(len(rt))
    out["matched_round_trips"] = int(rt["is_matched"].sum()) if len(rt) else 0
    out["round_trips_top"] = rt.head(top).to_dict("records")
    out["matched_round_trip_ids"] = [f"{r.a}|{r.b}" for r in rt[rt["is_matched"]].itertuples()] if len(rt) else []
    # Loops of three (A -> B -> C -> A), skipped when hubs would make it too costly.
    cost = con.execute("SELECT sum(out_cp * in_cp) FROM __acct WHERE out_n > 0 AND in_n > 0").fetchone()[0] or 0
    if cost <= 50_000_000:
        loops = q("""WITH e AS (SELECT src, dst, sum(amt) amt FROM __edges WHERE src <> dst GROUP BY 1, 2),
            m AS (SELECT account FROM __acct WHERE in_n > 0 AND out_n > 0),
            f AS (SELECT * FROM e WHERE src IN (SELECT account FROM m) AND dst IN (SELECT account FROM m))
            SELECT f1.src a, f1.dst b, f2.dst c, f1.amt ab, f2.amt bc, f3.amt ca,
                   greatest(f1.amt, f2.amt, f3.amt) <= 1.1 * least(f1.amt, f2.amt, f3.amt) AS is_matched
            FROM f f1 JOIN f f2 ON f1.dst = f2.src
            JOIN f f3 ON f2.dst = f3.src AND f3.dst = f1.src
            WHERE f1.src < f1.dst AND f1.src < f2.dst AND f1.dst <> f2.dst ORDER BY is_matched DESC, 1, 2, 3""")
        out["loops_of_three"] = int(len(loops))
        out["matched_loops"] = int(loops["is_matched"].sum()) if len(loops) else 0
        out["loops_top"] = loops.head(top).to_dict("records")
        out["matched_loop_ids"] = ["|".join(sorted([r.a, r.b, r.c])) for r in loops[loops["is_matched"]].itertuples()] if len(loops) else []
    else:
        out["loops_of_three"] = None
        out["loops_note"] = "skipped: hub accounts make the search too large for this machine"
    # Fan-out / fan-in outliers by number of counterparties (robust z).
    for col, name in (("out_cp", "fan_out"), ("in_cp", "fan_in")):
        med, mad = con.execute(f"SELECT median({col}), median(abs({col} - (SELECT median({col}) FROM __acct WHERE {col} > 0))) "
                               f"FROM __acct WHERE {col} > 0").fetchone()
        med, mad = float(med or 0), float(mad or 0) * 1.4826
        thr = med + 8 * max(mad, 1.0)
        df = q(f"SELECT account, {col} counterparties, out_amt, in_amt FROM __acct WHERE {col} > {thr} "
               f"ORDER BY {col} DESC, account LIMIT {top}")
        out[name + "_threshold"] = thr
        out[name + "_outliers"] = int(con.execute(f"SELECT count(*) FROM __acct WHERE {col} > {thr}").fetchone()[0])
        out[name + "_top"] = df.to_dict("records")
    con.execute("DROP TABLE IF EXISTS __acct")
    return out
