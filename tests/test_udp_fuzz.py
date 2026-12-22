"""Fuzz kênh UDP: máy chủ mẫu phải bỏ mọi gói sai mà vẫn sống; công cụ phải bắt được máy chủ lỗi."""

from __future__ import annotations

import asyncio

from conftest import running_server

from loadfuzz.__main__ import main as cli_main
from loadfuzz.settings import Settings
from loadfuzz.udp_fuzz import CASES, run_udp_fuzz
from loadfuzz.udp_load import FLAG_ECHO, PACKET, pack


def _settings(udp_port: int) -> Settings:
    return Settings(host="127.0.0.1", udp_port=udp_port)


def test_sample_server_survives_all_udp_cases(certs, users):
    async def go():
        async with running_server(certs, users) as (service, _):
            r = await run_udp_fuzz(_settings(service.udp_port), wait=0.1)
            return r, dict(service.udp_stats)

    r, stats = asyncio.run(go())
    assert r["cases"] == len(CASES) >= 15
    assert r["bugs"] == 0, [c for c in r["results"] if not c["ok"]]
    # Gói rác đã tới máy chủ và bị bỏ (một phần gói dồn dập mất ở bộ đệm UDP, đó là bản chất của UDP).
    assert stats["malformed"] >= 30


class _Reflector(asyncio.DatagramProtocol):
    """Máy chủ UDP lỗi để kiểm tra công cụ: trả lời mọi gói (kể cả gói rác) và đổ sau gói 65 000 byte."""

    def connection_made(self, transport):
        self.transport, self.dead = transport, False

    def datagram_received(self, data, addr):
        if self.dead:
            return
        if len(data) > 60_000:
            self.dead = True
            return
        if len(data) == PACKET.size:
            _, ver, flags, cid, seq, ts = PACKET.unpack(data)
            self.transport.sendto(pack(cid, seq, ts, flags | FLAG_ECHO), addr)
        else:
            self.transport.sendto(b"?" + data[:16], addr)


def test_udp_fuzz_detects_reflection_and_crash():
    async def go():
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(_Reflector, local_addr=("127.0.0.1", 0))
        try:
            port = transport.get_extra_info("sockname")[1]
            return await run_udp_fuzz(_settings(port), wait=0.1)
        finally:
            transport.close()

    r = asyncio.run(go())
    by_name = {c["name"]: c["reaction"] for c in r["results"]}
    assert by_name["valid_probe"] == "echo"
    assert by_name["one_byte"] == "reply"  # trả lời gói rác -> có thể bị lợi dụng khuếch đại
    assert by_name["short_by_one"] == "reply"
    assert by_name["max_datagram"] == "dead"  # sau gói lớn máy chủ không còn trả lời
    names = [c["name"] for c in r["results"]]
    after = names[names.index("max_datagram"):]
    assert all(by_name[n] == "dead" for n in after)
    assert r["bugs"] >= 3


def test_cli_udp_fuzz_prints_summary(certs, users, capsys, monkeypatch):
    async def go():
        async with running_server(certs, users) as (service, _):
            monkeypatch.setenv("TARGET_UDP_PORT", str(service.udp_port))
            return await asyncio.to_thread(
                cli_main, ["--host", "127.0.0.1", "--no-save", "udp-fuzz", "--wait", "0.1"])

    assert asyncio.run(go()) == 0
    out = capsys.readouterr().out
    assert f"Tổng {len(CASES)} ca, 0 lỗi" in out


def test_udp_fuzz_reports_unreachable_server():
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # cổng có người giữ nhưng không ai trả lời
        r = asyncio.run(run_udp_fuzz(_settings(port), wait=0.1))
    assert r["unreachable"] and r["cases"] == 0
