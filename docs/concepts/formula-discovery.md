# Formula discovery

Business data is full of columns that are calculated from other columns: `subtotal = qty × price`,
`tax = 11% × subtotal`, `net = gross − deductions`, `closing = opening + in − out`. Nobody tells
Moceg which ones. It finds them by search, decides when a column follows **more than one**
calculation, and works out **which column decides** which calculation applies. The
[consistency audit](consistency-audit.md) then checks every row. Code: `src/moceg/discover.py` and
`src/moceg/rules.py`.

## What it finds, on the example invoices

```text
subtotal: 1 pattern
   100.00%  subtotal = qty × unit_price
tax: 2 patterns, 203 zero rows (pattern depends on region)
    60.00%  tax = 0.11 × subtotal  when region in (ID)
    29.85%  tax = 0.09 × subtotal  when region in (SG)
total: 1 pattern, 6 exception rows
    99.70%  total = subtotal + tax − discount
```

Read it as: `tax` is calculated two different ways, 11% in Indonesia and 9% in Singapore, and is zero
in the 203 US rows; `total` follows one rule, except on 6 rows (the six typing errors planted in the
file). Nobody told Moceg about regions, tax rates or which column is the total.

## The idea in one paragraph

For every numeric column y (the *target*) and every small combination of other numeric columns
(the *operands*), Moceg asks: on how many rows does y equal this combination, **within rounding**?
A combination that holds on enough rows, and would not hold if the operands were shuffled at
random, is a candidate. Then, per target, it picks the best candidate, removes the rows it
explains, and repeats on what is left: each round is one *pattern*. If there are several patterns,
it looks for a column whose values predict which pattern a row follows.

## Step 1. "Equal within rounding": the tolerance

Stored numbers are rounded. `0.11 × 2963.91 = 326.0301` is stored as `326.03`. A formula that
demanded exact equality would fail on almost every row; one with a loose tolerance (say 1%) would
accept typing errors. Moceg derives the tolerance from each column's **decimal places**, which the
[profiler](profiling.md) measured:

| Part | Allowed error | Why |
| --- | --- | --- |
| target y with d decimals | 0.999 × 10⁻ᵈ | the stored target may be rounded, floored or truncated: just under one unit of its last decimal |
| operand x with d > 0 decimals | 0.5 × 10⁻ᵈ | the operand itself was rounded to half a unit |
| operand with 0 decimals | 0 | whole numbers (quantities, counts) are exact |
| any value | + 10⁻⁷ × \|y\| | floating-point noise on large numbers |

The errors add up through the formula the same way errors propagate in arithmetic:

```text
linear  y = k₁x₁ + k₂x₂ + … + c    tolerance = tol(y) + Σ |kᵢ| · tol(xᵢ)
product y = s · a · b              tolerance = tol(y) + |s| · (|b|·tol(a) + |a|·tol(b) + tol(a)·tol(b))
ratio   y = s · a / b              tolerance = tol(y) + |s| · (tol(a) + |a/b|·tol(b)) / |b|
```

Worked examples from the invoices (2 decimals everywhere, `qty` whole):

* `tax = 0.11 × subtotal`, row with subtotal 2,963.91 and tax 326.03.
  Prediction 326.0301; difference 0.0001.
  Tolerance 0.00999 + 0.11 × 0.005 = 0.0105. Holds.
* `total = subtotal + tax − discount`: tolerance 0.00999 + 3 × 0.005 = 0.025. A row whose total is
  off by 0.03 or more breaks the rule; a difference of one or two cents is treated as rounding.
* `subtotal = qty × unit_price`, qty = 12 (exact), price 19.99 (±0.005): tolerance
  0.00999 + 12 × 0.005 = 0.07. The tolerance grows with the quantity because a rounded unit price
  multiplied by 12 can be off by up to 12 half-cents.

This is why the same engine can find `tax = 0.11 × subtotal` and still flag a total that is off by
ten cents.

## Step 2. The search, cheapest first

The search runs on 3,000 rows drawn with a fixed seed from the 20,000-row sample (fewer rows for
very wide tables, never under 800), using only `measure` columns (at most 80, the most varied first).
For each target y, only rows where y is non-empty and non-zero count; zero rows are handled
separately, since "0 = anything × 0" proves nothing.

1. **Pairwise.** `y = a + b` and `y = a × b` (and `y = a × b ÷ 100`) for every pair. This is done as
   one vectorised NumPy comparison per operand, so 80 columns take well under a second. The
   other forms come for free: `y = a − b` is the same equation as `a = y + b`, and `y = a ÷ b` is
   `a = y × b`, which the search for target `a` finds.
2. **Signed sums of three.** `y = ±a ± b ± c`, over the 12 operands whose typical size is closest
   to y's (a column a thousand times bigger than y cannot be one of its terms).
3. **Rates.** For each operand a, the ratio y / a on every row, rounded to the precision the data
   supports, is counted. Each frequent ratio is a rate: 0.11 on 1,200 rows, 0.09 on 597 rows. This
   is how one column with several tax rates gives several patterns. Each rate is then simplified to
   the fewest decimals that still explain 99% of its rows (0.10001 → 0.1), and turned around when
   the inverse is cleaner (`y = 0.9091 × a` is reported as `a = 1.1 × y`).
   Rates are also looked for on sums and differences of two columns: `tax = 0.11 × (subtotal − discount)`,
   or `payout = (principal + fees) ÷ 389`. A rate only counts when it stands out: rows fit 0.11 and hardly
   any fit 0.112. When the ratio differs from row to row (amps ÷ watts), every rate nearby fits about as
   many rows, so none is shown.
4. **Fitted rules.** For formulas with clean coefficients and a constant, such as
   `net = 0.8 × gross + bonus − fee − 25`, Moceg runs a robust fit: 40 times, it fits a least-squares
   line through a few random rows, counts how many rows lie within tolerance of it (inliers), keeps
   the best, refits on its inliers, and rounds every coefficient to 0, 1, 2, 3 or 4 decimals. The
   rule is kept only if the rounded version still explains 98% of the inliers. Up to three fitted
   patterns are peeled off this way. Coefficients above 1,000, or an ill-conditioned fit
   (condition number above 10⁷), mean the columns are near-duplicates, not a formula, and are
   rejected. This approach is a form of RANSAC (random sample consensus).

A candidate must hold on at least 0.3% of the target's rows and on at least 8 rows.

```text
payroll: 2,000 rows, 4 columns
net_pay: 1 pattern
   100.00%  net_pay = bonus − fee + 0.8 × gross − 25
```

## Step 3. Rejecting coincidences: the shuffle test

With enough columns, some combination will match some rows by luck, especially columns with few
distinct values (a quantity of 1 makes `price = subtotal`). So each candidate is tested against
chance: the operand columns are shuffled (one fixed random permutation of rows, the target left in
place) and the rule is counted again.

* If the shuffled rule matches fewer than 20% as many rows as the real one, the rule is real.
* Otherwise it is kept only if the real count exceeds the shuffled count by a clear margin:
  at least max(8, 5 × √(shuffled + 1)) rows. That margin is about five standard deviations of the
  count you would expect by chance (a Poisson count of n has a standard deviation of √n).

Example: on the 2,000 example invoices, `total = subtotal + tax − discount` matches 1,994 rows;
shuffled, it matches 0. Real. A hypothetical coincidence that matches 40 rows real and 35 shuffled
fails both tests (35 is more than 20% of 40, and 40 − 35 = 5 is below the margin of 30): dropped.

## Step 4. One equation, one display

`total = subtotal + tax − discount`, `subtotal = total − tax + discount` and
`discount = subtotal + tax − total` are the same equation. All rearrangements are grouped (by a
normalised key of the coefficients) and one is shown. The preferred form is the one that holds
**exactly when computed from the stored values**: if `total` was really calculated from the stored
`subtotal`, `tax` and `discount`, the form with `total` on the left matches with no rounding slack on
the operands, while the others need it. That tells which column was derived. Ties are broken by
name (`total`, `net`, `balance` belong on the left; `opening`, `unit`, `qty` on the right), by
column position (calculated columns usually sit to the right), and by simplicity (no division,
fewer minus signs).

## Step 5. How many patterns: the greedy cover

For one target, all surviving rules are evaluated on the 20,000-row sample. Then:

1. Take the rule that explains the most rows not yet explained.
2. Among rules within a few rows of the best, take the **simplest** (fewest terms, unit
   coefficients): an extra term that only adds a handful of coincidental rows is not a better
   formula. This is Occam's razor, applied with a number.
3. Mark its rows as explained and repeat, up to 6 patterns, while the next rule still adds at least
   0.3% of rows (and 8 rows).

Two guards follow. Every operand of a multi-term rule must be non-zero on enough of the rows it
matches (otherwise `a + b + c` only "holds" where c happens to be 0). And all patterns together
must explain at least half the target's rows, zero rows included; otherwise the target is dropped
as not really calculated (a few rows where `price = subtotal` because qty = 1 do not make a formula).

The share of each pattern is reported as **coverage**: the rows it explains over all rows where the
target has a value.

## Step 6. Which column decides the pattern

When a target has two or more patterns, each sample row is labelled with the first pattern it
follows. Then every candidate explanation is tried:

* each category or flag column (and each numeric column with at most 30 distinct values): for each
  of its values, take the pattern most rows with that value follow, and count how many rows that
  mapping gets right;
* each numeric column as "x ≠ 0" and "x > 0".

The best explanation must label at least **95%** of rows correctly and beat "always guess the most
common pattern" by at least 5 points. If one does, it is reported as `pattern depends on <column>`
and each pattern gets an `applies_when`:

```text
total: 2 patterns (pattern depends on segment)
    70.90%  total = subtotal + tax  when segment in (guest)
    29.10%  total = subtotal + tax − discount  when segment in (member)
```

That example is a common real case: a discount column is filled for everyone but only applied to
members. A tool that fits one formula per column would report `total = subtotal + tax − discount`
with 30% coverage, or a blurred average; Moceg reports both rules and the reason.

## Reading the results with judgement

Discovery finds equations that hold, not intentions. Things to keep in mind:

* **Low coverage with many patterns is usually coincidence.** On public sales data, Moceg reports
  `MONTH_ID = 2.7 × QTR_ID (73.8%, 4 patterns)`: true on those rows (month 8 of quarter 3 is
  2.7 × 3 rounded), meaningless as business logic. A real calculated column typically shows one or
  two patterns covering more than 90%.
* **Fitted rules with odd coefficients and a large constant** (for example `YEAR_ID = 0.0067 ×
  ORDERNUMBER − … + 1935.1363`) are relationships between IDs that happen to grow together. They
  are exact on the data, so Moceg keeps them, but they are not formulas anyone typed.
* **A missing formula** can mean a column is rounded differently from what its decimals suggest
  (for example, stored with 4 decimals but computed from values rounded to 2), or that the formula
  needs more than three terms without clean coefficients. You can always
  [test a rule of your own](consistency-audit.md#testing-a-rule-you-already-know).
* **Search limits** are set by `DiscoveryConfig` (search rows, minimum support, maximum patterns,
  columns searched); see the [Python SDK](../guide/python-sdk.md#tune-discovery).

## Why not regression or symbolic regression?

Ordinary regression fits one blurred formula to all rows, and an error or a second pattern pulls the
coefficients away from the true ones. Symbolic regression (for example gplearn) searches a huge
space of expressions and returns one formula per column, slowly. The benchmark plants a sum, a
category-dependent rate and a two-pattern column into public datasets with 1% errors: Moceg finds
the formulas and both patterns with near-100% precision and recall on errors, while gplearn returns
one approximate expression and z-score or Isolation Forest outlier detection catch about 1% of the
errors, because a wrong total is rarely an extreme total. See `benchmarks/results/LATEST.md`.

## Whole-number columns

A count such as `qty` is compared with a tolerance of almost one unit, which is wide next to small
numbers: `0.003 × subtotal` can land near the right quantity on most rows by chance. For a target with
no decimals, a rule must therefore also round to the exact value in one consistent way (nearest, down
or up). `points = 0.01 × spend`, rounded down, is kept; a rate that is merely close is not.
