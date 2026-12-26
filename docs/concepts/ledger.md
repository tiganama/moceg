# Ledger and running balance

A bank statement, an escrow account, a general-ledger account or a stock card is one ledger: rows
that move money (or stock) in and out, often with a running balance and a free-text description.
The ledger module answers the questions an auditor or investigator asks first:

* How much came in and went out, by kind of transaction and by party?
* Does the running balance add up on every row? Where does it break, and is the break a mistyped
  balance or a missing transaction?
* Which money came in and left again as the same amount, how fast, and to whom?

Code: `src/moceg/ledger.py`.

## When it runs: three ways to read direction

| Mode | The table has | Signed movement s (positive = in) |
| --- | --- | --- |
| `debit_credit` | two non-negative amount columns where (almost) exactly one is non-zero per row | `in_column − out_column` |
| `direction` | one amount and a column whose values are CR/DB, C/D, K/D, IN/OUT, +/−, CREDIT/DEBIT, MASUK/KELUAR … | `+|amount|` for in values, `−|amount|` for out values |
| `signed` | one amount column named like an amount, with between 3% and 97% negative values | the amount itself |

For debit/credit, which column is "in" comes from the names (`credit`, `kredit`, `deposit`, `in` …
versus `debit`, `withdrawal`, `out` …). Bank statements label from the bank's point of view, which
is usually what you want. If the names say nothing, the **running balance decides**: whichever sign
makes the balance add up is the right one. With no names and no balance, two exclusive columns are
not treated as a ledger.

## Running balance check

A balance column B should satisfy, row after row:

```text
Bᵢ = Bᵢ₋₁ + sᵢ        (or Bᵢ₋₁ − sᵢ if the statement is from the other side)
```

Moceg does not assume which column is the balance or how rows are ordered. It tries every other
numeric column (up to 8), in three orders (by time then file order, file order, reverse file order),
with both signs, and computes with a SQL window function the share of rows where the equation holds
within one unit of the last decimal (1.001 × 10⁻ᵈ). If the best is below 99.9%, it also tries
the balance **per account** (`PARTITION BY` each account-like or category column), for files that
hold several accounts. The best combination is accepted if at least 90% of rows hold.

### Two kinds of break

When a row breaks, its `delta = balance − expected_balance` is recorded. Breaks come in two shapes,
and telling them apart is most of the work in a reconciliation:

* **A mistyped balance** (one wrong number in the balance column) breaks the equation twice: going
  into that row (delta +x) and coming out of it (delta −x), and the balance is right again after.
  Moceg counts pairs of consecutive breaks whose deltas cancel as `wrong_balance_rows`.
* **A missing or extra movement** (a transaction not recorded, or recorded twice) breaks once and
  shifts every later balance. Those are `balance_jumps`.

From the example bank statement, where the script added 75,000 to the balance on two rows:

```text
Running balance Saldo = previous Saldo + movement: 99.8666% consistent, 4 breaks (2 mistyped balance rows, 0 jumps)
```

| row | at_time | previous_balance | movement | expected_balance | balance | delta |
| --- | --- | --- | --- | --- | --- | --- |
| 225 | 2026-01-02 15:54 | 922,848,714.28 | 2,250,000 | 925,098,714.28 | 925,173,714.28 | +75,000 |
| 226 | 2026-01-02 16:20 | 925,173,714.28 | 1,650,000 | 926,823,714.28 | 926,748,714.28 | −75,000 |
| 1350 | 2026-01-11 13:04 | 1,486,548,142.89 | 4,050,000 | 1,490,598,142.89 | 1,490,673,142.89 | +75,000 |
| 1351 | 2026-01-11 13:58 | 1,490,673,142.89 | 1,400,000 | 1,492,073,142.89 | 1,491,998,142.89 | −75,000 |

Four breaks, two mistakes: rows 225 and 1350 have a mistyped balance, and rows 226 and 1351 only
break because they start from it. Opening (500,000,000) and closing balances are reported too.

## Totals, templates and parties

When the table has a fingerprinted text column (see [Text fingerprints](text-fingerprints.md)), the
ledger joins each row to its template and party:

* **by template**: rows and amounts in and out per template. In the example, all 985
  `TRSF E-BANKING CR …` rows are money in (4.96 billion), all 541 `TRSF E-BANKING DB …` rows are
  money out (2.81 billion), interest is in, platform fees are out;
* **parties**: how many parties only pay in (48), only receive (21), or both (47), the top parties by
  volume, and the parties that both pay in and receive, which in an escrow or nominee account are
  the ones to look at first.

## Pairing: money in, same money out

Pass-through is the core pattern of escrow abuse, nominee accounts and money mules: money arrives
and leaves again as the same amount, soon after. Moceg pairs them exactly.

1. Every movement gets a key: its amount, rounded to the ledger's decimals. Only amounts that occur
   both as an inflow and as an outflow are considered.
2. Rows with the same key are walked in time order. Each inflow waits in a stack; each outflow
   takes the **most recent** unpaired inflow of that amount (last in, first out).

Why last in, first out? It produces the shortest holding times, which is what a pass-through or a
reversal looks like. First in, first out would pair today's payment with a receipt from months ago
whenever a common amount recurs.

A tiny ledger shows the mechanics (one week, repeated four times):

| date | description | debit | credit | balance |
| --- | --- | --- | --- | --- |
| 01-01 09:00 | TRF CR \| JOHN TAN | 0 | 300 | 1,300 |
| 01-01 10:00 | TRF CR \| MARY LIM | 0 | 500 | 1,800 |
| 01-02 09:00 | TRF DB \| ACME LTD | 500 | 0 | 1,300 |
| 01-02 15:00 | TRF DB \| JOHN TAN | 300 | 0 | 1,000 |
| 01-05 09:00 | FEE \| BANK | 10 | 0 | 990 |
| 01-06 09:00 | TRF CR \| MARY LIM | 0 | 200 | 1,190 |

The 500 in is paired with the 500 out 23 hours later, and the 300 in with the 300 out 30 hours later;
the 200 in never leaves. Over the four weeks: 8 of 12 inflows matched, median holding time
(23 h and 30 h, four of each) 1.104 days, 4 unmatched inflows of 200, and a **peak outstanding** of
800 (both paired inflows received, neither paid out yet) on 01-01 at 10:00.

What the pairing reports:

| Field | Meaning |
| --- | --- |
| `inflows`, `matched`, `matched_pct`, `matched_amount` | how much incoming money left again as the same amount |
| `holding_time` | pairs held under 1 day, 1 to 2, 2 to 3, 3 to 7, 7 to 30, over 30 days; and `median_hold_days` |
| `returned_to_same_source` | pairs where the party paid in and the same party got the same amount back (a round trip or a reversal), and how many within one day |
| `routes` | in-template → out-template with pairs and amounts, for example 525 pairs `TRSF E-BANKING CR` → `TRSF E-BANKING DB` worth 2.79 billion in the example |
| `party_to_party_top` | who paid in → who received the same amount |
| `largest_unmatched_inflows` | the biggest inflows that never left as the same amount |
| `peak_outstanding` | the largest total of paired money held at one moment, and when |

From the example bank statement:

```text
Pairing: 834 of 1,956 inflows left again as the same amount, median hold 1.208 days, 39 went back to the same source
```

The 39 that went back to the same source are the planted reversals (`KOREKSI TRANSAKSI`), every one
of them within a day. The peak of paired money held was 353,650,000 on 5 January.

## Reading it

* A high `matched_pct` with short holding times means the account behaves as a conduit. For a
  payment platform's escrow that is expected; for a personal or operating account it is a red flag.
* Pairing uses exact amounts. Money split into several smaller payments, or forwarded minus a fee,
  is not paired here; the [money flows](money-flows.md) module (rapid pass-through allows up to 10%
  less going out) and the [classes](classes-and-anomalies.md) catch those patterns from other angles.
* Parties come from the text. Without a fingerprinted text column, routes say `(no template)` and
  party fields are empty, but totals, the balance check and pairing still work.
