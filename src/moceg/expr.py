"""Moceg's formula language: Excel-like expressions compiled to DuckDB SQL.

Examples
    [Price] * [Quantity]
    ([Gross Pay] - [Deductions]) / [Hours]
    IF([Region] = "ID", [Subtotal] * 11%, 0)
    ROUND([Net] + [VAT], 2)

A formula pasted from a spreadsheet works too: a leading "=", ";" between arguments, column letters
and same-row cell references ("=(A2+B2)/389") are understood by `from_spreadsheet`.

Users never run Python or raw SQL: the parser only accepts the grammar below and
only emits whitelisted SQL, so a formula cannot read files or reach the network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .engine import qi


class FormulaError(ValueError):
    pass


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?%?|\.\d+%?)
  | (?P<col>\[[^\]]+\])
  | (?P<str>"[^"]*"|'[^']*')
  | (?P<op><=|>=|<>|!=|==|&&|\|\||[-+*/^%(),;<>=&])
  | (?P<name>[A-Za-z_][A-Za-z0-9_\.]*)
""", re.VERBOSE)

_ROW_ORDER = 'ORDER BY "__row"'


def _match(a: str, crit: str) -> str:
    """SUMIF-style test: a plain value means "equal"; text such as ">100" or "<>ID" is a comparison."""
    m = re.fullmatch(r"'(<=|>=|<>|=|<|>)(.*)'", crit, re.S)
    if not m:
        return f"({a} = {crit})"
    op, v = m.groups()
    try:
        return f"(TRY_CAST({a} AS DOUBLE) {op} {float(v)!r})"
    except ValueError:
        return f"(CAST({a} AS VARCHAR) {op} '{v}')"


def _away(a: list[str], fn: str) -> str:
    """ROUNDUP and ROUNDDOWN: away from zero and towards zero, as spreadsheets do."""
    f = f"power(10, {a[1] if len(a) > 1 else 0})"
    # The inner round removes binary noise, so 1.10 * 100 does not become 111.
    return f"(sign({a[0]}) * {fn}(round(abs({a[0]}) * {f}, 6)) / {f})"


def _over_if(fn: str, rng: str, crit: str, value: str) -> str:
    """Aggregate `value` over the rows that match. When the criterion is the same column, it means
    "rows with the same value as this row", as when =SUMIF(C:C,C2,J:J) is filled down."""
    if rng == crit:
        return f"{fn}({value}) OVER (PARTITION BY {rng})"
    if '"' in re.sub(r"'(?:[^']|'')*'", "", crit):
        raise FormulaError("The condition must be a fixed value, or the same column as the range. To look a value up "
                           "in another column or file, match the file instead")
    return f"{fn}({value}) FILTER (WHERE {_match(rng, crit)}) OVER ()"


# name -> (min args, max args, SQL template builder)
FUNCS = {
    "ROUND": (1, 2, lambda a: f"round({a[0]}, {a[1] if len(a) > 1 else 0})"),
    "ABS": (1, 1, lambda a: f"abs({a[0]})"),
    "SQRT": (1, 1, lambda a: f"sqrt({a[0]})"),
    "LN": (1, 1, lambda a: f"ln({a[0]})"),
    "LOG10": (1, 1, lambda a: f"log10({a[0]})"),
    "EXP": (1, 1, lambda a: f"exp({a[0]})"),
    "FLOOR": (1, 1, lambda a: f"floor({a[0]})"),
    "CEIL": (1, 1, lambda a: f"ceil({a[0]})"),
    "POWER": (2, 2, lambda a: f"power({a[0]}, {a[1]})"),
    "MOD": (2, 2, lambda a: f"({a[0]} % NULLIF({a[1]}, 0))"),
    "MIN": (1, 99, lambda a: f"least({', '.join(a)})"),
    "MAX": (1, 99, lambda a: f"greatest({', '.join(a)})"),
    "IF": (3, 3, lambda a: f"(CASE WHEN {a[0]} THEN {a[1]} ELSE {a[2]} END)"),
    "COALESCE": (1, 99, lambda a: f"coalesce({', '.join(a)})"),
    "IFNULL": (2, 2, lambda a: f"coalesce({a[0]}, {a[1]})"),
    "ISNULL": (1, 1, lambda a: f"({a[0]} IS NULL)"),
    "LEN": (1, 1, lambda a: f"length(CAST({a[0]} AS VARCHAR))"),
    "UPPER": (1, 1, lambda a: f"upper({a[0]})"),
    "LOWER": (1, 1, lambda a: f"lower({a[0]})"),
    "CONCAT": (1, 99, lambda a: f"concat({', '.join(a)})"),
    "YEAR": (1, 1, lambda a: f"year(CAST({a[0]} AS TIMESTAMP))"),
    "MONTH": (1, 1, lambda a: f"month(CAST({a[0]} AS TIMESTAMP))"),
    "DAY": (1, 1, lambda a: f"day(CAST({a[0]} AS TIMESTAMP))"),
    "HOUR": (1, 1, lambda a: f"hour(CAST({a[0]} AS TIMESTAMP))"),
    "WEEKDAY": (1, 1, lambda a: f"isodow(CAST({a[0]} AS TIMESTAMP))"),
    "DAYS": (2, 2, lambda a: f"date_diff('day', CAST({a[1]} AS TIMESTAMP), CAST({a[0]} AS TIMESTAMP))"),
    # text: build groups from descriptions without scripts, e.g. IF(CONTAINS([Desc], "fee"), "Fee", "Other")
    "CONTAINS": (2, 2, lambda a: f"contains(upper(CAST({a[0]} AS VARCHAR)), upper({a[1]}))"),
    "STARTSWITH": (2, 2, lambda a: f"starts_with(upper(CAST({a[0]} AS VARCHAR)), upper({a[1]}))"),
    "ENDSWITH": (2, 2, lambda a: f"ends_with(upper(CAST({a[0]} AS VARCHAR)), upper({a[1]}))"),
    "MATCHES": (2, 2, lambda a: f"regexp_matches(CAST({a[0]} AS VARCHAR), {a[1]}, 'i')"),
    "EXTRACT": (2, 3, lambda a: f"nullif(regexp_extract(CAST({a[0]} AS VARCHAR), {a[1]}, {a[2] if len(a) > 2 else 0}, 'i'), '')"),
    "LEFT": (2, 2, lambda a: f"left(CAST({a[0]} AS VARCHAR), CAST({a[1]} AS INTEGER))"),
    "RIGHT": (2, 2, lambda a: f"right(CAST({a[0]} AS VARCHAR), CAST({a[1]} AS INTEGER))"),
    "MID": (3, 3, lambda a: f"substr(CAST({a[0]} AS VARCHAR), CAST({a[1]} AS INTEGER), CAST({a[2]} AS INTEGER))"),
    "TRIM": (1, 1, lambda a: f"trim(CAST({a[0]} AS VARCHAR))"),
    "REPLACE": (3, 3, lambda a: f"replace(CAST({a[0]} AS VARCHAR), {a[1]}, {a[2]})"),
    "TEXT": (1, 1, lambda a: f"CAST({a[0]} AS VARCHAR)"),
    "NUMBER": (1, 1, lambda a: f"TRY_CAST({a[0]} AS DOUBLE)"),
    "AND": (1, 99, lambda a: "(" + " AND ".join(a) + ")"),
    "OR": (1, 99, lambda a: "(" + " OR ".join(a) + ")"),
    "NOT": (1, 1, lambda a: f"(NOT {a[0]})"),
    "IFERROR": (2, 2, lambda a: f"coalesce({a[0]}, {a[1]})"),
    "ISBLANK": (1, 1, lambda a: f"({a[0]} IS NULL)"),
    "INT": (1, 1, lambda a: f"floor({a[0]})"),
    "ROUNDUP": (1, 2, lambda a: _away(a, "ceil")),
    "ROUNDDOWN": (1, 2, lambda a: _away(a, "floor")),
    "ROWSUM": (1, 99, lambda a: "(" + " + ".join(f"coalesce({x}, 0)" for x in a) + ")"),
    # whole column: one figure for every row, like =SUM(J:J)
    "SUM": (1, 1, lambda a: f"sum({a[0]}) OVER ()"),
    "AVERAGE": (1, 1, lambda a: f"avg({a[0]}) OVER ()"),
    "COUNT": (1, 1, lambda a: f"count({a[0]}) OVER ()"),
    "MEDIAN": (1, 1, lambda a: f"median({a[0]}) OVER ()"),
    "COLMIN": (1, 1, lambda a: f"min({a[0]}) OVER ()"),
    "COLMAX": (1, 1, lambda a: f"max({a[0]}) OVER ()"),
    "SUMIF": (3, 3, lambda a: _over_if("sum", a[0], a[1], a[2])),
    "AVERAGEIF": (3, 3, lambda a: _over_if("avg", a[0], a[1], a[2])),
    "COUNTIF": (2, 2, lambda a: _over_if("count", a[0], a[1], a[0])),
    # row order: carry-forward and running balances, in file order
    "PREV": (1, 2, lambda a: f"lag({a[0]}, {a[1] if len(a) > 1 else 1}) OVER (ORDER BY \"__row\")"),
    "NEXT": (1, 2, lambda a: f"lead({a[0]}, {a[1] if len(a) > 1 else 1}) OVER (ORDER BY \"__row\")"),
    "RUNNING_SUM": (1, 1, lambda a: f"sum({a[0]}) OVER (ORDER BY \"__row\" ROWS UNBOUNDED PRECEDING)"),
}


@dataclass
class _Tok:
    kind: str
    val: str
    pos: int


def _lex(src: str) -> list[_Tok]:
    out, i = [], 0
    while i < len(src):
        m = _TOKEN.match(src, i)
        if not m:
            raise FormulaError(f"Unexpected character {src[i]!r} at position {i + 1}")
        kind = m.lastgroup
        if kind != "ws":
            out.append(_Tok(kind, m.group(), i))
        i = m.end()
    out.append(_Tok("end", "", len(src)))
    return out


class _Parser:
    def __init__(self, src: str, columns: list[str]):
        self.t = _lex(src)
        self.i = 0
        self.cols = {c.lower(): c for c in columns}
        self.used: list[str] = []

    def peek(self, *vals):
        tok = self.t[self.i]
        return tok if (not vals or tok.val.upper() in vals) else None

    def take(self, val=None):
        tok = self.t[self.i]
        if val is not None and tok.val.upper() != val:
            raise FormulaError(f"Expected {val!r} at position {tok.pos + 1}, found {tok.val or 'end of formula'!r}")
        self.i += 1
        return tok

    def parse(self) -> str:
        e = self.or_()
        if self.t[self.i].kind != "end":
            tok = self.t[self.i]
            raise FormulaError(f"Unexpected {tok.val!r} at position {tok.pos + 1}")
        return e

    def or_(self):
        e = self.and_()
        while self.peek("OR", "||"):
            self.take(); e = f"({e} OR {self.and_()})"
        return e

    def and_(self):
        e = self.not_()
        while self.peek("AND", "&&"):
            self.take(); e = f"({e} AND {self.not_()})"
        return e

    def not_(self):
        if self.peek("NOT") and self.t[self.i + 1].val != "(":
            self.take(); return f"(NOT {self.not_()})"
        return self.cmp()

    def cmp(self):
        e = self.concat()
        tok = self.peek("=", "==", "!=", "<>", "<", "<=", ">", ">=")
        if tok:
            self.take()
            op = {"==": "=", "!=": "<>"}.get(tok.val, tok.val)
            e = f"({e} {op} {self.concat()})"
        return e

    def concat(self):
        e = self.add()
        while self.peek("&"):
            self.take(); e = f"concat({e}, {self.add()})"
        return e

    def add(self):
        e = self.mul()
        while self.peek("+", "-"):
            op = self.take().val
            e = f"({e} {op} {self.mul()})"
        return e

    def mul(self):
        e = self.pow()
        while self.peek("*", "/", "%"):
            op = self.take().val
            r = self.pow()
            e = f"({e} * {r})" if op == "*" else (f"({e} / NULLIF({r}, 0))" if op == "/" else f"({e} % NULLIF({r}, 0))")
        return e

    def pow(self):
        e = self.unary()
        if self.peek("^"):
            self.take(); e = f"power({e}, {self.pow()})"
        return e

    def unary(self):
        if self.peek("-"):
            self.take(); return f"(-{self.unary()})"
        if self.peek("+"):
            self.take(); return self.unary()
        return self.atom()

    def column(self, name: str, pos: int) -> str:
        c = self.cols.get(name.lower())
        if c is None:
            raise FormulaError(f"Unknown column {name!r} at position {pos + 1}")
        self.used.append(c)
        return f"{qi(c)}"

    def atom(self):
        tok = self.take()
        if tok.kind == "num":
            v = tok.val
            return repr(float(v[:-1]) / 100) if v.endswith("%") else v
        if tok.kind == "str":
            return "'" + tok.val[1:-1].replace("'", "''") + "'"
        if tok.kind == "col":
            return self.column(tok.val[1:-1].strip(), tok.pos)
        if tok.val == "(":
            e = self.or_(); self.take(")"); return e
        if tok.kind == "name":
            up = tok.val.upper()
            if up in ("TRUE", "FALSE"):
                return up
            if up == "NULL":
                return "NULL"
            if self.peek("("):
                if up not in FUNCS:
                    raise FormulaError(f"Unknown function {tok.val!r}")
                self.take("(")
                args = []
                if not self.peek(")"):
                    args.append(self.or_())
                    while self.peek(",", ";"):
                        self.take(); args.append(self.or_())
                self.take(")")
                lo, hi, build = FUNCS[up]
                if not lo <= len(args) <= hi:
                    raise FormulaError(f"{up} takes {lo}{'' if lo == hi else f' to {hi}'} argument(s), got {len(args)}")
                if any(" OVER (" in a for a in args) and " OVER (" in build(["0"] * len(args)):
                    raise FormulaError(f"{up} cannot be used around another whole-column or row-order function. "
                                       "Add the inner part as a column first")
                return build(args)
            return self.column(tok.val, tok.pos)
        raise FormulaError(f"Unexpected {tok.val or 'end of formula'!r} at position {tok.pos + 1}")


def compile_formula(formula: str, columns: list[str]) -> tuple[str, list[str]]:
    """Return (DuckDB SQL expression, columns used)."""
    src = formula.strip()
    if src.startswith("=") and not src.startswith("=="):
        src = " " + src[1:]  # as typed in a spreadsheet; the space keeps error positions right
    if not src.strip():
        raise FormulaError("Type a formula")
    p = _Parser(src, columns)
    sql = p.parse()
    return sql, list(dict.fromkeys(p.used))


def looks_across_rows(sql: str) -> bool:
    """True when compiled SQL needs other rows (SUM, SUMIF, PREV, ...), so it cannot stand in a WHERE clause."""
    return " OVER (" in sql


# --------------------------------------------------------------------------- formulas pasted from a spreadsheet
def column_letter(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


_QUOTED = re.compile(r"""("[^"]*"|'[^']*'|\[[^\]]*\])""")
_REF = r"\$?([A-Za-z]{1,3})\$?(\d+)"
_RANGE = re.compile(rf"(?<![\w.$]){_REF}\s*:\s*{_REF}(?![\w(])")
_WHOLE = re.compile(r"(?<![\w.$])\$?([A-Za-z]{1,3})\s*:\s*\$?([A-Za-z]{1,3})(?![\w(])")
_CELL = re.compile(rf"(?<![\w.$]){_REF}(?![\w(.])")
_BARE = re.compile(r"(?<![\w.])([A-Za-z]{1,3})(?![\w(.]|\s*\()")
_RESERVED = {"AND", "OR", "NOT", "TRUE", "NULL"}


def from_spreadsheet(formula: str, columns: list[str]) -> str:
    """Rewrite spreadsheet references into column names: "=(A2+B2)/389" -> "([Price] + ...)".

    Letters stand for the columns in order (A is the first). A column that is really called "A" wins over
    the letter. Cells must be on one row, because the formula runs down the whole table; a reference to a
    row above becomes PREV. Ranges work across a row (SUM(B2:D2)) and for whole columns (SUM(J:J)).
    """
    names = {c.lower() for c in columns}
    letters = {column_letter(i): c for i, c in enumerate(columns)}
    src = formula.strip()
    parts = _QUOTED.split(src)
    plain = parts[::2]
    if any(";" in x for x in plain):  # "IF(A2>0;A2*0,11;0)": semicolons between arguments, decimal commas
        plain = [re.sub(r"(\d),(\d)", r"\1.\2", x) for x in plain]
    is_cell = lambda m: f"{m.group(1)}{m.group(2)}".lower() not in names and m.group(1).upper() in letters  # noqa: E731
    rows = [int(m.group(2)) for x in plain for m in _CELL.finditer(x) if is_cell(m)]
    here = max(rows, default=0)

    def name(letter: str) -> str:
        c = letters.get(letter.upper())
        if c is None:
            raise FormulaError(f"There is no column {letter.upper()}: this table ends at column {column_letter(len(columns) - 1)}")
        if "]" in c:
            raise FormulaError(f"Column {c!r} has a ']' in its name, so a formula cannot use it")
        return f"[{c}]"

    def across(m):
        a, r1, b, r2 = m.groups()
        if r1 != r2:
            raise FormulaError(f"{m.group(0)} covers several rows. For a whole column write {a.upper()}:{a.upper()}; "
                               "for the row above use PREV")
        idx = list(letters)
        i, j = sorted((idx.index(a.upper()), idx.index(b.upper()))) if {a.upper(), b.upper()} <= set(idx) else (None, None)
        if i is None:
            name(a), name(b)
        return "\x00" + ", ".join(name(x) for x in idx[i:j + 1]) + "\x01"

    def cell(m):
        if not is_cell(m):
            return m.group(0)
        if "$" in m.group(0).lstrip("$"):
            raise FormulaError(f"{m.group(0)} points at one fixed cell. Type its value instead")
        back = here - int(m.group(2))
        return name(m.group(1)) if not back else f"PREV({name(m.group(1))}, {back})"

    def whole(m):
        if m.group(1).upper() != m.group(2).upper():
            raise FormulaError(f"{m.group(0)} covers several columns; use one column at a time")
        return m.group(1) if m.group(1).lower() in names else name(m.group(1))

    def bare(m):
        w = m.group(1)
        if w.lower() in names or w.upper() in _RESERVED or w.upper() not in letters:
            return w
        return name(w)

    def sub(rx, fn, text):
        """Replace outside the [names] that an earlier step wrote."""
        bits = _QUOTED.split(text)
        bits[::2] = [rx.sub(fn, b) for b in bits[::2]]
        return "".join(bits)

    out = []
    for x in plain:
        for rx, fn in ((_RANGE, across), (_WHOLE, whole), (_CELL, cell), (_BARE, bare)):
            x = sub(rx, fn, x)
        out.append(x)
    parts[::2] = out
    s = "".join(parts)
    s = re.sub(r"\bSUM\(\s*\x00([^\x01]*)\x01\s*\)", r"ROWSUM(\1)", s, flags=re.I)
    s = re.sub(r"\bAVERAGE\(\s*\x00([^\x01]*)\x01\s*\)", lambda m: f"(ROWSUM({m.group(1)}) / {m.group(1).count('], [') + 1})", s, flags=re.I)
    return s.replace("\x00", "").replace("\x01", "")
