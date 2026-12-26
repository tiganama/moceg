# Walkthrough: bank statement (Bank Transaction Data)

**Dataset:** [Bank Transaction Data on Kaggle](https://www.kaggle.com/datasets/apoorvwatsky/bank-transaction-data),
licence **CC0 1.0** (public domain). One Excel sheet, `bank.xlsx`, of 116,201 transactions from
2015 to 2019: `Account No, DATE, TRANSACTION DETAILS, CHQ.NO., VALUE DATE, WITHDRAWAL AMT,
DEPOSIT AMT, BALANCE AMT` and an empty column named `.`. Many descriptions are cut short in the source
file, which is why some templates below end mid-word.

```bash
kaggle datasets download apoorvwatsky/bank-transaction-data --unzip -p bank
pip install "moceg-analytics[excel]"          # reading .xlsx needs the excel extra
moceg analyze bank/bank.xlsx --json bank.json
```

## What Moceg reports

```text
bank: 116,201 rows, 9 columns
Column roles: category: Account No; datetime: DATE, VALUE DATE; text: TRANSACTION DETAILS; id: CHQ.NO.; measure: WITHDRAWAL AMT, DEPOSIT AMT, BALANCE AMT; constant: .
Text TRANSACTION DETAILS: 160 templates cover 98.69% of rows, 5,544 parties found in the text
     7.77%  FDRL/INTERNAL FUND TRANSFE
     5.75%  {text}
     5.51%  FDRL/NATIONAL ELECTRONIC F
     4.63%  CR{code}/RMCPL{code}/{n}
     4.16%  RTGS/{code}/INDFOR
     3.36%  INDIAFORENSIC NFS SETT {n}-{n}-201
     2.87%  INTERNAL FUND TRANSFER IN
     2.71%  TRF TO INDIAFORENSIC SERVICES I
Ledger (DEPOSIT AMT in, WITHDRAWAL AMT out): 62,652 in = 238,490,215,323.50, 53,549 out = 240,391,632,284.76, net -1,901,416,961.26
   Running balance BALANCE AMT = previous BALANCE AMT + movement: 100.0% consistent, 0 breaks (0 mistyped balance rows, 0 jumps)
   Parties: 5,544 (1,262 only pay in, 4,040 only receive, 242 both)
   Pairing: 18,871 of 62,652 inflows left again as the same amount, median hold 2.0 days, 3,533 went back to the same source
Classes of parties in TRANSACTION DETAILS: 5 learned from 5,544 entities (3 refinement passes using who they deal with, classes per pass 6 → 5 → 5 → 5); 422 fit no class
   class 1: 2,759 entities, 3,358 rows: money out only, low rows
   class 2: 1,388 entities, 16,774 rows: high amount spread (log), high rows
   class 3: 740 entities, 1,312 rows: money in only, high typical amount (log)
   class 4: 355 entities, 562 rows: money out only, high weekend share
   class 5: 302 entities, 1,166 rows: money in only, mostly NEFT/{code}/{text}
Unusual amounts for their template: 22 rows
Time (DATE): 2015-01-01 00:00:00 to 2019-03-05 00:00:00, 231 missing days, 10 unusual days
Done in 14.96s
```

### The text: 160 templates, learned with no keyword list

Nobody told Moceg what `RTGS`, `NEFT` or `FDRL` mean. It learned that `RTGS/YESBH16064937485/INDFOR`
and thousands of similar descriptions are one template, `RTGS/{code}/INDFOR`: a fixed prefix, a
reference code that is different on every row, and a fixed suffix. 160 templates cover 98.69% of
the rows; the rest are one-off descriptions. Where a slot holds a name that recurs (a counterparty),
it is marked as the party slot and pulled out of every row: 5,544 parties in all. How:
[Text fingerprints](../concepts/text-fingerprints.md).

### The ledger: the balance holds, money comes in and goes out again

* **Running balance.** Moceg tried each numeric column as the balance, in file order and sorted by
  date, and found `BALANCE AMT = previous BALANCE AMT + DEPOSIT AMT − WITHDRAWAL AMT` holding on
  **every** one of the 116,200 checked rows. No mistyped balances, no missing movements. That is a
  strong statement about the extract's completeness, worth writing in a working paper.
* **Pairing.** Each withdrawal is paired with the latest earlier deposit of exactly the same amount.
  18,871 of 62,652 deposits (30%) left again as the same amount, half of them within 2 days
  (8,532 within a day, 4,216 after more than 30 days). 3,533 went back to the party they came from,
  2,465 of those within a day: the pattern of a refund, or of an account used to pass money through.
* **Routes** show how paired money came in and went out: the busiest route is
  `FDRL/INTERNAL FUND TRANSFE` in and out (2,566 pairs, 12.6 billion), then deposits with no
  template out through `INTERNAL FUND TRANSFER IN` (1,646 pairs, 20.3 billion).

How each of these is computed: [Ledger](../concepts/ledger.md).

### Classes of parties and what does not fit

The 5,544 parties are described by their behaviour (direction, how often, how much, weekends,
which templates) and then, pass after pass, by the classes of the parties they deal with. Five
classes settle after three passes:

| Class | Parties | What sets it apart |
| --- | --- | --- |
| 1 | 2,759 | money out only, one or two rows each |
| 2 | 1,388 | regular counterparties: many rows over months, widely varying amounts |
| 3 | 740 | money in only, large typical amount (median 870,738 against 2,902 overall) |
| 4 | 355 | money out only, **83% on weekends** (9% overall) |
| 5 | 302 | money in only, all through `NEFT/{code}/{text}` |

422 parties fit no class. The most distant are one-off adjustments and a single transfer of
200 million to one person: the rows an investigator reads first. 22 rows have an amount more than
6 robust standard deviations from what is normal for their template, for example a cash deposit of
100 where cash deposits are usually far larger. How:
[Classes and anomalies](../concepts/classes-and-anomalies.md).

### Audit tests

| Test | Result | Reading |
| --- | --- | --- |
| Benford, DEPOSIT AMT | MAD 0.027, nonconformity; spikes at 50, 15, 20 | amounts starting 50, 15 and 20 are over-represented: round deposits such as 5,000, 15,000 or 20,000, common in business accounts |
| Benford, BALANCE AMT | MAD 0.131, nonconformity | a running balance is not a Benford set: consecutive balances share their leading digits |
| Duplicates on BALANCE AMT + DATE + Account No | 809 groups, 1,656 rows | the same balance twice on one day: worth checking, it is what a movement and its reversal leave behind |
| Weekend activity on DATE | 8.65% of rows | combine with class 4 above |

### Time

From 1 January 2015 to 5 March 2019 there are 231 days with no transactions at all and 10 unusual
days (far more rows or money than a normal day). Gaps that long in a business account deserve a
question to whoever provided the extract.

## With the Python SDK

```python
from moceg import open_dataset, analyze, caat

ds = open_dataset("bank/bank.xlsx")
rep = analyze("bank/bank.xlsx", dataset=ds)

lg = rep["ledger"]
print(lg["balance"]["rule"], lg["balance"]["consistent_pct"])
pr = lg["pairing"]
print(pr["matched"], pr["median_hold_days"], pr["returned_to_same_source_within_1_day"])
for r in pr["routes"][:5]:
    print(r["in_via"], "→", r["out_via"], r["pairs"], round(r["amount"]))

cls = next(c for c in rep["classes"] if c["entity"].startswith("parties"))
weekend = next(k for k in cls["classes"] if "weekend" in k["name"])
print(weekend["entities"], weekend["examples"])

print(caat.timing(ds, "DATE")["weekend_pct"])
```

## In Moceg Suite

The same file imported into Moceg Suite, with a screenshot of each screen, is in the Suite's
walkthroughs.
