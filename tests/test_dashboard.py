"""Dashboard: đăng nhập, tạo đợt chạy qua REST, xem tiến độ qua WebSocket (máy chủ mẫu thật)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from conftest import PASSWORD, server_in_thread
from dashboard.app import build_app
from loadfuzz.settings import Settings
from target.auth import AuthService


@pytest.fixture
def dash(certs, users):
    with server_in_thread(certs, users) as (svc, port):
        settings = Settings(host="127.0.0.1", tcp_port=port, udp_port=svc.udp_port, cafile=certs[0],
                            password=PASSWORD, server_name="localhost")
        with TestClient(build_app(settings, AuthService(dict(users)), max_clients=100, out_dir=None)) as client:
            yield client


def _login(client) -> str:
    r = client.post("/api/login", json={"username": "alice", "password": PASSWORD})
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
    {"kind": "fuzz"},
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
