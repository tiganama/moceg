# Example files

Four small synthetic files used throughout the documentation. They are generated with fixed seeds,
so every output shown in the docs can be reproduced exactly:

```bash
python docs/examples/make_examples.py      # rewrites the four CSV files
```

Each file has things planted in it on purpose. They are listed here so you can check that Moceg
finds them (row numbers are 0-based positions in the file, as in the report).

| File | Rows | What it is | Planted | What Moceg reports |
| --- | --- | --- | --- | --- |
| `invoices.csv` | 2,000 | sales invoices: `invoice_no, issued_at, customer, region, qty, unit_price, subtotal, tax, discount, total` | `subtotal = qty × unit_price`; tax 11% in ID, 9% in SG, 0 in US; `total = subtotal + tax − discount`; **6 totals mistyped** (+10, +90, +100 or +900) at rows 288, 325, 651, 1082, 1132, 1273; **3 invoice numbers never issued** (50401, 50402, 51501) and **one used twice** (50902, which also leaves 50903 missing) | the three formulas, tax's two patterns with `region` as the deciding column, the 6 exception rows with their deltas; `caat.sequence_gaps` finds the gaps and the reused number |
| `bank_statement.csv` | 3,000 | one escrow account's statement: `Tanggal, Keterangan, Debit, Kredit, Saldo` (Indonesian bank layout) | lenders pay in, borrowers receive the same amount 0–3 days later; platform fees; reversals; **2 rows with a broken balance** | 9 text templates and 116 parties, the ledger with `Saldo = previous Saldo + movement`, the 2 mistyped balances (4 breaks: each wrong balance breaks the rule on its own row and on the next one), 834 paired inflows, 3 classes of parties (lenders, borrowers, companies) |
| `transfers.csv` | 4,007 | transfers between accounts: `sender_account, receiver_account, amount, created_at` | random background traffic plus a **loop** LOOP1 → LOOP2 → LOOP3 → LOOP1 (900 each), a **pass-through** FEED1 → PASS1 → SINK1 (5,000 in, 4,990 out) and a **round trip** RT1 ⇄ RT2 (300) | the loop among matched loops, PASS1 among rapid pass-through accounts, RT1/RT2 among matched round trips, and the planted accounts as a separate small class |
| `netlog.csv` | 20,785 | network flow log: `timestamp, src_ip, dst_ip, dst_port, bytes` | 20 hosts with normal traffic for 48 hours; a **port scan** by 10.0.0.7 (600 ports on 172.16.0.9 in hour 50) and a **burst** of 900 events from 10.0.0.12 in hour 30 | 1 scan, 2 bursts (the planted one and the scan hour itself), and 3 March as an unusual day |

Try them:

```bash
moceg analyze docs/examples/invoices.csv
moceg analyze docs/examples/bank_statement.csv --json statement.json
```

What each result means is explained in the [concept pages](../README.md), and the
[Kaggle walkthroughs](../walkthroughs/README.md) show the same analysis on real public data.
