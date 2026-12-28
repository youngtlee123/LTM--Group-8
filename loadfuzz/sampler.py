"""Lấy mẫu số liệu trong lúc một đợt đang chạy (để dashboard vẽ biểu đồ trực tiếp)."""

from __future__ import annotations

import asyncio
import time
from typing import Callable

from .stats import summarize


class Sampler:
    """Mỗi `interval` giây gọi emit() với tốc độ và độ trễ của riêng khoảng vừa qua.

    counters() trả các bộ đếm cộng dồn; latencies là danh sách được nối thêm trong lúc chạy.
    emit=None thì không làm gì.
    """

    def __init__(self, emit: Callable[[dict], None] | None, counters: Callable[[], dict[str, int]],
                 latencies: list[float], interval: float = 0.5):
        self.emit, self.counters, self.latencies, self.interval = emit, counters, latencies, interval
        self._task: asyncio.Task | None = None
        self._samples = 0

    def _tick(self) -> None:
        now, current = time.perf_counter(), self.counters()
        elapsed = max(now - self._then, 1e-6)
        window = self.latencies[self._seen:]
        self._seen += len(window)
        stats = summarize(window)
        sample = {"t": round(now - self._start, 2),
                  "p50": stats["p50"] if window else None,
                  "p95": stats["p95"] if window else None}
        for key, value in current.items():
            sample[key] = value
            sample[f"{key}_per_s"] = round((value - self._previous.get(key, 0)) / elapsed, 1)
        self._then, self._previous = now, current
        self._samples += 1
        self.emit(sample)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            self._tick()

    def start(self) -> None:
        if self.emit is None:
            return
        self._start = self._then = time.perf_counter()
        self._previous = self.counters()
        self._seen = len(self.latencies)
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        # Mẫu cuối: bỏ qua nếu khoảng còn lại quá ngắn (tốc độ sẽ sai), trừ khi đợt chưa có mẫu nào
        long_enough = time.perf_counter() - self._then >= self.interval / 2
        if not self._samples or (long_enough and self.counters() != self._previous):
            self._tick()
