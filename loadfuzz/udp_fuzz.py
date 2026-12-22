"""Fuzz kênh UDP probe (docs/PROTOCOL.md mục 6): gửi gói sai độ dài, sai định dạng, gói dội và gói dồn dập.

Kỳ vọng của máy chủ với mọi gói sai: bỏ, KHÔNG trả lời (tránh bị dùng để khuếch đại lưu lượng hoặc
tạo vòng lặp ECHO), và vẫn sống: ngay sau mỗi ca, công cụ gửi một gói đúng và phải nhận được ECHO.

Phản ứng của mỗi ca:
- ``no_reply``: không trả lời gói sai (đúng với ca sai).
- ``echo``: trả gói ECHO đúng (đúng với ca hợp lệ).
- ``reply``: trả lời gói sai (lỗi: máy chủ có thể bị lợi dụng khuếch đại).
- ``dead``: gói đúng gửi sau ca không được trả lời (lỗi: máy chủ treo hoặc đổ).
"""

from __future__ import annotations

import asyncio
import random
import struct
import time
from dataclasses import dataclass
from typing import Callable

from .settings import Settings
from .udp_load import FLAG_ECHO, MAGIC, PACKET, UDP_VERSION, pack, unpack

FUZZ_CLIENT_ID = 0xF022


@dataclass
class UdpCase:
    name: str
    group: str
    make: Callable[[random.Random], list[bytes]]
    expect: str = "no_reply"  # "no_reply" với gói sai, "echo" với gói hợp lệ


def _valid(seq: int) -> bytes:
    return pack(FUZZ_CLIENT_ID, seq, time.time_ns() // 1000)


def _raw(magic: int = MAGIC, ver: int = UDP_VERSION, flags: int = 0) -> bytes:
    return PACKET.pack(magic, ver, flags, FUZZ_CLIENT_ID, 1, 0)


CASES: list[UdpCase] = [
    UdpCase("valid_probe", "đối chứng", lambda r: [_valid(1)], expect="echo"),
    UdpCase("empty_datagram", "độ dài", lambda r: [b""]),
    UdpCase("one_byte", "độ dài", lambda r: [b"\xb1"]),
    UdpCase("header_only", "độ dài", lambda r: [struct.pack("!HBB", MAGIC, UDP_VERSION, 0)]),
    UdpCase("short_by_one", "độ dài", lambda r: [_valid(1)[:-1]]),
    UdpCase("long_by_one", "độ dài", lambda r: [_valid(1) + b"\x00"]),
    UdpCase("two_packets_glued", "độ dài", lambda r: [_valid(1) + _valid(2)]),
    UdpCase("max_datagram", "độ dài", lambda r: [r.randbytes(65_000)]),
    UdpCase("wrong_magic", "định dạng", lambda r: [_raw(magic=0xDEAD)]),
    UdpCase("wrong_version", "định dạng", lambda r: [_raw(ver=2)]),
    UdpCase("version_zero", "định dạng", lambda r: [_raw(ver=0)]),
    UdpCase("echo_flag_set", "vòng lặp", lambda r: [_raw(flags=FLAG_ECHO)]),
    UdpCase("all_flags_set", "vòng lặp", lambda r: [_raw(flags=0xFF)]),
    UdpCase("random_24_bytes", "định dạng", lambda r: [r.randbytes(24) for _ in range(20)]),
    UdpCase("text_payload", "định dạng", lambda r: ['{"v":1,"type":"PING"}'.encode()]),
    UdpCase("garbage_flood", "tài nguyên", lambda r: [r.randbytes(r.randint(1, 512)) for _ in range(2000)]),
]


class _Client(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.inbox: asyncio.Queue[bytes] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr) -> None:
        self.inbox.put_nowait(data)


async def _drain(q: asyncio.Queue[bytes], wait: float) -> list[bytes]:
    got: list[bytes] = []
    try:
        while True:
            got.append(await asyncio.wait_for(q.get(), wait))
    except asyncio.TimeoutError:
        return got


async def _alive(q: asyncio.Queue[bytes], seq: int, wait: float) -> bool:
    """Chờ gói ECHO mang đúng seq; bỏ qua trả lời muộn của ca trước."""
    deadline = time.monotonic() + wait
    while (left := deadline - time.monotonic()) > 0:
        try:
            p = unpack(await asyncio.wait_for(q.get(), left))
        except asyncio.TimeoutError:
            return False
        if p and p[0] & FLAG_ECHO and p[2] == seq:
            return True
    return False


async def run_udp_fuzz(settings: Settings, wait: float = 0.5, seed: int = 16,
                       cases: list[UdpCase] | None = None) -> dict:
    """Chạy từng ca, phân loại phản ứng, rồi kiểm tra máy chủ còn sống bằng một gói đúng."""
    rng = random.Random(seed)
    loop = asyncio.get_running_loop()
    transport, client = await loop.create_datagram_endpoint(
        _Client, remote_addr=(settings.host, settings.udp_port))
    results = []
    try:
        transport.sendto(_valid(9_999))
        if not await _alive(client.inbox, 9_999, max(wait, 1.0)):
            return {"cases": 0, "bugs": 0, "unreachable": True, "results": []}
        for i, case in enumerate(cases or CASES):
            for pkt in case.make(rng):
                transport.sendto(pkt)
            replies = await _drain(client.inbox, wait)
            if case.expect == "echo":
                ok_echo = any((p := unpack(r)) and p[0] & FLAG_ECHO for r in replies)
                reaction = "echo" if ok_echo else "no_reply"
            else:
                reaction = "reply" if replies else "no_reply"
            seq = 10_000 + i
            transport.sendto(_valid(seq))
            if not await _alive(client.inbox, seq, wait):
                reaction = "dead"
            results.append({"name": case.name, "group": case.group, "expected": case.expect,
                            "reaction": reaction, "ok": reaction == case.expect})
    finally:
        transport.close()
    bugs = [r for r in results if not r["ok"]]
    return {"cases": len(results), "bugs": len(bugs), "unreachable": False, "results": results}
