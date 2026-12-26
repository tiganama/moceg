"""The names other programs build on. Moceg Suite uses the module-level ones: do not remove or reorder arguments."""
import importlib
import inspect

import pytest

import moceg

PUBLIC = {
    "moceg.analyze": {"analyze": ["source", "name", "max_rows", "sample_rows", "config", "dataset"],
                      "summary": ["report"]},
    "moceg.engine": {"open_dataset": ["source", "name", "max_rows", "memory_limit", "con"],
                     "restore_dataset": ["con", "state"], "connect": ["memory_limit", "threads", "database"],
                     "qi": ["name"], "default_memory_limit": []},
    "moceg.expr": {"compile_formula": ["formula", "columns"], "from_spreadsheet": ["formula", "columns"],
                   "looks_across_rows": ["sql"], "column_letter": ["i"]},
    "moceg.audit": {"rule_match_sql": ["target", "expected", "tolerance", "numeric"],
                    "check_rule": ["ds", "target", "sql_expr", "tolerance", "max_exceptions"]},
    "moceg.caat": {"benford": ["ds", "column", "min_value"], "duplicates": ["ds", "columns", "top"],
                   "sequence_gaps": ["ds", "column", "top"], "round_numbers": ["ds", "column"],
                   "timing": ["ds", "column", "day_start", "day_end"], "suggest": ["report"]},
}


@pytest.mark.parametrize("module,name,params", [(m, n, p) for m, fns in PUBLIC.items() for n, p in fns.items()])
def test_signatures_only_grow(module, name, params):
    fn = getattr(importlib.import_module(module), name)
    sig = inspect.signature(fn).parameters
    assert list(sig)[:len(params)] == params
    assert all(p.default is not p.empty for p in list(sig.values())[len(params):]), "new arguments need a default"


def test_top_level_names():
    assert all(hasattr(moceg, n) for n in moceg.__all__)
    assert {"Dataset", "analyze", "connect", "open_dataset", "restore_dataset"} <= set(moceg.__all__)
    from moceg.engine import ROW
    from moceg.expr import FUNCS
    assert ROW == "__row" and "IF" in FUNCS
