"""Formulas pasted from a spreadsheet, whole-column functions, and rules given by a client."""
import pandas as pd
import pytest

from moceg.audit import check_rule
from moceg.engine import open_dataset, restore_dataset
from moceg.expr import FormulaError, column_letter, compile_formula, from_spreadsheet


@pytest.fixture()
def ds():
    return open_dataset(pd.DataFrame({"Price": [1.5, 2, 3, 4], "Qty": [2, 3, 4, 0], "cust": ["a", "b", "a", "c"],
                                      "Total amount": [3.0, 6, 12.5, 1], "B": [1, 2, 3, 4]}))


def run(ds, f):
    sql, _ = compile_formula(from_spreadsheet(f, ds.columns), ds.columns)
    return [r[0] for r in ds.con.execute(f"SELECT {sql} FROM clean ORDER BY __row").fetchall()]


@pytest.mark.parametrize("formula, expected", [
    ("=A2*D2", [4.5, 12, 37.5, 4]),
    ("Price * Qty", [3, 6, 12, 0]),
    ("=A2/B2", [1.5, 1, 1, 1]),                       # B is a column name here, so B2 is not...
    ("=D3-D2", [None, 3, 6.5, -11.5]),
    ("=SUM(D:D)", [22.5] * 4),
    ("=SUM(A2:B2)", [3.5, 5, 7, 4]),
    ("=AVERAGE(A2:B2)", [1.75, 2.5, 3.5, 2]),
    ("=IF(A2>1,5;A2*0,5;0)", [0, 1, 1.5, 2]),
    ("=SUMIF(C:C;C2;D:D)", [15.5, 6, 15.5, 1]),
    ('COUNTIF(Qty, ">2")', [2] * 4),
    ('SUMIF(cust, "a", [Total amount])', [15.5] * 4),
    ('cust & "-" & Qty', ["a-2", "b-3", "a-4", "c-0"]),
    ("ROUNDUP(1.1 * 100, 0)", [110] * 4),
    ("AND(Price > 1, Qty > 2)", [False, True, True, False]),
    ("NOT Price > 2", [True, True, False, False]),
])
def test_spreadsheet_formulas(ds, formula, expected):
    if formula == "=A2/B2":
        expected = [0.75, 2 / 3, 0.75, None]           # ...it is the cell in the second column
    got = run(ds, formula)
    assert [None if g is None else g if isinstance(g, str) else pytest.approx(float(g)) for g in got] == expected


@pytest.mark.parametrize("formula, message", [
    ("SUM(A2:A9)", "several rows"), ("=$A$2*2", "fixed cell"), ("=H2+1", "Unknown column 'H2'"),
    ("SUM(PREV(Price))", "Add the inner part"), ("SUMIF(cust, Qty, Price)", "match the file"), ("=", "Type a formula"),
])
def test_unsupported_formulas_say_why(ds, formula, message):
    with pytest.raises(FormulaError, match=message):
        run(ds, formula)


def test_column_letters():
    assert [column_letter(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


def test_client_rule_counts_rows_that_cannot_be_checked():
    ds = open_dataset(pd.DataFrame({"a": [389, 778, None, 389], "b": [0, 389, 1, 389], "h": [1.0, 3.0, 2.0, 9.0]}))
    sql, _ = compile_formula("(a + b) / 389", ds.columns)
    r = check_rule(ds, "h", sql)
    assert (r["rows"], r["matching"], r["violations"], r["uncheckable"]) == (4, 2, 1, 1)
    assert r["exceptions"]["__row"].tolist() == [3]


def test_client_rule_across_rows_and_on_text():
    ds = open_dataset(pd.DataFrame({"m": [5, 3, 2], "bal": [5, 8, 11], "tag": ["hi", "lo", "hi"]}))
    sql, _ = compile_formula("IFNULL(PREV(bal), 0) + m", ds.columns)
    r = check_rule(ds, "bal", sql)
    assert (r["matching"], r["violations"]) == (2, 1)
    sql, _ = compile_formula('IF(m > 2, "hi", "lo")', ds.columns)
    r = check_rule(ds, "tag", sql)
    assert (r["matching"], r["violations"]) == (1, 2)


def test_stored_values_survive_reopening(ds):
    sql, _ = compile_formula("SUM(Price)", ds.columns)
    col = ds.store_values(f"SELECT __row, {sql} FROM clean")
    ds.add_column("all", sql, stored=col)
    ds.add_column("share", '"Price" / "all"')
    again = restore_dataset(ds.con, ds.state())
    assert again.sql("SELECT sum(share) s FROM clean")["s"][0] == pytest.approx(1)
    with pytest.raises(ValueError):
        again.drop_column("all")
    again.drop_column("share")
    again.drop_column("all")
    assert again.con.execute("SELECT count(*) FROM (DESCRIBE raw) WHERE column_name = ?", [col]).fetchone()[0] == 0
