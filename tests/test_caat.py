"""Audit tests (Benford, duplicates, gaps, round amounts, timing) and saving/reopening datasets."""
import numpy as np
import pandas as pd

import moceg
from moceg import caat


def test_benford_conforms_on_lognormal_and_flags_uniform():
    rng = np.random.default_rng(0)
    good = moceg.open_dataset(pd.DataFrame({"amt": np.round(rng.lognormal(7, 2, 20000), 2)}))
    b = caat.benford(good, "amt")
    assert b["conformity_first"] in ("close conformity", "acceptable conformity")
    bad = moceg.open_dataset(pd.DataFrame({"amt": np.round(rng.uniform(100, 999, 20000), 2)}))
    assert caat.benford(bad, "amt")["conformity_first"] == "nonconformity"
    cond = caat.benford_condition("amt", 1)
    n = bad.scalar(f"SELECT count(*) FROM clean WHERE {cond}")
    assert n == next(r["count"] for r in caat.benford(bad, "amt")["first_digit"] if r["digit"] == 1)


def test_duplicates_gaps_round_timing():
    df = pd.DataFrame({"inv": [1, 2, 3, 5, 6, 6, 9], "amt": [10.0, 20.0, 20.0, 1000.0, 33.0, 33.0, 7.0],
                       "day": pd.to_datetime(["2026-01-03 10:00", "2026-01-03 23:00", "2026-01-03 23:00", "2026-01-05 09:00",
                                              "2026-01-06 09:00", "2026-01-06 09:00", "2026-01-07 03:00"])})
    ds = moceg.open_dataset(df)
    d = caat.duplicates(ds, ["amt", "day"])
    assert d["duplicate_groups"] == 2 and d["rows_in_duplicates"] == 4
    assert ds.scalar(f"SELECT count(*) FROM clean WHERE {caat.duplicates_condition(ds, ['amt', 'day'])}") == 4
    g = caat.sequence_gaps(ds, "inv")
    assert g["missing_numbers"] == 3 and g["numbers_used_twice_or_more"] == 1
    r = caat.round_numbers(ds, "amt")
    assert next(x for x in r["levels"] if x["multiple_of"] == 1000)["rows"] == 1
    t = caat.timing(ds, "day")
    assert t["weekend_rows"] == 3 and t["after_hours_rows"] == 3


def test_state_restore_and_calculated_columns(tmp_path):
    db = str(tmp_path / "d.duckdb")
    con = moceg.connect(database=db)
    ds = moceg.open_dataset(pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]}), con=con)
    ds.add_column("c", "a + b")
    ds.add_column("d", '"c" * 2')  # a calculated column can use an earlier one
    st = ds.state()
    con.close()
    ds2 = moceg.restore_dataset(moceg.connect(database=db), st)
    assert ds2.sql("SELECT d FROM clean ORDER BY __row")["d"].tolist() == [8.0, 12.0]
    try:
        ds2.drop_column("c")
        raise AssertionError("dropping a column another one uses must fail")
    except ValueError:
        pass
    ds2.drop_column("d")
    ds2.drop_column("c")
    assert ds2.columns == ["a", "b"]


def test_duplicates_ignore_zero_amounts():
    # A debit of 0 on a credit row is not a payment: two credits in the same minute are not duplicate debits.
    df = pd.DataFrame({"debit": [0.0, 0.0, 50.0, 50.0], "at": pd.to_datetime(["2026-01-02 10:00"] * 2 + ["2026-01-02 11:00"] * 2)})
    ds = moceg.open_dataset(df)
    d = caat.duplicates(ds, ["debit", "at"])
    assert d["duplicate_groups"] == 1 and d["rows_in_duplicates"] == 2
    assert ds.scalar(f"SELECT count(*) FROM clean WHERE {caat.duplicates_condition(ds, ['debit', 'at'])}") == 2


def test_suggest_skips_columns_with_few_values():
    from moceg.caat import suggest
    prof = [{"name": "Year", "role": "measure", "max": 2014, "median": 2013, "non_null": 5000, "distinct": 4, "dtype": "BIGINT"},
            {"name": "Pay", "role": "measure", "max": 250000, "median": 60000, "non_null": 5000, "distinct": 4800, "dtype": "DOUBLE"}]
    assert suggest({"profile": prof})["benford"] == ["Pay"]
