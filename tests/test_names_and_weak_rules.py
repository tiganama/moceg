"""Names in descriptions are the same whatever surrounds them; coincidences on whole numbers are not rules."""
import numpy as np
import pandas as pd

from moceg import analyze
from moceg.engine import open_dataset

NAMES = [f"{a} {b}" for a in "MARIA JOHN SARI BUDI WEI ANNA".split() for b in "TAN SMITH LIM PUTRI COSTA".split()]


def escrow(n=3000):
    r = np.random.default_rng(3)
    kinds = r.integers(0, 3, n)
    who = r.integers(0, len(NAMES), n)
    ref = r.integers(100000, 999999, n)
    text = [[f"BUYER DEPOSIT {NAMES[w]} REF ESC{x}", f"RELEASE TO SELLER {NAMES[w]} REF ESC{x}", f"WIRE OUT {x}{x} {NAMES[w]}"][k]
            for k, w, x in zip(kinds, who, ref)]
    amt = r.uniform(10, 9000, n).round(2)
    return pd.DataFrame({"description": text, "debit": np.where(kinds > 0, amt, 0), "credit": np.where(kinds == 0, amt, 0)})


def test_the_same_name_is_one_party():
    df = escrow()
    ds = open_dataset(df)
    rep = analyze(None, dataset=ds)
    t = rep["text"][0]
    assert t["parties_found"] == len(NAMES)
    assert rep["ledger"]["parties"]["both_directions"] == len(NAMES)
    assert {p["party"] for p in rep["ledger"]["top_parties"]} <= set(NAMES)


def test_template_and_name_sql_can_be_used_on_the_dataset():
    ds = open_dataset(escrow())
    t = analyze(None, dataset=ds)["text"][0]
    got = dict(ds.con.execute(f"SELECT {t['template_sql']}, count(*) FROM clean GROUP BY 1").fetchall())
    assert got == {x["id"]: x["rows"] for x in t["templates"]}
    names = {r[0] for r in ds.con.execute(f"SELECT DISTINCT {t['party_sql']} FROM clean").fetchall()}
    assert names == set(NAMES)


def test_a_loose_rate_on_a_count_is_not_a_formula():
    r = np.random.default_rng(5)
    qty = r.integers(1, 6, 4000)
    price = r.uniform(280, 390, 4000).round(2)
    rep = analyze(pd.DataFrame({"qty": qty, "subtotal": (qty * price).round(2)}))
    assert not [f for f in rep["formulas"] if f["target"] == "qty"]


def test_a_real_rounded_rate_on_a_count_is_kept():
    r = np.random.default_rng(5)
    spend = r.uniform(100, 90000, 4000).round(2)
    rep = analyze(pd.DataFrame({"spend": spend, "points": np.floor(spend * 0.01).astype(int)}))
    f = [f for f in rep["formulas"] if f["target"] == "points"]
    assert f and f[0]["patterns"][0]["rule"] == "points = 0.01 × spend" and f[0]["exceptions"] < 5


def _found(df):
    return {f["target"]: f for f in analyze(df)["formulas"]}


def test_a_rate_on_a_sum_is_found_per_group():
    r = np.random.default_rng(1)
    n = 4000
    country = r.choice(["ID", "SG", "NL"], n)
    subtotal = r.uniform(50, 20000, n).round(2)
    discount = (subtotal * r.choice([0, 0.05, 0.1], n)).round(2)
    rate = pd.Series(country).map({"ID": 0.11, "SG": 0.09, "NL": 0.21}).to_numpy()
    f = _found(pd.DataFrame({"country": country, "subtotal": subtotal, "discount": discount, "tax": ((subtotal - discount) * rate).round(2)}))
    assert {p["expression"] for p in f["tax"]["patterns"]} == {f"{k} × (subtotal − discount)" for k in ("0.11", "0.09", "0.21")}
    assert f["tax"]["exceptions"] == 0 and f["tax"]["pattern_depends_on"] == "country"


def test_an_odd_divisor_is_shown_as_a_division():
    r = np.random.default_rng(2)
    a, b = r.uniform(5000, 90000, 3000).round(2), r.uniform(100, 9000, 3000).round(2)
    f = _found(pd.DataFrame({"principal": a, "fees": b, "payout": ((a + b) / 389).round(2)}))
    assert list(f) == ["payout"]
    p = f["payout"]["patterns"][0]
    assert p["expression"] == "(principal + fees) ÷ 389" and p["formula"] == "([principal] + [fees]) / 389" and p["coverage_pct"] == 100


def test_a_rate_that_differs_per_row_is_not_a_formula():
    r = np.random.default_rng(3)
    volts, amps = r.normal(230, 2, 5000).round(1), r.uniform(2, 14, 5000).round(2)
    f = _found(pd.DataFrame({"volts": volts, "amps": amps, "watts": (volts * amps).round(3)}))
    assert list(f) == ["watts"]


def test_two_tax_bands_and_an_allowance():
    r = np.random.default_rng(4)
    base, extra = r.uniform(2000, 9000, 4000).round(0), r.uniform(0, 300, 4000).round(2)
    allowance = r.choice([0.0, 150.0], 4000)
    gross = (base + extra + allowance).round(2)
    f = _found(pd.DataFrame({"base": base, "extra": extra, "allowance": allowance, "gross": gross,
                             "tax": (gross * np.where(gross < 5000, 0.1, 0.2)).round(2)}))
    assert f["gross"]["patterns"][0]["coverage_pct"] == 100 and "allowance" in f["gross"]["patterns"][0]["rule"]
    assert {p["expression"] for p in f["tax"]["patterns"]} == {"0.1 × gross", "0.2 × gross"} and f["tax"]["exceptions"] == 0


def test_only_the_simpler_direction_of_a_conversion_is_shown():
    c = np.random.default_rng(6).normal(21, 5, 3000).round(1)
    assert {t: f["patterns"][0]["expression"] for t, f in _found(pd.DataFrame({"c": c, "f": (c * 1.8 + 32).round(2)})).items()} == {"f": "1.8 × c + 32"}
