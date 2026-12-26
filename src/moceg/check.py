"""Test a formula somebody gives you ("total is subtotal plus tax") on every row of a file."""
from __future__ import annotations

import re

from .audit import check_rule
from .engine import Dataset, open_dataset
from .expr import FormulaError, compile_formula, from_spreadsheet

_ASSIGN = re.compile(r"^\s*(?:\[(?P<quoted>[^\]]+)\]|(?P<bare>[^=<>!\[\]]+?))\s*=(?!=)(?P<rest>.*)$", re.DOTALL)


def _column(name: str, columns: list[str]) -> str:
    name = name.strip()
    if name in columns:
        return name
    found = [c for c in columns if c.lower() == name.lower()]
    if not found:
        raise FormulaError(f"Unknown column {name!r}. Columns: {', '.join(columns)}")
    return found[0]


def split_formula(text: str, columns: list[str]) -> tuple[str, str]:
    """Split ``[Total] = [Subtotal] + [Tax]`` into the column it explains and the expression."""
    m = _ASSIGN.match(text)
    if not m:
        raise FormulaError("Write the rule as: column = formula, for example [total] = [subtotal] + [tax]")
    return _column(m["quoted"] or m["bare"], columns), m["rest"].strip()


def check_formula(source, formula: str, *, target: str | None = None, tolerance: float = 0.005,
                  max_exceptions: int = 200) -> dict:
    """Count the rows that follow a formula and list the ones that do not.

    ``source`` is a file path, a DataFrame or an open Dataset. Give the column to explain either in the
    formula (``"[H] = ([A] + [B]) / 389"``) or as ``target``. A row follows the formula when the two
    values differ by at most ``tolerance``. Rows where the target is empty are not counted. Formulas copied from a
    spreadsheet work too: ``"=(A2+B2)/389"`` reads columns by their letter.

    Returns ``target``, ``formula``, ``rows``, ``matching``, ``violations``, ``uncheckable`` (an input
    is empty), ``coverage_pct`` and ``exceptions``: a DataFrame with ``__row``, ``actual``, ``expected`` and ``delta``, largest first.
    """
    ds = source if isinstance(source, Dataset) else open_dataset(source)
    if target is None:
        target, expression = split_formula(formula, ds.columns)
    else:
        target, expression = _column(target, ds.columns), formula
    expression = from_spreadsheet(expression, ds.columns).strip().removeprefix("=").strip()
    sql, _ = compile_formula(expression, ds.columns)
    return {"target": target, "formula": expression, **check_rule(ds, target, sql, tolerance, max_exceptions)}
