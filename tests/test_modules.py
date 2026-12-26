import synth
from moceg import analyze


def test_flows_find_planted_structures():
    rep = analyze(synth.transfers(), name="tx")
    fl = rep["flows"]
    assert fl["roles"]["source"] == "sender_account" and fl["roles"]["destination"] == "receiver_account"
    assert "LOOP1|LOOP2|LOOP3" in fl["matched_loop_ids"]
    assert "RT1|RT2" in fl["matched_round_trip_ids"]
    assert "PASS1" in fl["rapid_pass_through_ids"]
    assert fl["matched_loops"] <= 10  # random graph noise stays small


def test_logs_find_scan_and_burst():
    rep = analyze(synth.netlog(), name="net")
    lg = rep["logs"]
    assert lg["scan_sources"] == ["10.0.0.7"]
    assert any(k.startswith("10.0.0.12|") for k in lg["burst_keys"])
    assert lg["sources"] == 40


def test_roles():
    rep = analyze(synth.netlog(), name="net")
    r = rep["roles"]
    assert set(r["ip"]) == {"src_ip", "dst_ip"}
    assert r["port"] == ["dst_port"] and r["datetime"] == ["timestamp"]
