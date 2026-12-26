"""Raw logs and plain text without a header row."""
import gzip

import pytest

from moceg import analyze
from moceg.engine import open_dataset


def write(tmp_path, name, lines):
    p = tmp_path / name
    data = ("\n".join(lines) + "\n").encode()
    p.write_bytes(gzip.compress(data) if name.endswith(".gz") else data)
    return p


APP = [f"2026-03-01 10:{i // 60:02}:{i % 60:02} {'ERROR' if i % 3 else 'INFO'} [api] Request {i * 7919} took {i} ms" for i in range(300)]


@pytest.mark.parametrize("name", ["a.log", "a.txt", "a.log.gz"])
def test_application_log(tmp_path, name):
    lines = APP[:5] + ["    at com.acme.Main.run(Main.java:22)", "Caused by: java.io.IOException"] + APP[5:]
    ds = open_dataset(write(tmp_path, name, lines))
    assert ds.n_rows == 300 and ds.columns == ["timestamp", "level", "source", "message", "details"]
    r = ds.sql("SELECT * FROM clean WHERE __row = 4").iloc[0]
    assert (r["level"], r["source"], r["message"]) == ("ERROR", "api", f"Request {4 * 7919} took 4 ms")
    assert r["details"].count("\n") == 1 and str(r["timestamp"]) == "2026-03-01 10:00:04"


@pytest.mark.parametrize("line, level, source, message", [
    ("2026-03-01 10:00:{:02},123 - app.db - WARNING - slow query", "WARNING", "app.db", "slow query"),
    ("2026-03-01 10:00:{:02},123 [main] ERROR com.acme.Foo - failed", "ERROR", "main", "com.acme.Foo - failed"),
    ("[2026-03-01T10:00:{:02}+07:00] [error] disk full", "ERROR", None, "disk full"),
])
def test_application_log_layouts(tmp_path, line, level, source, message):
    ds = open_dataset(write(tmp_path, "x.log", ["starting up"] + [line.format(i) for i in range(40)]))
    assert ds.n_rows == 41
    r = ds.sql("SELECT * FROM clean ORDER BY __row").to_dict("records")
    assert r[0]["message"] == "starting up"
    assert (r[1]["level"], r[1].get("source"), r[1]["message"]) == (level, source, message)
    assert str(r[1]["timestamp"]).startswith("2026-03-01 10:00:00")


def test_web_and_system_logs(tmp_path):
    web = open_dataset(write(tmp_path, "w.log", [f'10.0.0.{i} - - [01/Mar/2026:10:00:{i:02} +0700] "GET /p/{i} HTTP/1.1" 404 {i}'
                                                 for i in range(1, 50)]))
    r = web.sql("SELECT * FROM clean LIMIT 1").iloc[0]
    assert (r["address"], r["path"], str(r["status"]), r["bytes"], str(r["timestamp"])) == ("10.0.0.1", "/p/1", "404", 1, "2026-03-01 10:00:01")
    sy = open_dataset(write(tmp_path, "s.log", [f"Mar  1 10:00:{i:02} web1 sshd[{i}]: Failed password" for i in range(50)]))
    assert sy.sql("SELECT program FROM clean LIMIT 1")["program"][0] == "sshd"


def test_tables_and_lists_are_not_taken_for_logs(tmp_path):
    t = open_dataset(write(tmp_path, "t.txt", ["a\tb"] + [f"{i}\t{i * 2}" for i in range(50)]))
    assert t.columns == ["a", "b"] and t.n_rows == 50
    c = open_dataset(write(tmp_path, "c.log", ["time,level,msg"] + [f"2026-03-01 10:00:{i:02},ERROR,oops" for i in range(50)]))
    assert c.columns == ["time", "level", "msg"] and c.n_rows == 50
    d = open_dataset(write(tmp_path, "d.txt", [f"PAYMENT TO JOHN REF{i + 1000}" for i in range(50)]))
    assert d.columns == ["text"] and d.n_rows == 50
    a = open_dataset(write(tmp_path, "acc.txt", ["account"] + [str(i + 10000) for i in range(50)]))
    assert a.columns == ["account"] and a.n_rows == 50


def test_log_messages_are_fingerprinted(tmp_path):
    rep = analyze(write(tmp_path, "a.log", APP))
    assert rep["text"][0]["column"] == "message"
    assert rep["text"][0]["templates"][0]["template"].startswith("REQUEST {n")


def test_empty_file(tmp_path):
    p = tmp_path / "e.log"
    p.write_text("")
    with pytest.raises(ValueError, match="empty"):
        open_dataset(p)
