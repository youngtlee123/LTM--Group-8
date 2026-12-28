"""Quản lý đợt đo của dashboard: kiểm tra tham số, chạy lần lượt từng đợt, phát sự kiện tiến độ."""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from loadfuzz.load import DEFAULT_USERS, run_load, run_ramp
from loadfuzz.session import error_key
from loadfuzz.settings import Settings
from loadfuzz.stats import save_results
from loadfuzz.udp_load import run_udp

log = logging.getLogger(__name__)
MAX_RUNS_KEPT = 50


class RunRequest(BaseModel):
    """Tham số một đợt. extra="forbid": người dùng không gửi được host/port đích."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["load", "ramp", "udp"]
    clients: int = Field(50, ge=1)
    rooms: int = Field(5, ge=1, le=100)
    messages: int = Field(20, ge=1, le=1000)
    interval: float | None = Field(None, ge=0, le=10)
    packets: int = Field(200, ge=1, le=10000)
    steps: list[int] = Field(default_factory=lambda: [50, 100, 200], min_length=1, max_length=20)

    def check_limit(self, max_clients: int) -> None:
        sizes = self.steps if self.kind == "ramp" else [self.clients]
        if any(n < 1 or n > max_clients for n in sizes):
            raise ValueError(f"số client mỗi đợt phải từ 1 đến {max_clients} (MAX_LOAD_CLIENTS)")

    def used_params(self) -> dict[str, Any]:
        keys = {"load": ("clients", "rooms", "messages", "interval"),
                "ramp": ("steps",),
                "udp": ("clients", "packets", "interval")}[self.kind]
        return {k: getattr(self, k) for k in keys}


@dataclass
class Run:
    id: str
    kind: str
    owner: str
    params: dict[str, Any]
    status: str = "running"  # running | done | error
    created: float = field(default_factory=time.time)
    events: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    listeners: set[asyncio.Queue] = field(default_factory=set)

    def summary(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "owner": self.owner, "params": self.params,
                "status": self.status, "created": self.created}

    def detail(self) -> dict[str, Any]:
        return {**self.summary(), "events": self.events, "result": self.result, "error": self.error}

    def done_event(self) -> dict[str, Any]:
        return {"type": "done", "status": self.status, "result": self.result, "error": self.error}

    def emit(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        for queue in self.listeners:
            queue.put_nowait(event)

    def subscribe(self) -> asyncio.Queue:
        """Hàng đợi nhận cả sự kiện đã qua lẫn sự kiện mới (người xem vào muộn không bị thiếu)."""
        queue: asyncio.Queue = asyncio.Queue()
        for event in self.events:
            queue.put_nowait(event)
        if self.status == "running":
            self.listeners.add(queue)
        else:
            queue.put_nowait(self.done_event())
        return queue

    def finish(self, status: str) -> None:
        self.status = status
        for queue in self.listeners:
            queue.put_nowait(self.done_event())
        self.listeners.clear()


class Busy(Exception):
    """Đang có một đợt khác chạy."""


class RunManager:
    def __init__(self, settings: Settings, users: int = DEFAULT_USERS, out_dir: str | Path | None = "results"):
        self.settings, self.users, self.out_dir = settings, users, out_dir
        self.runs: dict[str, Run] = {}
        self._ids = itertools.count(1)
        self._task: asyncio.Task | None = None

    def start(self, request: RunRequest, owner: str) -> Run:
        if self._task is not None and not self._task.done():
            raise Busy()
        run = Run(str(next(self._ids)), request.kind, owner, request.used_params())
        self.runs[run.id] = run
        while len(self.runs) > MAX_RUNS_KEPT:
            self.runs.pop(next(iter(self.runs)))
        self._task = asyncio.create_task(self._execute(run, request))
        return run

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _execute(self, run: Run, request: RunRequest) -> None:
        try:
            result = await self._run_tool(run, request)
            latencies = result.pop("_latencies_ms", [])
            run.result = result
            if self.out_dir is not None:
                save_results(run.kind, result, latencies, self.out_dir)
            run.finish("done")
        except asyncio.CancelledError:
            run.error = "cancelled"
            run.finish("error")
            raise
        except Exception as exc:  # noqa: BLE001 - lỗi đợt đo phải hiện cho người dùng
            log.exception("run %s failed", run.id)
            run.error = error_key(exc)
            run.finish("error")

    async def _run_tool(self, run: Run, req: RunRequest) -> dict[str, Any]:
        def progress(message: str) -> None:
            run.emit({"type": "progress", "message": message})

        def sample(data: dict[str, Any]) -> None:
            run.emit({"type": "sample", **data})

        if req.kind == "load":
            interval = 0.15 if req.interval is None else req.interval
            return await run_load(self.settings, req.clients, req.rooms, req.messages, interval,
                                  self.users, progress=progress, on_sample=sample)
        if req.kind == "ramp":
            return await run_ramp(self.settings, req.steps, self.users, progress=progress,
                                  on_step=lambda step: run.emit({"type": "step", **step}))
        interval = 0.005 if req.interval is None else req.interval
        progress(f"đang gửi {req.clients} x {req.packets} gói UDP")
        return await run_udp(self.settings, req.clients, req.packets, interval, on_sample=sample)
