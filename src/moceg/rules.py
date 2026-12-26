"""Rule objects shared by discovery and the auditor.

A rule says: target ~= expression(operands), within a tolerance that comes from
the columns' decimal precision. Every rule can be evaluated in NumPy (on a sample)
and rendered to DuckDB SQL (on the full table) from the same definition.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .engine import qi

REL_EPS = 1e-7


def unit_tol(decimals: int | None, is_target: bool) -> float:
    """Allowed error from rounding. Targets may be rounded, floored or ceiled (just under
    one unit). Operands stored with decimals may themselves be rounded (half a unit);
    whole numbers are treated as exact; free floats rely on the relative epsilon."""
    if decimals is None:
        return 0.0
    if is_target:
        return 0.999 * 10.0 ** (-decimals)
    return 0.0 if decimals == 0 else 0.5 * 10.0 ** (-decimals)


def fmt_num(k: float) -> str:
    if float(k).is_integer():
        return str(int(k))
    return f"{k:.10g}"


def as_divisor(k: float) -> int | None:
    """389 for 0.0025706941 (1 ÷ 389): a rate nobody would write as a decimal, but simple as a division."""
    if not k or round(k, 4) == k:
        return None
    n = round(1 / abs(k))
    return n if 2 <= n <= 100_000 and abs(n * abs(k) - 1) < 1e-9 else None


def rate_digits(k: float) -> int:
    """Significant digits needed to write a rate: 1 for 0.2, 2 for 0.11, 4 for 0.08257. A plain divisor counts as 2."""
    if as_divisor(k):
        return 2
    return len(f"{abs(k):.9e}".split("e")[0].replace(".", "").rstrip("0")) or 1


@dataclass
class Rule:
    kind: str                     # linear | product | quotient
    target: str
    terms: list = field(default_factory=list)   # linear: [(coef, col)], product/quotient: [a, b]
    intercept: float = 0.0
    scale: float = 1.0            # product/quotient: y = scale * (a*b | a/b)
    # filled by discovery / auditor
    matches: int = 0
    support: float = 0.0
    full_matches: int | None = None
    full_rows: int | None = None
    condition: str | None = None  # explanation of when this pattern applies

    # ---- identity -------------------------------------------------------
    @property
    def operands(self) -> list[str]:
        return [c for _, c in self.terms] if self.kind == "linear" else list(self.terms)

    @property
    def columns(self) -> list[str]:
        return [self.target] + self.operands

    @property
    def complexity(self) -> float:
        if self.kind == "linear":
            c = len(self.terms)
            rates = [self.common_rate()[0]] if self.common_rate() else [k for k, _ in self.terms if abs(k) != 1]
            # 0.11 × x is a simpler story than 0.0991 × x
            c += sum(1.2 + 0.4 * max(0, rate_digits(k) - 2) for k in rates)
            c += 0.5 if self.intercept else 0
            c += sum(0.1 for k, _ in self.terms if k < 0)
            return c
        return 2.2 + (0.3 if self.scale != 1 else 0) + (0.2 if self.kind == "quotient" else 0)

    def key(self) -> tuple:
        """Same equation, whatever column is on the left: same key."""
        if self.kind == "linear":
            vec = {self.target: -1.0}
            for k, c in self.terms:
                vec[c] = vec.get(c, 0.0) + k
            first = min(vec)
            norm = vec[first]
            return ("lin",) + tuple(sorted((c, round(v / norm, 6)) for c, v in vec.items() if abs(v) > 1e-12)) + (
                round(-self.intercept / norm, 6),)
        a, b = self.terms
        exp = {self.target: 1}
        exp[a] = exp.get(a, 0) - 1
        exp[b] = exp.get(b, 0) + (-1 if self.kind == "product" else 1)
        first = min(c for c, v in exp.items() if v)
        sign = 1 if exp[first] > 0 else -1
        s = round(float(np.log10(self.scale)) * sign, 6)
        return ("mul",) + tuple(sorted((c, v * sign) for c, v in exp.items() if v)) + (s,)

    def common_rate(self) -> tuple[float, list] | None:
        """(k, signed terms) when the rule is one rate on a sum: 0.11 × (subtotal − discount), (a + b) ÷ 389."""
        if self.kind != "linear" or len(self.terms) < 2 or self.intercept:
            return None
        k = abs(self.terms[0][0])
        if k == 1 or any(abs(x) != k for x, _ in self.terms):
            return None
        return k, [(1.0 if x > 0 else -1.0, c) for x, c in self.terms]

    # ---- display --------------------------------------------------------
    def expression(self) -> str:
        if self.kind == "linear":
            if self.common_rate():
                k, terms = self.common_rate()
                inner = Rule("linear", self.target, terms).expression()
                return f"({inner}) ÷ {as_divisor(k)}" if as_divisor(k) else f"{fmt_num(k)} × ({inner})"
            if len(self.terms) == 1 and not self.intercept and as_divisor(self.terms[0][0]) and self.terms[0][0] > 0:
                return f"{self.terms[0][1]} ÷ {as_divisor(self.terms[0][0])}"
            parts = []
            for i, (k, c) in enumerate(self.terms):
                mag = abs(k)
                coef = "" if mag == 1 else f"{fmt_num(mag)} × "
                sign = "−" if k < 0 else "+"
                parts.append((("−" if k < 0 else "") if i == 0 else f" {sign} ") + f"{coef}{c}")
            s = "".join(parts)
            if self.intercept:
                s += f" {'+' if self.intercept > 0 else '−'} {fmt_num(abs(self.intercept))}"
            return s
        a, b = self.terms
        op = "×" if self.kind == "product" else "÷"
        s = f"{a} {op} {b}"
        if self.scale == 100:
            s = f"{s} × 100"
        elif self.scale == 0.01:
            s = f"{s} ÷ 100"
        elif self.scale != 1:
            s = f"{s} × {fmt_num(self.scale)}"
        return s

    def __str__(self):
        return f"{self.target} = {self.expression()}"

    def formula(self) -> str:
        """The rule in Moceg's formula language (bracketed column names)."""
        if self.kind == "linear":
            if self.common_rate():
                k, terms = self.common_rate()
                inner = Rule("linear", self.target, terms).formula()
                return f"({inner}) / {as_divisor(k)}" if as_divisor(k) else f"{fmt_num(k)} * ({inner})"
            if len(self.terms) == 1 and not self.intercept and as_divisor(self.terms[0][0]) and self.terms[0][0] > 0:
                return f"[{self.terms[0][1]}] / {as_divisor(self.terms[0][0])}"
            s = " + ".join(f"[{c}]" if k == 1 else f"-[{c}]" if k == -1 else f"{fmt_num(k)} * [{c}]" for k, c in self.terms)
            if self.intercept:
                s += f" + {fmt_num(self.intercept)}"
            return s.replace("+ -", "- ")
        a, b = self.terms
        op = "*" if self.kind == "product" else "/"
        s = f"[{a}] {op} [{b}]"
        return s if self.scale == 1 else f"({s}) * {fmt_num(self.scale)}"

    # ---- evaluation -----------------------------------------------------
    def eval_np(self, col, dec, strict: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """col(name) -> float array; dec(name) -> decimals. Returns (prediction, tolerance).
        strict=True treats operands as exact: the rule must hold when computed from the
        stored values, which tells which column was derived from which."""
        y = col(self.target)
        ty = unit_tol(dec(self.target), True)
        if strict:
            _dec = dec
            dec = lambda c, _d=_dec, _t=self.target: _d(c) if c == _t else None
        if self.kind == "linear":
            pred = np.full_like(y, self.intercept, dtype=float)
            tol = np.full_like(y, ty, dtype=float)
            for k, c in self.terms:
                x = col(c)
                pred = pred + k * x
                tol = tol + abs(k) * unit_tol(dec(c), False)
        else:
            a, b = (col(c) for c in self.terms)
            ea, eb = (unit_tol(dec(c), False) for c in self.terms)
            with np.errstate(divide="ignore", invalid="ignore"):
                if self.kind == "product":
                    f = a * b
                    tf = np.abs(b) * ea + np.abs(a) * eb + ea * eb
                else:
                    f = np.where(b != 0, a / b, np.nan)
                    tf = (ea + np.abs(f) * eb) / np.abs(b)
            pred = self.scale * f
            tol = ty + abs(self.scale) * tf
        tol = tol + REL_EPS * np.abs(y) + 1e-9
        return pred, tol

    def match_np(self, col, dec, strict: bool = False) -> np.ndarray:
        y = col(self.target)
        pred, tol = self.eval_np(col, dec, strict)
        with np.errstate(invalid="ignore"):
            return np.abs(pred - y) <= tol

    def sql(self, dec) -> tuple[str, str]:
        """(prediction SQL, tolerance SQL) for DuckDB."""
        y = qi(self.target)
        ty = unit_tol(dec(self.target), True)
        if self.kind == "linear":
            pred = " + ".join(f"({k!r}) * CAST({qi(c)} AS DOUBLE)" for k, c in self.terms) or "0"
            if self.intercept:
                pred += f" + ({self.intercept!r})"
            tol = repr(ty + sum(abs(k) * unit_tol(dec(c), False) for k, c in self.terms))
        else:
            a, b = (f"CAST({qi(c)} AS DOUBLE)" for c in self.terms)
            ea, eb = (unit_tol(dec(c), False) for c in self.terms)
            if self.kind == "product":
                f = f"({a} * {b})"
                tf = f"(abs({b}) * {ea!r} + abs({a}) * {eb!r} + {ea * eb!r})"
            else:
                f = f"({a} / NULLIF({b}, 0))"
                tf = f"(({ea!r} + abs({f}) * {eb!r}) / abs(NULLIF({b}, 0)))"
            pred = f"({self.scale!r}) * {f}"
            tol = f"({ty!r} + {abs(self.scale)!r} * {tf})"
        tol = f"({tol} + {REL_EPS!r} * abs(CAST({y} AS DOUBLE)) + 1e-9)"
        return pred, tol

    def to_dict(self) -> dict:
        d = {
            "rule": str(self), "target": self.target, "expression": self.expression(),
            "formula": self.formula(), "kind": self.kind, "operands": self.operands,
            "sample_support_pct": round(100 * self.support, 3),
        }
        if self.full_rows is not None:
            d["rows_matching"] = self.full_matches
            d["coverage_pct"] = round(100 * (self.full_matches or 0) / max(self.full_rows, 1), 3)
        if self.condition:
            d["applies_when"] = self.condition
        return d
