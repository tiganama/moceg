# How Moceg works

One call, `analyze("file.csv")`, runs the whole pipeline. This page shows what happens, in order,
and the few design rules that every step follows.

```text
file ──► load into DuckDB ──► clean text columns ──► profile every column ──► column roles
                                                                                 │
          ┌────────────────────────────┬───────────────────────────┬────────────┴─────────────┐
          ▼                            ▼                           ▼                          ▼
   formula discovery           text fingerprints              ledger, flows, logs        time profile
   (on a fixed sample)         (learned from the values)      (when the roles exist)
          │                            │                           │
          ▼                            └─────────────┬─────────────┘
   consistency audit                                 ▼
   (every row, in SQL)                 self-learning classes of entities
                                       + unusual amounts per kind of row
          └───────────────────────────────┬──────────────────────────────┘
                                           ▼
                                   one JSON report
```

## The steps

1. **Load.** The file (CSV, TSV, Parquet, JSON, Excel, or a pandas DataFrame) is loaded into
   DuckDB, an embedded columnar database. DuckDB keeps the table compressed, uses all CPU cores,
   and spills to disk instead of crashing when the data is bigger than the memory cap. Each row
   keeps its position in the file as `__row` (0-based), so every finding points back to the source.
2. **Clean.** Text columns that are really numbers (`$1,234.50`, `(12.00)`, `15%`, `1.234,56`) or
   dates (`31/12/2026`) are converted, by SQL, without touching the file. See [Profiling](profiling.md).
3. **Profile and give each column a role**: measure, id, account, category, flag, datetime, ip,
   port, text or constant. Roles decide which analyses run.
4. **Discover formulas** between the measure columns, on a fixed random sample of 20,000 rows.
   See [Formula discovery](formula-discovery.md).
5. **Audit** each discovered formula on every row of the full table in SQL, and keep the rows that
   break it. See [Consistency audit](consistency-audit.md).
6. **Run the structural modules** whose roles were found: [text fingerprints](text-fingerprints.md)
   for free text, [ledger](ledger.md) for a statement with debit/credit or a signed amount,
   [money flows](money-flows.md) for a sender and a receiver, [network logs](network-logs.md) for
   source and destination addresses, and [time](time.md) for a date column.
7. **Learn classes** of the entities the table is about (parties in the text, accounts, hosts,
   customers), refine them with who each entity deals with, and list the entities and rows that fit
   no class. See [Classes and anomalies](classes-and-anomalies.md).
8. **Report.** Everything goes into one JSON-safe dictionary. See the
   [report reference](../guide/report-reference.md).

[Audit tests](audit-tests.md) (Benford, duplicates, gaps, round amounts, timing) are not part of
`analyze()`: you run them on the columns you choose, and `moceg.caat.suggest(report)` proposes
which.

## Design rules

**Deterministic.** The same file gives the same report every time. Samples use fixed seeds
(`REPEATABLE (42)` in DuckDB, `seed=7` in NumPy), clustering starts from fixed seeds, and ties are
broken by name. An auditor can rerun an analysis months later and get identical numbers.

**Sample to search, full table to confirm.** Searching for formulas is combinatorial, so it runs on
a small sample (3,000 rows for the search, 20,000 for counting). But nothing is reported from the
sample alone: every rule is re-checked on every row in SQL, and the counts you see (rows
explained, exceptions) are exact.

**Explainable.** Every finding is a count, a sum, a rule or a distance with the traits that make it
large. There are no black-box scores: a class comes with the traits that set it apart, an anomaly
with the three traits that are furthest from its class, a broken row with its expected value and
the difference.

**Robust statistics.** Where the engine needs "typical" and "unusual", it uses the median and the
median absolute deviation (MAD) instead of the mean and standard deviation, so a few extreme values
cannot hide themselves by inflating the average. See the [statistics primer](statistics-primer.md).

**Bounded memory.** DuckDB's memory cap defaults to half the machine's RAM (at least 512 MB);
set `MOCEG_MEMORY_LIMIT=2GB` to change it and `MOCEG_TEMP_DIR` to choose where it spills. Only
samples (a few thousand rows) and one row per entity ever reach Python. The benchmark runs 5 million
invoice rows in under 4 seconds and under 2 GB on a 2-CPU, 4 GB container.

**Offline.** The engine never opens a network connection. DuckDB's automatic extension download is
switched off, and the Docker image is run with `--network=none` in all examples.

**One module failing does not lose the report.** If, say, the flows module hits something
unexpected, its error is recorded under `module_errors` and the rest of the report is still
produced.

## What runs on which data

| Your table has | Modules that run |
| --- | --- |
| Two or more numeric columns | formulas and the consistency audit |
| A free-text column with structure (average length ≥ 10, separators) | text fingerprints |
| Debit and credit columns, an amount with CR/DB, or a signed amount | ledger (with the text fingerprints, if any, for parties) |
| A sender and a receiver column that share values | money flows |
| Two IP or host columns | network logs |
| A date or timestamp | time |
| Recurring entities (any of the above, or a customer, merchant, card or user column) | classes and unusual rows |

For example, the [example invoices](../examples/README.md) run formulas, classes and time; the
example bank statement runs text, ledger, classes and time; the network log runs logs, classes and
time.
