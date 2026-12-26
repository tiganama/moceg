"""Benchmark orchestrator.

    python benchmarks/bench.py --data data --out benchmarks/results [--quick]

For every dataset in datasets.json that was downloaded into <data>/<owner>__<name>/,
it runs (each in its own process, so time and peak memory are per tool):
  moceg     full digest of the real data (what an analyst sees)
  planted   known formulas, patterns and 1% errors planted into the real data;
            Moceg vs z-score, Isolation Forest and gplearn symbolic regression
  ydata     ydata-profiling (minimal mode) time and memory on the same rows
plus a synthetic scaling suite that needs no download.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import platform
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE_EXT = (".csv", ".parquet", ".json", ".xlsx", ".tsv")


def pick_file(folder: str, wanted: str | None) -> str | None:
    files = [f for f in glob.glob(os.path.join(folder, "**", "*"), recursive=True) if f.lower().endswith(TABLE_EXT)]
    if wanted:
        m = [f for f in files if os.path.basename(f) == wanted]
        if m:
            return m[0]
    return max(files, key=os.path.getsize) if files else None


def run(task: str, path: str, out: str, max_rows: int | None, timeout: int) -> dict:
    cmd = [sys.executable, os.path.join(HERE, "task.py"), task, path, out, str(max_rows or 0)]
    try:
        subprocess.run(cmd, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"timeout after {timeout}s"}
    if not os.path.exists(out):
        return {"ok": False, "error": "process died (out of memory?)"}
    with open(out) as fh:
        return json.load(fh)


def machine() -> dict:
    mem = None
    try:
        with open("/sys/fs/cgroup/memory.max") as fh:
            v = fh.read().strip()
            mem = None if v == "max" else int(v) // 1024**2
    except OSError:
        pass
    cpus = None
    try:
        with open("/sys/fs/cgroup/cpu.max") as fh:
            q, p = fh.read().split()
            cpus = None if q == "max" else round(int(q) / int(p), 2)
    except (OSError, ValueError):
        pass
    return {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count(),
            "cpu_limit": cpus, "memory_limit_mb": mem, "network": "disabled" if not _online() else "enabled"}


def _online() -> bool:
    import socket
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2).close()
        return True
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    ap.add_argument("--quick", action="store_true", help="small synthetic suite only")
    ap.add_argument("--skip-ydata", action="store_true")
    ap.add_argument("--timeout", type=int, default=1500)
    args = ap.parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d_%H%M")
    outdir = os.path.join(args.out, stamp)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(HERE, "datasets.json")) as fh:
        datasets = json.load(fh)["datasets"]
    results = {"run": stamp, "machine": machine(), "synthetic": {}, "datasets": []}

    synth = [("invoices", 100_000), ("invoices_two_patterns", 100_000), ("transfers", 100_000), ("netlog", 0),
             ("bank_statement", 100_000)]
    if not args.quick:
        synth += [("invoices", 1_000_000), ("invoices", 5_000_000), ("transfers", 1_000_000), ("bank_statement", 1_000_000)]
    for name, rows in synth:
        key = f"{name}_{rows}"
        print(f"[synthetic] {key}", flush=True)
        results["synthetic"][key] = run(f"synthetic:{name}:{rows}", "-", os.path.join(outdir, f"synthetic_{key}.json"),
                                        None, args.timeout)

    for d in ([] if args.quick else datasets):
        folder = os.path.join(args.data, d["slug"].replace("/", "__"))
        entry = {"slug": d["slug"], "domain": d.get("domain"), "max_rows": d.get("max_rows")}
        path = pick_file(folder, d.get("file")) if os.path.isdir(folder) else None
        if not path:
            entry["status"] = "not downloaded"
            results["datasets"].append(entry)
            continue
        entry["file"] = os.path.relpath(path, args.data)
        entry["file_mb"] = round(os.path.getsize(path) / 1024**2, 1)
        base = os.path.join(outdir, d["slug"].replace("/", "__"))
        for task in ("moceg", "planted") + (() if args.skip_ydata else ("ydata",)):
            print(f"[{d['slug']}] {task}", flush=True)
            entry[task] = run(task, path, f"{base}.{task}.json", d.get("max_rows"), args.timeout)
        entry["status"] = "ok" if entry["moceg"].get("ok") else "failed"
        results["datasets"].append(entry)

    dl = os.path.join(args.data, "_download.json")
    if os.path.exists(dl):
        with open(dl) as fh:
            results["downloads"] = json.load(fh)
    with open(os.path.join(outdir, "results.json"), "w") as fh:
        json.dump(results, fh, indent=1, default=str)
    md = render(results)
    with open(os.path.join(outdir, "SUMMARY.md"), "w") as fh:
        fh.write(md)
    with open(os.path.join(args.out, "LATEST.md"), "w") as fh:
        fh.write(md)
    print(md)


def _pct(x):
    return "" if x is None else f"{100 * x:.1f}%"


def render(r: dict) -> str:
    m = r["machine"]
    L = [f"# Moceg benchmark, {r['run']} UTC", "",
         f"Machine: {m['cpu_limit'] or m['cpu_count']} CPUs, "
         f"{str(m['memory_limit_mb']) + ' MB' if m['memory_limit_mb'] else 'no'} memory cap, network {m['network']}, "
         f"Python {m['python']}.", "", "## Synthetic scaling (known answers)", "",
         "| Dataset | Rows | Moceg seconds | Peak memory MB | Findings |", "| --- | --- | --- | --- | --- |"]
    for k, v in r["synthetic"].items():
        if v.get("ok"):
            find = v["summary"].split("\n")[2:-1]
            L.append(f"| {k} | {v['rows']:,} | {v['seconds']:.2f} | {v['peak_memory_mb']:.0f} | {'<br>'.join(find)[:600]} |")
        else:
            L.append(f"| {k} | | failed | | {v.get('error', '')[:200]} |")
    L += ["", "## Kaggle datasets: what Moceg found in the real data", "",
          "| Dataset | Domain | Rows | Moceg s | Peak MB | ydata-profiling s | ydata peak MB | Modules | Formulas found |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for d in r["datasets"]:
        if d.get("status") != "ok":
            err = (d.get("moceg") or {}).get("error", "")
            L.append(f"| {d['slug']} | {d.get('domain')} | {d['status']} {err[:120]} | | | | | | |")
            continue
        mo, yd = d["moceg"], d.get("ydata") or {}
        rep = mo["report"]
        forms = "<br>".join(f"{f['patterns'][0]['rule']} ({f['patterns'][0].get('coverage_pct', 0):.1f}%"
                             + (f", {f['pattern_count']} patterns" if f['pattern_count'] > 1 else "") + ")"
                             for f in rep["formulas"][:6]) or "none"
        ys = f"{yd['seconds']:.1f}" if yd.get("ok") else ("failed" if yd else "skipped")
        ym = f"{yd['peak_memory_mb']:.0f}" if yd.get("ok") else ""
        L.append(f"| {d['slug']} | {d.get('domain')} | {rep['rows']:,} | {mo['seconds']:.1f} | {mo['peak_memory_mb']:.0f} | "
                 f"{ys} | {ym} | {', '.join(rep['modules_run'])} | {forms} |")
    L += ["", "## Planted formulas and errors in real data: Moceg vs baselines", "",
          "Each real table gets three planted columns: a sum, a rate that depends on a category, and a two-pattern "
          "column (80% a + b, 20% a + b − c). 1% of rows in each get an error.", "",
          "| Dataset | Column | Moceg formula | Moceg all patterns | Moceg error precision / recall | z-score P / R | "
          "Isolation Forest P / R | gplearn (one formula, rows exact) |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for d in r["datasets"]:
        pl = d.get("planted") or {}
        if not pl.get("ok") or "moceg" not in pl:
            if d.get("status") == "ok":
                L.append(f"| {d['slug']} | | {pl.get('skipped') or pl.get('error', 'failed')[:120]} | | | | | |")
            continue
        for col, v in pl["moceg"].items():
            if col == "seconds":
                continue
            b = pl["baselines"].get(col, {})
            z, iso = b.get("zscore_3", {}), b.get("isolation_forest", {})
            gp = b.get("gplearn")
            gps = "" if gp is None else ("error" if "error" in gp else
                                         f"{gp['program'][:40]} ({gp['rows_exact_pct']:.0f}%)")
            L.append(f"| {d['slug']} | {col} | {'yes' if v['formula_found'] else 'no'} | "
                     f"{'yes' if v['all_patterns_found'] else 'no'} ({v['found_patterns']}/{v['expected_patterns']}) | "
                     f"{_pct(v['errors']['precision'])} / {_pct(v['errors']['recall'])} | "
                     f"{_pct(z.get('precision'))} / {_pct(z.get('recall'))} | "
                     f"{_pct(iso.get('precision'))} / {_pct(iso.get('recall'))} | {gps} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
