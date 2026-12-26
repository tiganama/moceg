# Audit tests

Five standard computer-assisted audit techniques (CAATs) that auditors and forensic accountants run
on almost every ledger. They are plain SQL counts on the full table, so they are exact and easy to
reproduce in another tool. Unlike the other modules, they run on the columns **you** choose;
`moceg.caat.suggest(report)` proposes columns from an analysis report: for Benford and round amounts,
measures with at least 300 values, 100 distinct values and a maximum of 100 or more that span a wide
range (so a year column is not proposed); for sequence gaps, mostly unique ID columns; for timing,
the first date column; for duplicates, the main amount with the date and the account or category.
Code: `src/moceg/caat.py`.

```python
from moceg import open_dataset, analyze, caat
ds = open_dataset("invoices.csv")
rep = analyze("invoices.csv", dataset=ds)
print(caat.suggest(rep))
# {'benford': ['subtotal', 'tax', 'total'], 'sequence': ['invoice_no'], 'round': ['subtotal', 'tax'],
#  'timing': ['issued_at'], 'duplicates': ['subtotal', 'issued_at', 'customer']}
```

## Benford's law

In many naturally occurring sets of amounts (invoices, expenses, populations, transaction values
that span several orders of magnitude), the first digit is not uniform: 1 leads about 30% of the
time and 9 under 5%. The expected share of first digit d is

```text
P(d) = log₁₀(1 + 1/d)        1: 30.1%  2: 17.6%  3: 12.5%  4: 9.7%  5: 7.9%  6: 6.7%  7: 5.8%  8: 5.1%  9: 4.6%
```

and of first two digits dd (10 to 99), log₁₀(1 + 1/dd). Invented numbers, amounts split to stay
under an approval limit, or a batch of duplicated payments distort these shares.

`caat.benford(ds, column)` takes |value| ≥ 10 (Nigrini's usual cut-off), finds the first two
significant digits with logarithms (so it works for any magnitude), and reports:

| Output | Meaning |
| --- | --- |
| `first_digit`, `first_two_digits` | count, observed % and expected % per digit, and a z-statistic |
| `mad_first`, `mad_first_two` | mean absolute deviation between observed and expected proportions |
| `conformity_first`, `conformity_first_two` | Nigrini's (2012) reading of the MAD |
| `chi_square_first` | chi-square statistic for the first digit; above 15.51 rejects Benford at 5% (8 degrees of freedom) |
| `spikes` | first-two-digit pairs significantly over-represented (z > 3), largest first |
| `enough_data` | false under 1,000 amounts: the test is unreliable on small sets |

The z-statistic per digit, with a continuity correction:

```text
z = (|p_obs − p_exp| − 1/(2n)) / √(p_exp × (1 − p_exp) / n)
```

**MAD and conformity** (Nigrini):

| MAD, first digit | MAD, first two digits | Conformity |
| --- | --- | --- |
| ≤ 0.006 | ≤ 0.0012 | close |
| ≤ 0.012 | ≤ 0.0018 | acceptable |
| ≤ 0.015 | ≤ 0.0022 | marginal |
| above | above | nonconformity |

MAD is preferred over chi-square for large files because chi-square rejects almost any real data
set once n is in the tens of thousands, while MAD does not grow with n.

**Example results.**

* Example transfers (amounts drawn from a log-normal distribution, which follows Benford closely):
  4,007 amounts, MAD 0.0065, **acceptable conformity**, no spikes.
* Example invoices, `subtotal` (quantity 1–39 × price 2–300, both uniform): MAD 0.0168,
  **nonconformity**, chi-square 63.8. Not fraud: products of two uniform numbers do not follow
  Benford. Benford applies to amounts that arise from many multiplicative influences and span
  several orders of magnitude; prices from a price list, amounts capped by policy, or assigned
  numbers do not.
* Example bank statement, `Debit`: MAD 0.046, nonconformity, spikes at 90, 70 and 40. The
  amounts are multiples of 50,000, so a few leading digits dominate; the
  [round-amount test](#round-amounts) says the same thing more directly (100% are multiples of 1,000).

Click-through: `caat.benford_condition(column, 87)` is the SQL condition for the rows whose first two
digits are 87, so you can pull exactly the rows behind a spike.

## Duplicates

`caat.duplicates(ds, ["amount", "date", "vendor"])` groups rows that are identical on all the chosen
columns and reports the number of groups, rows in them, **extra copies** (rows − groups, the number
of possibly duplicated payments) and the top 50 groups with their row numbers.
`duplicates_condition(ds, columns)` selects every row in a duplicate group. Empty values never match,
and neither do zero amounts: in a statement with debit and credit columns, a debit of 0 is a credit
row, not a payment.

Choose the columns to match the risk: same amount + same day + same vendor for duplicate payments;
same invoice number + same vendor for invoices entered twice; same amount + same card within a
minute for double charges.

Example bank statement, `Debit` + `Tanggal` (the timestamp, to the minute): no duplicates. Before
zero amounts were excluded, this test reported 39 "duplicate" groups, nearly all of them credit
rows with a debit of 0 posted in the same minute.

## Sequence gaps

`caat.sequence_gaps(ds, "invoice_no")` reads the number at the end of each value (`INV-50401` →
50401), and reports the first and last number, how many numbers the range should contain, the
**missing numbers** (with the largest gaps), and the numbers **used more than once**.

Example invoices:

```text
2,000 numbers from 50001 to 52003 (2,003 expected): 4 missing, 1 reused
gaps: 50401–50402 (2), 50903 (1), 51501 (1)
reused: 50902 (2 times)
```

A missing invoice number may be a cancelled invoice that should be documented, or a sale that was
never recorded; a reused number is an entry error or a duplicate.

## Round amounts

`caat.round_numbers(ds, "amount")` gives the share of non-zero amounts that are exact multiples of
1,000,000, 100,000, 10,000, 1,000, 100 and 10. Genuine transactional amounts (with tax, unit prices,
exchange rates) are rarely round; estimates, manual journal entries, kickbacks and cash withdrawals
often are. Compare with what the business should produce: 100% round amounts are normal for an
escrow that only accepts multiples of 50,000 and alarming for supplier invoices.

`round_condition(column, 1000)` selects the round rows.

## Weekend and after-hours activity

`caat.timing(ds, "posted_at", day_start=7, day_end=19)` counts rows on Saturdays and Sundays and,
when times are present, rows before 07:00 or from 19:00 on, plus a weekday × hour grid. Postings made
outside working hours, especially manual journal entries, are a classic red flag for management
override. Example invoices: 30.9% on weekends, 51.3% after hours (the example times are random, so
two sevenths and one half are what you would expect).

`timing_condition(column, "weekend" | "after_hours")` selects those rows.

## The SQL conditions

Every test has a `*_condition` function that returns a SQL WHERE clause on the dataset view. Use it
to count, export or flag exactly the rows behind a result:

```python
cond = caat.timing_condition("issued_at", "after_hours")
rows = ds.sql(f"SELECT * FROM {ds.table} WHERE {cond}")
rows.to_csv("after_hours_invoices.csv", index=False)
```
