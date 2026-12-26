"""Writes the small example files used throughout the documentation.

    python docs/examples/make_examples.py

Every file is synthetic and generated with a fixed seed, so the outputs shown in the docs can
be reproduced exactly. The "answers" (planted errors and patterns) are listed in README.md.
"""
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).parent


def invoices(n=2000, seed=10):
    """Sales invoices. tax depends on region; total = subtotal + tax - discount; 6 typing errors."""
    rng = np.random.default_rng(seed)
    qty = rng.integers(1, 40, n)
    price = np.round(rng.uniform(2, 300, n), 2)
    sub = np.round(qty * price, 2)
    region = rng.choice(["ID", "SG", "US"], n, p=[.6, .3, .1])
    rate = np.where(region == "ID", .11, np.where(region == "SG", .09, 0.0))
    tax = np.round(sub * rate, 2)
    member = rng.random(n) < .2
    disc = np.where(member, np.round(rng.uniform(1, 25, n), 2), 0.0)
    total = np.round(sub + tax - disc, 2)
    bad = np.sort(rng.choice(n, 6, replace=False))
    total[bad] = np.round(total[bad] + rng.choice([10, 90, 100, 900], 6), 2)
    day = pd.Timestamp("2026-07-01") + pd.to_timedelta(rng.integers(0, 61 * 24 * 60, n), unit="min")
    day = day.sort_values()
    inv_no = np.arange(50001, 50001 + n + 3)
    inv_no = np.delete(inv_no, [400, 401, 1500])         # three invoice numbers never issued
    inv_no[900] = inv_no[899]                            # one number used twice
    df = pd.DataFrame(dict(invoice_no=[f"INV-{x}" for x in inv_no[:n]], issued_at=day.strftime("%Y-%m-%d %H:%M"),
                           customer=rng.choice([f"CUST-{i:03d}" for i in range(120)], n), region=region,
                           qty=qty, unit_price=price, subtotal=sub, tax=tax, discount=disc, total=total))
    df.to_csv(OUT / "invoices.csv", index=False)
    return bad


def bank_statement():
    """One account's statement with free-text descriptions, debit/credit and a running balance."""
    import sys
    sys.path.insert(0, str(OUT.parents[1] / "tests"))
    from synth import bank_statement as bs
    df, broken = bs(n=3000, seed=4)
    df.to_csv(OUT / "bank_statement.csv", index=False)
    return broken


def transfers():
    import sys
    sys.path.insert(0, str(OUT.parents[1] / "tests"))
    from synth import transfers as tr
    df = tr(n=4000, accounts=600, seed=2)
    df.to_csv(OUT / "transfers.csv", index=False)


def netlog():
    import sys
    sys.path.insert(0, str(OUT.parents[1] / "tests"))
    from synth import netlog as nl
    df = nl(hours=48, hosts=20, seed=3)
    df.to_csv(OUT / "netlog.csv", index=False)


if __name__ == "__main__":
    print("invoices: planted errors at rows", list(invoices()))
    print("bank_statement: broken balance rows", bank_statement())
    transfers()
    netlog()
    for f in sorted(OUT.glob("*.csv")):
        print(f.name, f.stat().st_size, "bytes")
