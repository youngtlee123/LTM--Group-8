"""Dashboard: đăng nhập, tạo đợt chạy qua REST, xem tiến độ qua WebSocket (máy chủ mẫu thật)."""

from __future__ import annotations

import contextlib
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from conftest import PASSWORD, server_in_thread
from dashboard.app import build_app
from dashboard.runs import RUN_TIMEOUT
from loadfuzz.settings import Settings
from target.auth import AuthService


@contextlib.contextmanager
def _dashboard(certs, users, **app_args):
    with server_in_thread(certs, users) as (svc, port):
        settings = Settings(host="127.0.0.1", tcp_port=port, udp_port=svc.udp_port, cafile=certs[0],
                            password=PASSWORD, server_name="localhost")
        app = build_app(settings, AuthService(dict(users)), max_clients=100, out_dir=None, **app_args)
        with TestClient(app) as client:
            client.target = svc
            yield client


@pytest.fixture
def dash(certs, users):
    with _dashboard(certs, users) as client:
        yield client


def _login(client, username: str = "alice") -> str:
    r = client.post("/api/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200
    return r.json()["token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _watch(client, run_id: str, token: str) -> list[dict]:
    events = []
    with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
        ws.send_json({"token": token})
        while not events or events[-1]["type"] != "done":
            events.append(ws.receive_json())
    return events


def test_login_rejects_wrong_password_and_missing_token(dash):
    r = dash.post("/api/login", json={"username": "alice", "password": "nope"})
    assert r.status_code == 401
    assert dash.get("/api/runs").status_code == 401
    assert dash.post("/api/runs", json={"kind": "udp"}, headers=_auth("fake")).status_code == 401


def test_health_reports_target_alive(dash):
    assert dash.get("/api/health").json()["target_alive"] is True


@pytest.mark.parametrize("body", [
    {"kind": "load", "clients": 101},
    {"kind": "ramp", "steps": [10, 500]},
    {"kind": "udp", "host": "10.0.0.1"},
    {"kind": "scan"},
])
def test_invalid_run_is_rejected(dash, body):
    assert dash.post("/api/runs", json=body, headers=_auth(_login(dash))).status_code == 422


@pytest.mark.parametrize("body,key,expected", [
    ({"kind": "load", "clients": 5, "rooms": 1, "messages": 2, "interval": 0.12}, "delivery_rate", 1.0),
    ({"kind": "ramp", "steps": [3, 6]}, "max_ok_connections", 6),
    ({"kind": "udp", "clients": 3, "packets": 10, "interval": 0.01}, "sent", 30),
])
def test_run_streams_progress_then_result(dash, body, key, expected):
    token = _login(dash)
    r = dash.post("/api/runs", json=body, headers=_auth(token))
    assert r.status_code == 202
    events = _watch(dash, r.json()["id"], token)
    assert events[0]["type"] == "progress"
    assert events[-1]["status"] == "done"
    assert events[-1]["result"][key] == expected
    detail = dash.get(f"/api/runs/{r.json()['id']}", headers=_auth(token)).json()
    assert detail["status"] == "done" and detail["result"][key] == expected


def test_only_one_run_at_a_time(dash):
    token = _login(dash)
    slow = {"kind": "load", "clients": 2, "rooms": 1, "messages": 5, "interval": 0.2}
    first = dash.post("/api/runs", json=slow, headers=_auth(token))
    assert dash.post("/api/runs", json=slow, headers=_auth(token)).status_code == 409
    assert _watch(dash, first.json()["id"], token)[-1]["status"] == "done"
    deadline = time.time() + 5
    while dash.post("/api/runs", json={"kind": "udp", "clients": 1, "packets": 1},
                    headers=_auth(token)).status_code != 202:
        assert time.time() < deadline
        time.sleep(0.05)


@pytest.mark.parametrize("frame,run_id,code", [
    ({"token": "fake"}, "1", 4401),
    ({}, "1", 4401),
    (None, "999", 4404),
])
def test_websocket_refuses_bad_token_or_unknown_run(dash, frame, run_id, code):
    token = _login(dash)
    with dash.websocket_connect(f"/ws/runs/{run_id}") as ws:
        ws.send_json({"token": token} if frame is None else frame)
        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()
    assert info.value.code == code


def test_web_page_and_assets_are_served_without_external_hosts(dash):
    page = dash.get("/")
    assert page.status_code == 200
    assert page.headers["content-security-policy"] == "default-src 'self'"
    for name in ("app.js", "style.css"):
        assert f"/static/{name}" in page.text
        asset = dash.get(f"/static/{name}")
        assert asset.status_code == 200 and "https://" not in asset.text


@pytest.mark.parametrize("body,event_type,field", [
    ({"kind": "load", "clients": 4, "rooms": 1, "messages": 6, "interval": 0.15}, "sample", "delivered_per_s"),
    ({"kind": "udp", "clients": 2, "packets": 30, "interval": 0.02}, "sample", "received_per_s"),
    ({"kind": "ramp", "steps": [2, 4]}, "step", "server"),
])
def test_run_sends_chart_data(dash, body, event_type, field):
    token = _login(dash)
    run_id = dash.post("/api/runs", json=body, headers=_auth(token)).json()["id"]
    charts = [e for e in _watch(dash, run_id, token) if e["type"] == event_type]
    assert charts and all(field in e for e in charts)


def test_fuzz_run_streams_each_case(dash, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)  # không gọi LLM thật trong test
    token = _login(dash)
    run_id = dash.post("/api/runs", json={"kind": "fuzz", "use_ai": True}, headers=_auth(token)).json()["id"]
    events = _watch(dash, run_id, token)
    cases = [e for e in events if e["type"] == "case"]
    result = events[-1]["result"]
    assert events[-1]["status"] == "done"
    assert result["source"] == "fallback" and len(cases) == result["cases"] > 0


LONG_RUNS = [
    {"kind": "load", "clients": 4, "rooms": 1, "messages": 1000, "interval": 1},
    {"kind": "udp", "clients": 2, "packets": 10000, "interval": 0.05},
    {"kind": "ramp", "steps": [3] * 20},
    {"kind": "fuzz"},
]


def _wait_no_connections(client) -> None:
    deadline = time.time() + 5
    while client.target.sessions:
        assert time.time() < deadline, "còn kết nối treo trên máy chủ mẫu"
        time.sleep(0.05)


def _assert_next_run_accepted(client, token: str) -> None:
    r = client.post("/api/runs", json={"kind": "udp", "clients": 1, "packets": 1}, headers=_auth(token))
    assert r.status_code == 202
    assert _watch(client, r.json()["id"], token)[-1]["status"] == "done"


@pytest.mark.parametrize("body", LONG_RUNS, ids=lambda b: b["kind"])
def test_cancel_stops_run_and_closes_connections(dash, body):
    token = _login(dash)
    run_id = dash.post("/api/runs", json=body, headers=_auth(token)).json()["id"]
    time.sleep(1.0)
    r = dash.post(f"/api/runs/{run_id}/cancel", headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert _watch(dash, run_id, token)[-1]["status"] == "cancelled"
    _wait_no_connections(dash)
    _assert_next_run_accepted(dash, token)


def test_cancel_is_refused_for_others_and_finished_runs(dash):
    token, other = _login(dash), _login(dash, "bob")
    run_id = dash.post("/api/runs", json=LONG_RUNS[0], headers=_auth(token)).json()["id"]
    url = f"/api/runs/{run_id}/cancel"
    assert dash.post(url).status_code == 401
    assert dash.post(url, headers=_auth(other)).status_code == 403
    assert dash.post("/api/runs/999/cancel", headers=_auth(token)).status_code == 404
    assert dash.post(url, headers=_auth(token)).status_code == 200
    assert dash.post(url, headers=_auth(token)).status_code == 409


def test_run_is_stopped_at_time_limit(certs, users):
    with _dashboard(certs, users, run_timeout=1.0) as client:
        token = _login(client)
        run_id = client.post("/api/runs", json=LONG_RUNS[0], headers=_auth(token)).json()["id"]
        done = _watch(client, run_id, token)[-1]
        assert done["status"] == "timeout" and done["result"] is None
        _wait_no_connections(client)


def test_default_time_limit_is_five_minutes():
    assert RUN_TIMEOUT == 300
