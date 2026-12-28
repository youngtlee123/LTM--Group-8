"""Kiểm thử thư viện client và CLI (dùng stream giả, không cần máy chủ thật)."""

import asyncio
import json

import pytest

from client import ChatClient, ChatError, cli
from client.connection import CLOSED
from common import protocol
from common.protocol import ErrorCode, ProtocolError, T


class FakeTLS:
    def version(self):
        return "TLSv1.3"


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

    def get_extra_info(self, name):
        return FakeTLS() if name == "ssl_object" else None


def make_client(responder=lambda req: [], timeout=2.0):
    """Gọi bên trong coroutine: tạo client với stream giả và bật task đọc nền."""
    reader = asyncio.StreamReader()
    writer = FakeWriter(reader, responder)
    client = ChatClient(timeout=timeout, reader=reader, writer=writer)
    client.start()
    return client, reader, writer


def answer(req, type_, **data):
    return protocol.make(type_, data, req["id"])


def run(coro_fn):
    return asyncio.run(coro_fn())


def test_connect_starts_reader_and_reports_tls(monkeypatch):
    seen = {}

    async def fake_open(host, port, **kw):
        reader = asyncio.StreamReader()
        seen.update(host=host, port=port, reader=reader, **kw)
        return reader, FakeWriter(reader, lambda req: [])

    monkeypatch.setattr(asyncio, "open_connection", fake_open)
    monkeypatch.setattr("client.connection.client_context", lambda cafile: ("CTX", cafile))

    async def go():
        with pytest.raises(ValueError):
            await ChatClient().connect()
        c = ChatClient("localhost", 1234, cafile="ca.crt")
        await c.connect()
        info = (c._reader is seen["reader"], c._task is not None and not c._task.done(),
                c.tls_version)
        await c.close()
        return info

    assert run(go) == (True, True, "TLSv1.3")
    assert seen["ssl"] == ("CTX", "ca.crt") and seen["port"] == 1234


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


def test_msg_and_presence_go_to_events_in_order():
    def responder(req):
        msg = protocol.make(T.MSG, {"from": "bob", "text": "hi"})
        presence = protocol.make(T.PRESENCE, {"room": "general", "user": "bob", "event": "join"})
        return [msg, presence, answer(req, T.PONG, server_ts=1)]

    async def go():
        c, _, _ = make_client(responder)
        await c.ping()
        return [(await c.next_event())["type"], (await c.next_event())["type"]]

    assert run(go) == [T.MSG, T.PRESENCE]


def test_error_reply_raises_chat_error():
    async def go():
        c, _, _ = make_client(lambda req: [protocol.error(ErrorCode.AUTH_FAILED, "sai", req["id"])])
        await c.auth("alice", "x")

    with pytest.raises(ChatError) as exc:
        run(go)
    assert exc.value.code == ErrorCode.AUTH_FAILED
    assert isinstance(exc.value, ProtocolError)


def test_error_without_id_goes_to_events():
    async def go():
        c, reader, _ = make_client()
        reader.feed_data(protocol.encode(protocol.error(ErrorCode.TIMEOUT, "het gio")))
        return await c.next_event()

    event = run(go)
    assert event["type"] == T.ERROR and event["data"]["code"] == 408


def test_server_close_fails_request_and_emits_closed():
    async def go():
        c, reader, _ = make_client()
        reader.feed_eof()
        with pytest.raises(ConnectionError):
            await c.ping()
        return (await c.next_event())["type"], (await c.next_event())["type"]

    assert run(go) == (CLOSED, CLOSED)  # CLOSED được giữ lại cho các lần gọi sau


def test_request_times_out_without_reply():
    async def go():
        c, _, _ = make_client(timeout=0.05)
        await c.ping()

    with pytest.raises(asyncio.TimeoutError):
        run(go)


def test_auth_stores_token_and_login_is_alias():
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


def test_next_event_without_timeout_waits_beyond_client_timeout():
    async def go():
        c, reader, _ = make_client(timeout=0.05)  # timeout của yêu cầu, không áp cho next_event()

        async def feed_later():
            await asyncio.sleep(0.2)
            reader.feed_data(protocol.encode(protocol.make(T.MSG, {"text": "muộn"})))

        feeder = asyncio.create_task(feed_later())
        event = await c.next_event()
        await feeder
        return event

    assert run(go)["data"]["text"] == "muộn"


def test_cli_arguments(monkeypatch):
    p = cli.build_parser()
    a = p.parse_args(["--user", "alice", "send", "general", "hi"])
    assert (a.action, a.room, a.text, a.port) == ("send", "general", "hi", 9443)
    b = p.parse_args(["--user", "alice", "listen", "general", "--count", "3"])
    assert (b.action, b.count) == ("listen", 3)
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
        
    async def list_rooms(self):
        return []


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


class ListenClient(RecordingClient):
    script = []
    next_event_calls = []

    async def next_event(self, *args, **kwargs):
        ListenClient.next_event_calls.append((args, kwargs))
        return ListenClient.script.pop(0)


def test_cli_listen_forever_without_timeout_until_closed(monkeypatch):
    monkeypatch.setenv("CHAT_PASSWORD", "s3cret")
    msg = lambda text: protocol.make(T.MSG, {"from": "bob", "text": text, "room": "general"})
    ListenClient.script = [msg("1"), msg("2"), msg("3"), msg("4"), protocol.make(CLOSED, {"reason": "x"})]
    ListenClient.next_event_calls = []
    with pytest.raises(SystemExit):  # CLOSED -> thoát với thông báo mất kết nối
        cli.main(["--user", "alice", "--cafile", "ca.crt", "listen", "general"],
                 client_factory=ListenClient)
    assert len(ListenClient.next_event_calls) == 5  # --count 0: không dừng sau vài tin
    assert all(c == ((), {}) for c in ListenClient.next_event_calls)  # không truyền timeout


def test_late_reply_is_not_an_event():
    async def go():
        c, reader, writer = make_client(timeout=0.01)
        with pytest.raises(asyncio.TimeoutError):
            await c.ping()
        reader.feed_data(protocol.encode(answer(writer.sent[0], T.PONG, server_ts=1)))
        reader.feed_data(protocol.encode(protocol.make(T.MSG, {"text": "next"})))
        assert (await c.next_event(timeout=1))["type"] == T.MSG
        await c.close()
    run(go)


def test_unknown_event_without_id():
    async def go():
        c, reader, _ = make_client()
        reader.feed_data(protocol.encode(protocol.make("FUTURE_EVENT", {})))
        assert (await c.next_event(timeout=1))["type"] == "FUTURE_EVENT"
        await c.close()
    run(go)


def test_close_wakes_event_waiter_and_bounds_writer():
    async def go():
        c, _, writer = make_client()
        waiter = asyncio.create_task(c.next_event())
        async def stuck():
            await asyncio.Event().wait()
        writer.wait_closed = stuck
        await asyncio.sleep(0)
        await c.close()
        assert (await asyncio.wait_for(waiter, 1))["type"] == CLOSED
    run(go)


def test_cli_reports_certificate_oserror(monkeypatch, capsys):
    class BadClient(RecordingClient):
        async def connect(self):
            raise OSError("bad certificate path")
    monkeypatch.setenv("CHAT_PASSWORD", "pw")
    with pytest.raises(SystemExit):
        cli.main(["--user", "alice", "--cafile", "missing", "rooms"], client_factory=BadClient)
    assert "Traceback" not in capsys.readouterr().err


def test_cli_loads_dotenv_before_parsing(monkeypatch):
    monkeypatch.delenv("CHAT_USER", raising=False)
    monkeypatch.delenv("CHAT_CAFILE", raising=False)
    monkeypatch.setenv("CHAT_PASSWORD", "pw")
    def load():
        monkeypatch.setenv("CHAT_USER", "alice")
        monkeypatch.setenv("CHAT_CAFILE", "ca.crt")
    monkeypatch.setattr(cli, "load_dotenv", load)
    cli.main(["rooms"], client_factory=RecordingClient)
