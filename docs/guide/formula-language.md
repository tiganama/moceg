# Formula language

Moceg's formulas look like spreadsheet formulas. They are used for calculated columns
(`Dataset.add_column`), for testing your own rules (`audit.check_rule`), for row conditions (the
Suite's data grid and charts), and every discovered rule is also given in this form (`formula` in the
report). Code: `src/moceg/expr.py`.

A formula is **compiled** to a DuckDB SQL expression by a small parser that accepts only the grammar
below. Users never write SQL or Python: there is no way to call other SQL functions, read files or
reach the network from a formula, so it is safe to accept formulas typed by end users.

```python
from moceg.expr import compile_formula
sql, used = compile_formula('IF([Region] = "ID", [Subtotal] * 11%, 0)', columns)
# sql  = (CASE WHEN ("Region" = 'ID') THEN ("Subtotal" * 0.11) ELSE 0 END)
# used = ['Region', 'Subtotal']
```

## Building blocks

| Element | Examples | Notes |
| --- | --- | --- |
| Leading `=` | `=[qty] * 2` | optional, as in a spreadsheet |
| Column | `[Unit Price]`, `[qty]`, `qty` | brackets for any name; a plain name works when it has no spaces or symbols. Case does not matter |
| Number | `12`, `0.5`, `.5`, `1e6`, `11%` | `11%` means 0.11 |
| Text | `"ID"`, `'fee'` | a quote cannot appear inside the same kind of quote |
| Logical | `TRUE`, `FALSE`, `NULL` | |
| Arithmetic | `+ - * / % ^` | `/` and `%` (remainder) give empty instead of an error when dividing by 0; `^` is power |
| Comparison | `= == != <> < <= > >=` | |
| Logic | `AND` `&&`, `OR` `\|\|`, `NOT` | |
| Joining text | `[First] & " " & [Last]` | |
| Grouping | `( … )` | |
| Between arguments | `IF(a, b, c)`, `IF(a; b; c)` | comma or semicolon |

Precedence, from loosest to tightest: `OR`, `AND`, `NOT`, comparison, `+ -`, `* / %`, `^`,
unary minus.

## Functions

| Function | Meaning |
| --- | --- |
| `ROUND(x, d)`, `FLOOR(x)`, `CEIL(x)`, `ABS(x)` | rounding and absolute value (`ROUND(x)` = 0 decimals) |
| `SQRT(x)`, `POWER(x, y)`, `EXP(x)`, `LN(x)`, `LOG10(x)`, `MOD(x, y)` | math |
| `MIN(a, b, …)`, `MAX(a, b, …)` | smallest or largest of the arguments on the same row |
| `IF(condition, then, else)` | |
| `COALESCE(a, b, …)`, `IFNULL(x, fallback)`, `ISNULL(x)` | empty values |
| `LEN(t)`, `UPPER(t)`, `LOWER(t)`, `TRIM(t)`, `CONCAT(a, b, …)`, `TEXT(x)`, `NUMBER(t)` | text; `NUMBER` gives empty when the text is not a number |
| `LEFT(t, n)`, `RIGHT(t, n)`, `MID(t, start, n)`, `REPLACE(t, old, new)` | parts of text (`MID` starts at 1) |
| `CONTAINS(t, s)`, `STARTSWITH(t, s)`, `ENDSWITH(t, s)` | true or false, ignoring case |
| `MATCHES(t, pattern)` | regular expression match, ignoring case |
| `EXTRACT(t, pattern [, group])` | the part of the text matched by a regular expression (or one of its groups), empty when none |
| `YEAR(d)`, `MONTH(d)`, `DAY(d)`, `HOUR(d)`, `WEEKDAY(d)` | parts of a date (`WEEKDAY`: 1 = Monday … 7 = Sunday) |
| `DAYS(end, start)` | whole days from start to end |
| `PREV(x [, n])`, `NEXT(x [, n])` | the value n rows earlier or later in file order (default 1) |
| `RUNNING_SUM(x)` | cumulative sum in file order |
| `SUM(x)`, `AVERAGE(x)`, `COUNT(x)`, `MEDIAN(x)`, `COLMIN(x)`, `COLMAX(x)` | one figure for the whole column, the same on every row |
| `SUMIF(range, condition, x)`, `AVERAGEIF(…)`, `COUNTIF(range, condition)` | the same over matching rows. The condition is a fixed value (`"ID"`, `">100"`, `"<>ID"`), or the range itself, which means "rows with the same value as this row" |
| `ROWSUM(a, b, …)` | adds the arguments on one row, counting empty as 0 |
| `ROUNDUP(x, d)`, `ROUNDDOWN(x, d)`, `INT(x)`, `IFERROR(x, fallback)`, `ISBLANK(x)`, `AND(…)`, `OR(…)`, `NOT(…)` | as in a spreadsheet |

## Examples

| Goal | Formula |
| --- | --- |
| Line amount | `[Quantity] * [Unit Price]` |
| Net pay per hour | `([Gross Pay] - [Deductions]) / [Hours]` |
| VAT by country | `IF([Country] = "ID", [Net] * 11%, IF([Country] = "SG", [Net] * 9%, 0))` |
| Recompute a total to the cent | `ROUND([Subtotal] + [Tax] - [Discount], 2)` |
| Group descriptions | `IF(CONTAINS([Description], "fee"), "Fee", IF(STARTSWITH([Description], "TRSF"), "Transfer", "Other"))` |
| Pull an account number out of text | `EXTRACT([Description], "(\d{10})", 1)` |
| Virtual-account payments | `MATCHES([Description], "^VA PAYMENT 8808")` |
| Days to pay | `DAYS([Paid Date], [Invoice Date])` |
| Weekend posting | `WEEKDAY([Posted At]) >= 6` |
| Running balance from movements | `1000000 + RUNNING_SUM([Credit] - [Debit])` |
| Balance check per row | `ABS([Balance] - (PREV([Balance]) + [Credit] - [Debit])) > 0.01` |
| Large and round | `[Amount] >= 10000 AND MOD([Amount], 1000) = 0` |

## Formulas copied from a spreadsheet

`from_spreadsheet(formula, columns)` rewrites spreadsheet references into column names, so a formula a
client sends can be tested as it is:

| Typed | Means, for columns Price, Qty, Total |
| --- | --- |
| `=(A2+B2)/389` | `([Price]+[Qty])/389` |
| `A * B` | `[Price] * [Qty]`; a column that is really named "A" wins over the letter |
| `=C3-C2` | `[Total]-PREV([Total], 1)`: the row above |
| `=SUM(A2:B2)` | `ROWSUM([Price], [Qty])` |
| `=C2/SUM(C:C)` | share of the column total |
| `=SUMIF(A:A;A2;C:C)` | total for this row's price |
| `=IF(A2>1;A2*0,11;0)` | semicolons between arguments and decimal commas |

Not supported, with a message that says so: ranges over several rows (`A2:A9`), fixed cells (`$A$2`)
and references to other sheets.

## Errors

Mistakes raise `FormulaError` with a position, for example:

```text
Unknown column 'Totl' at position 1          ← [Totl] + 1
Unknown function 'VLOOKUP'                   ← VLOOKUP(1)
IF takes 3 argument(s), got 2                ← IF(1, 2)
Expected ')' at position 17, found 'end of formula'   ← ROUND([Net] + (1
```

`PREV`, `NEXT` and `RUNNING_SUM` follow the order of rows in the file, not a sort you apply later.
Functions that look at other rows cannot be nested in each other: add the inner part as a column first.
`looks_across_rows(sql)` tells whether compiled SQL needs other rows; such SQL cannot stand in a `WHERE`
clause, so compute it in a subquery or save it with `Dataset.store_values`.
