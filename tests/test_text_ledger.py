"""Text fingerprints and single-ledger analysis (escrow statements, logs)."""
import numpy as np
import pandas as pd

from moceg.analyze import analyze
from moceg.engine import open_dataset
from moceg.expr import compile_formula
from synth import bank_statement


def _bank():
    df, broken = bank_statement()
    return df, broken, analyze(df, name="bank")


def test_bank_statement_templates_and_parties():
    df, _, r = _bank()
    tx = r["text"][0]
    assert tx["column"] == "Keterangan" and tx["coverage_pct"] > 99
    labels = [t["template"] for t in tx["templates"]]
    assert "TRSF E-BANKING CR | {n:10} {text} | REF{code}" in labels
    assert "VA PAYMENT 8808{n:8} | {text}" in labels          # shared account prefix found
    assert "BIAYA ADM PLATFORM | PT FINTEK NUSANTARA" in labels  # fixed text stays literal
    assert not any("BUNGA REKENING 0" in x for x in labels)     # periods are a variable, not 13 templates
    cr = next(t for t in tx["templates"] if t["template"].startswith("TRSF E-BANKING CR"))
    party = next(s for s in cr["variable_slots"] if s["is_party"])
    assert party["slot"] == "{text}"
    assert tx["parties_found"] >= 100


def test_bank_statement_ledger():
    df, broken, r = _bank()
    lg = r["ledger"]
    assert lg["roles"]["mode"] == "debit_credit"
    assert lg["roles"]["in_column"] == "Kredit" and lg["roles"]["out_column"] == "Debit"
    assert lg["in_amount"] == df["Kredit"].sum() or abs(lg["in_amount"] - df["Kredit"].sum()) < 1
    b = lg["balance"]
    assert b["column"] == "Saldo" and b["wrong_balance_rows"] == 2 and b["balance_jumps"] == 0
    assert set(broken) <= set(b["break_row_ids"])
    pr = lg["pairing"]
    reversals = int((df["Keterangan"] == "KOREKSI TRANSAKSI | REVERSAL").sum()) // 2
    assert pr["returned_to_same_source"] >= reversals * 0.95
    top_route = pr["routes"][0]
    assert top_route["in_via"].startswith("TRSF E-BANKING CR") and top_route["out_via"].startswith("TRSF E-BANKING DB")
    assert pr["median_hold_days"] < 3
    assert lg["parties"]["only_send_in"] >= 40


def test_ledger_direction_and_signed_modes():
    df, _ = bank_statement(8000)
    amt = df["Kredit"] + df["Debit"]
    d1 = pd.DataFrame({"date": df["Tanggal"], "description": df["Keterangan"], "amount": amt,
                       "dc": np.where(df["Kredit"] > 0, "CR", "DB"), "balance": df["Saldo"]})
    l1 = analyze(d1, name="dir")["ledger"]
    assert l1["roles"]["mode"] == "direction" and l1["balance"]["consistent_pct"] > 99.9
    d2 = pd.DataFrame({"date": df["Tanggal"], "description": df["Keterangan"], "amount": df["Kredit"] - df["Debit"],
                       "balance": df["Saldo"]})
    l2 = analyze(d2, name="signed")["ledger"]
    assert l2["roles"]["mode"] == "signed" and l2["balance"]["column"] == "balance"
    assert abs(l2["net"] - l1["net"]) < 1


def test_log_messages_fingerprint():
    rng = np.random.default_rng(0)
    users = [f"user{i}" for i in range(200)]
    msgs = []
    for _ in range(12000):
        r = rng.random()
        ip = f"10.1.{rng.integers(0, 255)}.{rng.integers(1, 255)}"
        if r < .6:
            msgs.append(f"Accepted password for {rng.choice(users)} from {ip} port {rng.integers(1024, 65535)} ssh2")
        elif r < .9:
            msgs.append(f"Failed password for invalid user {rng.choice(['admin', 'root'])} from {ip} port 22 ssh2")
        else:
            msgs.append(f"GET /api/orders/{rng.integers(1, 10**6)}?token={rng.bytes(12).hex()} HTTP/1.1 200")
    r = analyze(pd.DataFrame({"message": msgs}), name="auth")
    tx = r["text"][0]
    labels = [t["template"] for t in tx["templates"]]
    assert any(x.startswith("ACCEPTED PASSWORD FOR USER{code} FROM") for x in labels)
    assert "FAILED PASSWORD FOR INVALID USER ROOT FROM 10.1.{n}.{n} PORT 22 SSH2" in labels
    assert any("TOKEN={hex}" in x for x in labels)
    assert tx["parties_found"] == 200


def test_text_formula_functions():
    df, _ = bank_statement(2000)
    ds = open_dataset(df, name="b")
    for name, f in [("grp", 'IF(CONTAINS([Keterangan], "biaya"), "Fee", "Other")'),
                    ("acct", 'EXTRACT([Keterangan], "\\d{10}")'),
                    ("chk", "PREV([Saldo]) + [Kredit] - [Debit] - [Saldo]")]:
        sql, _ = compile_formula(f, ds.columns)
        ds.add_column(name, sql)
    fee = ds.scalar("SELECT count(*) FROM clean WHERE grp = 'Fee'")
    assert fee == int(df["Keterangan"].str.contains("BIAYA").sum())
    assert ds.scalar("SELECT count(acct) FROM clean") == int(df["Keterangan"].str.contains(r"\d{10}").sum())
    assert ds.scalar("SELECT count(*) FROM clean WHERE abs(chk) > 0.01") == 4  # two mistyped balances, two breaks each


def test_balance_per_account():
    a, ba = bank_statement(5000, seed=5)
    b, bb = bank_statement(5000, seed=6)
    a["Account No"], b["Account No"] = "409000611074", "409000493201"
    df = pd.concat([a, b]).sort_values("Tanggal", kind="stable").reset_index(drop=True)
    lg = analyze(df, name="two_accounts")["ledger"]
    bal = lg["balance"]
    assert bal["per"] == "Account No"
    assert bal["wrong_balance_rows"] == 4 and bal["balance_jumps"] == 0


def test_keywords_split_but_names_stay_variable():
    rng = np.random.default_rng(1)
    names = [f"{a} {b}" for a in ["JOHN", "MARY", "ALI", "WEI", "RAJ", "ANA"] for b in ["SMITH", "KHAN", "LEE", "DAS", "ROSS"]]
    v = []
    for _ in range(20000):
        r = rng.random()
        if r < .3:
            v.append("INTERNAL FUND TRANSFER IN" if rng.random() < .6 else "INTERNAL FUND TRANSFER OUT")
        elif r < .5:
            v.append(f"LOAN RECOVERY FOR{rng.integers(10**7, 10**8)}")
        elif r < .75:
            v.append(f"SALARY CREDIT {rng.choice(names)}")
        else:
            v.append(f"PURCHASE {rng.choice(['AMAZON', 'FLIPKART', 'UBER', 'ZOMATO', 'SWIGGY', 'MYNTRA', 'OLA'])} POS")
    tx = analyze(pd.DataFrame({"details": v}), name="kw")["text"][0]
    labels = {t["template"] for t in tx["templates"]}
    assert {"INTERNAL FUND TRANSFER IN", "INTERNAL FUND TRANSFER OUT", "SALARY CREDIT {text}"} <= labels
    assert not any(x.startswith("SALARY CREDIT JOHN") for x in labels)
    assert tx["coverage_pct"] == 100.0
