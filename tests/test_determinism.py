"""Same file, same report: the result must not depend on thread count or on where DuckDB stores the data."""
import json

from moceg import analyze, connect, open_dataset
from synth import bank_statement


def _report(df, threads, database):
    r = analyze(None, dataset=open_dataset(df, con=connect(threads=threads, database=database)))
    r.pop("timings")
    return json.loads(json.dumps(r, default=str))


def _same(a, b, path=""):
    if isinstance(a, dict):
        assert set(a) == set(b), path
        for k in a:
            _same(a[k], b[k], f"{path}/{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{path}[{i}]")
    elif isinstance(a, float) and isinstance(b, float):
        assert abs(a - b) <= 1e-9 * max(1.0, abs(a)), path      # parallel sums differ in the last bits
    else:
        assert a == b, path


def test_report_does_not_depend_on_threads_or_storage(tmp_path):
    df, _ = bank_statement(n=60_000, seed=4)
    _same(_report(df, 1, ":memory:"), _report(df, 4, str(tmp_path / "case.duckdb")))
