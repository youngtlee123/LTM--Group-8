"""Kiểm thử thư viện client và CLI (dùng stream giả, không cần máy chủ thật)."""

import asyncio
import json

import pytest

from client import cli
from client.connection import ChatClient, ChatError
from common import protocol
from common.protocol import ErrorCode, ProtocolError, T


class FakeWriter:
    """Ghi lại yêu cầu của client; mỗi yêu cầu được responder trả lời vào reader."""

    def __init__(self, reader, responder):
        self.reader, self.responder = reader, responder
        self.sent, self.closed = [], False

    def write(self, data):
        msg = json.loads(data[4:].decode("utf-8"))
        self.sent.append(msg)
        for reply in self.responder(msg):
            self.reader.feed_data(protocol.encode(reply))

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    async def wait_closed(self):
        return None


def make_client(responder=lambda req: [], timeout=2.0):
    reader = asyncio.StreamReader()
    writer = FakeWriter(reader, responder)
    return ChatClient(timeout=timeout, reader=reader, writer=writer), reader, writer


def answer(req, type_, **data):
    return protocol.make(type_, data, req["id"])


def run(coro_fn):
    return asyncio.run(coro_fn())


def test_connect_uses_tls_context_and_requires_cafile(monkeypatch):
    seen = {}

    async def fake_open(host, port, **kw):
        seen.update(host=host, port=port, **kw)
        return "R", "W"

    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    monkeypatch.setattr("client.connection.client_context", lambda cafile: ("CTX", cafile))

    async def go():
        with pytest.raises(ValueError):
            await ChatClient().connect()
        c = ChatClient("localhost", 1234, cafile="ca.crt")
        await c.connect()
        return c

    c = run(go)
    assert seen["ssl"] == ("CTX", "ca.crt") and seen["port"] == 1234
    assert (c.reader, c.writer) == ("R", "W")


def test_ids_increment_per_request():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.PONG, server_ts=1)])
        await c.ping()
        await c.ping()
        return [m["id"] for m in w.sent]

    assert run(go) == [1, 2]


def test_request_returns_matching_reply():
    def responder(req):
        stray = protocol.make(T.PONG, {"server_ts": 0}, 99)
        return [stray, answer(req, T.PONG, server_ts=5)]

    async def go():
        c, _, _ = make_client(responder)
        return await c.request(T.PING)

    assert run(go)["data"]["server_ts"] == 5


def test_events_buffered_while_waiting_for_reply():
    def responder(req):
        event = protocol.make(T.MSG, {"from": "bob", "text": "hi"})
        return [event, answer(req, T.PONG, server_ts=1)]

    async def go():
        c, _, _ = make_client(responder)
        await c.ping()
        return await c.next_event()

    assert run(go)["data"]["text"] == "hi"


def test_error_reply_raises_chat_error():
    async def go():
        c, _, _ = make_client(lambda req: [protocol.error(ErrorCode.AUTH_FAILED, "sai", req["id"])])
        await c.auth("alice", "x")

    with pytest.raises(ChatError) as exc:
        run(go)
    assert exc.value.code == ErrorCode.AUTH_FAILED
    assert isinstance(exc.value, ProtocolError)


def test_error_without_id_raises():
    async def go():
        c, reader, _ = make_client()
        reader.feed_data(protocol.encode(protocol.error(ErrorCode.TIMEOUT, "het gio")))
        await c.ping()

    with pytest.raises(ChatError) as exc:
        run(go)
    assert exc.value.code == ErrorCode.TIMEOUT


def test_closed_connection_raises():
    async def go():
        c, reader, _ = make_client()
        reader.feed_eof()
        await c.ping()

    with pytest.raises(ConnectionError):
        run(go)


def test_request_times_out_without_reply():
    async def go():
        c, _, _ = make_client(timeout=0.05)
        await c.ping()

    with pytest.raises(asyncio.TimeoutError):
        run(go)


def test_auth_stores_token():
    async def go():
        ok = lambda req: [answer(req, T.AUTH_OK, username="alice", token="T1", rooms=["general"])]
        c, _, w = make_client(ok)
        data = await c.auth("alice", "pw")
        return c.token, data["rooms"], w.sent[0]["data"]

    token, rooms, sent = run(go)
    assert ChatClient.login is ChatClient.auth
    assert (token, rooms) == ("T1", ["general"])
    assert sent == {"username": "alice", "password": "pw"}


def test_join_and_leave_payload():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.JOINED, room="general", members=[], history=[])])
        await c.join("general")
        await c.leave("general")
        return [(m["type"], m["data"]) for m in w.sent]

    assert run(go) == [(T.JOIN, {"room": "general"}), (T.LEAVE, {"room": "general"})]


def test_send_payload_has_client_ts():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.ACK, room="general", msg_id=1, server_ts=2)])
        await c.send("general", "xin chào", client_ts=123.5)
        return w.sent[0]

    sent = run(go)
    assert sent["type"] == T.SEND
    assert sent["data"] == {"room": "general", "text": "xin chào", "client_ts": 123.5}


def test_history_payload_and_result():
    async def go():
        msgs = [{"from": "bob", "text": "a"}]
        c, _, w = make_client(lambda req: [answer(req, T.HISTORY_RESULT, room="general", messages=msgs)])
        return await c.history("general", limit=7), w.sent[0]["data"]

    result, sent = run(go)
    assert result == [{"from": "bob", "text": "a"}]
    assert sent == {"room": "general", "limit": 7}


def test_list_rooms_returns_rooms():
    async def go():
        rooms = [{"name": "general", "members": 2}]
        c, _, _ = make_client(lambda req: [answer(req, T.ROOMS, rooms=rooms)])
        return await c.list_rooms()

    assert run(go) == [{"name": "general", "members": 2}]


def test_next_event_prefers_buffer_then_stream():
    async def go():
        c, reader, _ = make_client()
        c.events.append(protocol.make(T.PRESENCE, {"user": "bob"}))
        reader.feed_data(protocol.encode(protocol.make(T.MSG, {"text": "x"})))
        return (await c.next_event())["type"], (await c.next_event())["type"]

    assert run(go) == (T.PRESENCE, T.MSG)


def test_cli_parser_send_and_listen():
    p = cli.build_parser()
    a = p.parse_args(["--user", "alice", "send", "general", "hi"])
    assert (a.action, a.room, a.text, a.port) == ("send", "general", "hi", 9443)
    b = p.parse_args(["--user", "alice", "listen", "general", "--count", "3"])
    assert (b.action, b.count) == ("listen", 3)


def test_cli_requires_user_and_cafile(monkeypatch):
    monkeypatch.delenv("CHAT_USER", raising=False)
    monkeypatch.delenv("CHAT_CAFILE", raising=False)
    with pytest.raises(SystemExit):
        cli.main(["--cafile", "ca.crt", "rooms"])
    with pytest.raises(SystemExit):
        cli.main(["--user", "alice", "rooms"])


class RecordingClient:
    calls = []

    def __init__(self, host, port, cafile):
        RecordingClient.calls.append(("init", host, port, cafile))

    async def connect(self):
        return None

    async def auth(self, user, password):
        RecordingClient.calls.append(("auth", user, password))

    async def join(self, room):
        RecordingClient.calls.append(("join", room))

    async def send(self, room, text):
        RecordingClient.calls.append(("send", room, text))
        return {"msg_id": 1}

    async def close(self):
        RecordingClient.calls.append(("close",))


def test_cli_password_from_env_and_send(monkeypatch):
    monkeypatch.setenv("CHAT_PASSWORD", "s3cret")
    RecordingClient.calls.clear()
    cli.main(["--user", "alice", "--cafile", "ca.crt", "send", "general", "hi"],
                  client_factory=RecordingClient)
    calls = RecordingClient.calls
    assert ("auth", "alice", "s3cret") in calls
    assert [c[0] for c in calls if c[0] != "init"] == ["auth", "join", "send", "close"]
    with pytest.raises(SystemExit):  # không có tùy chọn --password
        cli.build_parser().parse_args(["--password=x", "rooms"])
