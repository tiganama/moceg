"""Column profiling and role detection (fixed rules, no AI).

Roles drive which analysis modules run:
  measure   numeric values that can take part in formulas
  id        row or entity identifiers (never used in formulas)
  account   identifier columns that look like parties of a transfer
  category  small set of repeated labels
  flag      two values (yes/no, 0/1)
  datetime  dates and timestamps
  ip        IPv4/IPv6 addresses
  port      network ports
  text      free text
  constant  a single value
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

import numpy as np
import pandas as pd

from .engine import Dataset, qi

NUMERIC_TYPES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
                 "UINTEGER", "UBIGINT", "FLOAT", "DOUBLE", "REAL", "DECIMAL")
INT_TYPES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT")

_IPV4 = re.compile(r"^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$")
_IPV6 = re.compile(r"^[0-9a-fA-F:]{2,39}$")
_TOKEN = re.compile(r"[a-z]+|\d+")

ID_TOKENS = {"id", "uuid", "guid", "key", "no", "num", "number", "code", "ref", "index", "idx", "nik", "nip"}
ACCOUNT_TOKENS = {"account", "acct", "acc", "name", "orig", "origin", "dest", "destination", "src", "source",
                  "dst", "sender", "receiver", "recipient", "payer", "payee", "from", "to", "debtor", "creditor",
                  "beneficiary", "customer", "merchant", "wallet", "iban"}
PORT_TOKENS = {"port", "sport", "dport", "srcport", "dstport"}
IP_TOKENS = {"ip", "ipv4", "ipv6", "addr", "address", "host", "ipn"}
CATEGORY_TOKENS = {"type", "class", "code", "status", "level", "group", "category", "cat", "segment", "region",
                   "zone", "grade", "tier", "kind", "label", "flag", "state", "branch", "channel"}
TIME_TOKENS = {"date", "time", "timestamp", "ts", "datetime", "day", "created", "updated", "at"}


def tokens(name: str) -> set[str]:
    # split camelCase and snake_case
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name)).lower()
    return set(_TOKEN.findall(s))


def base_type(t: str) -> str:
    return t.upper().split("(")[0].strip()


def is_numeric_type(t: str) -> bool:
    return base_type(t) in NUMERIC_TYPES


def decimals_of(values: np.ndarray, max_dec: int = 6) -> int | None:
    """Smallest number of decimal places that represents ~all values exactly; None = free float."""
    v = values[np.isfinite(values)]
    if len(v) == 0:
        return 0
    v = v[:5000]
    for d in range(0, max_dec + 1):
        scaled = v * (10.0 ** d)
        err = np.abs(scaled - np.round(scaled))
        if np.mean(err < 1e-6 * np.maximum(1.0, np.abs(scaled)) + 1e-9) >= 0.995:
            return d
    return None


@dataclass
class ColumnProfile:
    name: str
    dtype: str
    role: str
    non_null: int
    nulls: int
    null_pct: float
    distinct: int
    distinct_pct: float
    decimals: int | None = None
    min: float | str | None = None
    max: float | str | None = None
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    zeros: int | None = None
    negatives: int | None = None
    outliers: int | None = None        # robust z > 6 (median/MAD)
    top_values: list = field(default_factory=list)
    cleaned: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def _f(x):
    try:
        if x is None or (isinstance(x, float) and not np.isfinite(x)):
            return None
        return float(x)
    except (TypeError, ValueError):
        return str(x)


def profile_dataset(ds: Dataset, sample: pd.DataFrame | None = None) -> list[ColumnProfile]:
    n = max(ds.n_rows, 1)
    smp = sample if sample is not None else ds.sample(20000)
    out: list[ColumnProfile] = []
    for c in ds.columns:
        t = ds.types[c]
        bt = base_type(t)
        q = qi(c)
        nn, dist = ds.con.execute(
            f"SELECT count({q}), approx_count_distinct({q}) FROM {ds.table}").fetchone()
        # HyperLogLog can merge a handful of values into one (DuckDB 1.5 counts two
        # account numbers as 1). Roles hinge on small counts, so count those exactly.
        if (dist or 0) < 10000:
            dist = ds.con.execute(f"SELECT count(DISTINCT {q}) FROM {ds.table}").fetchone()[0]
        dist = int(min(dist or 0, nn or 0))
        p = ColumnProfile(name=c, dtype=t, role="text", non_null=int(nn), nulls=int(n - nn),
                          null_pct=round(100 * (n - nn) / n, 3), distinct=dist,
                          distinct_pct=round(100 * dist / max(nn, 1), 3), cleaned=ds.cleaned.get(c))
        toks = tokens(c)
        col = smp[c] if c in smp else pd.Series(dtype=object)
        if is_numeric_type(t):
            mn, mx, mean, std, med, zeros, neg = ds.con.execute(
                f"SELECT min({q}), max({q}), avg({q}), stddev_samp({q}), median({q}), "
                f"count(*) FILTER (WHERE {q} = 0), count(*) FILTER (WHERE {q} < 0) FROM {ds.table}").fetchone()
            p.min, p.max, p.mean, p.std, p.median = _f(mn), _f(mx), _f(mean), _f(std), _f(med)
            p.zeros, p.negatives = int(zeros), int(neg)
            vals = pd.to_numeric(col, errors="coerce").to_numpy(dtype=float)
            p.decimals = 0 if bt in INT_TYPES else decimals_of(vals)
            fin = vals[np.isfinite(vals)]
            if len(fin) > 20:
                m = np.median(fin)
                mad = np.median(np.abs(fin - m)) * 1.4826
                if mad > 0:
                    frac = float(np.mean(np.abs(fin - m) / mad > 6))
                    p.outliers = int(round(frac * nn))
            p.role = _numeric_role(p, toks, bt, fin, n)
        elif bt.startswith("TIMESTAMP") or bt in ("DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE", "TIMESTAMP_NS", "TIMESTAMP_MS", "TIMESTAMP_S", "TIME"):
            mn, mx = ds.con.execute(f"SELECT min({q})::VARCHAR, max({q})::VARCHAR FROM {ds.table}").fetchone()
            p.min, p.max, p.role = mn, mx, "datetime"
        elif bt == "BOOLEAN":
            p.role = "flag"
        else:
            p.role = _text_role(p, toks, col, n, ds, c)
        if p.distinct <= 1:
            p.role = "constant"
        if p.role in ("category", "flag", "port", "account", "ip") or (p.role == "text" and p.distinct <= 1000):
            top = ds.con.execute(
                f"SELECT {q}::VARCHAR AS v, count(*) AS n FROM {ds.table} WHERE {q} IS NOT NULL "
                f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10").fetchall()
            p.top_values = [[v, int(k)] for v, k in top]
        out.append(p)
    return out


def _numeric_role(p: ColumnProfile, toks: set[str], bt: str, fin: np.ndarray, n: int) -> str:
    is_int = bt in INT_TYPES or p.decimals == 0
    if p.distinct == 2:
        return "flag"
    if is_int and toks & (IP_TOKENS | {"asn", "mac"}):
        return "id"
    if toks & PORT_TOKENS and is_int and (p.min or 0) >= 0 and (p.max or 0) <= 65535:
        return "port"
    if is_int and (toks & ID_TOKENS) and p.distinct_pct > 50:
        return "id"
    if is_int and len(fin) > 50 and p.distinct_pct > 99.5:
        s = np.sort(fin)
        d = np.diff(s)
        if len(d) and np.mean(d == d[0]) > 0.99 and d[0] > 0:  # 1,2,3... row numbers
            return "id"
    if is_int and p.distinct <= 50 and toks & CATEGORY_TOKENS:
        return "category"
    return "measure"


def _text_role(p: ColumnProfile, toks: set[str], col: pd.Series, n: int, ds: Dataset, c: str) -> str:
    vals = col.dropna().astype(str).str.strip()
    vals = vals[vals != ""]
    if len(vals) == 0:
        return "text"
    v = vals.head(2000)
    if v.str.match(_IPV4).mean() > 0.95 or ((toks & IP_TOKENS) and v.str.match(_IPV6).mean() > 0.95 and v.str.contains(":").mean() > 0.9):
        return "ip"
    # dates stored as text
    if toks & TIME_TOKENS or v.str.match(r"^\d{4}-\d{2}-\d{2}").mean() > 0.9 or v.str.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}").mean() > 0.9:
        parsed = pd.to_datetime(v, errors="coerce", format="mixed") if hasattr(pd, "to_datetime") else None
        if parsed is not None and parsed.notna().mean() > 0.95:
            p.notes.append("dates stored as text")
            return "datetime"
    if p.distinct == 2:
        return "flag"
    avg_len = v.str.len().mean()
    if toks & ACCOUNT_TOKENS and p.distinct > 20:
        return "account"
    if p.distinct_pct > 90 and avg_len <= 40 and v.str.contains(" ").mean() < 0.2:
        return "id"
    if p.distinct <= max(50, 0.05 * p.non_null) and avg_len <= 60:
        return "category"
    return "text"


def roles(profiles: list[ColumnProfile]) -> dict[str, list[str]]:
    r: dict[str, list[str]] = {}
    for p in profiles:
        r.setdefault(p.role, []).append(p.name)
    return r
