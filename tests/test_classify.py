"""Self-learning classification: classes appear from behaviour and from who entities deal with."""
from collections import Counter

from moceg.analyze import analyze
from synth import bank_statement, mule_network, netlog


def _class_of(c):
    out = {}
    for k in c["classes"]:
        for e in k.get("members", []):
            out[e] = k["class"]
    return out


def test_mule_network_roles_found_by_iteration():
    df, truth = mule_network()
    c = analyze(df, name="mules")["classes"][0]
    assert len(c["iterations"]) >= 2 and c["converged"]
    owner = _class_of(c)
    seen = {}
    for role, ents in truth.items():
        cls, n = Counter(owner[e] for e in ents).most_common(1)[0]
        assert n >= 0.9 * len(ents), role
        seen[role] = cls
    assert len(set(seen.values())) == 3  # feeders, collectors and cash-out are three different classes
    normal_classes = Counter(owner[e] for e in owner if e.startswith("N"))
    assert all(cls not in seen.values() or n < 30 for cls, n in normal_classes.items())


def test_bank_parties_classes():
    df, _ = bank_statement()
    c = analyze(df, name="bank")["classes"][0]
    names = [k["name"] for k in c["classes"]]
    assert any(n.startswith("money in only") for n in names)
    lenders = next(k for k in c["classes"] if k["name"].startswith("money in only"))
    assert lenders["entities"] == 48


def test_scanner_stands_apart():
    c = analyze(netlog(), name="net")["classes"][0]
    small = [k for k in c["classes"] if k["entities"] <= 3]
    outl = [o["entity"] for o in c["outliers"]]
    assert any("10.0.0.7" in k["members"] for k in small) or "10.0.0.7" in outl
