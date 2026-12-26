"""Headless entry point: `moceg analyze <file>` and `moceg check <file> <formula>`. No GUI."""
from __future__ import annotations

import argparse
import json
import os
import sys
from importlib import resources

import duckdb

from . import __version__
from .analyze import _clean, analyze, summary
from .check import check_formula

EXIT_OK, EXIT_FINDINGS, EXIT_ERROR = 0, 1, 2


def _write_json(data, target: str) -> None:
    if target == "-":
        json.dump(data, sys.stdout, indent=1, default=str)
        print()
        return
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, default=str)


def _analyze(args) -> int:
    rep = analyze(args.path, max_rows=args.max_rows)
    if args.json != "-":
        print(summary(rep))
    if args.json:
        _write_json(rep, args.json)
    broken = any(f["exceptions"] for f in rep["formulas"])
    broken = broken or bool(((rep.get("ledger") or {}).get("balance") or {}).get("breaks"))
    return EXIT_FINDINGS if args.fail_on_exceptions and broken else EXIT_OK


def _check(args) -> int:
    everything = 2**62  # the CSV holds every exception, not only the largest ones
    res = check_formula(args.path, args.formula, tolerance=args.tolerance,
                        max_exceptions=everything if args.csv else 200)
    ex = res["exceptions"]
    if args.csv:
        ex.to_csv(args.csv, index=False)
    if args.json != "-":
        print(f"{res['target']} = {res['formula']}")
        print(f"   {res['matching']:,} of {res['rows']:,} rows follow it ({res['coverage_pct']}%), "
              f"{res['violations']:,} do not"
              + (f", {res['uncheckable']:,} cannot be checked because an input is empty" if res["uncheckable"] else ""))
        if len(ex):
            print(ex.head(10).to_string(index=False))
    if args.json:
        _write_json(_clean({**res, "exceptions": ex.head(200)}), args.json)
    return EXIT_FINDINGS if args.fail_on_exceptions and res["violations"] else EXIT_OK


def _licenses(_args) -> int:
    print(resources.files("moceg").joinpath("LICENSES.txt").read_text(encoding="utf-8")
          if resources.files("moceg").joinpath("LICENSES.txt").is_file()
          else "Moceg Analytics is open source; see the LICENSE file. Its dependencies are installed as separate "
               "packages, each with its own licence.")
    return EXIT_OK


def main(argv=None) -> int:
    # Reports use symbols such as × and −; keep them readable when output is piped on Windows.
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(prog="moceg", description="Digest a data file locally: profile, formulas, audit.",
                                 epilog="Exit codes: 0 done, 1 exceptions found (with --fail-on-exceptions), 2 error.")
    ap.add_argument("--version", action="version", version=f"moceg-analytics {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--json", metavar="FILE", help="write the result as JSON to this file; - prints only the JSON")
    out.add_argument("--fail-on-exceptions", action="store_true", help="exit with 1 when rows break a rule")

    a = sub.add_parser("analyze", parents=[out], help="analyze a CSV, Parquet, JSON or Excel file")
    a.add_argument("path")
    a.add_argument("--max-rows", type=int)
    a.set_defaults(run=_analyze)

    c = sub.add_parser("check", parents=[out], help="test a formula you were given on every row",
                       epilog='example: moceg check invoices.csv "[total] = [subtotal] + [tax] - [discount]"')
    c.add_argument("path")
    c.add_argument("formula", help='column = formula, for example "[H] = ([A] + [B]) / 389"')
    c.add_argument("--tolerance", type=float, default=0.005, help="largest difference that still counts as equal")
    c.add_argument("--csv", metavar="FILE", help="write every row that breaks the formula to this file")
    c.set_defaults(run=_check)

    lic = sub.add_parser("licenses", help="show the licences of the software in this program")
    lic.set_defaults(run=_licenses)

    args = ap.parse_args(argv)
    try:
        if getattr(args, "path", None) and not os.path.isfile(args.path):
            raise FileNotFoundError(f"no such file: {args.path}")
        return args.run(args)
    except (OSError, ValueError, ImportError, duckdb.Error) as e:
        print(f"moceg: {str(e).splitlines()[0] if str(e) else type(e).__name__}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
