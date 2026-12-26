"""One benchmark task, run in its own process so memory is measured per tool.

usage: python benchmarks/task.py <task> <data file> <out.json> [max_rows]
tasks: moceg | planted | ydata | synthetic:<name>:<rows>
"""
from __future__ import annotations

import json
import os
import resource
import sys
import time
import traceback

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))


def peak_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def task_moceg(path, max_rows):
    from moceg.analyze import analyze, summary
    t = time.perf_counter()
    rep = analyze(path, max_rows=max_rows)
    return {"seconds": time.perf_counter() - t, "summary": summary(rep), "report": {
        k: rep[k] for k in ("dataset", "rows", "columns", "roles", "formulas", "modules_run", "timings")},
        "flows": _slim(rep.get("flows")), "logs": _slim(rep.get("logs")), "time": rep.get("time"),
        "text": rep.get("text"), "ledger": _slim_ledger(rep.get("ledger")),
        "classes": [{**c, "classes": [{k: v for k, v in x.items() if k != "members"} for x in c["classes"]]}
                    for c in rep.get("classes") or []],
        "unusual_rows": rep.get("unusual_rows")}


def _slim_ledger(d):
    if not d:
        return d
    d = dict(d)
    if d.get("balance"):
        d["balance"] = {k: v for k, v in d["balance"].items() if k != "break_row_ids"}
    return d


def _slim(d):
    if not d:
        return d
    return {k: v for k, v in d.items() if not k.endswith("_ids") and k != "burst_keys"}


# ---------------------------------------------------------------- planted
def plant(df: pd.DataFrame, seed=11):
    """Add formula columns with known answers and inject errors into 1% of rows."""
    from moceg import open_dataset
    from moceg.profile import profile_dataset
    rng = np.random.default_rng(seed)
    ds = open_dataset(df)
    prof = profile_dataset(ds, ds.sample(20000))
    num = [p for p in prof if p.role == "measure" and p.null_pct < 20 and p.distinct > 20 and p.decimals is not None]
    num = sorted(num, key=lambda p: (-p.distinct, p.name))[:6]
    cats = [p for p in prof if p.role in ("category", "flag") and 2 <= p.distinct <= 30]
    if len(num) < 3:
        return None, None
    n = len(df)
    out = df.copy()
    # Operands are real columns with their rows shuffled: real value distributions, but no
    # hidden relation to other columns that could make a planted formula ambiguous.
    names = []
    for i, p in enumerate(num[:3]):
        nm = f"plant_in_{i + 1}"
        out[nm] = pd.to_numeric(df[p.name], errors="coerce").to_numpy()[rng.permutation(n)]
        names.append(nm)
    a, b, c = names
    A, B, C = (out[x].astype(float) for x in names)
    truth = {}
    errors = {}
    dec = max(p.decimals for p in num[:3])
    unit = 10.0 ** -dec

    def corrupt(name, vals):
        bad = rng.random(n) < 0.01
        vals = vals.copy()
        # Realistic errors: 1% to 20% of the value (at least 2 units in the last decimal).
        mag = np.abs(np.nan_to_num(vals[bad])) * rng.uniform(0.01, 0.2, bad.sum())
        vals[bad] += np.maximum(np.round(mag, dec), 2 * unit) * np.sign(rng.normal(size=bad.sum()))
        errors[name] = np.nonzero(bad & np.isfinite(vals))[0]
        return vals

    out["plant_sum"] = corrupt("plant_sum", np.round(A + B, dec).to_numpy())
    truth["plant_sum"] = {"patterns": [("linear", sorted([a, b]))]}
    if cats:
        cat = cats[0].name
        levels = sorted(df[cat].astype(str).unique())
        rates = {lv: [0.05, 0.1, 0.15, 0.2, 0.25][i % 5] for i, lv in enumerate(levels)}
        k = df[cat].astype(str).map(rates).to_numpy()
        out["plant_rate"] = corrupt("plant_rate", np.round(A.to_numpy() * k, 2))
        truth["plant_rate"] = {"patterns": [("linear", [a])] * len(set(rates.values())), "depends_on": cat}
    two = rng.random(n) < 0.2
    out["plant_two"] = corrupt("plant_two", np.where(two, np.round(A + B - C, dec), np.round(A + B, dec)))
    truth["plant_two"] = {"patterns": [("linear", sorted([a, b])), ("linear", sorted([a, b, c]))]}
    return out, {"truth": truth, "errors": errors, "columns": [a, b, c], "source_columns": [p.name for p in num[:3]]}


def _pr(found: set, truth: set):
    tp = len(found & truth)
    return {"precision": tp / len(found) if found else (1.0 if not truth else 0.0),
            "recall": tp / len(truth) if truth else 1.0, "flagged": len(found), "true": len(truth)}


def task_planted(path, max_rows):
    from moceg import open_dataset
    from moceg.audit import exception_row_ids
    from moceg.discover import Discoverer
    from moceg.engine import ROW
    from moceg.profile import profile_dataset
    ds0 = open_dataset(path, max_rows=max_rows)
    df = ds0.sql(f"SELECT * EXCLUDE ({ROW}) FROM clean")
    planted, gt = plant(df)
    if planted is None:
        return {"skipped": "fewer than 3 usable numeric columns"}
    res = {"operands": gt["columns"], "moceg": {}, "baselines": {}}
    t = time.perf_counter()
    ds = open_dataset(planted)
    smp = ds.sample(20000)
    prof = profile_dataset(ds, smp)
    targets, _ = Discoverer(smp, prof).run()
    dec = {p.name: p.decimals for p in prof}
    res["moceg"]["seconds"] = time.perf_counter() - t
    by_t = {tp.target: tp for tp in targets}
    for col, truth in gt["truth"].items():
        tp = by_t.get(col)
        found = [(p.rule.kind, tuple(sorted(p.rule.operands))) for p in tp.patterns] if tp else []
        exp = [(k, tuple(ops)) for k, ops in truth["patterns"]]
        hit = set(exp) & set(found)
        exc = set(exception_row_ids(ds, tp, dec)) if tp else set(range(len(planted)))
        res["moceg"][col] = {
            "found": [str(p.rule) for p in tp.patterns] if tp else [],
            "expected_patterns": len(exp), "found_patterns": len(found),
            "formula_found": bool(hit),
            "all_patterns_found": set(exp) <= set(found) and len(found) == len(exp),
            "depends_on": tp.explained_by if tp else None, "expected_depends_on": truth.get("depends_on"),
            "errors": _pr(exc, set(int(i) for i in gt["errors"][col])),
        }
    # Baselines on the same planted columns -------------------------------
    num = planted.select_dtypes("number")
    for col in gt["truth"]:
        err = set(int(i) for i in gt["errors"][col])
        y = planted[col].astype(float)
        z = (y - y.mean()) / (y.std() or 1)
        res["baselines"].setdefault(col, {})["zscore_3"] = _pr(set(np.nonzero(np.abs(z.to_numpy()) > 3)[0]), err)
        try:
            from sklearn.ensemble import IsolationForest
            feats = num[gt["columns"] + [col]].fillna(0).to_numpy()
            t = time.perf_counter()
            iso = IsolationForest(n_estimators=100, contamination=0.01, random_state=0).fit(feats)
            flag = set(np.nonzero(iso.predict(feats) == -1)[0])
            r = _pr(flag, err); r["seconds"] = time.perf_counter() - t
            res["baselines"][col]["isolation_forest"] = r
        except Exception as e:  # noqa: BLE001
            res["baselines"][col]["isolation_forest"] = {"error": repr(e)}
    for col in ("plant_sum", "plant_two"):
        try:
            from gplearn.genetic import SymbolicRegressor
            idx = np.random.default_rng(0).choice(len(planted), min(5000, len(planted)), replace=False)
            X = planted.loc[idx, gt["columns"]].astype(float).fillna(0).to_numpy()
            y = planted.loc[idx, col].astype(float).fillna(0).to_numpy()
            t = time.perf_counter()
            sr = SymbolicRegressor(population_size=1000, generations=20, function_set=("add", "sub", "mul", "div"),
                                   random_state=0, n_jobs=1, parsimony_coefficient=0.001)
            sr.fit(X, y)
            exact = float(np.mean(np.abs(sr.predict(X) - y) <= 0.01))
            res["baselines"][col]["gplearn"] = {"program": str(sr._program), "rows_exact_pct": 100 * exact,
                                               "formula_found": exact > 0.95, "patterns_found": 1,
                                               "seconds": time.perf_counter() - t}
        except Exception as e:  # noqa: BLE001
            res["baselines"][col]["gplearn"] = {"error": repr(e)}
    return res


def task_ydata(path, max_rows):
    from ydata_profiling import ProfileReport
    t = time.perf_counter()
    df = pd.read_csv(path, nrows=max_rows, encoding_errors="replace", low_memory=False)
    load = time.perf_counter() - t
    rep = ProfileReport(df, minimal=True, progress_bar=False)
    rep.get_description()
    return {"seconds": time.perf_counter() - t, "load_seconds": load}


def task_synthetic(name, rows):
    import synth
    from moceg.analyze import analyze, summary
    gen = getattr(synth, name)
    t = time.perf_counter()
    d = gen(rows) if name in ("invoices", "invoices_two_patterns", "transfers", "bank_statement") else gen()
    d = d[0] if isinstance(d, tuple) else d
    gen_s = time.perf_counter() - t
    t = time.perf_counter()
    rep = analyze(d, name=f"{name}_{rows}")
    return {"seconds": time.perf_counter() - t, "generate_seconds": gen_s, "rows": rep["rows"],
            "summary": summary(rep), "timings": rep["timings"]}


def main():
    task, path, out = sys.argv[1:4]
    max_rows = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != "0" else None
    t = time.perf_counter()
    try:
        if task.startswith("synthetic:"):
            _, name, rows = task.split(":")
            res = task_synthetic(name, int(rows))
        else:
            res = {"moceg": task_moceg, "planted": task_planted, "ydata": task_ydata}[task](path, max_rows)
        res["ok"] = True
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "error": repr(e), "trace": traceback.format_exc()[-3000:]}
    res["wall_seconds"] = time.perf_counter() - t
    res["peak_memory_mb"] = peak_mb()
    with open(out, "w") as fh:
        json.dump(res, fh, indent=1, default=str)


if __name__ == "__main__":
    main()
