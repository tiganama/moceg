"""Structural fingerprints of free-text columns (no keyword lists, no AI).

Bank descriptions, log messages, URLs and product codes are usually a few fixed
templates with variable slots: ``TRSF CR | 1234567890 JOHN SMITH``. This module
learns those templates from the data itself:

1. Each value is split into tokens: word runs, numbers, punctuation, hex and id codes.
2. Values with the same token shape form a group. Inside a group, a slot whose values
   are few and frequent is literal text (a keyword); a slot with many values is a
   variable (a name, an account, a reference). Groups split on literal slots, recursively.
3. Variable slots get a shared prefix where one exists (``VA 8808{n:8}``), and their
   recurring values are reported: they are the parties, accounts and codes in the text.
4. Templates compile to RE2 regexes, so DuckDB assigns every row of the full table to a
   template and pulls out its party slot, without loading the table into Python.

Everything is learned on a frequency-weighted sample of distinct values, so memory stays
bounded on large files.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field


from .engine import Dataset, qi

_WORD = r"[^\W\d_]+(?:['.&][^\W\d_]+)*\.?"
_HEX = re.compile(r"^(?=.*\d)(?=.*[A-F])[0-9A-F]{16,}$")
_CODE = re.compile(r"^(?=.*\d)(?=.*[^\W\d_])[^\W_]{8,}$")
_SUB = re.compile(r"((?=[0-9A-F]*\d)(?=[0-9A-F]*[A-F])[0-9A-F]{16,}(?![^\W_]))"   # hex hash
                  r"|([^\W\d_]+\d[^\W_]*|\d+[^\W\d_][^\W_]*)"                   # code: letters and digits mixed
                  rf"|({_WORD})|(\d+)|(\S)")

# RE2 pieces used to apply learned templates inside DuckDB
_RE_WORD = r"\pL+(?:['.&]\pL+)*\.?"
_RE_TEXT = rf"{_RE_WORD}(?:\s+{_RE_WORD})*"


@dataclass
class Slot:
    kind: str            # W word run, N number, P punctuation, H hex, C code
    key: str             # shape key (number length bucket or the punctuation char)
    space: bool          # whitespace before this slot
    literal: str | None = None   # fixed text, when the slot is a keyword
    prefix: str = ""     # fixed leading text of a variable slot
    suffix: str = ""

    def label(self) -> str:
        if self.literal is not None:
            return self.literal
        if self.kind == "W":
            core = "{text}"
        elif self.kind == "N":
            n = self.key[1:]
            if n.isdigit() and self.prefix:
                core = "{n:%d}" % (int(n) - len(self.prefix))
            else:
                core = "{n:%s}" % n if n.isdigit() else "{n}"
        elif self.kind == "H":
            core = "{hex}"
        elif self.kind == "C":
            core = "{code}"  # prefix, if any, is added below
        else:
            core = self.key
        sep = " " if self.kind == "W" else ""
        return (self.prefix + sep if self.prefix and self.kind == "W" else self.prefix) + core + \
            (sep + self.suffix if self.suffix else "")

    def regex(self, capture: bool = False) -> str:
        """RE2 pattern of this slot. With capture=True the variable part is a group: fixed words around a
        name ("BUYER DEPOSIT ... REF") stay outside it, so the same name reads the same in every template."""
        if self.literal is not None:
            return re.escape(self.literal).replace(r"\ ", r"\s+")
        if self.kind == "W":
            body = f"({_RE_TEXT})" if capture else _RE_TEXT
            if self.prefix:
                body = re.escape(self.prefix).replace(r"\ ", r"\s+") + r"\s+" + body
            if self.suffix:
                body = body + r"\s+" + re.escape(self.suffix).replace(r"\ ", r"\s+")
            return body
        if capture:
            return f"({self.regex()})"  # a number or code keeps its fixed leading digits: they are part of it
        if self.kind == "N":
            n = self.key[1:]
            if n.isdigit():
                rest = int(n) - len(self.prefix)
                return re.escape(self.prefix) + r"\d{%d}" % rest
            return r"\d{1,5}"
        if self.kind == "H":
            return r"[0-9A-F]{16,}"
        if self.kind == "C":
            return re.escape(self.prefix) + r"[\pL\d]+"
        return re.escape(self.key)


def _tokens(value: str) -> list[tuple[str, str, str, bool]]:
    """(kind, key, text, space_before) per token; consecutive words merge into one run."""
    out: list[list] = []
    first_chunk = True
    for chunk in value.split():
        space = not first_chunk
        first_chunk = False
        if _HEX.match(chunk):
            out.append(["H", "H", chunk, space]); continue
        if _CODE.match(chunk) and sum(1 for a, b in zip(chunk, chunk[1:]) if a.isdigit() != b.isdigit()) >= 3:
            out.append(["C", "C", chunk, space]); continue
        for m in _SUB.finditer(chunk):
            sp = space and m.start() == 0
            h, code, word, num, punct = m.groups()
            if h:
                out.append(["H", "H", h, sp])
            elif code:
                out.append(["C", "C", code, sp])
            elif word:
                if out and out[-1][0] == "W" and sp:
                    out[-1][2] += " " + word
                else:
                    out.append(["W", "W", word, sp])
            elif num:
                out.append(["N", f"N{len(num)}" if len(num) >= 6 else "N", num, sp])
            else:
                out.append(["P", punct, punct, sp])
    return [tuple(t) for t in out]


@dataclass
class Template:
    slots: list[Slot]
    rows: int
    distinct: int
    examples: list[str]
    slot_values: dict[int, Counter] = field(default_factory=dict)
    party_slot: int | None = None
    shape: tuple = ()

    def label(self) -> str:
        s = ""
        for i, sl in enumerate(self.slots):
            s += (" " if sl.space and i else "") + sl.label()
        return s

    def regex(self) -> str:
        parts = []
        for i, sl in enumerate(self.slots):
            if i:
                parts.append(r"\s+" if sl.space else (r"\s*" if sl.kind == "P" or self.slots[i - 1].kind == "P" else ""))
            parts.append(f"(?:{sl.regex(capture=i == self.party_slot)})")
        return "^" + "".join(parts) + "$"

    def literal_count(self) -> int:
        """Specificity: fixed characters in the template (tried first when applying)."""
        return sum(len(s.literal or "") + len(s.prefix) + len(s.suffix) for s in self.slots if s.kind != "P")


def _common_words(vals: Counter, total: int, from_end: bool) -> str:
    """Leading (or trailing) words shared by >= 90% of the weight, leaving at least one word."""
    split = {v: v.split() for v in vals}
    k = 0
    while True:
        cnt = Counter()
        for v, w in vals.items():
            ws = split[v]
            if len(ws) > k + 1:
                cnt[ws[-1 - k] if from_end else ws[k]] += w
        if not cnt:
            break
        word, wt = cnt.most_common(1)[0]
        if wt < 0.9 * total:
            break
        k += 1
        if k >= 4:
            break
    if not k:
        return ""
    best = Counter()
    for v, w in vals.items():
        ws = split[v]
        if len(ws) > k:
            best[" ".join(ws[-k:] if from_end else ws[:k])] += w
    return best.most_common(1)[0][0] if best else ""


def _common_digits(vals: Counter, total: int, length: int) -> str:
    if len(vals) < 10:
        return ""
    k = 0
    while k < length - 3:
        cnt = Counter()
        for v, w in vals.items():
            cnt[v[: k + 1]] += w
        p, wt = cnt.most_common(1)[0]
        if wt < 0.9 * total:
            break
        k += 1
    if k < 2:
        return ""
    cnt = Counter()
    for v, w in vals.items():
        cnt[v[:k]] += w
    return cnt.most_common(1)[0][0]


class Fingerprinter:
    def __init__(self, min_rows: int = 3, literal_share: float = 0.02, max_literals: int = 15, max_depth: int = 6):
        self.min_rows = min_rows
        self.literal_share = literal_share
        self.max_literals = max_literals
        self.max_depth = max_depth

    def fit(self, values: list[str], counts: list[int]) -> list[Template]:
        toks = [_tokens(v) for v in values]
        groups: dict[tuple, list[int]] = defaultdict(list)
        for i, t in enumerate(toks):
            if t:
                groups[tuple((k, key) for k, key, _, _ in t)].append(i)
        out: list[Template] = []
        for shape, idx in groups.items():
            self._split(shape, idx, toks, values, counts, {}, 0, out)
        out.sort(key=lambda t: (-t.rows, t.label()))
        return out

    def _split(self, shape, idx, toks, values, counts, fixed: dict, depth: int, out: list):
        total = sum(counts[i] for i in idx)
        thr = max(self.min_rows, self.literal_share * total)

        def rem(i, j):
            v = toks[i][j][2]
            f = fixed.get(j)
            if isinstance(f, tuple):
                return v[len(f[1]):].strip()
            return v

        decisions = {}
        for j, (kind, _) in enumerate(shape):
            f = fixed.get(j, "_free")
            if kind == "P" or not (f == "_free" or (isinstance(f, tuple) and f[2])):
                continue
            c = Counter()
            for i in idx:
                c[rem(i, j)] += counts[i]
            freq = {v: w for v, w in c.items() if w >= thr}
            cover = sum(freq.values())
            cap = self.max_literals if kind in ("W", "C") else 3  # many repeated numbers are periods or ids, not keywords
            if kind in ("W", "N", "C") and freq and len(freq) <= cap and cover >= 0.9 * total \
                    and (len(c) <= cap * 2 or len(freq) == 1):
                decisions[j] = ("literal", freq, c)
                continue
            if kind == "W":
                # Self-refining split: words that start many values are keywords of their own sub-template
                # ("INTERNAL FUND TRANSFER", "LOAN RECOVERY"), learned one word at a time.
                fw = Counter()
                for v, w in c.items():
                    if v:
                        fw[v.split(" ", 1)[0]] += w
                F = {x: w for x, w in fw.items() if w >= max(thr, 0.02 * total)}
                fc = sum(F.values())
                # Keywords lead on to a fixed next word ("LOAN" -> "RECOVERY"); names do not ("JOHN" -> any
                # surname). Split only when the frequent first words mostly have a predictable continuation.
                nxt: dict[str, Counter] = defaultdict(Counter)
                for v, w in c.items():
                    ws = v.split(" ", 2)
                    if ws[0] in F:
                        nxt[ws[0]][ws[1] if len(ws) > 1 else ""] += w
                conc = sum(max(nx.values()) for nx in nxt.values()) / max(fc, 1)
                if F and len(F) <= self.max_literals * 2 and fc >= 0.5 * total and conc >= 0.6 \
                        and not (len(F) == 1 and fc >= 0.98 * total and len(c) > 50):
                    decisions[j] = ("words", F, c)
                    continue
            decisions[j] = ("var", None, c)
        lit = [j for j, d in decisions.items() if d[0] == "literal"]
        wsplit = [j for j, d in decisions.items() if d[0] == "words"]
        if lit and depth < self.max_depth:
            j = lit[0]
            freq = decisions[j][1]
            pre = fixed[j][1] + " " if isinstance(fixed.get(j), tuple) else ""
            buckets: dict = defaultdict(list)
            for i in idx:
                v = rem(i, j)
                buckets[v if v in freq else None].append(i)
            for v, sub in buckets.items():
                f2 = dict(fixed)
                if v is None:
                    f2[j] = (fixed[j][0], fixed[j][1], False) if isinstance(fixed.get(j), tuple) else None
                else:
                    f2[j] = (pre + v).strip() if v or pre else v
                self._split(shape, sub, toks, values, counts, f2, depth + 1, out)
            return
        if wsplit and depth < self.max_depth + 6:
            j = wsplit[0]
            F = decisions[j][1]
            pre = fixed[j][1] + " " if isinstance(fixed.get(j), tuple) else ""
            buckets = defaultdict(list)
            for i in idx:
                r = rem(i, j)
                w0 = r.split(" ", 1)[0] if r else ""
                if not r:
                    key = ("lit", pre.strip())
                elif w0 in F:
                    key = ("lit", pre + w0) if r == w0 else ("pfx", pre + w0)
                else:
                    key = ("rest", pre.strip())
                buckets[key].append(i)
            for (kind_, text), sub in buckets.items():
                f2 = dict(fixed)
                if kind_ == "lit":
                    f2[j] = text
                elif kind_ == "pfx":
                    f2[j] = ("pfx", text, True)
                else:
                    f2[j] = ("pfx", text, False) if text else None
                self._split(shape, sub, toks, values, counts, f2, depth + 1, out)
            return
        # Build the template
        slots = []
        slot_values = {}
        for j, (kind, key) in enumerate(shape):
            sp = Counter(toks[i][j][3] for i in idx).most_common(1)[0][0]
            s = Slot(kind=kind, key=key, space=sp)
            if kind == "P":
                s.literal = key
            elif j in fixed and isinstance(fixed[j], str):
                s.literal = fixed[j]
            else:
                given = fixed[j][1] if isinstance(fixed.get(j), tuple) else ""
                c = Counter()
                for i in idx:
                    c[rem(i, j)] += counts[i]
                if len(c) == 1:
                    s.literal = (given + " " + next(iter(c))).strip()
                else:
                    if kind == "W":
                        common = _common_words(c, total, False)
                        if common:
                            c = Counter({_strip(v, common, False): w for v, w in c.items()})
                        s.prefix = (given + " " + common).strip()
                        s.suffix = _common_words(c, total, True)
                        if s.suffix:
                            c = Counter({_strip(v, s.suffix, True): w for v, w in c.items()})
                    elif kind == "N" and key[1:].isdigit():
                        s.prefix = _common_digits(c, total, int(key[1:]))
                    elif kind == "C":
                        s.prefix = _common_digits(c, total, min(len(v) for v in c) + 2)
                    slot_values[j] = c
            slots.append(s)
        ex = sorted(idx, key=lambda i: -counts[i])[:2]
        t = Template(slots=slots, rows=total, distinct=len(idx), examples=[values[i] for i in ex],
                     slot_values=slot_values, shape=shape)
        t.party_slot = _party_slot(t)
        out.append(t)


def _strip(v: str, part: str, from_end: bool) -> str:
    ws, ps = v.split(), part.split()
    if from_end and ws[-len(ps):] == ps and len(ws) > len(ps):
        return " ".join(ws[: -len(ps)])
    if not from_end and ws[: len(ps)] == ps and len(ws) > len(ps):
        return " ".join(ws[len(ps):])
    return v


def _party_slot(t: Template) -> int | None:
    """The variable slot that most looks like a counterparty: words that recur across rows."""
    best, score = None, 0.0
    for j, c in t.slot_values.items():
        kind = t.slots[j].kind
        if kind not in ("W", "N", "C") or len(c) < 2:
            continue
        if kind == "N" and (not t.slots[j].key[1:].isdigit() or int(t.slots[j].key[1:]) < 8):
            continue  # short numbers are amounts, counts, periods; accounts are long
        rec = t.rows / len(c)
        if rec < 1.2:
            continue
        sc = rec * (2.0 if kind == "W" else 1.5 if kind == "C" else 1.0)
        if sc > score:
            best, score = j, sc
    return best


def candidates(ds: Dataset, profiles, limit: int = 3) -> list[str]:
    """Text columns with internal structure worth fingerprinting."""
    out = []
    for p in profiles:
        if p.role not in ("text", "category", "account", "id") or p.distinct < 20:
            continue
        if not ds.types[p.name].upper().startswith("VARCHAR"):
            continue
        q = qi(p.name)
        avg_len, avg_tok = ds.con.execute(
            f"SELECT avg(length({q})), avg(length(regexp_replace({q}, '[^ |/:;,-]', '', 'g'))) "
            f"FROM (SELECT {q} FROM {ds.table} WHERE {q} IS NOT NULL LIMIT 20000)").fetchone()
        if (avg_len or 0) >= 10 and (avg_tok or 0) >= 1.5:
            out.append((float(avg_tok) * min(p.distinct, 10_000), p.name))
    out.sort(reverse=True)
    return [c for _, c in out[:limit]]


def _shape_template(shape, members: list[Template]) -> Template:
    """Catch-all for one token shape: keeps punctuation, every other slot variable."""
    sp = members[0].slots
    slots = [Slot(kind=k, key=key, space=sp[j].space, literal=key if k == "P" else None)
             for j, (k, key) in enumerate(shape)]
    ex = [e for m in members for e in m.examples][:2]
    return Template(slots=slots, rows=sum(m.rows for m in members), distinct=sum(m.distinct for m in members),
                    examples=ex, shape=shape)


def _on_column(sql: str, norm: str) -> str:
    """Rewrite an expression over the normalised text `v` so it can be used directly on the dataset."""
    for fn in ("regexp_full_match", "regexp_extract"):
        sql = sql.replace(f"{fn}(v, '", f"{fn}({norm}, '")
    return sql


def fingerprint_column(ds: Dataset, col: str, sample_values: int = 60_000, max_templates: int = 120,
                       top: int = 40) -> dict:
    q = qi(col)
    con = ds.con
    norm = f"upper(trim(CAST({q} AS VARCHAR)))"
    n_rows, n_distinct = con.execute(
        f"SELECT count({q}), approx_count_distinct({norm}) FROM {ds.table}").fetchone()
    # Frequency-weighted sample of distinct values: the most common values plus a random slice
    # of the rest, so rare-but-structured values still teach their template.
    df = con.execute(f"""WITH v AS (SELECT {norm} v, count(*) n FROM {ds.table} WHERE {q} IS NOT NULL GROUP BY 1)
        (SELECT v, n FROM v ORDER BY n DESC, v LIMIT {sample_values // 2})
        UNION
        (SELECT v, n FROM v ORDER BY hash(v), v LIMIT {sample_values // 2})""").df()
    # A fixed order: GROUP BY and UNION return rows in whatever order the threads finish, and the
    # templates learned must not depend on that (same file, same templates, on any machine).
    df = df[df["v"].str.len() > 0].sort_values(["n", "v"], ascending=[False, True], kind="stable").reset_index(drop=True)
    fp = Fingerprinter(min_rows=max(3, int(0.0005 * df["n"].sum())))
    temps = fp.fit(df["v"].tolist(), df["n"].astype(int).tolist())
    sampled_rows = int(df["n"].sum())
    if (n_distinct or 0) > 200_000:
        max_templates = min(max_templates, 40)  # each template is a regex over every distinct value
    keep = [t for t in temps if t.rows >= fp.min_rows][:max_templates]
    # Rows of rarer templates still get their token shape, so nothing falls through.
    rest: dict[tuple, list[Template]] = {}
    for t in temps[len(keep):]:
        rest.setdefault(t.shape, []).append(t)
    fallback = sorted((_shape_template(sh, ms) for sh, ms in rest.items()), key=lambda t: -t.rows)[:40]
    keep = keep + fallback
    # Apply on the full table, most specific template first.
    n_main = len(keep) - len(fallback)
    order = sorted(range(n_main), key=lambda i: (-keep[i].literal_count(), -keep[i].rows)) + list(range(n_main, len(keep)))
    cases, party, names = [], [], []
    for i in order:
        rx = keep[i].regex().replace("'", "''")
        cases.append(f"WHEN regexp_full_match(v, '{rx}') THEN {i + 1}")
        if keep[i].party_slot is not None:
            party.append(f"WHEN t = {i + 1} THEN regexp_extract(v, '{rx}', 1)")
        names.append(f"WHEN regexp_full_match(v, '{rx}') THEN "
                     + (f"regexp_extract(v, '{rx}', 1)" if keep[i].party_slot is not None else "NULL"))
    pattern_sql = f"CASE {' '.join(cases)} ELSE 0 END" if cases else "0"
    tname = f"__fp_{abs(hash(col)) % 10**8}"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE {tname} AS
        WITH d AS (SELECT {norm} v, count(*) n FROM {ds.table} WHERE {q} IS NOT NULL GROUP BY 1),
        a AS (SELECT v, n, {pattern_sql} t FROM d)
        SELECT v, n, t, {('CASE ' + ' '.join(party) + ' END') if party else 'NULL::VARCHAR'} party FROM a""")
    assigned = dict(con.execute(f"SELECT t, sum(n) FROM {tname} GROUP BY 1").fetchall())
    total = int(n_rows or 0)
    templates = []
    for i, t in enumerate(keep):
        rows = int(assigned.get(i + 1, 0))
        slots = []
        for j, c in t.slot_values.items():
            sl = t.slots[j]
            recurring = [[v, int(w)] for v, w in c.most_common(10) if w >= 3]
            slots.append({"slot": sl.label(), "distinct_in_sample": len(c), "recurring_values": recurring,
                          "is_party": j == t.party_slot})
        templates.append({"id": i + 1, "template": t.label(), "rows": rows,
                          "share_pct": round(100 * rows / max(total, 1), 3),
                          "examples": t.examples, "variable_slots": slots})
    templates.sort(key=lambda x: -x["rows"])
    other = int(assigned.get(0, 0))
    party_stats = con.execute(f"SELECT count(DISTINCT party), sum(n) FILTER (WHERE party IS NOT NULL) FROM {tname}").fetchone()
    return {
        "column": col, "rows": total, "distinct_values": int(n_distinct or 0),
        "templates_learned": len(temps), "templates_applied": len(keep),
        "rows_matched": total - other, "rows_unmatched": other,
        "coverage_pct": round(100 * (total - other) / max(total, 1), 2),
        "learned_from_rows": sampled_rows,
        "parties_found": int(party_stats[0] or 0), "rows_with_party": int(party_stats[1] or 0),
        "templates": templates[:top],
        # SQL on the dataset view, for drill-down and columns: the template id of a row, and the name in it.
        "template_sql": _on_column(pattern_sql, norm),
        "party_sql": _on_column(f"CASE {' '.join(names)} END", norm) if party else None,
        "_table": tname,
        "_names": {str(t["id"]): t["template"] for t in templates},   # every template, also past `top`
    }
