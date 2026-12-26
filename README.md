# Moceg Analytics

Moceg digests a data file and tells you what it is about: what each column is, which
columns are calculated from which, whether those calculations hold on every row, how many
different calculation patterns exist and when each one applies, and which rows break them.
It also fingerprints free text (bank descriptions, log messages), reconciles ledgers and
statements, learns classes of entities without labels, and analyses money flows between
accounts and traffic in network logs.

Everything runs locally. No AI models, no internet, no GPU. It is built for modest machines:
8 GB of RAM, a 4-core i5 or lower, and small VPSes.

This repository is the **engine**: the `moceg` Python package (published as
`moceg-analytics`), its SDK and its command-line tool. It has no GUI. The no-code workbench for
analysts and auditors, **Moceg Suite**, is a separate commercial product built on this
package's public API.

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
| Python 3.10+ | `pip install moceg_analytics-<v>-py3-none-any.whl` (from the [latest release](https://github.com/tiganama/moceg/releases/latest)) | `moceg analyze file.csv` |
| Windows, no Python | download `moceg-<v>-windows-x64.exe` from the release | `moceg-<v>-windows-x64.exe analyze file.csv` |
| Mac with Apple silicon, no Python | download `moceg-<v>-macos-arm64`, then `chmod +x` it | `./moceg-<v>-macos-arm64 analyze file.csv` |
| Linux, no Python | download `moceg-<v>-linux-x86_64` or `-linux-arm64`, then `chmod +x` it | `./moceg-<v>-linux-x86_64 analyze file.csv` |
| Docker | `docker pull ghcr.io/tiganama/moceg-analytics:latest` | `docker run --rm --network=none -v "$PWD":/data ghcr.io/tiganama/moceg-analytics analyze /data/file.csv` |

From source, without a release:

```bash
pip install "git+https://github.com/tiganama/moceg.git"      # or a tag: ...git@v0.3.0
```

Once the package is on PyPI (not published yet) this becomes `pip install moceg-analytics`, or
`uvx moceg-analytics analyze file.csv` to run it without installing.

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
| `release.yml` | Actions → Release → Run workflow (give a version) | runs the tests, then makes a GitHub Release with wheel, sdist, binaries, Docker image files and checksums; pushes `ghcr.io/tiganama/moceg-analytics` |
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
