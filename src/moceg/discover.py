"""Deterministic formula discovery with multiple-pattern detection.

Stages (cheapest first), all on a fixed, repeatable sample:
  1. pairwise arithmetic       y = a + b, a - b, a × b, a ÷ b (also ×100, ÷100)
  2. signed sums of three      y = a ± b ± c
  3. constant ratios           y = k × a, one pattern per distinct k (rates), and y = k × (a ± b)
  4. snapped linear fits       y = k1·a + k2·b + ... + c, coefficients snapped to clean values
  5. pattern cover             greedy: best rule, remove its rows, repeat on the rest
  6. explanation               which category (or "x ≠ 0") predicts each pattern
  7. significance + merge      drop rules that still match after shuffling the operands;
                               merge rearrangements (total = a + b, b = total − a) into one
The auditor (audit.py) then confirms every pattern on the full table in DuckDB.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .profile import ColumnProfile, tokens
from .rules import Rule, rate_digits, unit_tol, REL_EPS

TARGET_TOKENS = {"total", "net", "gross", "sum", "amount", "amt", "balance", "subtotal", "grand", "profit",
                 "revenue", "sales", "value", "price", "cost", "margin", "tax", "vat", "fee", "pay",
                 "income", "score", "result", "new", "final", "due", "paid", "rate", "pct", "percent", "ratio",
                 "closing", "after", "end", "ending", "remaining", "outstanding"}
INPUT_TOKENS = {"old", "opening", "previous", "prev", "before", "initial", "start", "starting", "begin", "beginning",
                "base", "unit", "qty", "quantity"}


@dataclass
class DiscoveryConfig:
    search_rows: int = 3000          # rows used for the combinatorial search
    min_support: float = 0.003       # a pattern must explain at least this share of rows
    min_rows: int = 8                # ... and at least this many sample rows
    min_explained: float = 0.5       # all patterns together must explain this share of the target
    min_explained_many: float = 0.75 # ... or this share, when it takes several patterns that nothing explains
    max_patterns: int = 6            # per target column
    max_columns: int = 80            # numeric columns kept for pairwise search
    ternary_columns: int = 12        # operands per target for 3-term search
    linear_columns: int = 8          # operands per target for fitted linear rules
    shuffle_ratio: float = 0.2       # reject if shuffled operands still match this share
    seed: int = 7


@dataclass
class Pattern:
    rule: Rule
    sample_rows: int
    share: float                     # share of the target's informative sample rows

@dataclass
class TargetPatterns:
    target: str
    patterns: list[Pattern] = field(default_factory=list)
    info_rows: int = 0
    zero_rows: int = 0
    unexplained_rows: int = 0
    explained_by: str | None = None


class _Data:
    def __init__(self, df: pd.DataFrame, cols: list[str], decimals: dict[str, int | None]):
        self.cols = cols
        self.idx = {c: i for i, c in enumerate(cols)}
        self.X = (np.column_stack([pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float) for c in cols])
                  if cols else np.empty((len(df), 0)))
        self.n = self.X.shape[0]
        self.dec = decimals
        self.E = np.array([unit_tol(decimals.get(c), False) for c in cols])

    def col(self, c):
        return self.X[:, self.idx[c]]

    def d(self, c):
        return self.dec.get(c)


def _display_score(rule: Rule, prof: dict[str, ColumnProfile], strict_rate: float = 0.0, pos: dict | None = None) -> tuple:
    """Higher = better form to show. First: the form that holds exactly when computed from
    the stored values (that column was derived). Then totals on the left, no division,
    few minus signs."""
    t = rule.target
    tk = tokens(t)
    tok = (1 if tk & TARGET_TOKENS else 0) - (1 if tk & INPUT_TOKENS else 0)
    neg = sum(1 for k, _ in rule.terms if k < 0) if rule.kind == "linear" else 0
    div = 1 if rule.kind == "quotient" else 0
    nonunit = sum(1 for k, _ in rule.terms if abs(k) != 1) if rule.kind == "linear" else 0
    p = prof.get(t)
    mag = abs(p.median) if p is not None and isinstance(p.median, float) else 0.0
    # Calculated columns usually sit to the right of their inputs.
    position = (pos or {}).get(t, 0)
    return (round(strict_rate, 2), -nonunit, tok, position, -div, -neg, mag)


def _alt_forms(r: Rule) -> list[Rule]:
    """Every rearrangement of a rule with unit coefficients, so the best one can be shown."""
    out = []
    if r.kind == "linear":
        for i, (k, c) in enumerate(r.terms):
            if abs(k) != 1:
                continue
            # y = k·c + rest  ->  c = (y - rest - b) / k
            rest = [(-kk * k, cc) for j, (kk, cc) in enumerate(r.terms) if j != i]
            out.append(Rule("linear", c, [(1.0 * k, r.target)] + rest, intercept=-r.intercept * k))
    elif r.kind == "product":
        a, b = r.terms
        # y = s·a·b  ->  a = (y / b) / s
        out.append(Rule("quotient", a, [r.target, b], scale=1 / r.scale))
        out.append(Rule("quotient", b, [r.target, a], scale=1 / r.scale))
    elif r.kind == "quotient":
        a, b = r.terms
        # y = s·a/b  ->  a = y·b/s,  b = s·a/y
        out.append(Rule("product", a, [r.target, b], scale=1 / r.scale))
        out.append(Rule("quotient", b, [a, r.target], scale=r.scale))
    return out


class Discoverer:
    def __init__(self, sample: pd.DataFrame, profiles: list[ColumnProfile], config: DiscoveryConfig | None = None):
        self.cfg = config or DiscoveryConfig()
        self.prof = {p.name: p for p in profiles}
        self.pos = {p.name: i for i, p in enumerate(profiles)}
        # A column with two amounts in it (an allowance of 0 or 150) can still be part of a sum; 0/1 marks cannot.
        measures = [p.name for p in profiles if p.role == "measure"
                    or (p.role == "flag" and isinstance(p.max, (int, float)) and not isinstance(p.max, bool)
                        and max(abs(p.min), abs(p.max)) >= 10)]
        # Very wide tables: keep the columns with the most distinct values first.
        if len(measures) > self.cfg.max_columns:
            measures = sorted(measures, key=lambda c: -self.prof[c].distinct)[: self.cfg.max_columns]
        self.measures = measures
        self.categories = [p.name for p in profiles if (p.role in ("category", "flag") and p.distinct <= 200)
                           or (p.role == "measure" and p.distinct <= 30)]
        self.sample = sample.reset_index(drop=True)
        dec = {c: self.prof[c].decimals for c in measures}
        self.full = _Data(self.sample, measures, dec)
        rng = np.random.default_rng(self.cfg.seed)
        n = len(self.sample)
        # Wide tables: the search grows with columns cubed, so search fewer rows (never under 1,000).
        c = max(len(measures), 1)
        rows = self.cfg.search_rows if c <= 20 else max(800, int(self.cfg.search_rows * (20 / c) ** 2))
        self.search_idx = np.sort(rng.choice(n, min(n, rows), replace=False)) if n else np.array([], int)
        self.perm_s = rng.permutation(len(self.search_idx))

    # ------------------------------------------------------------------
    def run(self) -> tuple[list[TargetPatterns], list[Rule]]:
        if len(self.measures) < 2 or self.full.n == 0:
            return [], []
        cands: dict[tuple, list[Rule]] = {}
        for t in self.measures:
            for r in self._candidates(t):
                for f in [r] + _alt_forms(r):
                    cands.setdefault(f.key(), []).append(f)
        # Owner of each equation = its best display form.
        owners: dict[tuple, Rule] = {}
        D, S = self.full, self.search_idx
        def strict_rate(r):
            y = D.col(r.target)[S]
            info = self._info(y)
            m = r.match_np(lambda c: D.col(c)[S], D.d, strict=True) & info
            loose = r.match_np(lambda c: D.col(c)[S], D.d) & info
            return m.sum() / max(loose.sum(), 1)
        for k, forms in cands.items():
            owners[k] = max(forms, key=lambda r: (_display_score(r, self.prof, strict_rate(r), self.pos), -r.complexity))
        results: list[TargetPatterns] = []
        for t in self.measures:
            own = [r for r in owners.values() if r.target == t]
            tp = self._cover(t, own)
            if tp.patterns:
                results.append(tp)
        # C = 0.556 × F − 17.778 adds nothing next to F = 1.8 × C + 32: keep the direction with the shorter numbers.
        def pair(tp):
            r = tp.patterns[0].rule
            return frozenset(r.columns) if len(tp.patterns) == 1 and r.kind == "linear" and r.intercept and len(r.terms) == 1 else None
        def digits(tp):
            r = tp.patterns[0].rule
            return rate_digits(r.terms[0][0]) + rate_digits(r.intercept)
        results = [tp for tp in results if pair(tp) is None
                   or not any(o is not tp and pair(o) == pair(tp) and digits(o) < digits(tp) for o in results)]
        relationships = [p.rule for tp in results for p in tp.patterns]
        return results, relationships

    # ------------------------------------------------------------------
    def _info(self, y: np.ndarray) -> np.ndarray:
        return np.isfinite(y) & (y != 0)

    def _candidates(self, t: str) -> list[Rule]:
        D = self.full
        S = self.search_idx
        X = D.X[S]
        y = X[:, D.idx[t]]
        info = self._info(y)
        n_info = int(info.sum())
        if n_info < self.cfg.min_rows:
            return []
        need = max(self.cfg.min_rows, int(self.cfg.min_support * n_info))
        ti = D.idx[t]
        ey = unit_tol(D.d(t), True)
        E = D.E
        others = [i for i in range(len(D.cols)) if i != ti]
        out: list[Rule] = []
        yi = y[info]
        Xi = X[info]
        rel = REL_EPS * np.abs(yi)[:, None] + 1e-9

        def keep(counts, mk):
            for j in np.nonzero(counts >= need)[0]:
                r = mk(j)
                if r is not None:
                    out.append(r)

        with np.errstate(all="ignore"):
            # Only y = a + b and y = s·a·b are searched: y = a − b is the same equation as
            # a = y + b, and y = a ÷ b is a = y × b, so other targets' searches find them and
            # _alt_forms() writes every rearrangement before the best one is chosen for display.
            for a in others:
                xa = Xi[:, a]
                ea = E[a]
                Xr, Er, off = Xi[:, a + 1:], E[a + 1:], a + 1   # b > a: each pair once
                if Xr.shape[1] == 0:
                    continue
                relr = rel
                M = np.abs((yi - xa)[:, None] - Xr) <= (ey + ea + Er[None, :] + relr)
                cnt = M.sum(0)
                if ti >= off:
                    cnt[ti - off] = 0
                keep(cnt, lambda j, a=a, off=off: Rule("linear", t, [(1.0, D.cols[a]), (1.0, D.cols[j + off])]))
                P = xa[:, None] * Xr
                TP = np.abs(Xr) * ea + np.abs(xa)[:, None] * Er[None, :] + ea * Er[None, :]
                for sc in (1.0, 0.01):
                    M = np.abs(sc * P - yi[:, None]) <= (ey + sc * TP + relr)
                    cnt = M.sum(0)
                    if ti >= off:
                        cnt[ti - off] = 0
                    keep(cnt, lambda j, a=a, sc=sc, off=off: Rule("product", t, [D.cols[a], D.cols[j + off]], scale=sc))
            out += self._ratio_modes(t, Xi, yi, ti, need)
            out += self._ternary(t, Xi, yi, ti, need, rel)
            out += self._rates_on_sums(t, Xi, yi, ti, need)
        out += self._linear_fits(t, out)
        # Significance: drop rules that also match when operands are shuffled.
        return [r for r in out if self._significant(r) and self._sharp(r)]

    def _ratio_modes(self, t, Xi, yi, ti, need) -> list[Rule]:
        """y = k × a for a few distinct k (e.g. tax rates). k = 1 means a duplicate column."""
        D = self.full
        out = []
        dy = D.d(t)
        for a in range(len(D.cols)):
            if a == ti:
                continue
            xa = Xi[:, a]
            ok = np.isfinite(xa) & (xa != 0)
            if ok.sum() < need:
                continue
            # Rates are read precisely only where |a| is large relative to y's rounding, so the larger half
            # of a sets the precision. The smaller half is read on its own: it may have its own rate (a tax band).
            half = np.median(np.abs(xa[ok]))
            large = np.abs(np.nan_to_num(xa)) >= half
            seen = set()
            for part in (ok & large, ok & ~large):
                if part.sum() < need:
                    continue
                size = half if large[part].any() else np.median(np.abs(xa[part]))
                kd = 6 if dy is None else int(np.clip(dy + np.floor(np.log10(size + 1e-12)), 2, 6))
                kr = np.round(yi / np.where(part, xa, np.nan), kd)
                vals, counts = np.unique(kr[np.isfinite(kr)], return_counts=True)
                for i in np.argsort(-counts)[: self.cfg.max_patterns]:
                    if counts[i] < need or vals[i] == 0:
                        continue
                    rows = kr == vals[i]
                    if rows.sum() < 3:
                        continue
                    kk = self._simplest_k(float(vals[i]), t, D.cols[a], Xi, yi, rows)
                    inv = self._inverse_k(kk, t, D.cols[a], Xi, yi, rows)
                    rule = Rule("linear", D.cols[a], [(inv, t)]) if inv is not None else Rule("linear", t, [(kk, D.cols[a])])
                    if rule.key() in seen:
                        continue
                    seen.add(rule.key())
                    out.append(rule)
        return out

    def _inverse_k(self, k, t, a, Xi, yi, rows) -> float | None:
        """0.9091 is really 1 / 1.1: if 1/k is clean, the rule runs the other way (a = 1.1 × t)."""
        if round(k, 2) == k:
            return None
        D = self.full
        xa = Xi[rows, D.idx[a]]
        y = yi[rows]
        for d in range(0, 3):
            ki = round(1 / k, d)
            if ki == 0:
                continue
            tol = unit_tol(D.d(a), True) + unit_tol(D.d(t), False) * abs(ki) + REL_EPS * np.abs(xa) + 1e-9
            if np.mean(np.abs(ki * y - xa) <= tol) >= 0.99:
                return ki
        return None

    def _simplest_k(self, k, t, a, Xi, yi, rows) -> float:
        """Fewest decimals that still explain the rows of this mode (0.10001 -> 0.1)."""
        D = self.full
        xa = Xi[rows, D.idx[a]]
        y = yi[rows]
        tol = unit_tol(D.d(t), True) + unit_tol(D.d(a), False) * abs(k) + REL_EPS * np.abs(y) + 1e-9
        for d in range(0, 7):
            kk = round(k, d)
            if kk != 0 and np.mean(np.abs(kk * xa - y) <= tol) >= 0.99:
                return kk
            if d == 4 and (kk := self._divisor(k)) and np.mean(np.abs(kk * xa - y) <= tol) >= 0.99:
                return kk
        return k

    @staticmethod
    def _divisor(k: float) -> float | None:
        """1 ÷ 389 for a measured rate of about 0.00257."""
        n = round(1 / k) if k else 0
        return np.sign(n) / abs(n) if 2 <= abs(n) <= 100_000 else None

    def _rates_on_sums(self, t, Xi, yi, ti, need) -> list[Rule]:
        """y = k × (a + b) or k × (a − b): tax on the amount after discount, or (a + b) ÷ 389."""
        D = self.full
        dy = D.d(t)
        if dy == 0:
            return []  # whole numbers are too coarse to tell one rate from the next
        need = max(need, int(0.03 * len(yi)))
        cor = []
        for i in range(len(D.cols)):
            x = Xi[:, i]
            m = np.isfinite(x)
            c = np.corrcoef(x[m], yi[m])[0, 1] if i != ti and m.sum() > 10 and np.std(x[m]) > 0 else 0
            cor.append(abs(c) if np.isfinite(c) else 0)
        ops = sorted(i for i in np.argsort(cor)[::-1][: self.cfg.linear_columns] if cor[i] > 0)
        out, seen = [], set()
        for a, b in itertools.combinations(ops, 2):
            for sign in (1.0, -1.0):
                base = Xi[:, a] + sign * Xi[:, b]
                ok = np.isfinite(base) & (np.abs(base) > 1e-9) & (np.nan_to_num(Xi[:, b]) != 0) & (np.nan_to_num(Xi[:, a]) != 0)
                if ok.sum() < need:
                    continue
                size = np.median(np.abs(base[ok]))
                big = ok & (np.abs(base) >= size)
                kd = 6 if dy is None else int(np.clip(dy + np.floor(np.log10(size)), 2, 9))
                k = yi[big] / base[big]
                vals, counts = np.unique(np.round(k, kd), return_counts=True)
                tol_ops = D.E[a] + D.E[b]
                for i in np.argsort(-counts)[: self.cfg.max_patterns]:
                    if counts[i] < max(need / 2, 5) or vals[i] == 0:
                        break
                    rough = float(np.median(k[np.round(k, kd) == vals[i]]))
                    yy, bb = yi[ok], base[ok]
                    lax = np.abs(rough * bb - yy) <= 2 * unit_tol(dy, True) + abs(rough) * tol_ops + REL_EPS * np.abs(yy) + 1e-9
                    for kk in [round(rough, d) for d in range(1, 5)] + [self._divisor(rough)]:  # only rates a person would write
                        if not kk or abs(kk) == 1:
                            continue
                        hit = np.abs(kk * bb - yy) <= unit_tol(dy, True) + abs(kk) * tol_ops + REL_EPS * np.abs(yy) + 1e-9
                        if hit.sum() >= need and hit.sum() >= 0.9 * lax.sum():
                            r = Rule("linear", t, [(float(kk), D.cols[a]), (float(sign * kk), D.cols[b])])
                            if r.key() not in seen:
                                seen.add(r.key())
                                out.append(r)
                            break
        return out

    def _ternary(self, t, Xi, yi, ti, need, rel) -> list[Rule]:
        D = self.full
        ops = [i for i in range(len(D.cols)) if i != ti]
        if len(ops) < 3:
            return []
        if len(ops) > self.cfg.ternary_columns:
            # Plausible operands: magnitude not wildly larger than the target.
            ym = np.nanmedian(np.abs(yi)) + 1e-12
            score = []
            for i in ops:
                xm = np.nanmedian(np.abs(Xi[:, i]))
                score.append(abs(np.log10((xm + 1e-12) / ym)))
            ops = [ops[i] for i in np.argsort(score)[: self.cfg.ternary_columns]]
        out = []
        E = D.E
        ey = unit_tol(D.d(t), True)
        sub = np.array(ops)
        Xs = Xi[:, sub]
        Es = E[sub]
        for ia, ib in itertools.combinations(range(len(ops)), 2):
            for sa, sb in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                R = yi - sa * Xs[:, ia] - sb * Xs[:, ib]
                base = ey + Es[ia] + Es[ib]
                for sc in (1, -1):
                    if sa < 0 and sb < 0 and sc < 0:
                        continue
                    M = np.abs(R[:, None] - sc * Xs) <= (base + Es[None, :] + rel)
                    cnt = M.sum(0)
                    cnt[: ib + 1] = 0
                    for ic in np.nonzero(cnt >= need)[0]:
                        out.append(Rule("linear", t, [(float(sa), D.cols[ops[ia]]), (float(sb), D.cols[ops[ib]]),
                                                      (float(sc), D.cols[ops[ic]])]))
        return out

    def _linear_fits(self, t, found: list[Rule]) -> list[Rule]:
        """Robust fit of y on its most related columns; keep only clean (snappable) coefficients."""
        D = self.full
        S = self.search_idx
        y = D.col(t)[S]
        ti = D.idx[t]
        info = self._info(y)
        if info.sum() < 20:
            return []
        Xs = D.X[S][info]
        ys = y[info]
        ops = [i for i in range(len(D.cols)) if i != ti]
        with np.errstate(all="ignore"):
            cor = []
            for i in ops:
                x = Xs[:, i]
                m = np.isfinite(x)
                c = np.corrcoef(x[m], ys[m])[0, 1] if m.sum() > 10 and np.nanstd(x[m]) > 0 else 0
                cor.append(0 if not np.isfinite(c) else abs(c))
        ops = [ops[i] for i in np.argsort(cor)[::-1][: self.cfg.linear_columns] if cor[i] > 0]
        if not ops or (len(ops) == 1 and D.d(t) == 0):
            return []  # a line through one column fits small counts too easily
        rng = np.random.default_rng(self.cfg.seed + ti)
        out = []
        remaining = np.ones(len(ys), bool)
        for _ in range(3):  # up to three fitted patterns
            idx = np.nonzero(remaining)[0]
            if len(idx) < 20:
                break
            best = None
            A_all = np.column_stack([Xs[:, ops], np.ones(len(ys))])
            fin = np.all(np.isfinite(A_all), axis=1) & np.isfinite(ys)
            idx = idx[fin[idx]]
            if len(idx) < 20:
                break
            m = len(ops) + 1
            ey = unit_tol(D.d(t), True)
            Eo = D.E[ops]
            for _trial in range(40):
                pick = rng.choice(idx, min(len(idx), m + 3), replace=False)
                coef, *_ = np.linalg.lstsq(A_all[pick], ys[pick], rcond=None)
                if not np.all(np.isfinite(coef)):
                    continue
                thr = 1.5 * (ey + np.abs(coef[:-1]) @ Eo) + REL_EPS * np.abs(ys[idx]) + 1e-9
                res = np.abs(A_all[idx] @ coef - ys[idx])
                inl = idx[res <= thr]
                if best is None or len(inl) > len(best):
                    best = inl
            if best is None or len(best) < max(20, m + 2):
                break
            if np.linalg.cond(A_all[best]) > 1e7:
                break
            coef, *_ = np.linalg.lstsq(A_all[best], ys[best], rcond=None)
            rule = None
            sub_col = lambda c, b=best: D.col(c)[S][info][b]
            for d in range(0, 5):
                ks = [round(float(k), d) for k in coef]
                terms = [(k, D.cols[ops[i]]) for i, k in enumerate(ks[:-1]) if k != 0]
                if not terms:
                    continue
                if any(abs(k) > 1000 for k, _ in terms):
                    break  # huge cancelling coefficients = collinear columns, not a formula
                cand = Rule("linear", t, terms, intercept=ks[-1])
                if cand.match_np(sub_col, D.d).mean() >= 0.98:
                    rule = cand
                    break
            if rule is None:
                break
            mask = rule.match_np(lambda c: D.col(c)[S][info], D.d)
            if mask.sum() < 20:
                break
            out.append(rule)
            remaining &= ~mask
        return out

    def _significant(self, r: Rule) -> bool:
        D = self.full
        S = self.search_idx
        real = r.match_np(lambda c: D.col(c)[S], D.d)
        y = D.col(r.target)[S]
        info = self._info(y)
        n_real = int((real & info).sum())
        if n_real == 0:
            return False
        # Shuffle operands only (target stays), deterministic permutation.
        perm_rows = S[self.perm_s]
        shuffled = r.match_np(lambda c: D.col(c)[S] if c == r.target else D.col(c)[perm_rows], D.d)
        n_shuf = int((shuffled & info).sum())
        if n_shuf < self.cfg.shuffle_ratio * n_real:
            return True
        # Many coincidences are possible with low-cardinality columns; accept only a clear excess.
        return (n_real - n_shuf) >= max(self.cfg.min_rows, 5 * np.sqrt(n_shuf + 1))

    def _sharp(self, r: Rule) -> bool:
        """Is the rate a real one? Real rates stand out: rows fit 0.11 and hardly any fit 0.112. When the true ratio
        differs per row (amps ÷ watts), any rate nearby fits about as many rows, and the rule means nothing."""
        if r.kind != "linear" or r.intercept or not (r.common_rate() or (len(r.terms) == 1 and abs(r.terms[0][0]) != 1)):
            return True
        D, S = self.full, self.search_idx
        y = D.col(r.target)[S]
        ok = self._info(y)
        pred, tol = r.eval_np(lambda c: D.col(c)[S], D.d)
        shift = 0.0
        with np.errstate(invalid="ignore"):
            if D.d(r.target) == 0:  # counts: judge with the way of rounding that fits best (nearest, down, up)
                tol = tol - unit_tol(0, True) + 0.5
                shift = max((0.0, -0.5, 0.5), key=lambda s: int((ok & (np.abs(pred + s - y) <= tol)).sum()))
            fits = ok & (np.abs(pred + shift - y) <= tol)
            n = int(fits.sum())
            if n < self.cfg.min_rows:
                return True  # too few to judge here; the other tests decide
            step = 2.2 * float(np.median(tol[fits] / np.abs(y[fits])))
            near = [int((ok & (np.abs(pred * (1 + e) + shift - y) <= tol)).sum()) for e in (step, -step)]
        return sum(near) / 2 <= 0.45 * n

    def _rounds_to(self, r: Rule, y: np.ndarray, m: np.ndarray) -> np.ndarray:
        """For whole-number targets: rows where one way of rounding (nearest, down or up) gives exactly y.

        The normal tolerance of just under one unit is wide next to a small count, so a rate that is
        merely close (``qty = 0.003 × subtotal``) would pass. A real rule rounds the same way every time.
        """
        pred, _ = r.eval_np(self.full.col, self.full.d)
        with np.errstate(invalid="ignore"):
            ways = [np.abs(pred - y) <= 0.5 + 1e-6, np.abs(np.floor(pred + 1e-6) - y) < 1e-6,
                    np.abs(np.ceil(pred - 1e-6) - y) < 1e-6]
        return max(ways, key=lambda w: int((w & m).sum()))

    # ------------------------------------------------------------------
    def _cover(self, t: str, rules: list[Rule]) -> TargetPatterns:
        D = self.full
        y = D.col(t)
        info = self._info(y)
        tp = TargetPatterns(target=t, info_rows=int(info.sum()),
                            zero_rows=int((np.isfinite(y) & (y == 0)).sum()))
        if not rules or tp.info_rows == 0:
            return tp
        need = max(self.cfg.min_rows, int(self.cfg.min_support * tp.info_rows))
        masks = []
        for r in rules:
            m = r.match_np(D.col, D.d) & info
            if D.d(t) == 0:
                m &= self._rounds_to(r, y, m)
            if r.kind != "linear" or any(abs(k) != 1 for k, _ in r.terms):
                # one or two values that happen to come out right (1 = sold ÷ opening, rounded) are no evidence
                if len(np.unique(y[m])) < 3:
                    continue
            if m.sum() and len(r.operands) > 1:
                # every operand must take part (be non-zero) in enough matched rows,
                # otherwise "a + b + c" only matches where c happens to be 0
                if min(int((np.nan_to_num(D.col(c)[m]) != 0).sum()) for c in r.operands) < need:
                    continue
            masks.append((r, m))
        remaining = info.copy()
        for _ in range(self.cfg.max_patterns):
            gains = [(int((m & remaining).sum()), r, m) for r, m in masks]
            top = max((g for g, _, _ in gains), default=0)
            if top < need:
                break
            # Occam: among rules within `need` rows of the best, take the simplest
            # (an extra term that only adds a few coincidental rows is not a better formula).
            close = [x for x in gains if x[0] >= top - need]
            best_gain, r0, m0 = min(close, key=lambda x: (x[1].complexity, -x[0]))
            best = (r0, m0)
            r, m = best
            r.matches = best_gain
            r.support = best_gain / tp.info_rows
            tp.patterns.append(Pattern(rule=r, sample_rows=best_gain, share=r.support))
            remaining &= ~m
        tp.unexplained_rows = int(remaining.sum())
        # Zero rows count too: a sparse column (mostly 0) whose few non-zero rows fit a rule is not a formula.
        zero = np.isfinite(y) & (y == 0)
        zero_ok = np.zeros(D.n, bool)
        for p in tp.patterns:
            zero_ok |= p.rule.match_np(D.col, D.d) & zero
        explained = (tp.info_rows - tp.unexplained_rows) + int(zero_ok.sum())
        nonzero = 1 - tp.unexplained_rows / tp.info_rows
        if tp.patterns and min(nonzero, explained / max(tp.info_rows + tp.zero_rows, 1)) < self.cfg.min_explained:
            # A few coincidental rows do not make a formula (e.g. price = subtotal when qty = 1).
            tp.patterns = []
            return tp
        if len(tp.patterns) > 1:
            self._explain(tp, [m for r, m in masks if any(p.rule is r for p in tp.patterns)], info)
            if tp.explained_by is None and explained / max(tp.info_rows + tp.zero_rows, 1) < self.cfg.min_explained_many:
                tp.patterns = []
        return tp

    def _explain(self, tp: TargetPatterns, _masks, info) -> None:
        """Find the column that predicts which pattern a row follows."""
        D = self.full
        assigned = np.full(D.n, -1)
        free = info.copy()
        for i, p in enumerate(tp.patterns):
            m = p.rule.match_np(D.col, D.d) & free
            assigned[m] = i
            free &= ~m
        sel = assigned >= 0
        if sel.sum() < 20:
            return
        lab = assigned[sel]
        base = np.bincount(lab).max() / len(lab)
        best = (base + 0.05, None, None)
        for c in self.categories:
            v = self.sample[c].astype(str).to_numpy()[sel]
            df = pd.DataFrame({"v": v, "p": lab})
            ct = pd.crosstab(df.v, df.p)
            acc = ct.max(axis=1).sum() / len(lab)
            if acc > best[0] and acc >= 0.95:
                mapping = ct.idxmax(axis=1)
                best = (acc, c, mapping)
        for c in self.measures:
            x = D.col(c)[sel]
            for name, feat in ((f"{c} ≠ 0", np.nan_to_num(x) != 0), (f"{c} > 0", np.nan_to_num(x) > 0)):
                df = pd.DataFrame({"v": feat, "p": lab})
                ct = pd.crosstab(df.v, df.p)
                acc = ct.max(axis=1).sum() / len(lab)
                if acc > best[0] + 0.01 and acc >= 0.95:
                    best = (acc, name, ct.idxmax(axis=1))
        acc, col, mapping = best
        if col is None:
            return
        tp.explained_by = col
        for i, p in enumerate(tp.patterns):
            vals = [str(v) for v, pi in mapping.items() if pi == i]
            if not vals:
                continue
            if col in self.categories:
                shown = ", ".join(vals[:8]) + (" …" if len(vals) > 8 else "")
                p.rule.condition = f"{col} in ({shown})"
            else:
                p.rule.condition = col if vals == ["True"] else f"not ({col})"


def discover(sample: pd.DataFrame, profiles: list[ColumnProfile], config: DiscoveryConfig | None = None):
    return Discoverer(sample, profiles, config).run()
