import pandas as pd
import pytest

from moceg import open_dataset
from moceg.audit import check_rule
from moceg.expr import FormulaError, compile_formula

COLS = ["Price", "Quantity", "Region", "Gross Pay", "Order Date"]


def run(formula, df):
    ds = open_dataset(df)
    sql, _ = compile_formula(formula, ds.columns)
    return ds.sql(f"SELECT {sql} AS v FROM clean ORDER BY __row")["v"].tolist()


def test_arithmetic_and_precedence():
    df = pd.DataFrame({"A": [1.0, 2.0], "B": [3.0, 4.0], "C": [2.0, 0.0]})
    assert run("[A] + [B] / [C]", df)[0] == 2.5
    assert pd.isna(run("[A] + [B] / [C]", df)[1])  # division by zero gives empty, not a crash
    assert run("(A + B) * 2 ^ 2", df) == [16.0, 24.0]
    assert run("-A + 10%", df) == [-0.9, -1.9]


def test_functions_and_conditions():
    df = pd.DataFrame({"Region": ["ID", "SG"], "Sub": [100.0, 200.0]})
    assert run('IF([Region] = "ID", [Sub] * 11%, 0)', df) == [11.0, 0.0]
    assert run("ROUND([Sub] / 3, 2)", df) == [33.33, 66.67]
    assert run("MAX([Sub], 150)", df) == [150.0, 200.0]


def test_rejects_unknown_columns_and_functions():
    with pytest.raises(FormulaError):
        compile_formula("[Nope] + 1", COLS)
    with pytest.raises(FormulaError):
        compile_formula("read_csv('x')", COLS)
    with pytest.raises(FormulaError):
        compile_formula("[Price]; DROP TABLE raw", COLS)


def test_spaces_in_names_and_user_rule_check():
    df = pd.DataFrame({"Gross Pay": [100.0, 200.0, 300.0], "Tax": [10.0, 20.0, 31.0], "Net Pay": [90.0, 180.0, 270.0]})
    ds = open_dataset(df)
    sql, used = compile_formula("[Gross Pay] - [Tax]", ds.columns)
    assert used == ["Gross Pay", "Tax"]
    res = check_rule(ds, "Net Pay", sql)
    assert res["violations"] == 1 and res["exceptions"]["delta"].tolist() == [1.0]
    ds.add_column("Check", sql)
    assert ds.sql('SELECT "Check" FROM clean')["Check"].tolist() == [90.0, 180.0, 269.0]
