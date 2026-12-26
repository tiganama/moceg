"""Data loading on top of DuckDB, with a memory cap suited to low-spec machines.

The engine keeps the full table inside DuckDB (columnar, spills to disk when it
exceeds the memory cap) and only pulls small samples into NumPy for discovery.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from . import logfile

ROW = "__row"  # stable row number, 0-based, in file order


def _total_ram_bytes() -> int:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 8 * 1024**3


def default_memory_limit() -> str:
    """Half of physical RAM, at least 512 MB. MOCEG_MEMORY_LIMIT overrides it."""
    env = os.environ.get("MOCEG_MEMORY_LIMIT")
    if env:
        return env
    mb = max(512, _total_ram_bytes() // 2 // 1024**2)
    return f"{mb}MB"


def qi(name: str) -> str:
    """Quote an identifier for DuckDB SQL."""
    return '"' + str(name).replace('"', '""') + '"'


def connect(memory_limit: str | None = None, threads: int | None = None,
            database: str = ":memory:") -> duckdb.DuckDBPyConnection:
    """A DuckDB connection with Moceg's limits. `database` may be a file path to keep the data on disk."""
    tmp = os.environ.get("MOCEG_TEMP_DIR") or os.path.join(tempfile.gettempdir(), "moceg-spill")
    os.makedirs(tmp, exist_ok=True)
    con = duckdb.connect(str(database), config={
        "memory_limit": memory_limit or default_memory_limit(),
        "threads": threads or max(1, os.cpu_count() or 1),
        "temp_directory": tmp,
        # Never download extensions or reach the network.
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
        "enable_external_access": True,  # local files only; no httpfs is loaded
    })
    con.execute("SET preserve_insertion_order = true")
    return con


# Strings like "$1,234.50", "(12.00)", "15%", "1.234,50" are numbers in disguise.
_NUMERIC_TEXT = re.compile(r"^\s*[\(\-+]?\s*[$€£¥₹]?\s*[\d.,]+\s*%?\s*\)?\s*$")


@dataclass
class Dataset:
    """A loaded table. `table` is the cleaned, typed view everything else reads."""
    con: duckdb.DuckDBPyConnection
    name: str = "dataset"
    table: str = "clean"
    n_rows: int = 0
    columns: list[str] = field(default_factory=list)
    types: dict[str, str] = field(default_factory=dict)
    cleaned: dict[str, str] = field(default_factory=dict)  # column -> how it was cleaned
    clean_sql: dict[str, str] = field(default_factory=dict)  # column -> SQL that cleans it
    derived: dict[str, str] = field(default_factory=dict)  # user-built column -> SQL
    stored: dict[str, str] = field(default_factory=dict)  # user-built column -> table column holding its values
    load_notes: list[str] = field(default_factory=list)  # what loading could not keep exactly as in the file

    def sql(self, query: str, params=None) -> pd.DataFrame:
        return self.con.execute(query, params or []).df()

    def scalar(self, query: str, params=None):
        row = self.con.execute(query, params or []).fetchone()
        return None if row is None else row[0]

    def sample(self, n: int = 20000, columns: list[str] | None = None, seed: int = 42) -> pd.DataFrame:
        cols = ", ".join([qi(ROW)] + [qi(c) for c in (columns or self.columns)])
        if self.n_rows <= n:
            return self.sql(f"SELECT {cols} FROM {self.table} ORDER BY {qi(ROW)}")
        # Deterministic: same file, same sample, every run.
        return self.sql(
            f"SELECT {cols} FROM {self.table} USING SAMPLE reservoir({int(n)} ROWS) REPEATABLE ({int(seed)}) "
            f"ORDER BY {qi(ROW)}")

    def rows(self, row_ids, columns: list[str] | None = None) -> pd.DataFrame:
        ids = [int(r) for r in row_ids]
        if not ids:
            return pd.DataFrame(columns=[ROW] + (columns or self.columns))
        cols = ", ".join([qi(ROW)] + [qi(c) for c in (columns or self.columns)])
        self.con.register("__ids", pd.DataFrame({"i": ids}))
        try:
            return self.sql(f"SELECT {cols} FROM {self.table} WHERE {qi(ROW)} IN (SELECT i FROM __ids) ORDER BY {qi(ROW)}")
        finally:
            self.con.unregister("__ids")

    def store_values(self, select_sql: str, params=None) -> str:
        """Save one value per row in the table and return the name of the (hidden) column that holds them.

        `select_sql` gives two columns: the row number and the value. Used for values that are slow to work
        out again on every read, such as totals over the whole column or data matched from another file.
        """
        used = {r[0] for r in self.con.execute("DESCRIBE raw").fetchall()}
        n = next(i for i in range(1, len(used) + 2) if f"__v{i}" not in used)
        col = f"__v{n}"
        self.con.execute(f"CREATE OR REPLACE TEMP TABLE __new AS SELECT r, v FROM ({select_sql}) t(r, v)", params or [])
        try:
            typ = self.con.execute("SELECT column_type FROM (DESCRIBE __new) WHERE column_name = 'v'").fetchone()[0]
            typ = "VARCHAR" if typ in ("NULL", '"NULL"') else typ
            self.con.execute(f"ALTER TABLE raw ADD COLUMN {col} {typ}")
            self.con.execute(f"UPDATE raw SET {col} = __new.v FROM __new WHERE raw.rowid = __new.r")
        finally:
            self.con.execute("DROP TABLE IF EXISTS __new")
        self._rebuild_view()
        return col

    def drop_values(self, col: str) -> None:
        """Remove values saved with store_values."""
        self.con.execute("DROP VIEW IF EXISTS clean")
        self.con.execute(f"ALTER TABLE raw DROP COLUMN IF EXISTS {qi(col)}")
        self._rebuild_view()

    def add_column(self, name: str, sql_expr: str, stored: str | None = None) -> None:
        """Add a calculated column (from the formula language) as part of the view.

        With `stored`, the values come from store_values and `sql_expr` only records how they were made.
        """
        if name.lower() in {c.lower() for c in self.columns}:
            raise ValueError(f"Column {name!r} already exists")
        if stored:
            self.stored[name] = stored
        self.derived[name] = sql_expr
        try:
            self._rebuild_view()
        except Exception:
            del self.derived[name]
            self.stored.pop(name, None)
            self._rebuild_view()
            raise
        self.columns.append(name)
        self.types[name] = str(self.con.execute(f"SELECT typeof({qi(name)}) FROM {self.table} LIMIT 1").fetchone()[0])

    def drop_column(self, name: str) -> None:
        """Remove a calculated column added with add_column."""
        if name not in self.derived:
            raise ValueError(f"Column {name!r} is not a calculated column")
        users = [n for n, e in self.derived.items() if n != name and qi(name) in e]
        if users:
            raise ValueError(f"Column {name!r} is used by {', '.join(users)}; remove those first")
        del self.derived[name]
        self.columns.remove(name)
        self.types.pop(name, None)
        self._rebuild_view()
        if name in self.stored:
            self.drop_values(self.stored.pop(name))

    def state(self) -> dict:
        """Everything needed to reopen this dataset from a database file (see restore_dataset)."""
        return {"name": self.name, "table": self.table, "n_rows": self.n_rows, "columns": list(self.columns),
                "types": dict(self.types), "cleaned": dict(self.cleaned), "clean_sql": dict(self.clean_sql),
                "derived": dict(self.derived), "stored": dict(self.stored), "load_notes": list(self.load_notes)}

    # internal -----------------------------------------------------------
    def _rebuild_view(self) -> None:
        base = [c for c in self.columns if c not in self.derived]
        parts = [f"rowid AS {qi(ROW)}"]
        for c in base:
            parts.append(f"{self.clean_sql.get(c, qi(c))} AS {qi(c)}")
        # Saved values (store_values) pass through under their hidden names, ready for the layers above.
        parts += [qi(r[0]) for r in self.con.execute("DESCRIBE raw").fetchall() if re.fullmatch(r"__v\d+", r[0])]
        inner = f"SELECT {', '.join(parts)} FROM raw"
        # One layer per calculated column, so a calculated column can use the ones made before it.
        for n, e in self.derived.items():
            e = qi(self.stored[n]) if n in self.stored else e
            inner = f"SELECT *, ({e}) AS {qi(n)} FROM ({inner})"
        self.con.execute(f"CREATE OR REPLACE VIEW clean AS {inner}")


def _numeric_text_sql(col: str, decimal_comma: bool) -> str:
    c = qi(col)
    s = f"trim(CAST({c} AS VARCHAR))"
    neg = f"(starts_with({s}, '(') AND ends_with({s}, ')')) OR starts_with({s}, '-')"
    digits = f"regexp_replace({s}, '[^0-9.,]', '', 'g')"
    if decimal_comma:
        digits = f"replace(replace({digits}, '.', ''), ',', '.')"
    else:
        digits = f"replace({digits}, ',', '')"
    val = f"TRY_CAST({digits} AS DOUBLE)"
    val = f"CASE WHEN {neg} THEN -{val} ELSE {val} END"
    return f"(CASE WHEN ends_with({s}, '%') THEN {val} / 100.0 ELSE {val} END)"


DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y/%m/%d",
                "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m-%d-%Y", "%d-%b-%Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"]
_DATEISH = re.compile(r"^\s*(\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|\d{1,2}[ -][A-Za-z]{3}|[A-Za-z]{3,9} \d{1,2},)")


def _clean_text_columns(ds: Dataset, sample_rows: int = 3000) -> None:
    """Turn text columns that are really numbers (currency, thousands, %) or dates into real types."""
    text_cols = [c for c, t in ds.types.items() if t.upper().startswith("VARCHAR")]
    for c in text_cols:
        q = qi(c)
        # Sample non-empty values across the whole file (the first rows may all be blank).
        vals = pd.Series([r[0] for r in ds.con.execute(
            f"SELECT CAST({q} AS VARCHAR) FROM raw WHERE {q} IS NOT NULL AND trim(CAST({q} AS VARCHAR)) <> '' "
            f"USING SAMPLE reservoir({sample_rows} ROWS) REPEATABLE (1)").fetchall()], dtype=object).astype(str).str.strip()
        if len(vals) < 5:
            continue
        if vals.str.match(_DATEISH).mean() > 0.9:
            ds.con.register("__v", pd.DataFrame({"v": vals.tolist()}))
            best, best_ok = None, 0.0
            for fmt in DATE_FORMATS:
                ok = ds.con.execute(f"SELECT avg(CASE WHEN try_strptime(v, '{fmt}') IS NOT NULL THEN 1 ELSE 0 END) FROM __v").fetchall()[0][0]
                if ok and ok > best_ok + 1e-9:
                    best, best_ok = fmt, ok
            ds.con.unregister("__v")
            if best and best_ok >= 0.95:
                ds.cleaned[c] = f"date text ({best}) -> timestamp"
                ds.clean_sql[c] = f"try_strptime(trim(CAST({q} AS VARCHAR)), '{best}')"
            continue
        ok = vals.str.match(_NUMERIC_TEXT)
        if ok.mean() < 0.95:
            continue
        has_sym = vals.str.contains(r"[$€£¥₹%(),]").mean() > 0
        lead_zero = vals.str.match(r"^0\d").mean() > 0.01
        if lead_zero or (not has_sym and vals.str.fullmatch(r"\d+").mean() == 1.0):
            continue  # codes like 00123 stay text; whole numbers stored as text with no junk are IDs or codes
        # 1.234,56 style: comma followed by exactly 2 digits at end, dots as thousands
        decimal_comma = vals.str.contains(r"\d\.\d{3},\d{1,2}$").mean() > 0.2 or (
            vals.str.contains(r",\d{1,2}%?$").mean() > 0.5 and not vals.str.contains(r"\.\d{1,2}%?$").any())
        ds.cleaned[c] = "currency/percent text -> number" if has_sym else "number stored as text (non-numbers emptied)"
        ds.clean_sql[c] = _numeric_text_sql(c, decimal_comma)


def _finish(con, name: str) -> Dataset:
    # __row is Moceg's own row number; a file exported from Moceg may already have one.
    if any(r[0] == ROW for r in con.execute("DESCRIBE raw").fetchall()):
        con.execute(f'ALTER TABLE raw RENAME COLUMN {qi(ROW)} TO "{ROW}_in_file"')
    desc = con.execute("DESCRIBE raw").fetchall()
    ds = Dataset(con=con, name=name)
    ds.columns = [r[0] for r in desc]
    ds.types = {r[0]: str(r[1]) for r in desc}
    _clean_text_columns(ds)
    ds._rebuild_view()
    ds.types = {r[0]: str(r[1]) for r in con.execute("DESCRIBE clean").fetchall() if r[0] != ROW}
    ds.n_rows = int(con.execute("SELECT count(*) FROM raw").fetchone()[0])
    return ds


def open_dataset(source, name: str | None = None, *, max_rows: int | None = None,
                 memory_limit: str | None = None, con=None) -> Dataset:
    """Load a CSV/TSV, Parquet, JSON, Excel, log or plain text file, or a pandas DataFrame."""
    con = con or connect(memory_limit)
    limit = f" LIMIT {int(max_rows)}" if max_rows else ""
    if isinstance(source, pd.DataFrame):
        # Older DuckDB builds do not read pandas' newer "str" dtype; plain objects always work.
        strs = [c for c in source.columns if pd.api.types.is_string_dtype(source[c]) and source[c].dtype != object]
        if strs:
            source = source.astype({c: object for c in strs})
        con.register("__src", source)
        con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM __src{limit}")
        con.unregister("__src")
        return _finish(con, name or "dataframe")
    path = Path(source)
    ext = path.suffix.lower()
    p = str(path).replace("'", "''")
    if ext == ".log" or ext == ".txt" or path.name.lower().endswith((".log.gz", ".txt.gz")):
        notes = _load_text(con, path, limit)
        if notes is not None:
            ds = _finish(con, name or path.stem)
            ds.load_notes = notes
            return ds
        ext = ".csv"  # columns separated by commas, tabs or similar
    if ext in (".csv", ".tsv", ".txt", ".gz"):
        rel = f"read_csv('{p}', sample_size=20000, ignore_errors=true, null_padding=true)"
    elif ext == ".parquet":
        rel = f"read_parquet('{p}')"
    elif ext in (".json", ".jsonl", ".ndjson"):
        rel = f"read_json_auto('{p}')"
    elif ext in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, nrows=max_rows)
        return open_dataset(df, name or path.stem, con=con)
    else:
        raise ValueError(f"Unsupported file type: {ext}")
    notes: list[str] = []
    try:
        if rel.startswith("read_csv"):
            notes = _load_csv(con, rel, limit)
        else:
            con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM {rel}{limit}")
    except duckdb.Error as e:
        msg = str(e).lower()
        if "unicode" in msg or "utf" in msg:
            rel = rel.replace("ignore_errors=true", "ignore_errors=true, encoding='latin-1'")
        elif "null_padding" in msg or "quoted new lines" in msg:
            rel = rel.replace(", null_padding=true", "")
        else:
            raise
        notes = _load_csv(con, rel, limit)
    ds = _finish(con, name or path.stem)
    ds.load_notes = notes
    return ds


def _load_text(con, path: Path, limit: str) -> list[str] | None:
    """Read a log or a text file without a header. None when the file is a table after all."""
    enc = None
    try:
        lines = logfile.head(con, str(path))
    except duckdb.Error:
        enc = "latin-1"
        lines = logfile.head(con, str(path), encoding=enc)
    if not lines:
        raise ValueError("The file is empty")
    fmt = logfile.recognise(con, lines)
    if not logfile.recognise(con, lines[:1] * 3):  # the first line is not an entry: maybe a header row
        for sep in ("\t", ",", ";", "|"):
            n = [x.count(sep) for x in lines]
            if min(n) >= 1 and sum(k == n[0] for k in n) >= 0.9 * len(n):
                return None
    if fmt == "json lines":
        con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM read_json_auto('{str(path).replace(chr(39), chr(39) * 2)}', "
                    f"format='newline_delimited', ignore_errors=true){limit}")
        return ["read as: one JSON record per line"]
    if fmt:
        return logfile.load(con, str(path), fmt, limit, enc)
    try:
        cols = con.execute("SELECT len(Columns), HasHeader FROM sniff_csv(?, ignore_errors=true)", [str(path)]).fetchone()
    except duckdb.Error:
        cols = (1, False)
    # A list of values with a heading ("account" above numbers) is a table with one column.
    if cols[0] > 1 and min(x.count(",") + x.count("\t") + x.count(";") + x.count("|") for x in lines) >= 1:
        return None
    if cols[0] == 1 and cols[1] and " " not in lines[0].strip() and any(c.isdigit() for c in lines[1:2] and lines[1]) \
            and not any(c.isdigit() for c in lines[0]):
        return None
    return logfile.load_lines(con, str(path), limit, enc)


def _load_csv(con, rel: str, limit: str) -> list[str]:
    """Read a CSV without silently losing rows.

    Types are guessed from the first 20,000 lines. A value further down that does not fit its column's
    type (``Not Provided`` in a column of numbers) would make DuckDB skip the whole row, so such columns
    are read again as text and cleaned like any other text column: the value is emptied, the row kept.
    Lines that are malformed (wrong number of fields, broken quotes) are still skipped, and counted.
    """
    forced: dict[str, str] = {}
    for _ in range(4):
        types = (", types={" + ", ".join(f"'{c.replace(chr(39), chr(39) * 2)}': 'VARCHAR'" for c in forced) + "}") if forced else ""
        con.execute("DROP TABLE IF EXISTS __rejects; DROP TABLE IF EXISTS __reject_scans")
        con.execute(f"CREATE OR REPLACE TABLE raw AS SELECT * FROM {rel[:-1]}{types}, store_rejects=true, "
                    f"rejects_table='__rejects', rejects_scan='__reject_scans'){limit}")
        cast = [r[0] for r in con.execute("SELECT DISTINCT column_name FROM __rejects WHERE error_type = 'CAST' "
                                          "AND column_name IS NOT NULL").fetchall() if r[0] not in forced]
        if not cast:
            break
        forced.update({c: "VARCHAR" for c in cast})
    bad = con.execute("SELECT count(DISTINCT line) FROM __rejects").fetchone()[0] or 0
    con.execute("DROP TABLE IF EXISTS __rejects; DROP TABLE IF EXISTS __reject_scans")
    notes = []
    if forced:
        notes.append("read as text, then cleaned, because some values further down the file do not fit the column's "
                     f"type (the rows are kept): {', '.join(forced)}")
    if bad:
        notes.append(f"{bad:,} malformed line(s) skipped (wrong number of fields or broken quotes)")
    return notes


def restore_dataset(con, state: dict) -> Dataset:
    """Reopen a dataset saved with Dataset.state() on a connection to the same database file."""
    ds = Dataset(con=con, **{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                             for k, v in state.items() if k in Dataset.__dataclass_fields__})
    ds._rebuild_view()
    return ds

