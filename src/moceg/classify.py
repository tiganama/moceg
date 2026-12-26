"""Self-learning, self-iterating classification of the entities in any table.

No labels, no keyword lists, no AI. Moceg finds the "who" of a table (parties pulled
out of free text, accounts of a transfer, IP addresses, customers, merchants) and
learns what kinds of them exist:

1. Behaviour fingerprint. Every entity gets a vector built in SQL from its rows:
   how many rows and active days, typical amount and its spread, round-amount share,
   money in vs out, how many counterparties, the share of each text template or
   category it uses, night and weekend activity.
2. Learn classes. Robust scaling, then k-means with a fixed seed; the number of classes
   is chosen by silhouette, so the data decides how many kinds there are.
3. Iterate. Each entity also gets "who it deals with": the share of its counterparties in
   each class. Classes are learned again with that added, then again, until assignments
   stop changing. A lender is then not only "pays in round amounts" but "pays in, and its
   money goes to borrowers"; a scanner is "talks to many hosts that are servers".
4. Explain. Each class is described by the traits that set it apart (class median vs
   everyone), and named from them. Nothing is a black box.
5. Anomalies. Entities that fit no class (far from their class centre, robust z) and rows
   whose amount is unusual for their kind (template or category) are listed with reasons.

Entity vectors are built in DuckDB; only one row per entity reaches NumPy, and clustering
is learned on a sample of entities, then applied to all.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .engine import Dataset, qi
from .profile import tokens

MAX_ENTITIES = 200_000
LEARN_SAMPLE = 3000
LEARN_ENTITIES = 20_000  # entities used to learn classes; the rest are assigned to the nearest class
MAX_CLASSES = 12
MEMBERS_LIMIT = 2000  # members listed per class in the report (the GUI can query the rest)


# --------------------------------------------------------------------------- specs
def specs(ds: Dataset, profiles, ledger_roles=None, ledger_text=None, flow_roles=None, log_roles=None,
          party_edges=None) -> list[dict]:
    """Which entities this table has, and how to turn rows into (entity, counterpart, time, amount, kinds)."""
    out = []
    prof = {p.name: p for p in profiles}
    ts = next((p.name for p in profiles if p.role == "datetime"), None)
    cats = [p.name for p in profiles if p.role in ("category", "flag") and 2 <= p.distinct <= 50]
    if ledger_roles and ledger_text:
        from .ledger import signed_sql
        out.append({"name": f"parties in {ledger_text['column']}", "kind": "ledger",
                    "sql": f"""SELECT f.party AS ent, NULL::VARCHAR AS cp,
                        {('CAST(x.' + qi(ts) + ' AS TIMESTAMP)') if ts else 'NULL::TIMESTAMP'} AS t,
                        {signed_sql(ledger_roles, 'x.')} AS s, CAST(f.t AS VARCHAR) AS c0
                        FROM {ds.table} x JOIN {ledger_text['_table']} f
                          ON f.v = upper(trim(CAST(x.{qi(ledger_text['column'])} AS VARCHAR)))
                        WHERE f.party IS NOT NULL""",
                    "cats": {"c0": "template"}, "labels": {"c0": ledger_text.get("_names") or {str(t["id"]): t["template"] for t in ledger_text["templates"]}},
                    "edges": party_edges, "signed": True})
    if flow_roles:
        s, d = qi(flow_roles["source"]), qi(flow_roles["destination"])
        amt = f"CAST({qi(flow_roles['amount'])} AS DOUBLE)" if flow_roles.get("amount") else "1.0"
        tcol = (f"CAST({qi(flow_roles['time'])} AS TIMESTAMP)" if flow_roles.get("time") and flow_roles.get("time_is_timestamp")
                else "NULL::TIMESTAMP")
        c = next((x for x in cats if x not in (flow_roles["source"], flow_roles["destination"])), None)
        csel = f"CAST({qi(c)} AS VARCHAR)" if c else "NULL::VARCHAR"
        out.append({"name": "accounts", "kind": "flows",
                    "sql": f"""SELECT CAST({s} AS VARCHAR) ent, CAST({d} AS VARCHAR) cp, {tcol} t, -{amt} s, {csel} c0
                               FROM {ds.table} WHERE {s} IS NOT NULL AND {d} IS NOT NULL
                               UNION ALL
                               SELECT CAST({d} AS VARCHAR), CAST({s} AS VARCHAR), {tcol}, {amt}, {csel}
                               FROM {ds.table} WHERE {s} IS NOT NULL AND {d} IS NOT NULL""",
                    "cats": {"c0": c} if c else {}, "edges": "cp", "signed": True})
    if log_roles:
        s, d = qi(log_roles["source"]), qi(log_roles["destination"])
        b = f"CAST({qi(log_roles['bytes'])} AS DOUBLE)" if log_roles.get("bytes") else "NULL::DOUBLE"
        tcol = f"CAST({qi(log_roles['time'])} AS TIMESTAMP)" if log_roles.get("time") else "NULL::TIMESTAMP"
        port = f"CAST({qi(log_roles['port'])} AS VARCHAR)" if log_roles.get("port") else "NULL::VARCHAR"
        c = next((x for x in cats if x not in (log_roles["source"], log_roles["destination"], log_roles.get("port"))), None)
        csel = f"CAST({qi(c)} AS VARCHAR)" if c else "NULL::VARCHAR"
        out.append({"name": "hosts", "kind": "logs",
                    "sql": f"""SELECT CAST({s} AS VARCHAR) ent, CAST({d} AS VARCHAR) cp, {tcol} t, {b} s, {port} c0, {csel} c1,
                                      'sends' c2 FROM {ds.table} WHERE {s} IS NOT NULL
                               UNION ALL
                               SELECT CAST({d} AS VARCHAR), CAST({s} AS VARCHAR), {tcol}, {b}, {port}, {csel}, 'receives'
                               FROM {ds.table} WHERE {d} IS NOT NULL""",
                    "cats": {k: v for k, v in (("c0", log_roles.get("port")), ("c1", c), ("c2", "direction")) if v},
                    "edges": "cp",
                    "signed": False})
    if not out:
        g = _generic_entity(ds, profiles, cats)
        if g:
            ent, measure = g
            ms = f"CAST({qi(measure)} AS DOUBLE)" if measure else "NULL::DOUBLE"
            use = [c for c in cats if c != ent][:3]
            sel = ", ".join(f"CAST({qi(c)} AS VARCHAR) c{i}" for i, c in enumerate(use))
            out.append({"name": ent, "kind": "column",
                        "sql": f"""SELECT CAST({qi(ent)} AS VARCHAR) ent, NULL::VARCHAR cp,
                            {('CAST(' + qi(ts) + ' AS TIMESTAMP)') if ts else 'NULL::TIMESTAMP'} t, {ms} s
                            {(', ' + sel) if sel else ''} FROM {ds.table} WHERE {qi(ent)} IS NOT NULL""",
                        "cats": {f"c{i}": c for i, c in enumerate(use)}, "edges": None,
                        "signed": bool(measure and (prof[measure].negatives or 0) > 0)})
    return out


def _generic_entity(ds, profiles, cats):
    """A column that names recurring things (customers, merchants, cards, users)."""
    n = max(ds.n_rows, 1)
    best = None
    for p in profiles:
        if p.role not in ("account", "id", "category", "text") or p.distinct < 20 or p.distinct > n / 3:
            continue
        if p.role == "text" and p.distinct > 50_000:
            continue
        score = (2 if p.role == "account" else 1) + (1 if tokens(p.name) & {"customer", "client", "user", "merchant",
                                                                             "card", "cc", "account", "member", "vendor",
                                                                             "supplier", "employee", "name"} else 0)
        if best is None or score > best[0]:
            best = (score, p.name)
    if not best:
        return None
    ms = [p for p in profiles if p.role == "measure"]
    amt = next((p.name for p in ms if tokens(p.name) & {"amount", "amt", "total", "sales", "value", "price", "pay",
                                                        "revenue", "quantity", "qty"}), None)
    if amt is None and ms:
        amt = max(ms, key=lambda p: abs(p.mean or 0)).name
    return best[1], amt


# --------------------------------------------------------------------------- features
def _features(con, spec) -> tuple[pd.DataFrame, list[str], list[str]]:
    con.execute(f"CREATE OR REPLACE TEMP TABLE __u AS {spec['sql']}")
    has_t = con.execute("SELECT count(t) > 0 AND count(*) FILTER (WHERE hour(t) <> 0 OR minute(t) <> 0) > 0, count(t) > 0 FROM __u").fetchone()
    has_s = con.execute("SELECT count(s) > 0 FROM __u").fetchone()[0]
    parts = ["ent", "count(*) AS n"]
    feats = [("ln_rows", "ln(count(*))", "rows")]
    if has_t[1]:
        feats.append(("ln_days", "ln(1 + count(DISTINCT CAST(t AS DATE)))", "active days"))
        feats.append(("ln_span", "ln(1 + date_diff('day', min(t), max(t)))", "days between first and last row"))
        feats.append(("weekend", "avg(CASE WHEN isodow(t) >= 6 THEN 1.0 ELSE 0.0 END)", "weekend share"))
    if has_t[0]:
        feats.append(("night", "avg(CASE WHEN hour(t) < 6 THEN 1.0 ELSE 0.0 END)", "night share (00-06)"))
    if has_s:
        feats.append(("amt", "avg(ln(1 + abs(s)))", "typical amount (log)"))
        feats.append(("amt_sd", "coalesce(stddev_samp(ln(1 + abs(s))), 0)", "amount spread (log)"))
        feats.append(("round", "avg(CASE WHEN abs(s) >= 1000 AND abs(s) % 1000 = 0 THEN 1.0 "
                               "WHEN abs(s) >= 10 AND abs(s) < 1000 AND abs(s) % 10 = 0 THEN 1.0 ELSE 0.0 END)",
                      "round-amount share"))
        if spec.get("signed"):
            feats.append(("in_share", "avg(CASE WHEN s > 0 THEN 1.0 ELSE 0.0 END)", "share of rows that are money in"))
    if spec.get("edges") == "cp":
        feats.append(("ln_cp", "ln(1 + count(DISTINCT cp))", "distinct counterparties"))
    for c, col in spec.get("cats", {}).items():
        top = [r[0] for r in con.execute(f"SELECT {c} FROM __u WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 6").fetchall()]
        labels = spec.get("labels", {}).get(c, {})
        for i, v in enumerate(top):
            vv = str(v).replace("'", "''")
            feats.append((f"{c}_{i}", f"avg(CASE WHEN {c} = '{vv}' THEN 1.0 ELSE 0.0 END)",
                          f"share {col} = {labels.get(str(v), v)}"))
        feats.append((f"{c}_n", f"ln(greatest(count(DISTINCT {c}), 1))", f"distinct {col} values"))
    sel = ", ".join(parts + [f"{e} AS {k}" for k, e, _ in feats])
    df = con.execute(f"""SELECT {sel} FROM __u WHERE ent IS NOT NULL GROUP BY ent
                         ORDER BY n DESC, ent LIMIT {MAX_ENTITIES}""").df()
    return df, [k for k, _, _ in feats], [d for _, _, d in feats]


# --------------------------------------------------------------------------- learning
def _sig(X, digits: int = 10):
    """Round to significant digits. Sums over many rows differ in their last bits depending on how
    DuckDB's threads split the work; rounding keeps that noise out of the clustering."""
    X = np.asarray(X, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        mag = np.where(np.isfinite(X) & (X != 0), np.floor(np.log10(np.abs(X))), 0)
        f = 10.0 ** (digits - 1 - mag)
        return np.where(np.isfinite(X), np.round(X * f) / f, X)


def _scale(X):
    X = _sig(X)
    med = np.nanmedian(X, 0)
    q1, q3 = np.nanpercentile(X, 25, 0), np.nanpercentile(X, 75, 0)
    sd = np.nanstd(X, 0)
    s = np.where(q3 - q1 > 1e-9, (q3 - q1) / 1.349, np.where(sd > 1e-9, sd, 1.0))
    Z = np.clip((X - med) / s, -5, 5)
    return np.nan_to_num(Z), med, s


def _kmeans(Z, k, rng, init=None, iters=30):
    if init is None:
        c = [Z[rng.integers(len(Z))]]
        for _ in range(1, k):
            d = np.min(((Z[:, None, :] - np.array(c)[None]) ** 2).sum(2), 1)
            p = d / d.sum() if d.sum() > 0 else None
            c.append(Z[rng.choice(len(Z), p=p)])
        C = np.array(c)
    else:
        C = init.copy()
    for _ in range(iters):
        lab = _assign(Z, C)
        newC = np.array([Z[lab == j].mean(0) if np.any(lab == j) else C[j] for j in range(len(C))])
        if np.allclose(newC, C):
            break
        C = newC
    lab = _assign(Z, C)
    return lab, C, float(((Z - C[lab]) ** 2).sum())


def _assign(Z, C, chunk=50_000):
    out = np.empty(len(Z), dtype=int)
    for i in range(0, len(Z), chunk):
        z = Z[i:i + chunk]
        out[i:i + chunk] = np.argmin(((z[:, None, :] - C[None]) ** 2).sum(2), 1)
    return out


def _silhouette(Z, lab):
    k = lab.max() + 1
    if k < 2:
        return -1
    D = np.sqrt(((Z[:, None, :] - Z[None]) ** 2).sum(2))
    s = []
    for i in range(len(Z)):
        own = lab == lab[i]
        if own.sum() <= 1:
            s.append(0.0); continue
        a = D[i, own].sum() / (own.sum() - 1)
        b = min(D[i, lab == j].mean() for j in range(k) if j != lab[i] and np.any(lab == j))
        s.append((b - a) / max(a, b, 1e-12))
    s = np.array(s)
    # Macro average: every class counts the same, so a small tight group (mules, scanners) is not
    # drowned out by one big loose class.
    return float(np.mean([s[lab == j].mean() for j in range(k) if np.any(lab == j)]))


def _learn(Z, rng, kmax=6):
    n = len(Z)
    idx = rng.choice(n, min(n, LEARN_SAMPLE), replace=False) if n > LEARN_SAMPLE else np.arange(n)
    S = Z[idx]
    sil_idx = idx[: min(len(idx), 1500)]
    best = None
    for k in range(2, min(kmax, max(2, n // 10)) + 1):
        runs = [_kmeans(S, k, np.random.default_rng(7 + r)) for r in range(3)]
        lab, C, inertia = min(runs, key=lambda x: x[2])
        full_lab = _assign(Z[sil_idx], C)
        sizes = np.bincount(full_lab, minlength=k)
        if sizes.min() < max(2, 0.005 * len(sil_idx)):
            sil = -1
        else:
            sil = _silhouette(Z[sil_idx], full_lab)
        if best is None or sil > best[0] + 0.02:  # prefer fewer classes unless clearly better
            best = (sil, k, C)
    return best


def classify_entities(ds: Dataset, spec: dict, max_iter: int = 4, top: int = 12) -> dict | None:
    con = ds.con
    df, keys, desc = _features(con, spec)
    if len(df) < 20:
        con.execute("DROP TABLE IF EXISTS __u")
        return None
    X = df[keys].to_numpy(dtype=float)
    Z, med, sc = _scale(X)
    rng = np.random.default_rng(7)
    sil, k, C = _learn(Z, rng)
    if sil < 0.25:
        # Silhouette under 0.25 means no clear split of the bulk: start from one class.
        k, C = 1, Z.mean(0, keepdims=True)
    # Learn on a sample of entities (bounded time and memory), then assign everyone.
    L = np.sort(rng.choice(len(Z), LEARN_ENTITIES, replace=False)) if len(Z) > LEARN_ENTITIES else np.arange(len(Z))
    min_group = max(5, int(0.002 * len(L)))

    def fit(Zf, lab_l):
        lab_l, found = _peel(Zf[L], _compact(lab_l), min_group, rng)
        Cc = np.array([Zf[L][lab_l == j].mean(0) for j in range(lab_l.max() + 1)])
        return _assign(Zf, Cc), found
    lab, found = fit(Z, _assign(Z[L], C))
    k = int(lab.max() + 1)
    history = [{"iteration": 0, "uses": "behaviour only", "classes": k, "changed": None,
                "silhouette": round(sil, 3), "classes_found_among_misfits": found}]
    ent_index = {e: i for i, e in enumerate(df["ent"])}
    edges = _edges(con, spec, ent_index)
    Zn = Z
    base_desc, base_keys = list(desc), list(keys)
    if edges is not None and len(edges[0]):
        a, b, w = edges
        W = _norm_adj(a, b, w, len(Z))
        nbr = W @ Z  # counterparties' average behaviour: needs no classes, so it works from iteration 1
        for it in range(1, max_iter + 1):
            Zn = np.hstack([Z, 0.7 * nbr, 2.0 * (W @ np.eye(k)[lab])])  # + share of counterparties per class
            ZL, labL = Zn[L], lab[L]
            init = np.array([ZL[labL == j].mean(0) if np.any(labL == j) else Zn[lab == j].mean(0) for j in range(k)])
            new_l, _, _ = _kmeans(ZL, k, rng, init=init)
            new_lab, found = fit(Zn, new_l)
            changed = _changed(lab, new_lab)
            nk = int(new_lab.max() + 1)
            history.append({"iteration": it, "uses": "behaviour + who they deal with", "classes": nk,
                            "changed": changed, "classes_found_among_misfits": found})
            same_k = nk == k
            lab, k = _compact(new_lab), int(_compact(new_lab).max() + 1)
            if same_k and changed <= max(1, 0.01 * len(Z)):
                break
        # Describe with interpretable values: counterparties' raw averages and their final classes.
        Wraw = W @ X
        shares = W @ np.eye(k)[lab] if k > 1 else np.zeros((len(Z), 0))
        X = np.hstack([X, Wraw, shares])
        desc = base_desc + [f"counterparties' {d}" for d in base_desc] + \
            [f"share of counterparties in class {j + 1}" for j in range(k)]
        keys = base_keys + [f"cp_{x}" for x in base_keys] + [f"cp_class_{j + 1}" for j in range(k)]
    # Stable class numbering: biggest first
    order = np.argsort(-np.bincount(lab, minlength=k), kind="stable")
    remap = np.empty(k, dtype=int)
    remap[order] = np.arange(k)
    lab = remap[lab]
    if k > 1 and X.shape[1] > len(base_keys) * 2:
        X[:, -k:] = X[:, -k:][:, order]
    classes = _describe(df, X, keys, desc, lab, k, top)
    anomalies = _entity_anomalies(df, Zn, lab, X, keys, desc, top)
    con.execute("DROP TABLE IF EXISTS __u")
    return {"entity": spec["name"], "source": spec["kind"], "entities": int(len(df)),
            "entities_capped": len(df) >= MAX_ENTITIES, "classes_found": int(k), "iterations": history,
            "converged": len(history) == 1 or (history[-1]["changed"] or 0) <= max(1, 0.01 * len(df)),
            "classes": classes, "entities_fitting_no_class": anomalies["count"], "outliers": anomalies["top"],
            "features": desc}


def _compact(lab):
    u, inv = np.unique(lab, return_inverse=True)
    return inv.astype(int)


def _peel(Z, lab, min_group, rng, rounds=4):
    """Find classes the first pass missed: entities that fit their class badly and fit each other well.

    k-means splits the bulk of the data and swallows small, tight groups (mules, scanners, a
    platform's own accounts). So: flag entities far from their class centre (robust distance),
    cluster the misfits among themselves, and keep every misfit group that is much tighter
    than its distance to the old class. Then re-assign everyone and repeat until nothing new appears.
    """
    added_total = 0
    for _ in range(rounds):
        k = lab.max() + 1
        C = np.array([Z[lab == j].mean(0) for j in range(k)])
        d = np.sqrt(((Z - C[lab]) ** 2).sum(1))
        mis = np.zeros(len(Z), bool)
        for j in range(k):
            m = lab == j
            if m.sum() < 10:
                continue
            med = np.median(d[m])
            mad = np.median(np.abs(d[m] - med)) * 1.4826
            mis |= m & (d > med + 4 * max(mad, 0.25))
        M = np.where(mis)[0]
        if len(M) < min_group:
            break
        ZM = Z[M]
        best = (np.zeros(len(M), int), -1.0)
        for kk in range(2, min(5, len(M) // min_group) + 1):
            sl, _, _ = _kmeans(ZM, kk, np.random.default_rng(11 + kk))
            sil = _silhouette(ZM[:1500], sl[:1500]) if len(M) > 1 else -1
            if sil > max(best[1], 0.25):
                best = (sl, sil)
        sub = best[0]
        new = []
        for g in range(sub.max() + 1):
            gi = np.where(sub == g)[0]
            if len(gi) < min_group:
                continue
            c = ZM[gi].mean(0)
            tight = np.sqrt(((ZM[gi] - c) ** 2).sum(1)).mean()
            if tight < 0.5 * d[M[gi]].mean():
                new.append((len(gi), c))
        # at most three new classes per round, largest first, so real structure wins over noise
        new = [c for _, c in sorted(new, key=lambda x: -x[0])][: max(0, min(3, MAX_CLASSES - k))]
        if not new:
            break
        added_total += len(new)
        lab, _, _ = _kmeans(Z, k + len(new), rng, init=np.vstack([C] + new))
        lab = _compact(lab)
    return _merge(Z, lab), added_total


def _merge(Z, lab, min_sil=0.25, per_class=300):
    """Merge pairs of classes that are not really apart (pairwise silhouette under min_sil)."""
    while lab.max() >= 1:
        k = lab.max() + 1
        pick = {j: np.where(lab == j)[0][:per_class] for j in range(k)}
        worst = None
        for i in range(k):
            for j in range(i + 1, k):
                idx = np.r_[pick[i], pick[j]]
                sl = (lab[idx] == j).astype(int)
                sil = _silhouette(Z[idx], sl)
                if worst is None or sil < worst[0]:
                    worst = (sil, i, j)
        if worst[0] >= min_sil:
            break
        lab = _compact(np.where(lab == worst[2], worst[1], lab))
    return lab


def _norm_adj(a, b, w, n):
    """Row-normalised weighted adjacency as a sparse-ish matrix product helper."""
    deg = np.zeros(n)
    np.add.at(deg, a, w)

    class _W:
        def __matmul__(self, M):
            out = np.zeros((n, M.shape[1]))
            np.add.at(out, a, w[:, None] * M[b])
            return out / np.maximum(deg, 1e-12)[:, None]
    return _W()


def _changed(old, new) -> int:
    """Entities whose class changed, after matching new classes to old ones by overlap."""
    ko, kn = old.max() + 1, new.max() + 1
    T = np.zeros((kn, ko), int)
    np.add.at(T, (new, old), 1)
    same = 0
    used = set()
    for i, j in sorted(((i, j) for i in range(kn) for j in range(ko)), key=lambda x: -T[x]):
        if i in {u[0] for u in used} or j in {u[1] for u in used}:
            continue
        used.add((i, j))
        same += T[i, j]
    return int(len(old) - same)


def _edges(con, spec, ent_index):
    e = spec.get("edges")
    if e is None:
        return None
    if isinstance(e, str):
        df = con.execute("SELECT ent, cp, count(*) w FROM __u WHERE cp IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2").df()
    else:
        df = pd.DataFrame(e, columns=["ent", "cp", "w"]) if len(e) else pd.DataFrame(columns=["ent", "cp", "w"])
        df = pd.concat([df, df.rename(columns={"ent": "cp", "cp": "ent"})], ignore_index=True)
    a = df["ent"].map(ent_index)
    b = df["cp"].map(ent_index)
    ok = a.notna() & b.notna()
    return a[ok].to_numpy(int), b[ok].to_numpy(int), df["w"][ok].to_numpy(float)


def _describe(df, X, keys, desc, lab, k, top):
    n = df["n"].to_numpy()
    allmed = np.nanmedian(X, 0)
    scale = np.nanstd(X, 0) + 1e-9
    out = []
    for j in range(k):
        m = lab == j
        cm = np.nanmedian(X[m], 0) if m.any() else allmed
        cmean = np.nanmean(X[m], 0) if m.any() else allmed
        gap = np.abs(cmean - np.nanmean(X, 0)) / scale
        traits = []
        for f in np.argsort(-gap)[:4]:
            if gap[f] < 0.5:
                break
            traits.append({"trait": desc[f], "class": _fmt(keys[f], cmean[f], cm[f]),
                           "everyone": _fmt(keys[f], np.nanmean(X[:, f]), allmed[f]), "strength": round(float(gap[f]), 2)})
        members = df.loc[m].sort_values(["n", "ent"], ascending=[False, True])["ent"]
        ex = members.head(5).tolist()
        ins = keys.index("in_share") if "in_share" in keys else None
        nm = _name(traits, float(cmean[ins]) if ins is not None else None,
                   float(np.nanmean(X[:, ins])) if ins is not None else None)
        out.append({"class": j + 1, "name": nm, "entities": int(m.sum()),
                    "rows": int(n[m].sum()), "traits": traits, "examples": ex,
                    "members": members.head(MEMBERS_LIMIT).tolist()})
    return out


def _fmt(key, mean, med):
    if key.startswith("cp_") and not key.startswith("cp_class_"):
        return _fmt(key[3:], mean, med)  # counterparties' average of a trait: same units as the trait
    if key.startswith("ln_"):
        return f"median {np.expm1(med) if key != 'ln_rows' else np.exp(med):,.0f}"
    if key in ("amt",):
        return f"median {np.expm1(med):,.2f}"
    if key == "amt_sd" or key.endswith("_n"):
        return f"{mean:.2f}" if key == "amt_sd" else f"median {np.exp(med):,.0f}"
    return f"{100 * mean:.0f}%"


def _name(traits, in_share=None, overall_in=None):
    bits = []
    if in_share is not None and overall_in is not None and 0.1 < overall_in < 0.9:
        if in_share >= 0.95:
            bits.append("money in only")
        elif in_share <= 0.05:
            bits.append("money out only")
    for t in traits:
        if len(bits) >= 2:
            break
        if t["trait"] == "share of rows that are money in" and bits:
            continue
        c, e = t["class"], t["everyone"]
        hi = _num(c) > _num(e)
        d = t["trait"]
        if d.startswith("share ") and "=" in d:
            bits.append(("mostly " if hi else "rarely ") + d.split("=", 1)[1].strip()[:70])
        elif d == "share of rows that are money in":
            bits.append("money in" if hi else "money out")
        elif d.startswith("distinct "):
            bits.append(("many " if hi else "few ") + d[len("distinct "):])
        else:
            bits.append(("high " if hi else "low ") + d)
    return ", ".join(bits) if bits else "typical"


def _num(s):
    try:
        return float(str(s).replace("median", "").replace("%", "").replace(",", "").strip())
    except ValueError:
        return 0.0


def _entity_anomalies(df, Z, lab, X, keys, desc, top):
    C = np.array([Z[lab == j].mean(0) if np.any(lab == j) else np.zeros(Z.shape[1]) for j in range(lab.max() + 1)])
    d = np.sqrt(((Z - C[lab]) ** 2).sum(1))
    flag = np.zeros(len(Z), bool)
    for j in range(len(C)):
        m = lab == j
        if m.sum() < 10:
            continue
        med = np.median(d[m])
        mad = np.median(np.abs(d[m] - med)) * 1.4826
        flag |= m & (d > med + 6 * max(mad, 0.25))
    idx = np.where(flag)[0]
    idx = idx[np.argsort(-d[idx])][:top]
    res = []
    for i in idx:
        j = lab[i]
        dev = np.abs(Z[i] - C[j])[: len(keys)]
        f = np.argsort(-dev)[:3]
        res.append({"entity": df["ent"].iloc[i], "rows": int(df["n"].iloc[i]), "nearest_class": int(j + 1),
                    "distance": round(float(d[i]), 2),
                    "why": [{"trait": desc[x], "value": _fmt(keys[x], X[i, x], X[i, x])} for x in f]})
    return {"count": int(flag.sum()), "top": res}


# --------------------------------------------------------------------------- rows
def unusual_rows(ds: Dataset, spec: dict, top: int = 15) -> dict | None:
    """Rows whose amount is far from what is normal for their kind (template or category)."""
    if not spec.get("cats"):
        return None
    con = ds.con
    con.execute(f"CREATE OR REPLACE TEMP TABLE __u AS {spec['sql']}")
    c = "c0"
    labels = spec.get("labels", {}).get(c, {})
    r = con.execute(f"""WITH x AS (SELECT {c} kind, ent, t, s, ln(1 + abs(s)) l FROM __u WHERE s IS NOT NULL AND s <> 0 AND {c} IS NOT NULL),
        st AS (SELECT kind, median(l) m, count(*) n FROM x GROUP BY 1 HAVING count(*) >= 30),
        sd AS (SELECT x.kind, median(abs(l - m)) * 1.4826 mad FROM x JOIN st USING (kind) GROUP BY 1),
        z AS (SELECT x.*, (l - st.m) / sd.mad AS z FROM x JOIN st USING (kind) JOIN sd USING (kind) WHERE sd.mad > 0)
        SELECT kind, ent, t::VARCHAR at_time, s amount, round(z, 2) z FROM z WHERE abs(z) > 6 ORDER BY abs(z) DESC, kind, ent, t, s""").df()
    con.execute("DROP TABLE IF EXISTS __u")
    by = r.groupby("kind").size().sort_values(ascending=False) if len(r) else pd.Series(dtype=int)
    r["kind"] = [labels.get(str(v), v) for v in r["kind"]]
    return {"kind_column": spec["cats"][c], "rows": int(len(r)),
            "by_kind": [{"kind": labels.get(str(kk), kk), "rows": int(v)} for kk, v in by.head(top).items()],
            "top": r.head(top).to_dict("records")}
