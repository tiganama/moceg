"""Raw log files and plain text without a header row, read into columns.

The format is recognised from the first lines, never from a setting. A line that does not start a new
entry (a stack trace, a wrapped message) belongs to the entry above it, so one event stays one row.
Everything runs inside DuckDB: the file is streamed, not loaded into Python.
"""
from __future__ import annotations

import re

_LEVEL = "TRACE|DEBUG|INFO|INFORMATION|NOTICE|WARN|WARNING|ERROR|ERR|SEVERE|CRITICAL|CRIT|ALERT|EMERG|FATAL|PANIC"
_ISO = r"\d{4}[-/.]\d{2}[-/.]\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})?"
_WEB_DATE = r"\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4}"

# RE2 patterns: they run in DuckDB, and are tried in this order.
FORMATS = {
    "web server access log": (
        rf'^(\S+) \S+ (\S+) \[({_WEB_DATE})\] "([A-Z]+) (\S+)[^"]*" (\d{{3}}) (\d+|-)(?: "([^"]*)" "([^"]*)")?',
        ["address", "user", "timestamp", "method", "path", "status", "bytes", "referrer", "user_agent"]),
    "application log": (
        rf"^\[?({_ISO})\]?[ \t|,:-]*(?:\[([^\]]*)\][ \t:-]*|([\w.$/:-]+) +(?:- +)?)?"
        rf"[\[(<]?\b((?i:{_LEVEL}))\b[\])>]?[ \t|:-]*(?:\[([^\]]*)\][ \t:-]*)?(.*)$",
        ["timestamp", "source", "source_2", "level", "source_3", "message"]),
    "system log": (
        r"^(?:<\d+>)?([A-Z][a-z]{2} [ \d]\d \d{2}:\d{2}:\d{2}) (\S+) ([^\s:\[]+)(?:\[(\d+)\])?: ?(.*)$",
        ["timestamp", "host", "program", "process_id", "message"]),
}

# The same kind of entry with no level in it.
_NO_LEVEL = rf"^\[?({_ISO})\]?[ \t|,:-]*(?:\[([^\]]*)\][ \t:-]*)?(.*)$"


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def _lines_sql(path: str, encoding: str | None = None) -> str:
    """The file as one text column. The delimiter is a control character that text files do not contain."""
    enc = f", encoding={_q(encoding)}" if encoding else ""
    return (f"read_csv({_q(path)}, columns={{'line': 'VARCHAR'}}, header=false, delim='\x1f', quote='', escape='', "
            f"comment='', auto_detect=false, null_padding=true, ignore_errors=true, max_line_size=16000000{enc})")


def head(con, path: str, n: int = 400, encoding: str | None = None) -> list[str]:
    """The first non-empty lines."""
    rows = con.execute(f"SELECT line FROM {_lines_sql(path, encoding)} LIMIT {n * 3}").fetchall()
    return [r[0] for r in rows if r[0] and r[0].strip()][:n]


def _start(fmt: str) -> str:
    """What the first line of an entry looks like."""
    return _NO_LEVEL if fmt == "application log" else FORMATS[fmt][0]


def recognise(con, lines: list[str]) -> str | None:
    """The log format at least 6 in 10 lines follow (stack traces make up the rest), or 'json lines'."""
    if len(lines) < 3:
        return None
    if sum(x.lstrip().startswith("{") and x.rstrip().endswith("}") for x in lines) >= 0.9 * len(lines):
        return "json lines"
    best, share = None, 0.0
    for name in FORMATS:
        rx = _start(name)
        hit = [r[0] for r in con.execute(f"SELECT regexp_matches(l, {_q(rx)}) FROM (SELECT unnest(?) l)", [lines]).fetchall()]
        # Lines that are indented or start with "Caused by" continue an entry, so they do not count against a format.
        starts = [h for h, x in zip(hit, lines) if h or not re.match(r"\s|Caused by|\.\.\. |Traceback|[\w.]+(?:Error|Exception)\b", x)]
        s = sum(hit) / max(len(starts), 1)
        if s > share and sum(hit) >= 3:
            best, share = name, s
    return best if share >= 0.6 else None


def load(con, path: str, fmt: str, limit: str = "", encoding: str | None = None) -> list[str]:
    """Create the table `raw` from a log file. Returns notes for the reader."""
    rx, cols = FORMATS[fmt]
    con.execute(f"""CREATE OR REPLACE TEMP TABLE __entries AS
        WITH l AS (SELECT row_number() OVER () n, rtrim(line, chr(13)) line FROM {_lines_sql(path, encoding)} WHERE line IS NOT NULL),
        s AS (SELECT n, line, regexp_matches(line, {_q(_start(fmt))}) is_start FROM l WHERE trim(line) <> ''),
        g AS (SELECT n, line, is_start, sum(is_start::INT) OVER (ORDER BY n ROWS UNBOUNDED PRECEDING) entry FROM s)
        SELECT entry, min(n) n, arg_min(line, n) first_line,
               string_agg(line, chr(10) ORDER BY n) FILTER (WHERE NOT is_start) more, count(*) - 1 more_lines
        FROM g GROUP BY entry{limit}""")
    names = ", ".join(_q(c) for c in cols)
    ts = "nullif(m['timestamp'], '')"
    if fmt == "application log":
        when = f"TRY_CAST(replace(replace(regexp_replace(regexp_replace({ts}, '(Z|[+-]\\d{{2}}:?\\d{{2}})$', ''), '^(\\d{{4}})[/.](\\d{{2}})[/.]', '\\1-\\2-'), ',', '.'), 'T', ' ') AS TIMESTAMP)"
        source = "coalesce(nullif(m['source'], ''), nullif(m['source_2'], ''), nullif(m['source_3'], ''))"
        out = {"timestamp": when, "level": "upper(nullif(m['level'], ''))", "source": source,
               # When both a thread and a logger are given, the logger is the more useful one; keep the other in the text.
               "message": "CASE WHEN nullif(m['source'], '') IS NOT NULL AND nullif(m['source_3'], '') IS NOT NULL "
                          "THEN '[' || m['source_3'] || '] ' ELSE '' END || m['message']"}
    elif fmt == "web server access log":
        out = {"timestamp": f"try_strptime(left({ts}, 20), '%d/%b/%Y:%H:%M:%S')",
               **{c: f"nullif(nullif(m['{c}'], ''), '-')" for c in cols if c not in ("timestamp", "bytes")},
               "bytes": "TRY_CAST(m['bytes'] AS BIGINT)"}
        out = {c: out[c] for c in ["timestamp", *[c for c in cols if c != "timestamp"]]}
    else:
        # These lines carry no year. 2000 is a leap year, so 29 February is read too.
        out = {"timestamp": f"try_strptime('2000 ' || regexp_replace({ts}, ' +', ' ', 'g'), '%Y %b %d %H:%M:%S')",
               **{c: f"nullif(m['{c}'], '')" for c in cols if c != "timestamp"}}
    parsed = f"regexp_extract(first_line, {_q(rx)}, [{names}])"
    if fmt == "application log":
        plain = (f"regexp_extract(first_line, {_q(_NO_LEVEL)}, ['timestamp', 'source', 'message'])")
        blank = "{" + ", ".join(f"'{c}': " + (f"p['{c}']" if c in ("timestamp", "source", "message") else "''") for c in cols) + "}"
        parsed = f"CASE WHEN regexp_matches(first_line, {_q(rx)}) THEN {parsed} ELSE {blank.replace('p[', plain + '[')} END"
    sel = ", ".join(f'{sql} AS "{c}"' for c, sql in out.items())
    con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT {sel}, more AS details, first_line, entry FROM "
                f"(SELECT *, {parsed} m FROM __entries) ORDER BY n")
    joined, orphans, total = con.execute(
        "SELECT sum(more_lines) FILTER (WHERE entry > 0), coalesce(sum(more_lines + 1) FILTER (WHERE entry = 0), 0), count(*) "
        "FROM __entries").fetchone()
    con.execute("DROP TABLE __entries")
    # Lines before the first entry have no time or level: keep them, as text.
    con.execute("UPDATE raw SET message = coalesce(details, first_line), details = NULL, "
                + ", ".join(f'"{c}" = NULL' for c in out if c != "message") + " WHERE entry = 0") if "message" in out else None
    for c in ("entry", "first_line"):
        con.execute(f"ALTER TABLE raw DROP COLUMN {c}")
    empty = [c for c in [*out, "details"] if not con.execute(f'SELECT count("{c}") FROM raw').fetchone()[0]]
    for c in empty:
        if len(empty) < len(out):
            con.execute(f'ALTER TABLE raw DROP COLUMN "{c}"')
    notes = [f"read as: {fmt} ({total:,} entries)"]
    if joined:
        notes.append(f"{int(joined):,} continuation line(s), such as stack traces, were joined to the entry above, in the column details")
    if orphans:
        notes.append(f"{int(orphans):,} line(s) before the first entry were kept as text")
    # Kept as written, because "after hours" means the clock on the wall, not UTC.
    if con.execute("SELECT count(*) FROM (SELECT line FROM " + _lines_sql(path, encoding) + " LIMIT 50) "
                   f"WHERE regexp_matches(line, '^.{{0,80}}\\d{{2}}:\\d{{2}}:\\d{{2}}[.,\\d]* ?[+-]\\d{{2}}:?\\d{{2}}')").fetchone()[0]:
        notes.append("times are kept as written in the file; the time zone offset is left out")
    if fmt == "system log":
        notes.append("the lines give no year, so the timestamps use 2000")
    return notes


def load_lines(con, path: str, limit: str = "", encoding: str | None = None) -> list[str]:
    """Plain text: one row per non-empty line."""
    con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT rtrim(line, chr(13)) AS text FROM {_lines_sql(path, encoding)} "
                f"WHERE trim(coalesce(line, '')) <> ''{limit}")
    return ["read as plain text, one row per line"]
