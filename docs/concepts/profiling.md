# Loading, cleaning and profiling

Before Moceg can find a formula or a suspicious account, it has to know what each column is. This
page explains how a file becomes a typed table, how text that hides numbers and dates is cleaned,
and how each column gets a **role**. Code: `src/moceg/engine.py` and `src/moceg/profile.py`.

## Loading

| File | How it is read |
| --- | --- |
| `.csv`, `.tsv`, `.txt`, `.gz` | DuckDB `read_csv` with automatic delimiter and type detection over the first 20,000 lines; badly formed lines are skipped, short lines padded. If the file is not UTF-8 it is retried as Latin-1 |
| `.log`, `.txt` (also `.gz`) | recognised from the first lines: application logs (time, level, source, message), web server access logs, system logs, and one JSON record per line. Lines that continue an entry, such as stack traces, are joined to it in `details`. Times are kept as written, without the time zone. Text that is neither a log nor a table becomes one row per line in a column `text` |
| `.parquet` | DuckDB `read_parquet` |
| `.json`, `.jsonl`, `.ndjson` | DuckDB `read_json_auto` |
| `.xlsx`, `.xlsm`, `.xls` | pandas with openpyxl (install the `excel` extra), first sheet |
| a pandas DataFrame | registered directly |

The loaded table is called `raw` and is never changed. Everything else reads a view called `clean`
that adds `__row` (the 0-based row number in the file) and applies the cleaning below.

## Cleaning text that is really numbers or dates

For each text column, Moceg takes up to 3,000 non-empty values from across the file (a repeatable
random sample, so blank leading rows do not fool it) and asks two questions.

**Is it a date?** If more than 90% of values *look* like dates (`2026-07-01`, `01/07/2026`,
`1 Jul 2026`, `July 1, 2026`), each of 18 formats is tried on the sample and the one that parses
the most values wins, provided it parses at least 95%. When two formats parse the same share,
the first in the list wins, which puts month-first (`%m/%d/%Y`) before day-first. If your file uses
day-first dates and every day in it is 12 or lower, check the cleaned column, or convert the dates
before loading.

**Is it a number in disguise?** If at least 95% of values match "optional sign or bracket, optional
currency symbol, digits with `,` or `.`, optional `%`", the column is converted with SQL that:

* removes currency symbols and thousands separators,
* turns `(12.00)` and `-12.00` into −12,
* divides values ending in `%` by 100,
* detects decimal commas (`1.234,56`) when they dominate.

Two exceptions keep text as text: codes with leading zeros (`00123`) and columns that are only plain
digits with no symbols at all (those are usually IDs, and the database already reads true numbers
as numbers).

Example. This table:

| TxnDate | Account No | Amount | Fee % | Status |
| --- | --- | --- | --- | --- |
| 03/01/2026 | 00123 | $1,234.50 | 1.5% | OK |
| 04/01/2026 | 00456 | (12.00) | 2% | OK |
| 05/01/2026 | 00789 | $80.00 | 1.5% | FAIL |

is cleaned to:

| __row | TxnDate | Account No | Amount | Fee % | Status |
| --- | --- | --- | --- | --- | --- |
| 0 | 2026-03-01 | 00123 | 1234.5 | 0.015 | OK |
| 1 | 2026-04-01 | 00456 | −12.0 | 0.020 | OK |
| 2 | 2026-05-01 | 00789 | 80.0 | 0.015 | FAIL |

and the report says how: `TxnDate: date text (%m/%d/%Y) -> timestamp`, `Amount: currency/percent
text -> number`. Note that `03/01/2026` became 1 March, the month-first reading.

## The profile of each column

For every column the profiler records, over the full table:

* **non-null and null counts**, and the **distinct count** (DuckDB's HyperLogLog estimate, recounted
  exactly when it is below 10,000, because roles depend on small counts);
* for numbers: **min, max, mean, median, standard deviation, zeros, negatives**;
* **decimals**: the fewest decimal places that represent at least 99.5% of sampled values exactly
  (`12.50` and `3.10` → 2). This number matters a great deal later: it sets the rounding
  tolerance used to decide whether a formula holds (see [Formula discovery](formula-discovery.md));
* **outliers**: how many values have a robust z-score above 6 (see below);
* **top values** (up to 10) for categories, flags, accounts, IPs, ports and short text.

### Outliers: robust z above 6

For a numeric column with values x₁ … xₙ:

```text
median     m   = median(x)
MAD            = median(|xᵢ − m|)
robust sd  s   = 1.4826 × MAD          (equals the standard deviation when data is normal)
robust z   zᵢ  = |xᵢ − m| / s
outlier        = zᵢ > 6
```

Why the median and MAD and not the mean and standard deviation? A single huge value moves the mean
and inflates the standard deviation, which makes that same value look less extreme. The median and
MAD barely move, so the outlier stays visible. The threshold of 6 is deliberately strict: with
normal data, values beyond 6 robust standard deviations essentially never happen by chance, so
whatever is flagged deserves a look. See the [statistics primer](statistics-primer.md).

Example (the engine needs more than 20 values; six keep the arithmetic short): amounts 100, 102, 98, 101, 99, 5,000. Median 100.5, MAD 1.5, s = 2.22. The value 5,000 has
z = 2,203: an outlier. The mean (916.7) and standard deviation (2,000) would have given it z = 2.0,
which a mean-based rule would have missed.

## Roles

Roles are decided by fixed rules from the values and, as a hint, the words in the column name
(`account`, `sender`, `id`, `status`, `port` and so on). No model, no training.

| Role | Rule (simplified) | Used by |
| --- | --- | --- |
| `constant` | one distinct value | nothing |
| `flag` | exactly two distinct values | explaining which formula pattern applies |
| `datetime` | a date or timestamp type, or text where more than 95% parses as a date | time, ledger order, flows windows, timing test |
| `ip` | more than 95% of values are IPv4 addresses (or IPv6 with an IP-like name) | network logs |
| `port` | whole numbers 0 to 65,535 and a name like `port`, `dport` | network logs |
| `id` | whole numbers with an id-like name and more than 50% distinct, or 1, 2, 3, … row numbers, or short text without spaces that is more than 90% distinct | sequence-gap test; never in formulas |
| `account` | text with a party-like name (`account`, `sender`, `payee`, `customer`, …) and more than 20 distinct values | money flows, classes |
| `category` | few distinct values (at most 50, or 5% of rows) and short | explaining patterns, classes, unusual rows |
| `measure` | any other number | formulas, ledger, amounts everywhere |
| `text` | any other text | text fingerprints |

From the example invoices:

| Column | Type | Role | Distinct | Decimals |
| --- | --- | --- | --- | --- |
| invoice_no | VARCHAR | id | 1,999 | |
| issued_at | TIMESTAMP | datetime | 1,967 | |
| customer | VARCHAR | account | 120 | |
| region | VARCHAR | category | 3 | |
| qty | BIGINT | measure | 39 | 0 |
| unit_price | DOUBLE | measure | 1,941 | 2 |
| subtotal | DOUBLE | measure | 1,993 | 2 |
| tax | DOUBLE | measure | 1,770 | 2 |
| discount | DOUBLE | measure | 347 | 2 |
| total | DOUBLE | measure | 1,995 | 2 |

`invoice_no` has 1,999 distinct values in 2,000 rows: one number is used twice, which the
[sequence test](audit-tests.md#sequence-gaps) later reports.

If a role is wrong for your data, rename the column (roles use name hints) or, in Python, edit
`ColumnProfile.role` before running the modules yourself; see the [Python SDK](../guide/python-sdk.md).
