# Moceg Analytics documentation

Moceg Analytics is the engine behind Moceg: a Python package (`moceg`), a command-line tool and a
Docker image that read a data file and tell you what is in it, which numbers are calculated from
which, which rows break those calculations, and which entities, amounts and events look unlike the
rest. It runs entirely on your machine, with no internet and no AI models, and every result can be
traced back to a count, a sum or a rule that you can check by hand.

These pages explain **how each analysis works** in plain English, the **math or statistics behind
it**, and **what you can build with the engine**, with worked examples you can run yourself.

## Start here

| If you want to | Read |
| --- | --- |
| Know what the engine can do for you and pick a way to use it | [What you can do with Moceg Analytics](guide/what-you-can-do.md) |
| Run it on a file from the command line | [Command line](guide/cli.md) |
| Use it from Python (notebooks, scripts, pipelines) | [Python SDK](guide/python-sdk.md) |
| Run it on a server or in CI without installing Python | [Docker image](guide/docker.md) |
| Follow a real public dataset from start to finish | [Kaggle walkthroughs](walkthroughs/README.md) |
| Understand a number in a report | [Report reference](guide/report-reference.md) |
| Write formulas and conditions | [Formula language](guide/formula-language.md) |

## How it works

Read [How Moceg works](concepts/how-moceg-works.md) first: it shows the whole pipeline on one page.
Then each analysis has its own page.

| Analysis | What it answers | Page |
| --- | --- | --- |
| Loading and profiling | What is each column: an amount, an ID, a party, a category, a date, an IP address? Are numbers hiding as text? | [Profiling](concepts/profiling.md) |
| Formula discovery | Which columns are calculated from others, and how many different ways? | [Formula discovery](concepts/formula-discovery.md) |
| Consistency audit | On every row, does the calculation hold? Which rows break it, and by how much? | [Consistency audit](concepts/consistency-audit.md) |
| Text fingerprints | What templates is a free-text column made of, and who are the parties named in it? | [Text fingerprints](concepts/text-fingerprints.md) |
| Ledger | Does the running balance add up? Which money came in and went straight out again? | [Ledger and running balance](concepts/ledger.md) |
| Self-learning classes | What kinds of customers, accounts or hosts exist, without being told? Which fit none? | [Classes and anomalies](concepts/classes-and-anomalies.md) |
| Money flows | Who pays whom? Pass-through accounts, round trips, loops, fan-in and fan-out | [Money flows](concepts/money-flows.md) |
| Network logs | Top talkers, bursts, port scans, rare ports, new destinations | [Network logs](concepts/network-logs.md) |
| Time | Missing days and unusual days | [Activity over time](concepts/time.md) |
| Audit tests | Benford's law, duplicates, sequence gaps, round amounts, weekend and after-hours activity | [Audit tests](concepts/audit-tests.md) |
| The statistics used | Median and MAD, robust z-scores, k-means, silhouette, chi-square | [Statistics primer](concepts/statistics-primer.md) |

## Example files

[`examples/`](examples/README.md) holds four small synthetic files with known answers (invoices, a
bank statement, transfers between accounts, a network log), and the script that makes them. Every
output quoted in these pages comes from running the engine on those files or on the Kaggle datasets
in the walkthroughs.

## Moceg Suite

Moceg Suite is the separate, commercial no-code workbench built on this engine for analysts,
auditors and investigators: cases, evidence flags, charts and PDF reports. Everything it shows is
computed by the engine described here.
