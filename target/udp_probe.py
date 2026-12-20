"""Dịch vụ UDP của máy chủ mẫu: phản hồi gói đo (probe) để đo RTT, mất gói, trùng và sai thứ tự.

Định dạng gói (nhị phân, big-endian, cố định 24 byte), xem docs/PROTOCOL.md mục 6:

    +-------+-----+-------+-----------+--------+-----------------+
    | magic | ver | flags | client_id | seq    | client_ts_us    |
    | 2 B   | 1 B | 1 B   | 4 B       | 4 B    | 8 B (+4 B pad)  |
    +-------+-----+-------+-----------+--------+-----------------+

Máy chủ trả lại nguyên gói với flags = 0x01 (ECHO). Gói sai magic/version/độ dài
bị bỏ và đếm vào stats["malformed"] (không trả lời gói rác để tránh bị lợi dụng
khuếch đại lưu lượng).
"""

from __future__ import annotations

import asyncio
import logging
import struct

log = logging.getLogger(__name__)

MAGIC = 0xB16B
VERSION = 1
FLAG_ECHO = 0x01
PACKET = struct.Struct("!HBBIIQ4x")  # 24 byte


def pack(client_id: int, seq: int, client_ts_us: int, flags: int = 0) -> bytes:
    return PACKET.pack(MAGIC, VERSION, flags, client_id, seq, client_ts_us)


def unpack(data: bytes) -> tuple[int, int, int, int] | None:
    """Trả về (flags, client_id, seq, client_ts_us) hoặc None nếu gói không hợp lệ."""
    if len(data) != PACKET.size:
        return None
    magic, ver, flags, client_id, seq, ts = PACKET.unpack(data)
    if magic != MAGIC or ver != VERSION:
        return None
    return flags, client_id, seq, ts


class ProbeProtocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.stats = {"received": 0, "echoed": 0, "malformed": 0}

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self.stats["received"] += 1
        parsed = unpack(data)
        if parsed is None or parsed[0] & FLAG_ECHO:
            self.stats["malformed"] += 1
            return
        _, client_id, seq, ts = parsed
        self.transport.sendto(pack(client_id, seq, ts, FLAG_ECHO), addr)
        self.stats["echoed"] += 1


async def start_udp_probe(host: str, port: int) -> tuple[asyncio.DatagramTransport, ProbeProtocol]:
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(ProbeProtocol, local_addr=(host, port))
    log.info("Target UDP probe listening on %s", transport.get_extra_info("sockname"))
    return transport, proto
