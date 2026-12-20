"""Kiểm thử: một khung bị cắt thành nhiều mảnh ngẫu nhiên vẫn được máy chủ ghép và đọc đúng.

TCP là luồng byte, không giữ ranh giới "tin nhắn". Một lần write() bên gửi có thể
tới bên nhận thành nhiều lần đọc, hoặc nhiều khung dính vào một lần đọc. Máy chủ
phải dựa vào 4 byte độ dài để ghép lại, không được giả định "một lần đọc = một khung".
Test này gửi khung qua TLS thật, mỗi mảnh một lần write() + drain() + nghỉ ngắn,
để mỗi mảnh đi thành một bản ghi TLS / gói TCP riêng.
"""

from __future__ import annotations

import asyncio
import random

import pytest
from conftest import PASSWORD, running_server

from common import protocol
from common.protocol import T
from common.tls import client_context


def random_cuts(data: bytes, rng: random.Random, max_pieces: int = 12) -> list[bytes]:
    """Cắt data thành 2..max_pieces mảnh ở các vị trí ngẫu nhiên (có thể cắt giữa header 4 byte)."""
    n = rng.randint(2, min(max_pieces, len(data)))
    points = sorted(rng.sample(range(1, len(data)), n - 1))
    return [data[a:b] for a, b in zip([0, *points], [*points, len(data)])]


async def send_in_pieces(writer: asyncio.StreamWriter, data: bytes, rng: random.Random) -> int:
    pieces = random_cuts(data, rng)
    for piece in pieces:
        writer.write(piece)
        await writer.drain()
        await asyncio.sleep(rng.uniform(0, 0.01))  # nghỉ để mảnh không bị gộp lại
    return len(pieces)


async def reply(reader: asyncio.StreamReader) -> dict:
    """Đọc khung trả lời kế tiếp, bỏ qua sự kiện không có "id" (MSG, PRESENCE)."""
    while True:
        msg = await asyncio.wait_for(protocol.read_frame(reader), 2.0)
        if "id" in msg:
            return msg


@pytest.mark.parametrize("mode", ["v1", "v0"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_frame_split_into_random_pieces(certs, users, mode, seed):
    rng = random.Random(seed)  # seed cố định: lỗi nào cũng chạy lại được y hệt

    async def go():
        async with running_server(certs, users, mode=mode) as (_, port):
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", port, ssl=client_context(certs[0]), server_hostname="localhost")
            try:
                # 1. AUTH bị cắt nhiều mảnh -> vẫn AUTH_OK
                auth = protocol.encode(protocol.make(
                    T.AUTH, {"username": "alice", "password": PASSWORD}, 1))
                assert await send_in_pieces(writer, auth, rng) >= 2
                got = await reply(reader)
                assert (got["type"], got["id"]) == (T.AUTH_OK, 1)

                # 2. JOIN rồi gửi tin tiếng Việt dài, cắt cả giữa ký tự UTF-8 nhiều byte
                join = protocol.encode(protocol.make(T.JOIN, {"room": "general"}, 5))
                await send_in_pieces(writer, join, rng)
                got = await reply(reader)
                assert (got["type"], got["id"]) == (T.JOINED, 5)
                text = "Xin chào cả nhóm 👋 " * 50
                send = protocol.encode(protocol.make(T.SEND, {"room": "general", "text": text}, 2))
                await send_in_pieces(writer, send, rng)
                got = await reply(reader)
                assert (got["type"], got["id"]) == (T.ACK, 2)

                # 3. Hai khung dính liền rồi cắt ngẫu nhiên -> tách đúng 2 trả lời theo thứ tự
                both = (protocol.encode(protocol.make(T.PING, id_=3))
                        + protocol.encode(protocol.make(T.PING, id_=4)))
                await send_in_pieces(writer, both, rng)
                first, second = await reply(reader), await reply(reader)
                assert [(m["type"], m["id"]) for m in (first, second)] == [(T.PONG, 3), (T.PONG, 4)]
            finally:
                writer.close()

    asyncio.run(go())
