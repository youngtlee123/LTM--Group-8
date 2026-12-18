from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
import pytest

from dashboard.app import create_app
from loadfuzz.load import format_report, percentile, summarize_latencies
from loadfuzz.udp_load import run_udp_load


def test_percentile_and_summary() -> None:
    vals = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile([], 95) == 0.0
    assert percentile(vals, 50) == 30.0
    assert percentile(vals, 95) == 50.0
    assert percentile(vals, 99) == 50.0

    summary = summarize_latencies("load", vals, errors=1, duration_s=2.0)
    assert summary.total_requests == 6
    assert summary.throughput_rps == 3.0
    assert "[load]" in format_report(summary)


@pytest.mark.asyncio
async def test_udp_load_loopback() -> None:
    loop = asyncio.get_running_loop()

    class EchoProtocol(asyncio.DatagramProtocol):
        def __init__(self) -> None:
            self.transport = None

        def connection_made(self, transport) -> None:  # type: ignore[override]
            self.transport = transport

        def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
            if self.transport:
                self.transport.sendto(data, addr)

    transport, _ = await loop.create_datagram_endpoint(EchoProtocol, local_addr=("127.0.0.1", 0))
    try:
        port = transport.get_extra_info("sockname")[1]
        metrics = await run_udp_load("127.0.0.1", port, packets=5, interval_s=0, timeout_s=0.2)
        assert metrics.total_requests == 5
        assert metrics.errors == 0
    finally:
        transport.close()


def test_dashboard_index_login_run_and_ws(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", "secret123")
    app = create_app()
    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert "B16 Load &amp; Fuzz Dashboard" in index.text

        bad = client.post("/api/auth/login", json={"username": "tester", "password": "wrong"})
        assert bad.status_code == 401

        ok = client.post("/api/auth/login", json={"username": "tester", "password": "secret123"})
        assert ok.status_code == 200
        assert "access_token" in ok.json()

        created = client.post("/api/runs", json={"mode": "load", "clients": 10})
        assert created.status_code == 202
        run_id = created.json()["run_id"]

        with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
            msg = ws.receive_json()
            assert msg["run_id"] == run_id

        detail = client.get(f"/api/runs/{run_id}")
        assert detail.status_code == 200