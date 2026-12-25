"""Đo CPU và RAM của tiến trình máy chủ mẫu trong lúc chạy tải (psutil, chỉ khi cùng máy).

CPU tính theo một lõi: 100% là dùng hết một lõi, có thể vượt 100% khi dùng nhiều lõi
(máy chủ băm PBKDF2 trong nhiều thread).
"""

from __future__ import annotations

import asyncio
import time

import psutil

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def find_server_pid(host: str, port: int) -> int | None:
    """PID tiến trình đang LISTEN ở cổng TCP của máy chủ mẫu; None nếu ở máy khác hoặc không thấy."""
    if host not in LOCAL_HOSTS:
        return None
    for proc in psutil.process_iter():
        try:
            for conn in proc.net_connections(kind="tcp"):
                if conn.status == psutil.CONN_LISTEN and conn.laddr.port == port:
                    return proc.pid
        except psutil.Error:  # tiến trình của người khác hoặc vừa thoát
            continue
    return None


class ServerMonitor:
    """`async with ServerMonitor(pid) as m:` rồi đọc m.summary (None nếu không đo được)."""

    def __init__(self, pid: int | None, interval: float = 0.2):
        self.pid, self.interval = pid, interval
        self.summary: dict[str, float] | None = None
        self._proc: psutil.Process | None = None
        self._task: asyncio.Task | None = None
        self._peak_cpu = 0.0
        self._peak_rss = 0

    def _cpu_seconds(self) -> float:
        times = self._proc.cpu_times()
        return times.user + times.system

    def _sample(self) -> None:
        now, used = time.perf_counter(), self._cpu_seconds()
        then, before = self._last
        if now - then >= self.interval / 2:  # khoảng quá ngắn cho số CPU nhiễu
            self._peak_cpu = max(self._peak_cpu, (used - before) / (now - then) * 100.0)
            self._last = (now, used)
        self._peak_rss = max(self._peak_rss, self._proc.memory_info().rss)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            try:
                self._sample()
            except psutil.Error:
                return

    async def __aenter__(self) -> "ServerMonitor":
        if self.pid is None:
            return self
        try:
            self._proc = psutil.Process(self.pid)
            self._start = self._last = (time.perf_counter(), self._cpu_seconds())
            self._peak_rss = self._proc.memory_info().rss
        except psutil.Error:
            self._proc = None
            return self
        self._task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        try:
            self._sample()
            elapsed = time.perf_counter() - self._start[0]
            average = (self._cpu_seconds() - self._start[1]) / elapsed * 100.0
        except psutil.Error:  # máy chủ thoát giữa chừng
            return
        self.summary = {
            "cpu_avg_percent": round(average, 1),
            "cpu_peak_percent": round(max(self._peak_cpu, average), 1),
            "rss_max_mb": round(self._peak_rss / 1024 / 1024, 1),
        }
