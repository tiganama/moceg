# Command line

The `moceg` command analyses one file and prints a plain-language summary, or tests a formula you were
given on every row. Both can write JSON.

## Install

| You have | Install | Command |
| --- | --- | --- |
| Python 3.10+ | `pip install moceg_analytics-<v>-py3-none-any.whl` from a release, or `pip install "git+https://github.com/tiganama/moceg.git"` | `moceg` |
| Windows, no Python | download `moceg-<v>-windows-x64.exe` from a release | `moceg-<v>-windows-x64.exe` |
| Mac with Apple silicon, no Python | download `moceg-<v>-macos-arm64`, then `chmod +x` it | `./moceg-<v>-macos-arm64` |
| Linux, no Python | download `moceg-<v>-linux-x86_64` (or `-linux-arm64`), then `chmod +x` it | `./moceg-<v>-linux-x86_64` |
| Docker | see [Docker image](docker.md) | `docker run … ghcr.io/tiganama/moceg-analytics` |

Add `[excel]` to the pip install (`pip install "moceg-analytics[excel]"`) to read `.xlsx` files;
the binaries and the Docker image include it.

## Usage

```text
moceg analyze PATH [--max-rows N] [--json REPORT.json] [--fail-on-exceptions]
moceg check PATH "COLUMN = FORMULA" [--tolerance T] [--csv ROWS.csv] [--json RESULT.json] [--fail-on-exceptions]
moceg licenses
moceg --version
moceg --help
```

| Option | Meaning |
| --- | --- |
| `PATH` | a `.csv`, `.tsv`, `.txt`, `.gz`, `.parquet`, `.json`, `.jsonl`, `.ndjson`, `.xlsx`, `.xlsm` or `.xls` file, or a raw `.log` file |
| `--max-rows N` | read only the first N rows (quick look at a huge file) |
| `--json FILE` | also write the full report, with every number behind the summary; `--json -` prints only the JSON, for use from other programs |
| `--fail-on-exceptions` | exit with 1 when rows break a formula or the running balance |
| `--tolerance T` | `check` only: the largest difference that still counts as equal (default 0.005) |
| `--csv FILE` | `check` only: write every row that breaks the formula |

| Environment variable | Meaning |
| --- | --- |
| `MOCEG_MEMORY_LIMIT` | DuckDB memory cap, for example `2GB` (default: half of the machine's RAM, at least 512 MB) |
| `MOCEG_TEMP_DIR` | where DuckDB spills when data exceeds the cap (default: the system temp folder, `moceg-spill`) |

Exit codes: 0 when the command ran, whatever it found; 1 when `--fail-on-exceptions` is given and rows
break a rule; 2 when the file or the formula cannot be read. For finer rules, see the
[CI recipe](python-sdk.md#fail-a-pipeline-when-the-data-breaks-its-own-rules).

## Example

Using the [example files](../examples/README.md):

```console
$ moceg analyze docs/examples/invoices.csv
invoices: 2,000 rows, 10 columns
Column roles: id: invoice_no; datetime: issued_at; account: customer; category: region; measure: qty, unit_price, subtotal, tax, discount, total
subtotal: 1 pattern
   100.00%  subtotal = qty × unit_price
tax: 2 patterns, 203 zero rows (pattern depends on region)
    60.00%  tax = 0.11 × subtotal  when region in (ID)
    29.85%  tax = 0.09 × subtotal  when region in (SG)
total: 1 pattern, 6 exception rows
    99.70%  total = subtotal + tax − discount
Classes of customer: 1 learned from 120 entities (behaviour only); 1 fit no class
   class 1: 120 entities, 2,000 rows: typical
Time (issued_at): 2026-07-01 00:00:00 to 2026-08-30 00:00:00, 0 missing days, 0 unusual days
Done in 0.37s
```

## Test a formula you were given

Write it as `column = formula`, in the [formula language](formula-language.md):

```console
$ moceg check docs/examples/invoices.csv "[total] = [subtotal] + [tax] - [discount]" --csv wrong.csv
total = [subtotal] + [tax] - [discount]
   1,994 of 2,000 rows follow it (99.7%), 6 do not
 __row  actual  expected  delta
  1273 1892.34    992.34  900.0
   651 1132.57   1032.57  100.0
  1082  369.15    279.15   90.0
   288 5928.21   5918.21   10.0
   325 8757.12   8747.12   10.0
  1132  924.49    914.49   10.0
```

## Reading the summary

| Line | Meaning | More |
| --- | --- | --- |
| `Loading: …` | something in the file could not be read exactly as written (values that do not fit their column, malformed lines) | [Profiling](../concepts/profiling.md) |
| `Column roles` | what each column was taken to be | [Profiling](../concepts/profiling.md#roles) |
| `<column>: N patterns, …` | a calculated column; each indented line is one pattern with its coverage and, if found, the column value that decides it | [Formula discovery](../concepts/formula-discovery.md) |
| `exception rows` | rows that follow no pattern | [Consistency audit](../concepts/consistency-audit.md) |
| `rows with empty inputs` | rows where an operand is empty, so no pattern can be checked | |
| `Text <column>` | templates learned from a free-text column and parties found | [Text fingerprints](../concepts/text-fingerprints.md) |
| `Ledger (…)` | totals in and out, running balance check, parties, pairing | [Ledger](../concepts/ledger.md) |
| `Classes of …` | kinds of entities learned, how many passes, entities that fit no class | [Classes](../concepts/classes-and-anomalies.md) |
| `Unusual amounts for their …` | rows far from the usual amount for their template or category | [Classes](../concepts/classes-and-anomalies.md#anomalies) |
| `Flows (…)` | transfers, accounts, pass-through, round trips, loops | [Money flows](../concepts/money-flows.md) |
| `Logs (…)` | events, sources, destinations, bursts, scans | [Network logs](../concepts/network-logs.md) |
| `Time (…)` | first and last day, missing days, unusual days | [Time](../concepts/time.md) |

## Getting the details: the JSON report

```console
$ moceg analyze docs/examples/invoices.csv --json invoices.json
$ python -c "import json; r=json.load(open('invoices.json')); f=next(f for f in r['formulas'] if f['target']=='total'); print([(e['__row'], round(e['delta'], 2)) for e in f['exception_sample']])"
[(1273, 900.0), (651, 100.0), (1082, 90.0), (288, 10.0), (325, 10.0), (1132, 10.0)]
```

With [jq](https://jqlang.github.io/jq/):

```console
$ jq '.formulas[] | {target, exceptions, rule: .patterns[0].rule}' invoices.json
$ jq '.ledger.balance | {rule, breaks, wrong_balance_rows, balance_jumps}' statement.json
$ jq -r '.classes[0].outliers[] | [.entity, .distance] | @tsv' transfers.json
```

Every field is described in the [report reference](report-reference.md).

## Audit tests and other functions

Benford, duplicates, sequence gaps, round amounts and timing are
Python functions; a one-liner runs them without writing a script:

```console
$ python -c "from moceg import open_dataset, caat; ds=open_dataset('docs/examples/invoices.csv'); print(caat.sequence_gaps(ds,'invoice_no')['gaps_top'])"
[{'gap_from': 50401, 'gap_to': 50402, 'missing': 2}, {'gap_from': 50903, 'gap_to': 50903, 'missing': 1}, {'gap_from': 51501, 'gap_to': 51501, 'missing': 1}]
```

See the [Python SDK](python-sdk.md) for everything else.
