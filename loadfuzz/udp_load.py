"""Sinh tải UDP: nhiều client gửi gói 24 byte (seq + timestamp), máy chủ echo lại (PROTOCOL mục 6).

Đo RTT p50/p95/p99, tỷ lệ mất gói, gói trùng, gói sai thứ tự.
"""

from __future__ import annotations

import asyncio
import struct
import time
from typing import Any

from .sampler import Sampler
from .settings import Settings
from .stats import summarize

MAGIC = 0xB16B
UDP_VERSION = 1
FLAG_ECHO = 0x01
# magic(2) ver(1) flags(1) client_id(4) seq(4) client_ts_us(8) pad(4) = 24 byte, big-endian
PACKET = struct.Struct("!HBBIIQ4x")
assert PACKET.size == 24


def pack(client_id: int, seq: int, ts_us: int, flags: int = 0) -> bytes:
    return PACKET.pack(MAGIC, UDP_VERSION, flags, client_id, seq, ts_us)


def unpack(data: bytes) -> tuple[int, int, int, int] | None:
    """Trả (flags, client_id, seq, ts_us) hoặc None nếu gói sai độ dài / magic / version."""
    if len(data) != PACKET.size:
        return None
    magic, ver, flags, client_id, seq, ts_us = PACKET.unpack(data)
    if magic != MAGIC or ver != UDP_VERSION:
        return None
    return flags, client_id, seq, ts_us


def now_us() -> int:
    return time.time_ns() // 1000


class ClientStats:
    """Số liệu của một client UDP, tính đúng theo định nghĩa trong PROTOCOL mục 6."""

    def __init__(self, sink: list[float] | None = None) -> None:
        self.sink = sink  # danh sách RTT chung của cả đợt, cho biểu đồ trực tiếp
        self.sent = 0
        self.seen: set[int] = set()
        self.max_seq = -1
        self.duplicates = 0
        self.out_of_order = 0
        self.malformed = 0
        self.rtt_ms: list[float] = []

    def on_echo(self, seq: int, ts_us: int, recv_us: int) -> None:
        if seq in self.seen:
            self.duplicates += 1
            return
        self.seen.add(seq)
        if seq < self.max_seq:
            self.out_of_order += 1
        self.max_seq = max(self.max_seq, seq)
        rtt = max(0.0, (recv_us - ts_us) / 1000.0)
        self.rtt_ms.append(rtt)
        if self.sink is not None:
            self.sink.append(rtt)


class _Proto(asyncio.DatagramProtocol):
    def __init__(self, client_id: int, stats: ClientStats):
        self.client_id = client_id
        self.stats = stats

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        parsed = unpack(data)
        if parsed is None or not parsed[0] & FLAG_ECHO or parsed[1] != self.client_id:
            self.stats.malformed += 1
            return
        _, _, seq, ts_us = parsed
        self.stats.on_echo(seq, ts_us, now_us())


async def run_udp(settings: Settings, clients: int = 50, packets: int = 200, interval: float = 0.005,
                  grace: float = 1.0, on_sample=None) -> dict[str, Any]:
    """`clients` client, mỗi client gửi `packets` gói cách nhau `interval` giây, rồi chờ `grace` giây lấy echo."""
    loop = asyncio.get_running_loop()
    all_stats: list[ClientStats] = []
    transports = []
    live_rtts: list[float] = []
    sampler = Sampler(on_sample, lambda: {"sent": sum(s.sent for s in all_stats),
                                          "received": sum(len(s.seen) for s in all_stats)}, live_rtts)
    try:
        for cid in range(1, clients + 1):
            st = ClientStats(live_rtts)
            transport, _ = await loop.create_datagram_endpoint(
                lambda cid=cid, st=st: _Proto(cid, st), remote_addr=(settings.host, settings.udp_port)
            )
            all_stats.append(st)
            transports.append(transport)

        async def sender(cid: int, st: ClientStats, tr) -> None:  # noqa: ANN001
            next_t = time.perf_counter()
            for seq in range(packets):
                tr.sendto(pack(cid, seq, now_us()))
                st.sent += 1
                next_t += interval
                delay = next_t - time.perf_counter()
                await asyncio.sleep(delay if delay > 0 else 0)  # nhường event loop kể cả khi interval = 0

        sampler.start()
        t0 = time.perf_counter()
        await asyncio.gather(*(sender(i + 1, st, tr) for i, (st, tr) in enumerate(zip(all_stats, transports))))
        send_s = time.perf_counter() - t0
        await asyncio.sleep(grace)
    finally:
        await sampler.stop()
        for tr in transports:
            tr.close()

    sent = sum(s.sent for s in all_stats)
    received = sum(len(s.seen) for s in all_stats)
    rtts = [v for s in all_stats for v in s.rtt_ms]
    lost = sent - received
    return {
        "kind": "udp",
        "params": {"clients": clients, "packets": packets, "interval": interval,
                   "host": settings.host, "port": settings.udp_port},
        "sent": sent,
        "received": received,
        "lost": lost,
        "loss_rate": round(lost / sent, 4) if sent else 0.0,
        "duplicates": sum(s.duplicates for s in all_stats),
        "out_of_order": sum(s.out_of_order for s in all_stats),
        "malformed_replies": sum(s.malformed for s in all_stats),
        "send_seconds": round(send_s, 3),
        "throughput_pkts_per_s": round(sent / send_s, 2) if send_s > 0 else 0.0,
        "rtt_ms": summarize(rtts),
        "_latencies_ms": rtts,
    }
