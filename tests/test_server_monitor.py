"""CPU/RAM máy chủ mẫu trong lệnh ramp (test chạy máy chủ ngay trong tiến trình pytest)."""

from __future__ import annotations

import asyncio
import os

from conftest import PASSWORD, running_server
from loadfuzz.load import run_ramp
from loadfuzz.server_monitor import ServerMonitor, find_server_pid
from loadfuzz.settings import Settings


def test_ramp_records_server_cpu_and_ram(certs, users):
    async def go():
        async with running_server(certs, users) as (_svc, port):
            settings = Settings(host="127.0.0.1", tcp_port=port, cafile=certs[0],
                                password=PASSWORD, server_name="localhost")
            return await run_ramp(settings, steps=[5, 10], hold=0.3)

    result = asyncio.run(go())
    assert result["server_pid"] == os.getpid()
    for step in result["steps"]:
        assert step["server"]["rss_max_mb"] > 0
        assert step["server"]["cpu_peak_percent"] >= step["server"]["cpu_avg_percent"] >= 0


def test_remote_or_missing_server_is_skipped():
    async def go():
        async with ServerMonitor(None) as monitor:
            await asyncio.sleep(0)
        return monitor.summary

    assert find_server_pid("192.0.2.10", 9443) is None
    assert asyncio.run(go()) is None
