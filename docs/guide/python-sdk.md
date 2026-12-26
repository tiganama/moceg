# Python SDK

Everything the command line and Moceg Suite do is available from Python. The examples below run as
written from the `docs/examples/` folder (run `python make_examples.py` there first if the CSV
files are missing).

```bash
pip install "moceg-analytics[excel]"        # or the wheel from a release, or git+https://github.com/tiganama/moceg.git
```

The import name is `moceg`.

## The main objects

| Name | What it is |
| --- | --- |
| `moceg.analyze(source, *, name=None, max_rows=None, sample_rows=20000, config=None, dataset=None) -> dict` | runs the whole pipeline and returns the [report](report-reference.md) |
| `moceg.open_dataset(source, name=None, *, max_rows=None, memory_limit=None, con=None) -> Dataset` | loads a file path or a pandas DataFrame into DuckDB |
| `moceg.connect(memory_limit=None, threads=None, database=":memory:")` | a DuckDB connection with Moceg's limits; give `database` a file path to keep the data on disk |
| `moceg.restore_dataset(con, state) -> Dataset` | reopens a dataset saved with `Dataset.state()` |
| `moceg.check_formula(source, formula, *, target=None, tolerance=0.005, max_exceptions=200) -> dict` | tests a formula you were given on every row |
| `moceg.compile_formula(formula, columns)`, `moceg.FormulaError` | the [formula language](formula-language.md) on its own |
| `moceg.summary(report) -> str` | the plain-language summary the CLI prints |

A `Dataset` holds:

| Attribute or method | Meaning |
| --- | --- |
| `con` | the DuckDB connection |
| `table` | the name of the cleaned view (`"clean"`); every query reads it |
| `n_rows`, `columns`, `types` | size, column names, DuckDB types after cleaning |
| `cleaned` | column → how it was cleaned (`"currency/percent text -> number"`) |
| `load_notes` | what loading could not keep exactly as in the file |
| `sql(query, params=None) -> DataFrame` | run any SQL; the column `__row` is the 0-based row number in the file |
| `scalar(query, params=None)` | first value of a query |
| `sample(n=20000, columns=None, seed=42) -> DataFrame` | a repeatable random sample |
| `rows(row_ids, columns=None) -> DataFrame` | specific rows by row number |
| `add_column(name, sql_expr)`, `drop_column(name)` | calculated columns (see the [formula language](formula-language.md)) |
| `state() -> dict` | everything needed to reopen the dataset from a DuckDB file |

Modules you can call directly: `moceg.profile`, `moceg.discover`, `moceg.audit`, `moceg.caat`,
`moceg.expr`, `moceg.textprint`, `moceg.ledger`, `moceg.flows`, `moceg.logs`, `moceg.classify`,
`moceg.timeseries`.

## Analyse a file and read the results

```python
from moceg import analyze, summary

rep = analyze("invoices.csv")
print(summary(rep))

for f in rep["formulas"]:
    print(f["target"], f["pattern_count"], "patterns,", f["exceptions"], "exceptions")
    for p in f["patterns"]:
        print("   ", p["rule"], p.get("coverage_pct"), p.get("applies_when", ""))
```

```text
subtotal 1 patterns, 0 exceptions
    subtotal = qty × unit_price 100.0
tax 2 patterns, 0 exceptions
    tax = 0.11 × subtotal 60.0 region in (ID)
    tax = 0.09 × subtotal 29.85 region in (SG)
total 1 patterns, 6 exceptions
    total = subtotal + tax − discount 99.7
```

`analyze` also accepts a pandas DataFrame: `analyze(df, name="sales")`.

## Get every exception row

The report keeps the 50 largest exceptions. All of them are one SQL condition away:

```python
from moceg import open_dataset, analyze

ds = open_dataset("invoices.csv")
rep = analyze("invoices.csv", dataset=ds)          # reuse the loaded dataset
f = next(f for f in rep["formulas"] if f["target"] == "total")
rows = ds.sql(f"SELECT * FROM {ds.table} WHERE {f['exception_sql']} ORDER BY __row")
rows.to_csv("total_exceptions.csv", index=False)
print(len(rows))                                    # 6
```

Pass `dataset=ds` whenever you want to query the same data after `analyze`; otherwise `analyze`
loads the file into its own connection.

## Test a rule you already know

```python
from moceg import check_formula

res = check_formula("invoices.csv", "[total] = [subtotal] + [tax] - [discount]")
print(res["matching"], res["violations"])           # 1994 6
print(res["exceptions"].head())                     # __row, actual, expected, delta
```

To test several rules on one file, open it once with `open_dataset` and pass the dataset instead of the
path. `check_formula` only accepts the [formula language](formula-language.md) and raises
`moceg.FormulaError` with the position of the problem otherwise, so it is safe to pass user input.

## Add calculated columns

```python
from moceg import compile_formula, open_dataset

ds = open_dataset("invoices.csv")
sql, _ = compile_formula('IF([region] = "ID", [subtotal] * 11%, 0)', ds.columns)
ds.add_column("expected_tax_id", sql)
print(ds.sql("SELECT region, subtotal, tax, expected_tax_id FROM clean LIMIT 3"))
```

```text
  region  subtotal      tax  expected_tax_id
0     ID   2963.91   326.03         326.0301
1     ID  10646.84  1171.15        1171.1524
2     ID   1112.10   122.33         122.3310
```

Calculated columns are part of the view, so a later `analyze("invoices.csv", dataset=ds)` sees them
too, and a column can use the ones added before it. `ds.drop_column("expected_tax_id")` removes it.

## Run the audit tests

```python
from moceg import caat

print(caat.suggest(rep))                            # which columns each test should use
b = caat.benford(ds, "subtotal")
print(b["mad_first"], b["conformity_first"], b["spikes"][:2])
print(caat.duplicates(ds, ["customer", "total"])["duplicate_groups"])
print(caat.sequence_gaps(ds, "invoice_no")["gaps_top"])
print(caat.round_numbers(ds, "subtotal")["levels"][-1])
t = caat.timing(ds, "issued_at", day_start=8, day_end=18)
print(t["weekend_pct"], t["after_hours_pct"])

# The rows behind a result:
after = ds.sql(f"SELECT * FROM clean WHERE {caat.timing_condition('issued_at', 'after_hours', 8, 18)}")
```

Each test is explained in [Audit tests](../concepts/audit-tests.md).

## Look at one module on its own

```python
from moceg import open_dataset, textprint, ledger
from moceg.profile import profile_dataset

ds = open_dataset("bank_statement.csv")
profiles = profile_dataset(ds)
t = textprint.fingerprint_column(ds, "Keterangan")
for x in t["templates"][:3]:
    print(x["share_pct"], x["template"])

roles = ledger.detect(ds, profiles, ds.sample())
lg = ledger.analyze_ledger(ds, roles, t)
print(lg["balance"]["rule"], lg["balance"]["breaks"], lg["pairing"]["matched"])
```

```text
32.833 TRSF E-BANKING CR | {n:10} {text} | REF{code}
18.033 TRSF E-BANKING DB | {n:10} {text} | REF{code}
17.033 BUNGA REKENING 012026
Saldo = previous Saldo + movement 4 834
```

`detect` returns `None` when the table has no structure for that module. You can also build or
change the roles dictionary yourself, for example to force which column is the balance:
`roles["balance_candidates"] = ["Saldo"]`.

## Tune discovery

```python
from moceg.discover import DiscoveryConfig

cfg = DiscoveryConfig(
    search_rows=3000,      # rows used for the combinatorial search
    min_support=0.003,     # a pattern must explain at least this share of rows ...
    min_rows=8,            # ... and at least this many rows
    min_explained=0.5,     # patterns together must explain this share of the column
    max_patterns=6,        # per column
    max_columns=80,        # numeric columns searched (widest tables)
    shuffle_ratio=0.2,     # coincidence test
)
rep = analyze("invoices.csv", config=cfg, sample_rows=50_000)
```

Raise `min_support` to hide rare patterns, lower `max_patterns` for a simpler picture, raise
`sample_rows` for very large files where a rare pattern matters. The defaults are what the
benchmarks use.

## Save the data and reopen it later

Load into a DuckDB **file** instead of memory, keep the dataset's state, and reopen without reading
the source again:

```python
import json
from moceg import connect, open_dataset, restore_dataset

con = connect(database="case.duckdb")
ds = open_dataset("invoices.csv", con=con)
json.dump(ds.state(), open("case.json", "w"))
con.close()

con = connect(database="case.duckdb")
ds = restore_dataset(con, json.load(open("case.json")))
print(ds.n_rows, ds.scalar("SELECT sum(total) FROM clean"))
```

This is how Moceg Suite stores each dataset of a case.

## Analyse a folder of files

```python
import csv, json
from pathlib import Path
from moceg import analyze

with open("summary.csv", "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["file", "rows", "formulas", "exceptions", "modules", "seconds"])
    for p in sorted(Path("incoming").glob("*.csv")):       # a folder that holds only the data files
        rep = analyze(p)
        json.dump(rep, open(p.with_suffix(".report.json"), "w"), default=str)
        w.writerow([p.name, rep["rows"], len(rep["formulas"]),
                    sum(f["exceptions"] for f in rep["formulas"]), " ".join(rep["modules_run"]),
                    rep["timings"]["total_s"]])
```

Each file gets its own DuckDB connection, which is closed when the dataset is garbage-collected, so
memory does not build up across files.

## Fail a pipeline when the data breaks its own rules

Save as `check_extract.py` and run it after each extract; it exits with 1 when something is wrong:

```python
import sys
from moceg import analyze

rep = analyze(sys.argv[1])
problems = []
problems += [f"loading: {n}" for n in rep.get("load_notes") or []]
problems += [f"{f['target']}: {f['exceptions']} rows break {f['patterns'][0]['rule']}"
             for f in rep["formulas"] if f["exceptions"]]
bal = (rep.get("ledger") or {}).get("balance") or {}
if bal.get("breaks"):
    problems.append(f"running balance breaks {bal['breaks']} times")
print("\n".join(problems) or "ok")
sys.exit(1 if problems else 0)
```

```console
$ python check_extract.py invoices.csv
total: 6 rows break total = subtotal + tax − discount
$ echo $?
1
```

For a stricter gate, pin the expected rules: check them with `check_formula` instead of relying on
discovery, so a column that silently changes how it is calculated also fails the job.

## From another language

There is one engine and no separate client library per language. Run the command and read its JSON:

```js
const { execFileSync } = require("node:child_process");
const out = execFileSync("moceg", ["analyze", "invoices.csv", "--json", "-"], { maxBuffer: 1 << 28 });
console.log(JSON.parse(out).formulas.length);
```

## Memory and speed

* `MOCEG_MEMORY_LIMIT=2GB` (or `open_dataset(..., memory_limit="2GB")`) caps DuckDB; beyond it, data
  spills to `MOCEG_TEMP_DIR`.
* `max_rows` reads only the first N rows, for a quick look.
* Only samples and one row per entity reach Python; tables themselves stay in DuckDB. 5 million rows
  take a few seconds on a 2-CPU machine.

## Errors

* `ValueError("Unsupported file type: .xyz")`: convert to CSV, Parquet, JSON or Excel.
* `FormulaError`: a formula or condition does not follow the [formula language](formula-language.md).
* A module that fails does not stop `analyze`: its error is in `rep["module_errors"]` and the rest of
  the report is complete.
