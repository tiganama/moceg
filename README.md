# Moceg Analytics

Moceg is an adaptive data analytics engine with self-discovery capabilities.

An overview on how it works : Moceg digests the data file and lays out the data for you: what each column is, which
columns are calculated from which, whether those calculations hold on every row, how many
different calculation patterns exist and when each one applies, and which rows break them.

One feature that we use often is the automatic data fingerprinting. Based on our experience, it particularly useful if you need to find pattern in the description column of a vast amount of data, for instance, when you analyse escrow account transactions. Moceg is able to perform automatic fingerprinting, reconciles ledgers and statements, learns classes of entities without labels, and analyses money flows between accounts and traffic in network logs.

Also important (especially for us) : Everything runs locally. No AI models, no internet, no GPU, and Moceg is built for modest machines:
8 GB of RAM, a 4-core i5 or lower, so it could run in lite-type of VPS.

This repository is the **engine**: the `moceg` Python package (published as
`moceg-analytics`), its SDK and its command-line tool. It has no GUI. The no-code workbench for
analysts and auditors, **[Moceg Suite](https://github.com/tiganama/moceg#moceg-suite-the-no-code-workbench)**, is a separate commercial
product built on this package's public API: [see what it does](https://github.com/tiganama/moceg#moceg-suite-the-no-code-workbench), or email
[contact@tiganama.com](mailto:contact@tiganama.com?subject=Moceg%20Suite%20deployment) to have it installed for your team.

## Documentation

The [documentation](https://github.com/tiganama/moceg/blob/main/docs/README.md) explains how each analysis works in plain language, with the
math behind it and examples you can run:

* **Concepts**: [how Moceg works](https://github.com/tiganama/moceg/blob/main/docs/concepts/how-moceg-works.md), [profiling](https://github.com/tiganama/moceg/blob/main/docs/concepts/profiling.md), [formula discovery](https://github.com/tiganama/moceg/blob/main/docs/concepts/formula-discovery.md), [consistency audit](https://github.com/tiganama/moceg/blob/main/docs/concepts/consistency-audit.md), [text fingerprints](https://github.com/tiganama/moceg/blob/main/docs/concepts/text-fingerprints.md), [ledger](https://github.com/tiganama/moceg/blob/main/docs/concepts/ledger.md), [classes and anomalies](https://github.com/tiganama/moceg/blob/main/docs/concepts/classes-and-anomalies.md), [money flows](https://github.com/tiganama/moceg/blob/main/docs/concepts/money-flows.md), [network logs](https://github.com/tiganama/moceg/blob/main/docs/concepts/network-logs.md), [time](https://github.com/tiganama/moceg/blob/main/docs/concepts/time.md), [audit tests](https://github.com/tiganama/moceg/blob/main/docs/concepts/audit-tests.md), [statistics primer](https://github.com/tiganama/moceg/blob/main/docs/concepts/statistics-primer.md)
* **Guides**: [what you can do with it](https://github.com/tiganama/moceg/blob/main/docs/guide/what-you-can-do.md), [command line](https://github.com/tiganama/moceg/blob/main/docs/guide/cli.md), [Python SDK](https://github.com/tiganama/moceg/blob/main/docs/guide/python-sdk.md), [Docker](https://github.com/tiganama/moceg/blob/main/docs/guide/docker.md), [formula language](https://github.com/tiganama/moceg/blob/main/docs/guide/formula-language.md), [report reference](https://github.com/tiganama/moceg/blob/main/docs/guide/report-reference.md)
* **Try it**: [example files](https://github.com/tiganama/moceg/blob/main/docs/examples/README.md) with planted answers, and [walkthroughs on public Kaggle datasets](https://github.com/tiganama/moceg/blob/main/docs/walkthroughs/README.md)

## What the engine does

| Module | Runs when | Finds |
| --- | --- | --- |
| Profiler | always | type, role (measure, id, account, category, flag, datetime, ip, port, text), nulls, distinct values, decimal precision, outliers; cleans `$1,234.50`, `15%` and `(12.00)` text into numbers |
| Formula discovery | 2+ numeric columns | `a ± b`, `a × b`, `a ÷ b` (also ×100 / ÷100), signed sums of three, rates `k × a`, fitted rules with clean coefficients like `0.8 × gross + bonus − fee − 25` |
| Multiple patterns | a column follows more than one formula | each pattern, its share of rows, and the column that decides which pattern applies (`tax = 0.11 × subtotal when region in (ID)`) |
| Auditor | for every pattern, on the full table | rows explained, rows that break every pattern (with expected value and delta), rows that cannot be checked |
| Text fingerprints | a free-text column with structure | the templates the text is made of (`TRSF E-BANKING CR \| {n:10} {text} \| REF{code}`), learned from the data with no keyword lists; fixed prefixes inside variables (`VA PAYMENT 8808{n:8}`); the recurring values in each slot; the counterparty slot of each template, pulled out on every row |
| Ledger | one account's statement: debit and credit columns, an amount with CR/DB, or a signed amount | totals in and out per text template; how many transfers from and to each party found in the text; the running balance rule and every row that breaks it (mistyped balance vs missing movement), per account when a file holds several; each outflow paired with the latest earlier inflow of the same amount, holding times, in-via → out-via routes, money returned to its source, unmatched inflows, peak funds held |
| Self-learning classes | any table with recurring entities: parties in text, accounts, IPs, customers, merchants | a behaviour fingerprint per entity built in SQL; classes learned without labels (k chosen by silhouette); small tight groups found among the misfits; then re-learned with who each entity deals with, pass after pass, until stable. Every class is explained by the traits that set it apart and named from them. Entities that fit no class, and rows whose amount is unusual for their template or category, are the anomalies |
| Flows | a sender and a receiver column | per-account fingerprint, pass-through accounts (balanced, and rapid within 48 h), round trips and loops of three with matched amounts, fan-in / fan-out outliers |
| Logs | source and destination addresses | top talkers and pairs, rare ports, per-source hourly baselines, bursts, port and host scans, new destinations |
| Time | a date or timestamp | span, missing days, unusual days, weekday profile |
| Audit tests (`moceg.caat`) | on request | Benford's law (first and first-two digits, Nigrini MAD conformity), duplicates on chosen columns, sequence gaps and reused numbers, round amounts, weekend and after-hours activity |
| Formula language | the no-code column builder | `IF([Region] = "ID", [Subtotal] * 11%, 0)` compiled to safe SQL; users never run code. Text: `CONTAINS`, `STARTSWITH`, `MATCHES`, `EXTRACT`, `LEFT`, `MID`, `REPLACE`. Row order: `PREV`, `NEXT`, `RUNNING_SUM` for carry-forward pools |

Discovery is a bounded, deterministic search: a fixed sample, exact tolerances from each
column's decimal places, a shuffle test that rejects coincidences, and a greedy cover that
peels off one pattern at a time. The same rule is then checked on every row in DuckDB.

## Install

Pick whichever fits. They all give you the same `moceg` command.

| You have | Install | Run |
| --- | --- | --- |
| Python 3.10+ | `pip install moceg-analytics` | `moceg analyze file.csv` |
| Windows, no Python | download `moceg-<v>-windows-x64.exe` from the [latest release](https://github.com/tiganama/moceg/releases/latest) | `moceg-<v>-windows-x64.exe analyze file.csv` |
| Mac with Apple silicon, no Python | download `moceg-<v>-macos-arm64`, then `chmod +x` it | `./moceg-<v>-macos-arm64 analyze file.csv` |
| Linux, no Python | download `moceg-<v>-linux-x86_64` or `-linux-arm64`, then `chmod +x` it | `./moceg-<v>-linux-x86_64 analyze file.csv` |
| Docker | `docker pull ghcr.io/tiganama/moceg:latest` | `docker run --rm --network=none -v "$PWD":/data ghcr.io/tiganama/moceg analyze /data/file.csv` |

`uvx moceg-analytics analyze file.csv` runs it without installing. From source:

```bash
pip install "git+https://github.com/tiganama/moceg.git"      # or a tag: ...git@v0.3.0
```

Optional extras: `moceg-analytics[excel]` reads `.xlsx` files.

## Use it

```bash
moceg analyze path/to/file.csv                     # summary on screen
moceg analyze path/to/file.csv --json report.json  # full report as JSON
moceg check path/to/file.csv "[H] = ([A] + [B]) / 389"   # how many rows follow a formula you were given?
moceg --version
```

From any other language, run `moceg analyze file.csv --json -` and read the JSON it prints.

Python API:

```python
from moceg import analyze, check_formula, summary
print(summary(analyze("invoices.csv")))
r = check_formula("invoices.csv", "[total] = [subtotal] + [tax] - [discount]")
print(r["matching"], r["violations"])
```

Memory is capped at half of the machine's RAM by default (`MOCEG_MEMORY_LIMIT=2GB` to change);
larger data spills to disk (`MOCEG_TEMP_DIR`) instead of crashing.

## Moceg Suite: An easy-to-use GUI for Moceg Engine

Moceg Suite puts this engine behind a screen that works like a spreadsheet, for auditors, forensic
investigators and business analysts who don't want to write code. Open a client's file, see the
formulas behind it, find the rows that break them and write the report, all in one place. It runs
fully offline, so the data stays on your own machines.

Moceg Suite is a commercial product and its code is not in this repository.
**[Ask us about a deployment](https://github.com/tiganama/moceg#get-moceg-suite)**. The screenshots show version 0.4.0 with made-up sample data.

**Test a formula the client gave you.** Type `=(A+B)/389` and see at once how many rows follow it, how
many do not, and what the value should have been. Moceg also shows the formula it found by itself.

![Moceg Suite's sheet: a client's formula tested on 4,000 payouts, 177 of which do not follow it](https://raw.githubusercontent.com/tiganama/moceg/main/docs/img/suite/sheet-formula.png)

**See the patterns in free text.** 12,013 bank descriptions come down to 46 patterns. Click one for
its rows, or turn patterns and names into columns you can filter and total.

![Moceg Suite's sheet: an escrow account's descriptions grouped into 46 text patterns](https://raw.githubusercontent.com/tiganama/moceg/main/docs/img/suite/sheet-text.png)

**Summarise with a pivot table.** Click any figure to see the rows behind it.

![Moceg Suite's pivot table: gross pay by department and grade](https://raw.githubusercontent.com/tiganama/moceg/main/docs/img/suite/pivot.png)

**Write the report where you work.** Add tables from the sheet and the pivot table, write your
conclusions and download a PDF that carries the source file's SHA-256.

![Moceg Suite's report: written conclusions above a table of the rows that break the formula](https://raw.githubusercontent.com/tiganama/moceg/main/docs/img/suite/report.png)

### What it can do

| | |
| --- | --- |
| **Open** | CSV, Excel, Parquet, JSON and raw log files. Tried with 20 million rows |
| **Calculate** | add columns with Excel-like formulas (`SUMIF`, `IF`, `ROUND`, running totals), and match a second file the way `VLOOKUP` does |
| **Find problems** | a ranked list of findings, each linked to its evidence, and cells that break a formula shown in red |
| **Audit tests** | Benford's law, duplicates, sequence gaps, round amounts, weekend and after-hours activity |
| **Follow the money** | running balances and their breaks, who paid in and who was paid out, pass-through accounts, round trips |
| **Chart** | bar, line, area, donut, treemap, histogram, scatter, box plot and heatmap; click a mark for its rows |
| **Keep the evidence** | the file's SHA-256 taken on import, the original never changed, rows flagged with notes, and a log of who did what and when |
| **Hand over** | a PDF report, plus CSV and JSON exports |

### Get Moceg Suite

We offer Moceg Suite as a **managed deployment**, arranged directly with our team:

1. **Email [contact@tiganama.com](mailto:contact@tiganama.com?subject=Moceg%20Suite%20deployment)** and tell us
   what kind of files you work with, how many people will use it, and whether you want it on Windows or
   Linux computers or on your own server.
2. **We agree the scope and price by email**, and send the invoice the same way. There is no online checkout or
   account to create.
3. **Our team installs it on site**, on your own machines.

Please don't attach client or personal data to your email.

## Develop

```bash
pip install -e ".[excel,dev]"
python -m pytest -q
python -m build                                  # wheel and sdist into dist/
pip install ".[excel,binary]" && pyinstaller packaging/moceg.spec --noconfirm   # dist/moceg(.exe)
docker build -t moceg-analytics .
```

| Workflow | When | What |
| --- | --- | --- |
| `tests.yml` | every push and pull request | tests on Linux (Python 3.10, 3.13) and Windows |
| `build.yml` | changes to the package | builds the wheel, the Docker images and the CLI binaries, and runs each (run it by hand to include macOS) |
| `release.yml` | Actions → Release → Run workflow (give a version) | runs the tests, then makes a GitHub Release with wheel, sdist, binaries, Docker image files and checksums; pushes `ghcr.io/tiganama/moceg` |
| `pypi.yml` | manual only, never automatic | uploads an existing release's wheel and sdist to TestPyPI or PyPI (trusted publishing) |
| `benchmark.yml` | by hand | Kaggle benchmark on a 2-CPU, 4 GB, offline container |

## Benchmark

`.github/workflows/benchmark.yml` downloads the Kaggle datasets in
`benchmarks/datasets.json` (using the `KAGGLE_USERNAME` and `KAGGLE_API_TOKEN` repository
secrets), then runs everything inside a container limited to **2 CPUs, 4 GB RAM and no
network**. Results are committed to `benchmarks/results/<date>/` (only the newest run is kept) and summarised in
`benchmarks/results/LATEST.md`.

For each dataset it records what Moceg finds in the real data, and runs a planted test: known
formulas, a category-dependent rate, a two-pattern column and 1% injected errors are added to
the real table, then Moceg is compared with z-score and Isolation Forest outlier detection,
gplearn symbolic regression, and ydata-profiling for speed and memory.

Run it by hand from the Actions tab ("Benchmark", "Run workflow"), or locally:

```bash
python benchmarks/bench.py --quick              # synthetic suite, no download
python benchmarks/download.py --out data        # needs Kaggle credentials
python benchmarks/bench.py --data data
```

## Contributing

See [CONTRIBUTING.md](https://github.com/tiganama/moceg/blob/main/CONTRIBUTING.md). Please report security problems privately, as
described in [SECURITY.md](https://github.com/tiganama/moceg/blob/main/SECURITY.md).

## License

[MIT](https://github.com/tiganama/moceg/blob/main/LICENSE). The licence covers the code, not the Moceg name: please give a product built on it a name
of its own.
