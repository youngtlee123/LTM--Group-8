"""Kiểm thử máy chủ mẫu qua TCP/TLS thật: xác thực, nhiều phòng, lỗi giao thức, v0 và v1, UDP probe."""

import asyncio
import socket
import ssl

import pytest
from conftest import PASSWORD, running_server

from client.connection import ChatClient, ChatError
from common.protocol import T, ErrorCode
from target import udp_probe


async def connect(port, certs, user=None):
    c = ChatClient("127.0.0.1", port, certs[0])
    await c.connect()
    if user:
        await c.login(user, PASSWORD)
    return c


async def next_event(c, type_, timeout=2.0):
    while True:
        msg = await asyncio.wait_for(c.events.get(), timeout)
        if msg["type"] == type_:
            return msg["data"]


def test_tls13_and_login(certs, users):
    async def go():
        async with running_server(certs, users) as (_, port):
            c = await connect(port, certs)
            assert c.tls_version == "TLSv1.3"
            with pytest.raises(ChatError) as exc:
                await c.join("general")
            assert exc.value.code == ErrorCode.UNAUTHENTICATED
            with pytest.raises(ChatError) as exc:
                await c.login("alice", "wrong-password")
            assert exc.value.code == ErrorCode.AUTH_FAILED
            data = await c.login("alice", PASSWORD)
            assert data["token"] and "general" in data["rooms"]
            await c.close()

    asyncio.run(go())


def test_tls12_client_rejected(certs, users):
    async def go():
        async with running_server(certs, users) as (_, port):
            ctx = ssl.create_default_context(cafile=certs[0])
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            with pytest.raises((ssl.SSLError, ConnectionError)):
                await asyncio.open_connection("127.0.0.1", port, ssl=ctx, server_hostname="localhost")

    asyncio.run(go())


def test_broadcast_only_to_same_room(certs, users):
    async def go():
        async with running_server(certs, users) as (_, port):
            alice, bob, carol = [await connect(port, certs, u) for u in ("alice", "bob", "carol")]
            await alice.join("dev")
            await bob.join("dev")
            await carol.join("random")
            assert (await next_event(alice, T.PRESENCE))["user"] == "bob"
            ack = await alice.send("dev", "deploy lúc 3h nhé")
            got = await next_event(bob, T.MSG)
            assert got["text"] == "deploy lúc 3h nhé" and got["msg_id"] == ack["msg_id"]
            with pytest.raises(asyncio.TimeoutError):
                await next_event(carol, T.MSG, timeout=0.3)
            with pytest.raises(ChatError) as exc:
                await carol.send("dev", "không phải thành viên")
            assert exc.value.code == ErrorCode.NOT_IN_ROOM
            for c in (alice, bob, carol):
                await c.close()

    asyncio.run(go())


def test_bad_json_keeps_connection_but_oversized_frame_closes(certs, users):
    async def go():
        async with running_server(certs, users) as (_, port):
            c = await connect(port, certs, "alice")
            body = b"{oops"
            c._writer.write(len(body).to_bytes(4, "big") + body)
            assert (await next_event(c, T.ERROR))["code"] == ErrorCode.BAD_REQUEST
            assert "server_ts" in await c.ping()
            c._writer.write((10_000_000).to_bytes(4, "big"))
            assert (await next_event(c, T.ERROR))["code"] == ErrorCode.FRAME_TOO_LARGE
            await next_event(c, "CLOSED")

    asyncio.run(go())


async def _send_body(c, body: bytes) -> None:
    c._writer.write(len(body).to_bytes(4, "big") + body)


def test_lone_surrogate_does_not_break_room(certs, users):
    """L10: tin có nửa ký tự Unicode từng làm ngắt mọi người trong phòng."""

    async def go():
        async with running_server(certs, users) as (_, port):
            a, b = await connect(port, certs, "alice"), await connect(port, certs, "bob")
            await a.join("dev")
            await b.join("dev")
            await _send_body(a, b'{"v":1,"type":"SEND","data":{"room":"dev","text":"\\ud800"}}')
            assert (await next_event(a, T.ERROR))["code"] == ErrorCode.BAD_REQUEST
            await a.send("dev", "\U0001f600 vẫn gửi được")
            assert (await next_event(b, T.MSG))["text"] == "\U0001f600 vẫn gửi được"
            assert len(await b.history("dev")) == 1
            for x in (a, b):
                await x.close()

    asyncio.run(go())


def test_long_history_fits_in_one_frame(certs, users):
    """L11: 20 tin dài có dấu vượt 64 KiB, người mới từng không JOIN được."""

    async def go():
        async with running_server(certs, users) as (_, port):
            a, b = await connect(port, certs, "alice"), await connect(port, certs, "bob")
            await a.join("dev")
            for i in range(20):
                await a.send("dev", f"{i:02d}" + "ế" * 1998)
            history = (await b.join("dev"))["history"]
            assert 0 < len(history) < 20
            assert history[-1]["text"].startswith("19")  # giữ tin mới nhất, bỏ tin cũ
            for x in (a, b):
                await x.close()

    asyncio.run(go())


def test_very_long_integer_gets_error_and_keeps_connection(certs, users):
    """L12: json.loads ném ValueError (không phải JSONDecodeError) khi số có hơn 4300 chữ số."""

    async def go():
        async with running_server(certs, users) as (_, port):
            c = await connect(port, certs, "alice")
            await _send_body(c, b'{"v":1,"type":"PING","data":{"n":' + b"1" * 5000 + b"}}")
            assert (await next_event(c, T.ERROR))["code"] == ErrorCode.BAD_REQUEST
            assert "server_ts" in await c.ping()
            await c.close()

    asyncio.run(go())


def test_auth_timeout_v1_but_not_v0(certs, users):
    async def go():
        async with running_server(certs, users, auth_timeout=0.3) as (_, port):
            c = await connect(port, certs)
            assert (await next_event(c, T.ERROR))["code"] == ErrorCode.TIMEOUT
            await next_event(c, "CLOSED")
        async with running_server(certs, users, auth_timeout=0.3, mode="v0") as (_, port):
            c = await connect(port, certs)
            with pytest.raises(asyncio.TimeoutError):  # v0: kết nối chưa đăng nhập bị giữ mãi
                await next_event(c, T.ERROR, timeout=1.0)
            await c.close()

    asyncio.run(go())


def test_rate_limit(certs, users):
    async def go():
        async with running_server(certs, users, rate_per_sec=1, rate_burst=3) as (_, port):
            c = await connect(port, certs, "alice")
            await c.join("general")
            for i in range(3):
                await c.send("general", f"m{i}")
            with pytest.raises(ChatError) as exc:
                await c.send("general", "too fast")
            assert exc.value.code == ErrorCode.RATE_LIMITED
            await c.close()

    asyncio.run(go())


def test_max_connections(certs, users):
    async def go():
        async with running_server(certs, users, max_connections=2) as (_, port):
            a, b = await connect(port, certs), await connect(port, certs)
            await a.ping(), await b.ping()
            c = await connect(port, certs)
            assert (await next_event(c, T.ERROR))["code"] == ErrorCode.SERVER_BUSY
            for x in (a, b, c):
                await x.close()

    asyncio.run(go())


def test_udp_probe_echo_and_drops_garbage(certs, users):
    async def go():
        async with running_server(certs, users) as (service, _):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(2)
            sock.sendto(udp_probe.pack(7, 42, 123456), ("127.0.0.1", service.udp_port))
            data, _ = await asyncio.to_thread(sock.recvfrom, 64)
            assert udp_probe.unpack(data) == (udp_probe.FLAG_ECHO, 7, 42, 123456)
            sock.sendto(b"garbage", ("127.0.0.1", service.udp_port))
            sock.sendto(udp_probe.pack(1, 1, 1, udp_probe.FLAG_ECHO), ("127.0.0.1", service.udp_port))
            await asyncio.sleep(0.2)
            assert service.udp_stats["malformed"] == 2 and service.udp_stats["echoed"] == 1
            sock.close()

    asyncio.run(go())
