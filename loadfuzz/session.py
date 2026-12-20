"""Phiên client TCP/TLS tối giản cho bộ sinh tải (chỉ dùng common/protocol.py)."""

from __future__ import annotations

import asyncio
import ssl
import time
from typing import Any, Callable

from common import protocol as P
from common.tls import client_context

REQUEST_TIMEOUT = 30.0  # PROTOCOL mục 5: chờ trả lời một yêu cầu (phía client)


class ServerError(Exception):
    """Máy chủ trả ERROR (ví dụ 503, 429)."""

    def __init__(self, code: int, message: str = ""):
        super().__init__(f"ERROR {code}: {message}")
        self.code = code


def make_ssl_context(cafile: str) -> ssl.SSLContext:
    return client_context(cafile)


def error_key(exc: BaseException) -> str:
    """Tên ngắn của lỗi để đếm theo nhóm (ERROR 503, Timeout, OSError 24...)."""
    if isinstance(exc, ServerError):
        return f"ERROR {exc.code}"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "Timeout"
    if isinstance(exc, OSError) and exc.errno:
        return f"{type(exc).__name__} errno={exc.errno}"
    return type(exc).__name__


class Session:
    """Một kết nối: mở TLS, gửi yêu cầu có id, nhận sự kiện qua callback."""

    def __init__(self, on_event: Callable[[dict[str, Any], float], None] | None = None):
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._on_event = on_event
        self._task: asyncio.Task | None = None
        self.closed = False
        self.connect_ms = 0.0

    async def open(self, host: str, port: int, ctx: ssl.SSLContext, server_name: str | None = None,
                   timeout: float = 15.0) -> None:
        t0 = time.perf_counter()
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ctx, server_hostname=server_name or host),
            timeout,
        )
        self.connect_ms = (time.perf_counter() - t0) * 1000.0
        self._task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        reason: BaseException = ConnectionError("connection closed")
        try:
            while True:
                msg = await P.read_frame(self.reader)  # type: ignore[arg-type]
                if msg is None:
                    break
                recv_ms = P.now_ms()
                mid = msg.get("id")
                fut = self._pending.pop(mid, None) if isinstance(mid, int) else None
                if fut is not None:
                    if not fut.done():
                        fut.set_result(msg)
                    continue
                if msg.get("type") == P.T.ERROR:
                    # ERROR không gắn với yêu cầu nào (503, 408...): làm hỏng mọi yêu cầu đang chờ
                    code = int(msg.get("data", {}).get("code", 0))
                    reason = ServerError(code, str(msg.get("data", {}).get("message", "")))
                elif self._on_event is not None:
                    self._on_event(msg, recv_ms)
        except (asyncio.IncompleteReadError, ConnectionError, OSError, P.ProtocolError) as exc:
            reason = exc
        except asyncio.CancelledError:
            reason = ConnectionError("cancelled")
        finally:
            self.closed = True
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(reason)
            self._pending.clear()

    async def request(self, type_: str, data: dict[str, Any] | None = None,
                      timeout: float = REQUEST_TIMEOUT) -> dict[str, Any]:
        if self.closed or self.writer is None:
            raise ConnectionError("connection closed")
        self._next_id += 1
        rid = self._next_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            self.writer.write(P.encode(P.make(type_, data, rid)))
            await self.writer.drain()
            reply = await asyncio.wait_for(fut, timeout)
        except BaseException:
            self._pending.pop(rid, None)
            raise
        if reply.get("type") == P.T.ERROR:
            d = reply.get("data", {})
            raise ServerError(int(d.get("code", 0)), str(d.get("message", "")))
        return reply

    async def login(self, username: str, password: str) -> dict[str, Any]:
        return await self.request(P.T.AUTH, {"username": username, "password": password})

    async def close(self) -> None:
        self.closed = True
        if self.writer is not None:
            try:
                self.writer.close()
                await asyncio.wait_for(self.writer.wait_closed(), 2.0)
            except Exception:
                pass
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
