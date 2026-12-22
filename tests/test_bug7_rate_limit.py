"""Lỗi cài sẵn L7: bản v0 không giới hạn tốc độ gửi tin, bản v1 trả 429 (docs/SPEC.md mục 4)."""

import asyncio

from conftest import PASSWORD, running_server

from common import protocol
from common.protocol import T, ErrorCode
from common.tls import client_context

BURST = 30


async def flood(port, certs):
    """Đăng nhập, JOIN rồi gửi dồn BURST tin SEND không chờ ACK; trả về danh sách trả lời theo id."""
    reader, writer = await asyncio.open_connection(
        "127.0.0.1", port, ssl=client_context(certs[0]), server_hostname="localhost")
    try:
        writer.write(protocol.encode(protocol.make(T.AUTH, {"username": "alice", "password": PASSWORD}, 1)))
        writer.write(protocol.encode(protocol.make(T.JOIN, {"room": "general"}, 2)))
        for i in range(BURST):
            writer.write(protocol.encode(protocol.make(T.SEND, {"room": "general", "text": f"spam {i}"}, 100 + i)))
        await writer.drain()
        replies = {}
        while len(replies) < BURST:
            msg = await asyncio.wait_for(protocol.read_frame(reader), 3.0)
            if isinstance(msg.get("id"), int) and msg["id"] >= 100:
                replies[msg["id"]] = msg
        return replies
    finally:
        writer.close()


def test_v0_accepts_flood_without_rate_limit(certs, users):
    async def go():
        async with running_server(certs, users, mode="v0", rate_per_sec=1, rate_burst=5) as (service, port):
            replies = await flood(port, certs)
            assert all(m["type"] == T.ACK for m in replies.values())
            assert service.stats["messages"] == BURST

    asyncio.run(go())


def test_v1_rate_limits_flood(certs, users):
    async def go():
        async with running_server(certs, users, mode="v1", rate_per_sec=1, rate_burst=5) as (service, port):
            replies = await flood(port, certs)
            types = [replies[100 + i]["type"] for i in range(BURST)]
            assert types[:5] == [T.ACK] * 5
            limited = [m for m in replies.values() if m["type"] == T.ERROR]
            assert limited and all(m["data"]["code"] == ErrorCode.RATE_LIMITED for m in limited)
            assert service.stats["messages"] < BURST

    asyncio.run(go())
