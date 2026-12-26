"""Event and log analysis (network traffic, access logs, forensics).

Runs when the table has a source and a destination (IP addresses or hosts),
ideally with a timestamp and ports. Baselines are robust statistics
(median and MAD) per source, so a flagged hour always comes with its reason.
"""
from __future__ import annotations

from .engine import Dataset, qi
from .profile import ColumnProfile, tokens

SRC = {"src", "source", "orig", "from", "client", "l", "local", "sip", "saddr"}
DST = {"dst", "dest", "destination", "resp", "to", "server", "r", "remote", "dip", "daddr"}
BYTES = {"bytes", "byte", "size", "len", "length", "octets", "packets", "pkts", "f", "flow", "volume"}


def detect(profiles: list[ColumnProfile]) -> dict | None:
    cands = [p for p in profiles if p.role == "ip" or (p.role in ("account", "id", "category", "text")
                                                         and tokens(p.name) & {"ip", "host", "addr", "ipn", "asn", "mac", "hostname"})]
    if len(cands) < 2:
        return None
    src = next((p.name for p in cands if tokens(p.name) & SRC), None)
    dst = next((p.name for p in cands if tokens(p.name) & DST and p.name != src), None)
    if src is None and len(cands) >= 2:
        src = cands[0].name
    if dst is None:
        dst = next((p.name for p in cands if p.name != src), None)
    if src is None or dst is None:
        return None
    ports = [p.name for p in profiles if p.role == "port"]
    dport = next((c for c in ports if tokens(c) & (DST | {"dport", "dstport"})), ports[-1] if ports else None)
    ts = next((p.name for p in profiles if p.role == "datetime"), None)
    measures = [p for p in profiles if p.role == "measure"]
    size = next((p.name for p in measures if tokens(p.name) & BYTES), None)
    return {"source": src, "destination": dst, "time": ts, "port": dport, "bytes": size}


def analyze_logs(ds: Dataset, roles: dict, top: int = 15) -> dict:
    con = ds.con
    s, d = qi(roles["source"]), qi(roles["destination"])
    port = f"CAST({qi(roles['port'])} AS BIGINT)" if roles.get("port") else "NULL::BIGINT"
    size = f"CAST({qi(roles['bytes'])} AS DOUBLE)" if roles.get("bytes") else "1.0"
    ts = f"CAST({qi(roles['time'])} AS TIMESTAMP)" if roles.get("time") else "NULL::TIMESTAMP"
    con.execute(f"""CREATE OR REPLACE TEMP VIEW __ev AS SELECT CAST({s} AS VARCHAR) src, CAST({d} AS VARCHAR) dst,
        {port} port, {size} sz, {ts} ts FROM {ds.table} WHERE {s} IS NOT NULL AND {d} IS NOT NULL""")
    q = lambda sql: con.execute(sql).df()
    row = con.execute("""SELECT count(*), count(DISTINCT src), count(DISTINCT dst), min(ts)::VARCHAR, max(ts)::VARCHAR,
        sum(sz) FROM __ev""").fetchone()
    out = {"roles": roles, "events": int(row[0]), "sources": int(row[1]), "destinations": int(row[2]),
           "first_seen": row[3], "last_seen": row[4], "total_volume": float(row[5] or 0)}
    out["distinct_pairs"] = int(con.execute("SELECT count(*) FROM (SELECT DISTINCT src, dst FROM __ev)").fetchone()[0])
    out["top_sources"] = q(f"SELECT src, count(*) events, sum(sz) volume, count(DISTINCT dst) destinations FROM __ev "
                           f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {top}").to_dict("records")
    out["top_destinations"] = q(f"SELECT dst, count(*) events, sum(sz) volume, count(DISTINCT src) sources FROM __ev "
                                f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {top}").to_dict("records")
    out["top_pairs"] = q(f"SELECT src, dst, count(*) events, sum(sz) volume FROM __ev GROUP BY 1, 2 "
                         f"ORDER BY 3 DESC, 1, 2 LIMIT {top}").to_dict("records")
    if roles.get("port"):
        out["top_ports"] = q(f"SELECT port, count(*) events, count(DISTINCT src) sources FROM __ev WHERE port IS NOT NULL "
                             f"GROUP BY 1 ORDER BY 2 DESC LIMIT {top}").to_dict("records")
        out["rare_ports"] = q(f"""SELECT port, count(*) events, count(DISTINCT src) sources FROM __ev WHERE port IS NOT NULL
            GROUP BY 1 HAVING count(*) <= greatest(1, 0.0001 * (SELECT count(*) FROM __ev)) AND count(DISTINCT src) <= 3
            ORDER BY 2, 1 LIMIT {top}""").to_dict("records")
    if not roles.get("time"):
        out["note"] = "no timestamp column: baselines and bursts need one"
        return out
    # Hourly activity per source, baseline = that source's own median and MAD.
    con.execute("""CREATE OR REPLACE TEMP TABLE __h AS SELECT src, date_trunc('hour', ts) h, count(*) n,
        count(DISTINCT dst) nd, count(DISTINCT port) np, sum(sz) vol FROM __ev WHERE ts IS NOT NULL GROUP BY 1, 2""")
    bursts = q("""WITH b AS (SELECT src, median(n) med, count(*) n_hours FROM __h GROUP BY 1),
        m AS (SELECT h.src, median(abs(h.n - b.med)) * 1.4826 mad FROM __h h JOIN b USING (src) GROUP BY 1)
        SELECT h.src, h.h::VARCHAR AS \"hour\", h.n events, b.med usual_median, round(m.mad, 2) usual_mad
        FROM __h h JOIN b USING (src) JOIN m USING (src)
        WHERE b.n_hours >= 6 AND h.n >= 50 AND h.n > b.med + 8 * greatest(m.mad, 1)
        ORDER BY h.n / greatest(b.med, 1) DESC, 1, 2""")
    out["bursts"] = int(len(bursts))
    out["bursts_top"] = bursts.head(top).to_dict("records")
    out["burst_keys"] = [f"{r.src}|{r.hour}" for r in bursts.itertuples()]
    # Scans: one source touching many ports or many destinations within an hour.
    scans = q("""WITH g AS (SELECT median(np) mp, median(nd) md FROM __h)
        SELECT src, h::VARCHAR AS \"hour\", np distinct_ports, nd distinct_destinations, n events FROM __h, g
        WHERE (np >= 100 AND np > 20 * greatest(g.mp, 1)) OR (nd >= 100 AND nd > 20 * greatest(g.md, 1))
        ORDER BY greatest(np, nd) DESC, 1, 2""")
    out["scans"] = int(len(scans))
    out["scans_top"] = scans.head(top).to_dict("records")
    out["scan_sources"] = sorted(set(scans["src"].tolist()))
    # New destinations: pairs first seen in the last 30% of the time span, for known sources.
    newd = q(f"""WITH cut AS (SELECT min(ts) + 0.7 * (max(ts) - min(ts)) c FROM __ev),
        first AS (SELECT src, dst, min(ts) f FROM __ev GROUP BY 1, 2),
        known AS (SELECT DISTINCT src FROM first, cut WHERE f < c)
        SELECT src, count(*) new_destinations FROM first, cut WHERE f >= c AND src IN (SELECT src FROM known)
        GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {top}""")
    out["new_destinations_top"] = newd.to_dict("records")
    out["activity_by_hour_of_day"] = q("SELECT hour(ts) AS hour_of_day, count(*) events FROM __ev WHERE ts IS NOT NULL "
                                       "GROUP BY 1 ORDER BY 1").to_dict("records")
    con.execute("DROP TABLE IF EXISTS __h")
    return out
