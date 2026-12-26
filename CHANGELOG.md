# Changelog

Versions follow [semantic versioning](https://semver.org). The public interface is the names in
`moceg.__all__`, the functions pinned in `tests/test_public_api.py`, the command line and the fields in the
[report reference](docs/guide/report-reference.md). Before 1.0, a minor version may change it, and this file
says so.

## 0.3.0 (not released yet)

### Added
* `moceg check FILE "[total] = [subtotal] + [tax]"` and `moceg.check_formula`: test a formula you were given on
  every row, and write the rows that break it to a CSV file.
* `--json -` prints only JSON, so any language can use the engine. `--fail-on-exceptions` for pipelines.
* `moceg.summary`, `moceg.compile_formula` and `moceg.FormulaError` at the top level; type information for editors.
* Binaries for Macs with Apple silicon and for ARM Linux; Docker image for ARM; checksums for every download.
* Raw logs (`.log`, `.txt`, gzipped or not): application, web server and system logs become a table with time, level,
  source and message.
* Formulas copied from a spreadsheet, such as `=(A2+B2)/389`, and `SUM`, `AVERAGE`, `SUMIF`, `COUNTIF`, `IFERROR` and more.
* Formula discovery finds a rate on a sum or difference (`tax = 0.11 × (subtotal − discount)`), odd divisors
  (`(a + b) ÷ 389`), tax bands, and amounts that are one of two values.
* Licence texts of all included software in the binaries (`moceg licenses`).

### Changed
* Fewer meaningless formulas: a rate is only shown when it stands out from the rates next to it.
* Names found in text no longer include the words around them, so the same party is one party.
* `check_rule` counts rows with an empty input as `uncheckable`, not as violations.
* A file that cannot be read gives a one-line message and exit code 2 instead of a Python traceback.
* The Docker image moved from Debian 12 with Python 3.11 to Debian 13 with Python 3.13.

## 0.2.0

First version as a stand-alone engine: discovery, audit, text fingerprints, ledger, classes, flows, logs, time,
audit tests, the formula language, and the documentation.
