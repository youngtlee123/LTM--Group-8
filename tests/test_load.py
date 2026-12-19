"""Sinh tải TCP/TLS và UDP chạy thật vào máy chủ mẫu (cổng ngẫu nhiên trên 127.0.0.1).

Cần fixture `certs`, `users`, `running_server` trong conftest.py (máy chủ mẫu của R1 phải có trong main).
"""

from __future__ import annotations

import asyncio

from loadfuzz.load import run_load, run_ramp
from loadfuzz.settings import Settings
from loadfuzz.udp_load import run_udp
from conftest import PASSWORD, running_server


def _settings(certs, port: int, udp_port: int | None = None) -> Settings:
    return Settings(host="127.0.0.1", tcp_port=port, udp_port=udp_port or 0, cafile=certs[0],
                    password=PASSWORD, server_name="localhost")


def test_load_50_clients_delivers_every_message(certs, users):
    async def go():
        async with running_server(certs, users) as (_svc, port):
            return await run_load(_settings(certs, port), clients=50, rooms=5, messages=5, interval=0.12)

    r = asyncio.run(go())
    assert r["connected"] == 50
    assert r["acked"] == r["sent"] == 250
    assert r["delivery_rate"] == 1.0
    assert r["server_errors"] == {}
    assert 0 < r["broadcast_latency_ms"]["p50"] <= r["broadcast_latency_ms"]["p99"]
    assert r["throughput_msgs_per_s"] > 0


def test_load_60_clients_reports_latency_percentiles(certs, users):
    async def go():
        async with running_server(certs, users) as (_svc, port):
            return await run_load(_settings(certs, port), clients=60, rooms=3, messages=3, interval=0.12)

    r = asyncio.run(go())
    assert r["connected"] == 60
    for key in ("p50", "p95", "p99"):
        assert r["broadcast_latency_ms"][key] >= 0
    assert r["connect_ms"]["count"] == 60 and r["auth_ms"]["count"] == 60


def test_load_counts_failed_logins(certs, users):
    async def go():
        async with running_server(certs, users) as (_svc, port):
            s = _settings(certs, port)
            s.password = "wrong-password"
            return await run_load(s, clients=5, rooms=1, messages=1)

    r = asyncio.run(go())
    assert r["connected"] == 0
    assert r["connect_failures"] == {"ERROR 403": 5}


def test_ramp_finds_connection_limit(certs, users):
    async def go():
        async with running_server(certs, users, max_connections=30) as (_svc, port):
            return await run_ramp(_settings(certs, port), steps=[10, 20, 50, 100], hold=0.1)

    r = asyncio.run(go())
    assert r["max_ok_connections"] == 20
    assert r["stopped_at"] == 50
    assert "MAX_CONNECTIONS" in r["limit_reason"]


def test_ramp_without_limit_runs_all_steps(certs, users):
    async def go():
        async with running_server(certs, users) as (_svc, port):
            return await run_ramp(_settings(certs, port), steps=[5, 10], hold=0.1)

    r = asyncio.run(go())
    assert r["stopped_at"] is None
    assert r["max_ok_connections"] == 10
    assert [s["ok"] for s in r["steps"]] == [5, 10]


def test_udp_50_clients_echo_all_packets(certs, users):
    async def go():
        async with running_server(certs, users) as (svc, _port):
            s = _settings(certs, 0, svc.udp_port)
            return await run_udp(s, clients=50, packets=20, interval=0.01, grace=0.5)

    r = asyncio.run(go())
    assert r["sent"] == 1000
    assert r["received"] == r["sent"]
    assert r["loss_rate"] == 0.0
    assert r["rtt_ms"]["p99"] >= r["rtt_ms"]["p50"] > 0


def test_cli_load_prints_percentiles_and_saves_results(certs, users, monkeypatch, capsys, tmp_path):
    from conftest import server_in_thread
    from loadfuzz.__main__ import main

    with server_in_thread(certs, users) as (_svc, port):
        monkeypatch.setenv("TARGET_TCP_PORT", str(port))
        monkeypatch.setenv("TLS_CERT", certs[0])
        monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
        code = main(["--host", "localhost", "--out", str(tmp_path), "load",
                     "--clients", "10", "--rooms", "2", "--messages", "3", "--interval", "0.12"])
    out = capsys.readouterr().out
    assert code == 0
    assert "p50=" in out and "p95=" in out and "p99=" in out
    assert "Giao tin: " in out and "100.00%" in out
    assert len(list(tmp_path.glob("load_*.json"))) == 1
