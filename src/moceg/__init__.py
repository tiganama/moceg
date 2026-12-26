"""Moceg: local, deterministic data analytics engine.

Everything here runs on the local machine. No network calls, no AI models.

The names in ``__all__`` are the public interface. They follow semantic versioning: see CHANGELOG.md.
"""
from .engine import Dataset, connect, open_dataset, restore_dataset
from .analyze import analyze, summary
from .check import check_formula
from .expr import FormulaError, compile_formula

__all__ = ["Dataset", "FormulaError", "analyze", "check_formula", "compile_formula", "connect", "open_dataset",
           "restore_dataset", "summary"]
__version__ = "0.3.0"
