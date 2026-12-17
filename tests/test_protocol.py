"""Kiểm thử định khung thông điệp (yêu cầu chung 1)."""

import asyncio

import pytest

from common import protocol
from common.protocol import T, ErrorCode, ProtocolError


def feed(data: bytes, eof: bool = True) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    if eof:
        reader.feed_eof()
    return reader


def test_roundtrip_unicode():
    msg = protocol.make(T.SEND, {"room": "general", "text": "Xin chào 👋"}, 7)
    frame = protocol.encode(msg)
    assert int.from_bytes(frame[:4], "big") == len(frame) - 4

    async def go():
        return await protocol.read_frame(feed(frame))

    assert asyncio.run(go()) == msg


def test_two_frames_in_one_chunk_and_split_frames():
    a = protocol.encode(protocol.make(T.PING, id_=1))
    b = protocol.encode(protocol.make(T.PING, id_=2))

    async def go():
        reader = asyncio.StreamReader()
        data = a + b
        # Gửi từng byte để mô phỏng TCP cắt gói tùy ý.
        for i in range(len(data)):
            reader.feed_data(data[i:i + 1])
        reader.feed_eof()
        return [await protocol.read_frame(reader) for _ in range(3)]

    first, second, end = asyncio.run(go())
    assert (first["id"], second["id"], end) == (1, 2, None)


def test_oversized_frame_rejected():
    header = (protocol.MAX_FRAME_SIZE + 1).to_bytes(4, "big")
    async def go():
        return await protocol.read_frame(feed(header))

    with pytest.raises(ProtocolError) as exc:
        asyncio.run(go())
    assert exc.value.code == ErrorCode.FRAME_TOO_LARGE


def test_encode_refuses_oversized_body():
    with pytest.raises(ProtocolError):
        protocol.encode(protocol.make(T.SEND, {"text": "x" * protocol.MAX_FRAME_SIZE}))


@pytest.mark.parametrize("body", [b"not json", b"[1,2]", b'{"no_type":1}', b'{"type":"PING","data":[]}',
                                  b'{"type":"PING","v":2}', b"\xff\xfe"])
def test_bad_body(body):
    with pytest.raises(ProtocolError) as exc:
        protocol.decode_body(body)
    assert exc.value.code == ErrorCode.BAD_REQUEST


def test_truncated_frame_raises():
    frame = protocol.encode(protocol.make(T.PING))
    async def go():
        return await protocol.read_frame(feed(frame[:-2]))

    with pytest.raises(asyncio.IncompleteReadError):
        asyncio.run(go())


def test_deeply_nested_json_is_bad_request_not_crash():
    """Lỗi thật fuzzing tìm ra trên khung A05: json.loads ném RecursionError, không phải JSONDecodeError."""
    body = b'{"type":"PING","data":{"x":' + b"[" * 20000 + b"]" * 20000 + b"}}"
    with pytest.raises(ProtocolError) as exc:
        protocol.decode_body(body)
    assert exc.value.code == ErrorCode.BAD_REQUEST
    with pytest.raises(RecursionError):  # bản v0 (strict=False) giữ nguyên lỗi để demo
        protocol.decode_body(body, strict=False)


def test_lax_mode_skips_type_and_size_checks():
    msg = protocol.decode_body(b'{"type":"AUTH","data":"x","id":"abc"}', strict=False)
    assert msg["data"] == "x" and msg["id"] == "abc"
    with pytest.raises(ProtocolError):
        protocol.decode_body(b'{"type":"AUTH","data":"x"}')

    async def go():
        frame = (100_000).to_bytes(4, "big") + b"y" * 100_000
        with pytest.raises(ProtocolError):  # strict: 413 ngay khi đọc header
            await protocol.read_frame(feed(frame))
        with pytest.raises(ProtocolError) as exc:  # lax: đọc hết rồi mới thấy JSON sai
            await protocol.read_frame(feed(frame), strict=False)
        assert exc.value.code == ErrorCode.BAD_REQUEST

    asyncio.run(go())
