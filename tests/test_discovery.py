import numpy as np
import pandas as pd
import pytest

import synth
from moceg import analyze, open_dataset
from moceg.audit import exception_row_ids
from moceg.discover import Discoverer
from moceg.profile import profile_dataset


def _formulas(rep):
    return {f["target"]: f for f in rep["formulas"]}


def test_invoice_formulas_patterns_and_errors():
    df, bad = synth.invoices(60_000)
    rep = analyze(df, name="inv")
    f = _formulas(rep)
    assert [p["rule"] for p in f["subtotal"]["patterns"]] == ["subtotal = qty × price"]
    tax = sorted(p["rule"] for p in f["tax"]["patterns"])
    assert tax == ["tax = 0.09 × subtotal", "tax = 0.11 × subtotal"]
    assert f["tax"]["pattern_depends_on"] == "region"
    assert f["total"]["patterns"][0]["rule"] == "total = subtotal + tax − discount"
    assert f["total"]["exceptions"] == len(bad)
    # noise and the id column never show up in a formula
    used = {c for x in rep["formulas"] for p in x["patterns"] for c in [x["target"], *p["operands"]]}
    assert "noise" not in used and "invoice_id" not in used


def test_exception_rows_are_exactly_the_injected_errors():
    df, bad = synth.invoices(30_000, seed=5)
    ds = open_dataset(df)
    smp = ds.sample(20000)
    prof = profile_dataset(ds, smp)
    targets, _ = Discoverer(smp, prof).run()
    tp = next(t for t in targets if t.target == "total")
    ids = exception_row_ids(ds, tp, {p.name: p.decimals for p in prof})
    assert sorted(ids) == sorted(bad.tolist())


def test_two_patterns_explained_by_category():
    rep = analyze(synth.invoices_two_patterns(), name="two")
    f = _formulas(rep)["total"]
    rules = {p["rule"]: p for p in f["patterns"]}
    assert set(rules) == {"total = subtotal + tax", "total = subtotal + tax − discount"}
    assert rules["total = subtotal + tax − discount"]["applies_when"] == "segment in (member)"
    assert f["exceptions"] == 0
    # implied relationships (subtotal = total / 1.1) are not reported as separate formulas
    assert "subtotal" not in _formulas(rep)


def test_no_formulas_in_random_data():
    rng = np.random.default_rng(0)
    df = pd.DataFrame(np.round(rng.normal(100, 30, (20_000, 8)), 2), columns=[f"c{i}" for i in range(8)])
    df["small"] = rng.integers(0, 5, 20_000)
    rep = analyze(df, name="rand")
    assert rep["formulas"] == []


def test_currency_text_is_cleaned():
    rng = np.random.default_rng(9)
    price = np.round(rng.uniform(1, 2000, 500), 2)
    qty = rng.integers(1, 20, 500)
    df = pd.DataFrame({"price": [f"${p:,.2f}" for p in price], "qty": qty,
                       "total": [f"${v:,.2f}" for v in np.round(price * qty, 2)]})
    rep = analyze(df, name="cur")
    f = _formulas(rep)
    assert f["total"]["patterns"][0]["rule"] in ("total = qty × price", "total = price × qty")


def test_linear_fit_with_coefficients():
    rng = np.random.default_rng(4)
    n = 20_000
    gross = np.round(rng.uniform(1000, 9000, n), 2)
    fee = np.round(rng.uniform(5, 50, n), 2)
    bonus = np.round(rng.uniform(0, 500, n), 2)
    net = np.round(0.8 * gross + bonus - fee - 25, 2)
    rep = analyze(pd.DataFrame(dict(gross=gross, fee=fee, bonus=bonus, net=net)), name="pay")
    f = _formulas(rep)["net"]
    assert f["patterns"][0]["coverage_pct"] > 99.9
    assert "0.8 × gross" in f["patterns"][0]["rule"]
