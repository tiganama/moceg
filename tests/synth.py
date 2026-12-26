"""Synthetic datasets with known answers, shared by tests and benchmarks."""
import numpy as np
import pandas as pd


def invoices(n=50_000, seed=0, error_rate=0.003):
    rng = np.random.default_rng(seed)
    qty = rng.integers(1, 50, n)
    price = np.round(rng.uniform(1, 500, n), 2)
    sub = np.round(qty * price, 2)
    region = rng.choice(["ID", "SG", "US"], n, p=[.6, .3, .1])
    rate = np.where(region == "ID", .11, np.where(region == "SG", .09, 0.0))
    tax = np.round(sub * rate, 2)
    member = rng.random(n) < .15
    disc = np.where(member, np.round(rng.uniform(1, 20, n), 2), 0.0)
    total = np.round(sub + tax - disc, 2)
    bad = rng.random(n) < error_rate
    total = np.where(bad, total + rng.integers(1, 100, n), total)
    df = pd.DataFrame(dict(invoice_id=np.arange(100000, 100000 + n), qty=qty, price=price, subtotal=sub, tax=tax,
                           discount=disc, total=total, region=region,
                           customer_type=np.where(member, "member", "guest"), noise=rng.normal(0, 1, n)))
    return df, np.nonzero(bad)[0]


def invoices_two_patterns(n=40_000, seed=1):
    """Discount is stored for everyone but only applied to members."""
    rng = np.random.default_rng(seed)
    sub = np.round(rng.uniform(10, 900, n), 2)
    tax = np.round(sub * 0.1, 2)
    disc = np.round(rng.uniform(1, 30, n), 2)
    member = rng.random(n) < 0.3
    total = np.where(member, np.round(sub + tax - disc, 2), np.round(sub + tax, 2))
    return pd.DataFrame(dict(subtotal=sub, tax=tax, discount=disc, total=total,
                             segment=np.where(member, "member", "guest")))


def transfers(n=30_000, accounts=3000, seed=2):
    """Escrow-like transfers with planted pass-through accounts, a loop and a round trip."""
    rng = np.random.default_rng(seed)
    acct = np.array([f"AC{i:05d}" for i in range(accounts)])
    src = rng.choice(acct, n)
    dst = rng.choice(acct, n)
    amt = np.round(rng.lognormal(6, 1, n), 2)
    ts = pd.Timestamp("2026-01-01") + pd.to_timedelta(rng.integers(0, 90 * 24 * 3600, n), unit="s")
    rows = [pd.DataFrame(dict(sender_account=src, receiver_account=dst, amount=amt, created_at=ts))]
    t0 = pd.Timestamp("2026-02-01")
    # loop X1 -> X2 -> X3 -> X1, and pass-through P1 (receives 5000, sends 5000 on)
    planted = [("LOOP1", "LOOP2", 900.0), ("LOOP2", "LOOP3", 900.0), ("LOOP3", "LOOP1", 900.0),
               ("FEED1", "PASS1", 5000.0), ("PASS1", "SINK1", 4990.0),
               ("RT1", "RT2", 300.0), ("RT2", "RT1", 300.0)]
    rows.append(pd.DataFrame([dict(sender_account=a, receiver_account=b, amount=v, created_at=t0) for a, b, v in planted]))
    return pd.concat(rows, ignore_index=True)


def netlog(hours=72, hosts=40, seed=3):
    """Network flow log with a planted port scan and a traffic burst."""
    rng = np.random.default_rng(seed)
    rows = []
    start = pd.Timestamp("2026-03-01")
    srcs = [f"10.0.0.{i}" for i in range(1, hosts + 1)]
    dsts = [f"172.16.{i // 250}.{i % 250 + 1}" for i in range(60)]
    for h in range(hours):
        for s in srcs:
            k = rng.poisson(20)
            rows.append(pd.DataFrame(dict(
                timestamp=start + pd.Timedelta(hours=h) + pd.to_timedelta(rng.integers(0, 3600, k), unit="s"),
                src_ip=s, dst_ip=rng.choice(dsts, k), dst_port=rng.choice([80, 443, 53, 22], k, p=[.3, .5, .15, .05]),
                bytes=rng.integers(200, 20000, k))))
    # scan: 10.0.0.7 touches 600 ports on one host in hour 50
    t = start + pd.Timedelta(hours=50)
    rows.append(pd.DataFrame(dict(timestamp=t + pd.to_timedelta(np.arange(600), unit="s"), src_ip="10.0.0.7",
                                  dst_ip="172.16.0.9", dst_port=np.arange(1000, 1600), bytes=60)))
    # burst: 10.0.0.12 sends 900 events in hour 30
    t = start + pd.Timedelta(hours=30)
    rows.append(pd.DataFrame(dict(timestamp=t + pd.to_timedelta(rng.integers(0, 3600, 900), unit="s"), src_ip="10.0.0.12",
                                  dst_ip=rng.choice(dsts, 900), dst_port=443, bytes=rng.integers(200, 20000, 900))))
    return pd.concat(rows, ignore_index=True).sort_values("timestamp").reset_index(drop=True)


def bank_statement(n=20_000, seed=4):
    """One escrow account's statement: free-text descriptions, debit/credit columns, running balance.

    Planted: lenders pay in, borrowers receive the same amount 0-3 days later (pass-through),
    a platform fee template, a few reversals, and two broken balance rows.
    """
    rng = np.random.default_rng(seed)
    first = ["BUDI", "SITI", "AGUS", "DEWI", "RINA", "JOKO", "ANDI", "MAYA", "EKO", "LINA", "TONO", "SARI"]
    last = ["SANTOSO", "WIJAYA", "PRATAMA", "LESTARI", "HALIM", "SETIAWAN", "KUSUMA", "HARTONO"]
    lenders = [f"{a} {b}" for a in first for b in last[:4]]
    borrowers = [f"{a} {b}" for a in first for b in last[4:]] + [f"PT MAJU JAYA {i}" for i in range(20)]
    lacct = {p: f"{rng.integers(10**9, 10**10)}" for p in lenders}
    bacct = {p: f"{rng.integers(10**9, 10**10)}" for p in borrowers}
    day0 = pd.Timestamp("2026-01-01")
    rows = []
    t = 0
    while len(rows) < n:
        t += 1
        d = day0 + pd.Timedelta(minutes=int(rng.integers(5, 120)) * t // 3)
        r = rng.random()
        if r < 0.45:
            p = rng.choice(lenders)
            amt = float(rng.integers(1, 200) * 50_000)
            rows.append((d, f"TRSF E-BANKING CR | {lacct[p]} {p} | REF{rng.integers(10**11, 10**12)}", 0.0, amt))
            if rng.random() < 0.8:
                b = rng.choice(borrowers)
                d2 = d + pd.Timedelta(days=int(rng.integers(0, 4)), hours=int(rng.integers(1, 9)))
                rows.append((d2, f"TRSF E-BANKING DB | {bacct[b]} {b} | REF{rng.integers(10**11, 10**12)}", amt, 0.0))
        elif r < 0.6:
            va = "8808" + f"{rng.integers(10**7, 10**8)}"
            amt = float(rng.integers(1, 100) * 25_000)
            rows.append((d, f"VA PAYMENT {va} | {rng.choice(borrowers)}", 0.0, amt))
        elif r < 0.7:
            amt = float(rng.integers(1, 50) * 1_000)
            rows.append((d, "BIAYA ADM PLATFORM | PT FINTEK NUSANTARA", amt, 0.0))
        elif r < 0.72:
            amt = float(rng.integers(1, 20) * 10_000)
            rows.append((d, "KOREKSI TRANSAKSI | REVERSAL", 0.0, amt))
            rows.append((d + pd.Timedelta(hours=1), "KOREKSI TRANSAKSI | REVERSAL", amt, 0.0))
        else:
            amt = float(rng.integers(1, 30) * 5_000)
            rows.append((d, f"BUNGA REKENING {d.strftime('%m%Y')}", 0.0, round(amt / 7, 2)))
    df = pd.DataFrame(rows[:n], columns=["Tanggal", "Keterangan", "Debit", "Kredit"]).sort_values("Tanggal", kind="stable")
    df = df.reset_index(drop=True)
    bal = 500_000_000 + (df["Kredit"] - df["Debit"]).cumsum()
    df["Saldo"] = bal.round(2)
    broken = [int(n * 0.075), int(n * 0.45)]
    for b in broken:
        df.loc[b, "Saldo"] += 75_000  # one mistyped balance; later rows keep the true balance
    return df, broken


def mule_network(normal=2000, feeders=150, collectors=30, cashout=6, seed=8):
    """Transfers where collectors look like everyone else on their own and differ only in who they deal with.

    Feeders send to collectors, collectors send on to cash-out accounts. Every account has the same
    number of transfers and the same amount distribution, so behaviour alone cannot separate them.
    """
    rng = np.random.default_rng(seed)
    norm = [f"N{i:05d}" for i in range(normal)]
    feed = [f"F{i:04d}" for i in range(feeders)]
    coll = [f"C{i:03d}" for i in range(collectors)]
    cash = [f"X{i:02d}" for i in range(cashout)]
    rows = []
    t0 = pd.Timestamp("2026-01-01")
    def tx(a, b):
        rows.append((a, b, float(np.round(rng.lognormal(6, 0.8), 2)), t0 + pd.Timedelta(minutes=int(rng.integers(0, 60 * 24 * 60)))))
    for a in norm:
        for _ in range(5):
            tx(a, rng.choice(norm))
    for a in feed:
        for _ in range(5):
            tx(a, rng.choice(coll) if rng.random() < 0.8 else rng.choice(norm))
    for a in coll:
        for _ in range(5):
            tx(a, rng.choice(cash) if rng.random() < 0.8 else rng.choice(norm))
    for a in cash:
        for _ in range(5):
            tx(a, rng.choice(norm))
    df = pd.DataFrame(rows, columns=["sender_account", "receiver_account", "amount", "created_at"])
    return df, {"feeders": feed, "collectors": coll, "cashout": cash}
