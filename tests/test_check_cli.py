import json

import pandas as pd
import pytest

from moceg import FormulaError, check_formula, open_dataset
from moceg.cli import main


@pytest.fixture(scope="module")
def frame():
    df = pd.DataFrame({"A": range(1, 1001), "B": range(1001, 2001)})
    df["H"] = (df.A + df.B) / 389
    df.loc[:299, "H"] += 1
    return df


@pytest.fixture(scope="module")
def path(frame, tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "client.csv"
    frame.to_csv(p, index=False)
    return str(p)


@pytest.mark.parametrize("formula,target", [
    ("[H] = ([A] + [B]) / 389", None), ("h=(a+b)/389", None), ("([A] + [B]) / 389", "H")])
def test_check_formula_counts_both_sides(frame, formula, target):
    r = check_formula(open_dataset(frame), formula, target=target)
    assert (r["target"], r["rows"], r["matching"], r["violations"]) == ("H", 1000, 700, 300)
    assert r["exceptions"]["delta"].round(6).eq(1).all()


def test_check_formula_keeps_later_equals_signs(frame):
    r = check_formula(frame, '[A] = IF([B] = 1001, 1, [A])')
    assert r["violations"] == 0


@pytest.mark.parametrize("formula", ["[A] + [B]", "[Nope] = [A]", "[H] = [Nope]", "[H] = [A] +"])
def test_bad_formulas_are_explained(frame, formula):
    with pytest.raises(FormulaError):
        check_formula(frame, formula)


def test_cli_check(path, tmp_path, capsys):
    out = tmp_path / "bad.csv"
    assert main(["check", path, "[H] = ([A] + [B]) / 389", "--csv", str(out)]) == 0
    assert "700 of 1,000 rows follow it (70.0%), 300 do not" in capsys.readouterr().out
    assert len(pd.read_csv(out)) == 300
    assert main(["check", path, "[H] = ([A] + [B]) / 389", "--fail-on-exceptions"]) == 1
    capsys.readouterr()
    assert main(["check", path, "[H] = ([A] + [B]) / 389", "--json", "-"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["violations"] == 300 and len(rep["exceptions"]) == 200


def test_cli_analyze_json_to_stdout_is_only_json(path, capsys):
    assert main(["analyze", path, "--json", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == 1000


def test_cli_errors_are_one_line(tmp_path, capsys):
    bad = tmp_path / "x.xyz"
    bad.write_text("a")
    for args in (["analyze", str(bad)], ["analyze", str(tmp_path / "missing.csv")]):
        assert main(args) == 2
        err = capsys.readouterr().err
        assert err.startswith("moceg: ") and err.count("\n") == 1


def test_a_formula_copied_from_a_spreadsheet(tmp_path):
    from moceg import check_formula
    f = tmp_path / "x.csv"
    f.write_text("a,b,h\n100,289,1\n389,389,2\n10,20,9\n")
    r = check_formula(str(f), "=(A2+B2)/389", target="h")
    assert (r["matching"], r["violations"], r["formula"]) == (2, 1, "([a]+[b])/389")
