# What you can do with Moceg Analytics

Moceg Analytics is the engine only: no screens, no cases, no PDF. That makes it the right tool when
you want results **inside your own workflow**: a notebook, a nightly job, a data pipeline, a CI
check, an internal web app, or a quick look at a file from the terminal. This page lists what people
use it for and how, with links to the recipes.

## Three ways to run it

| Way | Best for | Guide |
| --- | --- | --- |
| `moceg analyze file.csv` | a quick look at a file; scripted batch runs; JSON for another tool | [Command line](cli.md) |
| `import moceg` | notebooks, custom checks, pipelines, building your own app | [Python SDK](python-sdk.md) |
| `docker run ghcr.io/tiganama/moceg-analytics` | servers, CI runners and locked-down machines with no Python; guaranteed no network | [Docker image](docker.md) |

All three run the same engine and produce the same report. Standalone binaries
(`moceg-<v>-windows-x64.exe`, `moceg-<v>-linux-x86_64`, `moceg-<v>-macos-arm64`) behave exactly like the command line, with
nothing to install.

## Use cases

### 1. Understand a file you have never seen

Run `moceg analyze file.csv`. In seconds you get every column's role, the formulas that tie the
numbers together, the templates in the text, and which modules found structure. It is the fastest
way to learn what an export from an unfamiliar system contains before you write a single query.
[CLI](cli.md) · [Profiling](../concepts/profiling.md)

### 2. Check that calculated columns are right on every row

Invoices, payroll, tax schedules, loan schedules, price lists: Moceg discovers `total = subtotal +
tax − discount`, `tax = 11% × subtotal when region = ID`, and lists every row that breaks them with
its expected value. Or test a rule you already know with `moceg check` or `check_formula`.
[Formula discovery](../concepts/formula-discovery.md) ·
[Recipe: every exception to CSV](python-sdk.md#get-every-exception-row) ·
[Recipe: test your own rule](python-sdk.md#test-a-rule-you-already-know)

### 3. Reconcile a bank statement or a ledger

The ledger module checks the running balance on every row, tells a mistyped balance from a missing
transaction, totals money in and out by kind of transaction and by party (pulled out of the
description), and pairs money that came in and left again as the same amount.
[Ledger](../concepts/ledger.md) · [Kaggle walkthrough: bank transactions](../walkthroughs/README.md)

### 4. Run standard audit tests

Benford's law, duplicate payments, gaps and reused numbers in invoice or cheque sequences, round
amounts, weekend and after-hours postings. One function each, exact SQL counts, and a SQL condition
for the rows behind every result.
[Audit tests](../concepts/audit-tests.md) · [Recipe](python-sdk.md#run-the-audit-tests)

### 5. Investigate money flows

Transfer files become a graph: pass-through accounts (balanced, and rapid within 48 hours), round
trips, loops of three, and accounts with unusually many counterparties. Self-learning classes then
separate feeders, collectors and cash-out accounts by who they deal with.
[Money flows](../concepts/money-flows.md) · [Classes](../concepts/classes-and-anomalies.md) ·
[Kaggle walkthrough: PaySim](../walkthroughs/README.md)

### 6. Triage network and access logs

Top talkers, rare ports, per-source hourly baselines, bursts, port and host scans, and new
destinations late in the period.
[Network logs](../concepts/network-logs.md)

### 7. Find unusual entities and rows without labels

Customers, merchants, cards, users, parties in text: Moceg learns the kinds that exist, names them
from their traits, and lists the entities that fit no kind and the rows whose amount is unusual for
their kind. No training data needed.
[Classes and anomalies](../concepts/classes-and-anomalies.md)

### 8. Put a data-quality gate in a pipeline

Run the engine on each new extract and fail the job when a formula that always held starts
breaking, when the running balance breaks, or when rows were lost while loading.
[Recipe: CI gate](python-sdk.md#fail-a-pipeline-when-the-data-breaks-its-own-rules) ·
[Docker in CI](docker.md#in-ci)

### 9. Analyse a folder of files in one go

A short loop writes one JSON report and one summary line per file.
[Recipe: batch](python-sdk.md#analyse-a-folder-of-files)

### 10. Build your own app on top

The engine's public API (open a dataset, analyze, query rows, add calculated columns, check rules,
run tests, save and reopen a dataset from a DuckDB file) is what Moceg Suite itself is built on. You
can build a small internal tool the same way, under the MIT licence, with a name of its own.
[Python SDK](python-sdk.md) · [Formula language](formula-language.md) ·
[Report reference](report-reference.md)

## What it does not do

* It does not connect to databases or APIs: export to CSV, Parquet, JSON or Excel first (or pass a
  pandas DataFrame you loaded yourself).
* It does not decide what is fraud. It finds rows, entities and shapes that break the data's own
  rules or stand out from their peers, with the reason; a person decides what they mean.
* It does not send anything anywhere. There is no telemetry, no update check, no model download.

## System needs

Python 3.10 or later (or the binary or Docker image), any 64-bit CPU, no GPU. 8 GB of RAM handles
millions of rows; DuckDB spills to disk beyond its memory cap. The benchmark container has 2 CPUs and
4 GB.
