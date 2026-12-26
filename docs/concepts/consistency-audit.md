# Consistency audit

[Formula discovery](formula-discovery.md) works on a sample. The auditor takes every discovered
pattern and checks it on **every row of the full table**, in one SQL query, so the counts in the
report are exact however large the file is. Code: `src/moceg/audit.py`.

## What it counts

For a target column with patterns P1, P2, … the rows are sorted into buckets, in this order:

| Bucket | Rule | Report field |
| --- | --- | --- |
| empty target | the target is empty | not counted in `rows` |
| zero | the target is 0 | `zero_rows` |
| explained by P1 | P1 holds within tolerance | `patterns[0].rows_matching` |
| explained by P2 | P1 does not hold, P2 does | `patterns[1].rows_matching` |
| … | | |
| uncheckable | no pattern can be evaluated because an operand is empty | `uncheckable_rows` |
| **exception** | the target has a non-zero value, the inputs are there, and **no** pattern holds | `exceptions` |

`explained_rows` is the sum of the pattern buckets. A target is `consistent` when it has exactly one
pattern and no exceptions.

"Holds within tolerance" is the same test discovery used: `|prediction − actual| ≤ tolerance`, with
the tolerance built from each column's decimal places (see
[Formula discovery, step 1](formula-discovery.md#step-1-equal-within-rounding-the-tolerance)). Both
the NumPy check used during discovery and the SQL used here are generated from the same rule
object, so they cannot disagree.

## Exceptions, expected and delta

For each exception, the report gives the row number, the columns involved, the value **pattern 1**
would give (`expected`), and `delta = actual − expected`. Up to 200 are kept, largest delta first,
and the report shows the top 50. The SQL condition that selects **all** of them is in
`exception_sql`, so you can pull every exception from the database (see the
[Python SDK](../guide/python-sdk.md#get-every-exception-row)).

The six exceptions in the example invoices (rows are 0-based positions in the file):

| __row | total | subtotal | tax | discount | expected | delta |
| --- | --- | --- | --- | --- | --- | --- |
| 1273 | 1,892.34 | 894.00 | 98.34 | 0.00 | 992.34 | 900.00 |
| 651 | 1,132.57 | 930.24 | 102.33 | 0.00 | 1,032.57 | 100.00 |
| 1082 | 369.15 | 279.15 | 0.00 | 0.00 | 279.15 | 90.00 |
| 288 | 5,928.21 | 5,429.55 | 488.66 | 0.00 | 5,918.21 | 10.00 |
| 325 | 8,757.12 | 7,884.69 | 867.32 | 4.89 | 8,747.12 | 10.00 |
| 1132 | 924.49 | 838.98 | 75.51 | 0.00 | 914.49 | 10.00 |

These are exactly the six rows the example script corrupted. The deltas tell the story an auditor
needs: 900 and 90 look like an extra digit typed (`1,892.34` for `992.34`), 100 and 10 like a
slipped key. None of these totals is unusually large or small for an invoice, which is why
outlier detection on the `total` column alone would not find them.

### How large is "breaking the rule"?

Because the tolerance follows the decimals, an exception means "different by more than rounding
can explain". For a two-decimal sum of three two-decimal columns, that is 0.025: a one-cent
difference is rounding, three cents is an exception. If your process rounds more loosely than the
stored decimals suggest (for example totals rounded to whole currency units but stored with two
decimals), test your own rule with a tolerance of your choice, below.

## Testing a rule you already know

You do not have to wait for discovery. `moceg.audit.check_rule` tests any rule written in the
[formula language](../guide/formula-language.md) on every row, with your tolerance:

```python
from moceg import open_dataset
from moceg.expr import compile_formula
from moceg.audit import check_rule

ds = open_dataset("invoices.csv")
sql, used = compile_formula("[subtotal] + [tax] - [discount]", ds.columns)
res = check_rule(ds, "total", sql, tolerance=0.005)
print(res["rows"], res["matching"], res["violations"], res["coverage_pct"])
print(res["exceptions"].head(3))
```

```text
2000 1994 6 99.7
   __row   actual  expected  delta
0   1273  1892.34    992.34  900.0
1    651  1132.57   1032.57  100.0
2   1082   369.15    279.15   90.0
```

The tolerance here is absolute (plus 10⁻⁷ of the value for floating-point noise). Use it for
policies such as "net pay must equal gross minus deductions to the cent" or "VAT must be 11% within
one rupiah".

## Patterns versus exceptions

A column with two patterns and no exceptions is consistent with **two** rules, which may itself be a
finding: "the discount was applied only to members" is fine; "tax was 11% on 60% of invoices and 10%
on the rest, and the rate depends on the clerk" is not. Look at `pattern_depends_on` and
`applies_when` before deciding which is which.
