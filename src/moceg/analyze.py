"""One call that digests a dataset: profile, roles, formulas, audit, flows, logs, time."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from . import classify, flows, ledger, logs, textprint
from .audit import audit_patterns, exception_condition
from .discover import DiscoveryConfig, Discoverer
from .engine import Dataset, open_dataset
from .profile import profile_dataset, roles as role_map
from .timeseries import analyze_time


def _clean(o):
    """Make results JSON-safe."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, pd.DataFrame):
        return _clean(o.to_dict("records"))
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if np.isfinite(f) else None
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return str(o)
    return o


def analyze(source, *, name: str | None = None, max_rows: int | None = None,
            sample_rows: int = 20000, config: DiscoveryConfig | None = None,
            dataset: Dataset | None = None) -> dict:
    t0 = time.perf_counter()
    timings = {}
    ds = dataset or open_dataset(source, name=name, max_rows=max_rows)
    timings["load_s"] = time.perf_counter() - t0

    t = time.perf_counter()
    sample = ds.sample(sample_rows)
    profiles = profile_dataset(ds, sample)
    timings["profile_s"] = time.perf_counter() - t

    t = time.perf_counter()
    disc = Discoverer(sample, profiles, config)
    targets, _ = disc.run()
    timings["discovery_s"] = time.perf_counter() - t

    t = time.perf_counter()
    decimals = {p.name: p.decimals for p in profiles}
    audits = {tp.target: audit_patterns(ds, tp, decimals) for tp in targets}
    timings["audit_s"] = time.perf_counter() - t

    formulas = []
    for tp in targets:
        a = audits[tp.target]
        formulas.append({
            "target": tp.target,
            "patterns": [p.rule.to_dict() for p in tp.patterns],
            "pattern_count": len(tp.patterns),
            "rows": a.rows, "zero_rows": a.zero_rows,
            "explained_rows": sum(a.pattern_rows), "exceptions": a.unexplained,
            "uncheckable_rows": a.uncheckable,
            "consistent": a.consistent,
            "pattern_depends_on": tp.explained_by,
            "exception_sample": a.exceptions.head(50),
            # SQL condition on the dataset view that selects every exception row (for drill-down and export)
            "exception_sql": exception_condition(tp, decimals) if a.unexplained else None,
        })
    formulas.sort(key=lambda f: (-(f["explained_rows"] / max(f["rows"] - f["zero_rows"], 1)), f["target"]))

    t = time.perf_counter()
    module_errors = {}

    def safe(name, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001  a module failing must not lose the rest of the report
            module_errors[name] = repr(e)[:500]
            return None
    flow_roles = safe("flows", lambda: flows.detect(ds, profiles))
    flow = safe("flows", lambda: flows.analyze_flows(ds, flow_roles)) if flow_roles else None
    log_roles = logs.detect(profiles)
    log = safe("logs", lambda: logs.analyze_logs(ds, log_roles)) if log_roles else None
    text_cols = safe("text", lambda: textprint.candidates(ds, profiles)) or []
    texts = [r for r in (safe("text", lambda c=c: textprint.fingerprint_column(ds, c)) for c in text_cols) if r]
    led_roles = safe("ledger", lambda: ledger.detect(ds, profiles, sample))
    led_text = max(texts, key=lambda r: r["rows_with_party"]) if texts else None
    led = safe("ledger", lambda: ledger.analyze_ledger(ds, led_roles, led_text)) if led_roles else None
    t = time.perf_counter()
    edges = (led or {}).get("pairing", {}).pop("_party_edges", None) if led else None
    cspecs = safe("classes", lambda: classify.specs(ds, profiles, led_roles if led else None, led_text, flow_roles,
                                                   log_roles, edges)) or []
    classes = [c for c in (safe("classes", lambda sp=sp: classify.classify_entities(ds, sp)) for sp in cspecs) if c]
    unusual = [u for u in (safe("classes", lambda sp=sp: classify.unusual_rows(ds, sp)) for sp in cspecs) if u]
    timings["classes_s"] = time.perf_counter() - t
    for r in texts:
        ds.con.execute(f"DROP TABLE IF EXISTS {r.pop('_table')}")
        r.pop("_names", None)
    tcol = next((p.name for p in profiles if p.role == "datetime"), None)
    tm = safe("time", lambda: analyze_time(ds, tcol, flow_roles.get("amount") if flow_roles else None)) if tcol else None
    timings["modules_s"] = time.perf_counter() - t
    timings["total_s"] = time.perf_counter() - t0

    report = {
        "dataset": ds.name, "rows": ds.n_rows, "columns": len(ds.columns), "load_notes": list(ds.load_notes),
        "roles": role_map(profiles),
        "profile": [p.to_dict() for p in profiles],
        "formulas": formulas,
        "modules_run": [m for m, v in (("formulas", targets), ("text", texts), ("ledger", led),
                                                  ("classes", classes), ("flows", flow), ("logs", log), ("time", tm)) if v],
        "text": texts, "ledger": led, "classes": classes, "unusual_rows": unusual, "flows": flow, "logs": log, "time": tm, "module_errors": module_errors,
        "timings": {k: round(v, 3) for k, v in timings.items()},
    }
    return _clean(report)


def summary(report: dict) -> str:
    """Plain-language summary of a report."""
    L = [f"{report['dataset']}: {report['rows']:,} rows, {report['columns']} columns"]
    for n in report.get("load_notes") or []:
        L.append(f"Loading: {n}")
    L.append("Column roles: " + "; ".join(f"{k}: {', '.join(v[:6])}{' …' if len(v) > 6 else ''}"
                                         for k, v in report["roles"].items()))
    for f in report["formulas"]:
        pats = f["patterns"]
        head = f"{f['target']}: {len(pats)} pattern{'s' if len(pats) != 1 else ''}"
        if f["exceptions"]:
            head += f", {f['exceptions']:,} exception rows"
        if f.get("uncheckable_rows"):
            head += f", {f['uncheckable_rows']:,} rows with empty inputs"
        if f.get("zero_rows"):
            head += f", {f['zero_rows']:,} zero rows"
        if f["pattern_depends_on"]:
            head += f" (pattern depends on {f['pattern_depends_on']})"
        L.append(head)
        for p in pats:
            cond = f"  when {p['applies_when']}" if p.get("applies_when") else ""
            L.append(f"   {p.get('coverage_pct', 0):6.2f}%  {p['rule']}{cond}")
    for tx in report.get("text") or []:
        L.append(f"Text {tx['column']}: {tx['templates_applied']} templates cover {tx['coverage_pct']}% of rows, "
                 f"{tx['parties_found']:,} parties found in the text")
        for t in tx["templates"][:8]:
            L.append(f"   {t['share_pct']:6.2f}%  {t['template']}")
    if report.get("ledger"):
        lg = report["ledger"]
        r = lg["roles"]
        how = (f"{r['in_column']} in, {r['out_column']} out" if r["mode"] == "debit_credit"
               else f"{r['amount']} by {r['direction']}" if r["mode"] == "direction" else f"signed {r['amount']}")
        L.append(f"Ledger ({how}): {lg['in_rows']:,} in = {lg['in_amount']:,.2f}, {lg['out_rows']:,} out = "
                 f"{lg['out_amount']:,.2f}, net {lg['net']:,.2f}")
        b = lg.get("balance")
        if b:
            L.append(f"   Running balance {b['rule']}: {b['consistent_pct']}% consistent, {b['breaks']} breaks "
                     f"({b['wrong_balance_rows']} mistyped balance rows, {b['balance_jumps']} jumps)")
        if lg.get("parties"):
            pc = lg["parties"]
            L.append(f"   Parties: {pc['total']:,} ({pc['only_send_in']:,} only pay in, {pc['only_receive_out']:,} only "
                     f"receive, {pc['both_directions']:,} both)")
        pr = lg.get("pairing") or {}
        if pr.get("inflows"):
            L.append(f"   Pairing: {pr['matched']:,} of {pr['inflows']:,} inflows left again as the same amount"
                     + (f", median hold {pr['median_hold_days']} days" if "median_hold_days" in pr else "")
                     + f", {pr.get('returned_to_same_source', 0):,} went back to the same source")
    for c in report.get("classes") or []:
        it = c["iterations"]
        how = (f"{len(it) - 1} refinement passes using who they deal with, classes per pass "
               + " → ".join(str(h["classes"]) for h in it)
               + ("" if c["converged"] else ", not yet stable")) if len(it) > 1 else "behaviour only"
        L.append(f"Classes of {c['entity']}: {c['classes_found']} learned from {c['entities']:,} entities ({how}); "
                 f"{c['entities_fitting_no_class']} fit no class")
        for k in c["classes"]:
            L.append(f"   class {k['class']}: {k['entities']:,} entities, {k['rows']:,} rows: {k['name']}")
    for u in report.get("unusual_rows") or []:
        if u["rows"]:
            L.append(f"Unusual amounts for their {u['kind_column']}: {u['rows']:,} rows")
    if report.get("flows"):
        fl = report["flows"]
        L.append(f"Flows ({fl['roles']['source']} → {fl['roles']['destination']}): {fl['transfers']:,} transfers, "
                 f"{fl['accounts']:,} accounts; {fl['pass_through_accounts']:,} balanced pass-through, "
                 f"{fl.get('rapid_pass_through_accounts', 'n/a')} rapid pass-through, "
                 f"{fl.get('matched_round_trips', 0)} matched round trips (of {fl['round_trips']:,}), "
                 + (f"{fl.get('matched_loops')} matched loops of three (of {fl['loops_of_three']:,})"
                    if fl.get("loops_of_three") is not None else "loop search skipped (hub accounts)"))
    if report.get("logs"):
        lg = report["logs"]
        L.append(f"Logs ({lg['roles']['source']} → {lg['roles']['destination']}): {lg['events']:,} events, "
                 f"{lg['sources']:,} sources, {lg['destinations']:,} destinations, "
                 f"{lg.get('bursts', 0)} bursts, {lg.get('scans', 0)} scans")
    if report.get("time"):
        tm = report["time"]
        L.append(f"Time ({tm['column']}): {tm['first_day']} to {tm['last_day']}, {tm['missing_days']} missing days, "
                 f"{len(tm.get('unusual_days', []))} unusual days")
    L.append(f"Done in {report['timings']['total_s']:.2f}s")
    return "\n".join(L)
