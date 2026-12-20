"""Kiểm thử thư viện client và CLI (dùng stream giả, không cần máy chủ thật)."""

import asyncio
import json

import pytest

from client import ChatClient, ChatError, cli
from client.connection import CLOSED
from common import protocol
from common.protocol import ErrorCode, T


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

    def get_extra_info(self, name):
        return None

    def close(self):
        self.closed = True
        self.reader.feed_eof()

    async def wait_closed(self):
        return None


def make_client(responder=lambda req: [], timeout=2.0):
    """Phải gọi bên trong event loop (attach tạo tác vụ đọc nền)."""
    reader = asyncio.StreamReader()
    writer = FakeWriter(reader, responder)
    c = ChatClient(timeout=timeout)
    c.attach(reader, writer)
    return c, reader, writer


def answer(req, type_, **data):
    return protocol.make(type_, data, req["id"])


def run(coro_fn):
    return asyncio.run(coro_fn())


def test_connect_uses_tls_context_and_requires_cafile(monkeypatch):
    seen = {}

    async def fake_open(host, port, **kw):
        seen.update(host=host, port=port, **kw)
        reader = asyncio.StreamReader()
        return reader, FakeWriter(reader, lambda req: [])

    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    monkeypatch.setattr("client.connection.client_context", lambda cafile: ("CTX", cafile))

    async def go():
        with pytest.raises(ValueError):
            await ChatClient().connect()
        c = ChatClient("127.0.0.1", 1234, cafile="ca.crt")
        await c.connect()
        await c.close()

    run(go)
    assert seen["ssl"] == ("CTX", "ca.crt") and seen["port"] == 1234
    assert seen["server_hostname"] == "127.0.0.1"


def test_ids_increment_per_request():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.PONG, server_ts=1)])
        await c.ping()
        await c.ping()
        await c.close()
        return [m["id"] for m in w.sent]

    assert run(go) == [1, 2]


def test_request_returns_matching_reply_data():
    def responder(req):
        stray = protocol.make(T.PONG, {"server_ts": 0}, 99)
        return [stray, answer(req, T.PONG, server_ts=5)]

    async def go():
        c, _, _ = make_client(responder)
        data = await c.request(T.PING)
        await c.close()
        return data

    assert run(go) == {"server_ts": 5}


def test_events_queued_while_waiting_for_reply():
    def responder(req):
        event = protocol.make(T.MSG, {"from": "bob", "text": "hi"})
        return [event, answer(req, T.PONG, server_ts=1)]

    async def go():
        c, _, _ = make_client(responder)
        await c.ping()
        event = await c.next_event(timeout=1)
        await c.close()
        return event

    assert run(go)["data"]["text"] == "hi"


def test_error_reply_raises_chat_error():
    async def go():
        c, _, _ = make_client(lambda req: [protocol.error(ErrorCode.AUTH_FAILED, "sai", req["id"])])
        try:
            await c.login("alice", "x")
        finally:
            await c.close()

    with pytest.raises(ChatError) as exc:
        run(go)
    assert exc.value.code == ErrorCode.AUTH_FAILED


def test_error_without_id_goes_to_events():
    async def go():
        c, reader, _ = make_client()
        reader.feed_data(protocol.encode(protocol.error(ErrorCode.TIMEOUT, "het gio")))
        event = await c.next_event(timeout=1)
        await c.close()
        return event

    event = run(go)
    assert event["type"] == T.ERROR and event["data"]["code"] == ErrorCode.TIMEOUT


def test_closed_connection_fails_pending_and_emits_closed():
    async def go():
        c, reader, _ = make_client()
        task = asyncio.create_task(c.ping())
        await asyncio.sleep(0)
        reader.feed_eof()
        with pytest.raises(ConnectionError):
            await task
        event = await c.next_event(timeout=1)
        with pytest.raises(ConnectionError):  # gửi tiếp sau khi đã đóng
            await c.ping()
        await c.close()
        return event["type"]

    assert run(go) == CLOSED


def test_request_times_out_without_reply():
    async def go():
        c, _, _ = make_client(timeout=0.05)
        try:
            await c.ping()
        finally:
            await c.close()

    with pytest.raises(asyncio.TimeoutError):
        run(go)


def test_login_stores_token():
    async def go():
        ok = lambda req: [answer(req, T.AUTH_OK, username="alice", token="T1", rooms=["general"])]
        c, _, w = make_client(ok)
        data = await c.login("alice", "pw")
        await c.close()
        return c.username, c.token, data["rooms"], w.sent[0]["data"]

    user, token, rooms, sent = run(go)
    assert (user, token, rooms) == ("alice", "T1", ["general"])
    assert sent == {"username": "alice", "password": "pw"}


def test_join_and_leave_payload():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.JOINED, room="general", members=[], history=[])])
        await c.join("general")
        await c.leave("general")
        await c.close()
        return [(m["type"], m["data"]) for m in w.sent]

    assert run(go) == [(T.JOIN, {"room": "general"}), (T.LEAVE, {"room": "general"})]


def test_send_payload_has_client_ts():
    async def go():
        c, _, w = make_client(lambda req: [answer(req, T.ACK, room="general", msg_id=1, server_ts=2)])
        await c.send("general", "xin chào", client_ts=123.5)
        await c.close()
        return w.sent[0]

    sent = run(go)
    assert sent["type"] == T.SEND
    assert sent["data"] == {"room": "general", "text": "xin chào", "client_ts": 123.5}


def test_history_payload_and_result():
    async def go():
        msgs = [{"from": "bob", "text": "a"}]
        c, _, w = make_client(lambda req: [answer(req, T.HISTORY_RESULT, room="general", messages=msgs)])
        result = await c.history("general", limit=7)
        await c.close()
        return result, w.sent[0]["data"]

    result, sent = run(go)
    assert result == [{"from": "bob", "text": "a"}]
    assert sent == {"room": "general", "limit": 7}


def test_list_rooms_returns_rooms():
    async def go():
        rooms = [{"name": "general", "members": 2}]
        c, _, _ = make_client(lambda req: [answer(req, T.ROOMS, rooms=rooms)])
        result = await c.list_rooms()
        await c.close()
        return result

    assert run(go) == [{"name": "general", "members": 2}]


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

    async def login(self, user, password):
        RecordingClient.calls.append(("login", user, password))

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
    assert ("login", "alice", "s3cret") in calls
    assert [c[0] for c in calls if c[0] != "init"] == ["login", "join", "send", "close"]
    with pytest.raises(SystemExit):  # không có tùy chọn --password
        cli.build_parser().parse_args(["--password=x", "rooms"])


def test_cli_listen_waits_past_timeout_and_stops_on_closed():
    """--count 0 không thoát sau timeout; chỉ dừng khi máy chủ đóng kết nối."""

    async def go():
        c, reader, _ = make_client(lambda req: [answer(req, T.JOINED, room="general")], timeout=0.05)

        async def later():
            await asyncio.sleep(0.2)  # lâu hơn timeout 0.05 s của client
            reader.feed_data(protocol.encode(protocol.make(T.MSG, {"from": "bob", "text": "hi"})))
            reader.feed_eof()

        asyncio.create_task(later())
        args = cli.build_parser().parse_args(["listen", "general"])
        with pytest.raises(ConnectionError):
            await cli.do_listen(c, args)
        await c.close()

    run(go)
