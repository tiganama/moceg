# Walkthrough: payroll (SF Salaries)

**Dataset:** [SF Salaries on Kaggle](https://www.kaggle.com/datasets/kaggle/sf-salaries), published by
Kaggle, licence **CC0 1.0** (public domain). Pay of City of San Francisco employees, 2011 to 2014:
`Id, EmployeeName, JobTitle, BasePay, OvertimePay, OtherPay, Benefits, TotalPay, TotalPayBenefits,
Year, Notes, Agency, Status`. We use `Salaries.csv` (148,654 rows).

```bash
kaggle datasets download kaggle/sf-salaries --unzip -p sf-salaries
moceg analyze sf-salaries/Salaries.csv --json salaries.json
```

## What Moceg reports

```text
Salaries: 148,654 rows, 13 columns
Loading: read as text, then cleaned, because some values further down the file do not fit the column's type (the rows are kept): BasePay, OvertimePay, OtherPay
Column roles: id: Id; account: EmployeeName; category: JobTitle; measure: BasePay, OvertimePay, OtherPay, Benefits, TotalPay, TotalPayBenefits …; constant: Notes, Agency; flag: Status
TotalPayBenefits: 2 patterns, 30 zero rows (pattern depends on Year)
    75.66%  TotalPayBenefits = Benefits + TotalPay  when Year in (2012, 2013, 2014)
    24.32%  TotalPayBenefits = TotalPay  when Year in (2011)
TotalPay: 1 pattern, 317 rows with empty inputs, 368 zero rows
    99.54%  TotalPay = BasePay + OvertimePay + OtherPay
Text JobTitle: 103 templates cover 99.59% of rows, 1,345 parties found in the text
    78.41%  {text}
     2.31%  {text} {n}
     1.69%  PUBLIC SVC AIDE-PUBLIC WORKS
     1.63%  POLICE OFFICER 3
     …
Classes of JobTitle: 8 learned from 2,159 entities (behaviour only); 10 fit no class
   class 1: 798 entities, 10,715 rows: rarely FT, few Status values
   class 2: 438 entities, 14,689 rows: mostly FT
   class 3: 263 entities, 54,453 rows: high rows, many Status values
   class 4: 208 entities, 16,334 rows: mostly PT, many Status values
   class 5: 175 entities, 6,996 rows: low typical amount (log), rarely FT
   class 6: 150 entities, 9,038 rows: high amount spread (log), low typical amount (log)
   class 7: 111 entities, 36,344 rows: mostly PT, many Status values
   class 8: 16 entities, 85 rows: mostly FT, low rows
Unusual amounts for their Status: 1 rows
Done in 4.32s
```

### Loading: nothing dropped

The pay columns look like numbers for the first 20,000 lines, then contain `Not Provided` further
down. A loader that guesses types from the top would reject those rows (an earlier Moceg build lost
4 of them silently). Moceg re-reads such columns as text, then cleans them: the value becomes empty
and the row stays. The `Loading:` line says so, and so does the report's `load_notes`. `Benefits`
(text in the file) is cleaned to a number the same way. See [Profiling](../concepts/profiling.md).

### Two formulas, one of which changes with the year

`TotalPay = BasePay + OvertimePay + OtherPay` holds on every row that can be checked: 99.54% of the
rows follow it, 368 rows are zero (not tested), 317 rows have an empty input. No exceptions.

`TotalPayBenefits` follows **two** patterns, and Moceg finds the column that decides which:

| Pattern | Rows | When |
| --- | --- | --- |
| `TotalPayBenefits = Benefits + TotalPay` | 75.66% | Year in 2012, 2013, 2014 |
| `TotalPayBenefits = TotalPay` | 24.32% | Year = 2011 |

The data explains it: `Benefits` is empty for the 2011 rows (24.3% of the file, the same share),
so the 2011 "total with benefits" is just the total. Anyone comparing pay costs across years needs
to know that before reading a jump between 2011 and 2012 as a real increase. How patterns and their deciding column are found:
[Formula discovery](../concepts/formula-discovery.md#step-6-which-column-decides-the-pattern).

### Audit tests

`caat.suggest` proposes Benford and round-amount tests on the pay columns, sequence gaps on `Id`,
and duplicates on pay and name:

| Test | Result |
| --- | --- |
| Benford, TotalPay | MAD 0.048 on the first digit: **nonconformity**. Spikes at 10, 11, 12 (e.g. 6.3% of totals start with 10 against 4.1% expected) |
| Round amounts, TotalPay | 0.87% are multiples of 10, 0.2% of 100: about what chance gives |
| Duplicates on TotalPay + EmployeeName | 23 groups, 46 rows |
| Sequence gaps, Id | 148,654 numbers, none missing, none reused |

Pay is not a Benford set: salaries cluster on pay scales and steps instead of spreading over
several orders of magnitude, so nonconformity is expected and is not evidence of anything. That is the point of
reading the [conditions under which Benford applies](../concepts/audit-tests.md#benfords-law)
before reading the verdict. The 23 duplicate pairs (same person, same total) are worth a look:
the same pay twice in two years, or one payment recorded twice.

### Classes of job titles

Each of the 2,159 job titles is described by how it is paid: rows, typical amount and spread,
share of full-time (FT) and part-time (PT) status. Eight classes come out with no labels given,
from "rarely FT, few rows" (class 1) to "mostly FT, few rows, high pay" (class 8). The ten titles
that fit no class are mostly boards and commissions paid per meeting (`BdComm Mbr, Grp3,M=$50/Mtg`,
84% round amounts), which is exactly what an analyst would want singled out. How classes are learned:
[Classes and anomalies](../concepts/classes-and-anomalies.md).

## With the Python SDK

```python
from moceg import open_dataset, analyze, caat

ds = open_dataset("sf-salaries/Salaries.csv")
rep = analyze("sf-salaries/Salaries.csv", dataset=ds)
print(rep["load_notes"])

f = next(f for f in rep["formulas"] if f["target"] == "TotalPayBenefits")
for p in f["patterns"]:
    print(p["rule"], p["coverage_pct"], p.get("applies_when"))

b = caat.benford(ds, "TotalPay")
print(b["mad_first"], b["conformity_first"], b["spikes"][:3])
d = caat.duplicates(ds, ["TotalPay", "EmployeeName"])
rows = ds.sql(f"SELECT * FROM clean WHERE {caat.duplicates_condition(ds, ['TotalPay', 'EmployeeName'])} "
              "ORDER BY EmployeeName, __row")
rows.to_csv("duplicate_pay.csv", index=False)

cls = rep["classes"][0]
for o in cls["outliers"][:5]:
    print(o["entity"], o["rows"], [w["trait"] for w in o["why"]])
```

## In Moceg Suite

The same file imported into Moceg Suite, with a screenshot of each screen, is in the Suite's
walkthroughs.
