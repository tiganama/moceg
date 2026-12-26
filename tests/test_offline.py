"""Moceg must work with no network at all: any attempt to open a socket fails this test."""
import socket

import pytest

import synth
from moceg import analyze


@pytest.fixture
def no_network(monkeypatch):
    def deny(*a, **k):
        raise AssertionError("Moceg tried to use the network")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


def test_full_analysis_offline(no_network, tmp_path):
    df, _ = synth.invoices(5000)
    path = tmp_path / "inv.csv"
    df.to_csv(path, index=False)
    for src in (path, synth.transfers(3000, 300), synth.netlog(hours=12, hosts=10)):
        rep = analyze(src)
        assert rep["rows"] > 0
