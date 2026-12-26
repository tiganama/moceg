"""Time profile: activity per day, gaps, and unusual days (robust z on daily counts), with the daily amount when there is one."""
from __future__ import annotations

from .engine import Dataset, qi


def analyze_time(ds: Dataset, time_col: str, measure: str | None = None, top: int = 10) -> dict:
    t = f"CAST({qi(time_col)} AS TIMESTAMP)"
    m = f"sum(CAST({qi(measure)} AS DOUBLE))" if measure else "NULL"
    con = ds.con
    con.execute(f"CREATE OR REPLACE TEMP TABLE __d AS SELECT date_trunc('day', {t}) d, count(*) n, {m} v "
                f"FROM {ds.table} WHERE {qi(time_col)} IS NOT NULL GROUP BY 1")
    first, last, days = con.execute("SELECT min(d)::VARCHAR, max(d)::VARCHAR, count(*) FROM __d").fetchone()
    span = con.execute("SELECT date_diff('day', min(d), max(d)) + 1 FROM __d").fetchone()[0] or 0
    out = {"column": time_col, "first_day": first, "last_day": last, "active_days": int(days),
           "span_days": int(span), "missing_days": int(span - days) if span else 0}
    med, mad = con.execute("SELECT median(n), median(abs(n - (SELECT median(n) FROM __d))) * 1.4826 FROM __d").fetchone()
    if med is not None:
        thr = 6 * max(float(mad or 0), 1.0)
        out["unusual_days"] = con.execute(
            f"SELECT d::VARCHAR AS \"day\", n AS \"rows\"{', v AS amount' if measure else ''} FROM __d WHERE abs(n - {float(med)}) > {thr} ORDER BY abs(n - {float(med)}) DESC LIMIT {top}"
        ).df().to_dict("records")
        out["median_rows_per_day"] = float(med)
        if measure:
            out["amount_column"] = measure
            out["median_amount_per_day"] = con.execute("SELECT median(v) FROM __d").fetchone()[0]
    out["by_weekday"] = con.execute("SELECT isodow(d) AS weekday, sum(n) AS n_rows FROM __d GROUP BY 1 ORDER BY 1").df().to_dict("records")
    con.execute("DROP TABLE IF EXISTS __d")
    return out
