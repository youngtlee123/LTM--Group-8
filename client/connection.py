"""Thư viện client bất đồng bộ cho máy chủ mẫu (xem docs/PROTOCOL.md).

Dùng chung common.protocol (định khung, mã lỗi) và common.tls (TLS 1.3, kiểm tra
chứng chỉ và hostname) với máy chủ, nên hai bên luôn khớp nhau.

Một tác vụ nền đọc mọi khung từ máy chủ:
- trả lời có "id" được giao cho yêu cầu đang chờ cùng id;
- sự kiện (MSG, PRESENCE, ERROR không có id) vào hàng đợi `events`;
- khi kết nối đóng, các yêu cầu đang chờ nhận ConnectionError và `events`
  nhận một thông điệp giả loại "CLOSED".
"""

from __future__ import annotations

import asyncio
import itertools
from typing import Any

from common import protocol
from common.protocol import ProtocolError, T
from common.tls import client_context

CLOSED = "CLOSED"  # loại sự kiện nội bộ của client, không gửi qua mạng


class ChatError(Exception):
    """Máy chủ trả lời ERROR cho một yêu cầu (code theo ErrorCode trong common.protocol)."""

    def __init__(self, code: int, message: str = ""):
        super().__init__(f"{code} {message}".strip())
        self.code, self.message = code, message


class ChatClient:
    def __init__(self, host: str = "localhost", port: int = 9443, cafile: str | None = None,
                 timeout: float = 30.0, server_hostname: str | None = None):
        self.host, self.port, self.cafile, self.timeout = host, port, cafile, timeout
        self.server_hostname = server_hostname or host  # chứng chỉ lab có localhost và 127.0.0.1
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.username: str | None = None
        self.token: str | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._read_task: asyncio.Task | None = None

    # ----- kết nối -----
    async def connect(self) -> None:
        if not self.cafile:
            raise ValueError("cần cafile (chứng chỉ của máy chủ) để kiểm tra TLS")
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, ssl=client_context(self.cafile),
                                    server_hostname=self.server_hostname),
            self.timeout,
        )
        self.attach(reader, writer)

    def attach(self, reader, writer) -> None:
        """Gắn stream có sẵn (connect() gọi hàm này; test dùng để tiêm stream giả)."""
        self._reader, self._writer = reader, writer
        self._read_task = asyncio.create_task(self._read_loop())

    @property
    def tls_version(self) -> str | None:
        ssl_obj = self._writer.get_extra_info("ssl_object") if self._writer else None
        return ssl_obj.version() if ssl_obj else None

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), 2)
            except (asyncio.TimeoutError, ConnectionError, OSError):
                pass
        if self._read_task is not None:
            if not self._read_task.done():
                self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
            self._read_task = None

    async def _read_loop(self) -> None:
        try:
            while True:
                msg = await protocol.read_frame(self._reader)
                if msg is None:
                    break
                id_ = msg.get("id")
                if id_ is not None:
                    fut = self._pending.pop(id_, None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                elif msg["type"] in (T.MSG, T.PRESENCE, T.ERROR):
                    self.events.put_nowait(msg)
        except (asyncio.IncompleteReadError, ProtocolError, ConnectionError, OSError):
            pass  # máy chủ đóng giữa khung hoặc gửi khung hỏng: coi như mất kết nối
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("máy chủ đã đóng kết nối"))
            self._pending.clear()
            self.events.put_nowait(protocol.make(CLOSED))

    # ----- yêu cầu / sự kiện -----
    async def request(self, type_: str, data: dict[str, Any] | None = None,
                      timeout: float | None = None) -> dict[str, Any]:
        """Gửi một yêu cầu, chờ trả lời cùng id và trả về phần "data" của trả lời."""
        if self._read_task is None or self._read_task.done():
            raise ConnectionError("chưa kết nối hoặc kết nối đã đóng")
        id_ = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[id_] = fut
        try:
            self._writer.write(protocol.encode(protocol.make(type_, data, id_)))
            await self._writer.drain()
            reply = await asyncio.wait_for(fut, self.timeout if timeout is None else timeout)
        finally:
            self._pending.pop(id_, None)
        if reply["type"] == T.ERROR:
            err = reply.get("data") or {}
            raise ChatError(err.get("code", 0), err.get("message", ""))
        return reply.get("data") or {}

    async def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        """Lấy sự kiện kế tiếp; timeout=None nghĩa là chờ mãi."""
        if timeout is None:
            return await self.events.get()
        return await asyncio.wait_for(self.events.get(), timeout)

    # ----- các lệnh theo PROTOCOL.md -----
    async def login(self, username: str, password: str) -> dict[str, Any]:
        data = await self.request(T.AUTH, {"username": username, "password": password})
        self.username, self.token = data.get("username", username), data["token"]
        return data

    async def join(self, room: str) -> dict[str, Any]:
        return await self.request(T.JOIN, {"room": room})

    async def leave(self, room: str) -> dict[str, Any]:
        return await self.request(T.LEAVE, {"room": room})

    async def list_rooms(self) -> list[dict[str, Any]]:
        return (await self.request(T.LIST_ROOMS))["rooms"]

    async def ping(self) -> dict[str, Any]:
        return await self.request(T.PING)

    async def send(self, room: str, text: str, client_ts: float | None = None) -> dict[str, Any]:
        ts = protocol.now_ms() if client_ts is None else client_ts
        return await self.request(T.SEND, {"room": room, "text": text, "client_ts": ts})

    async def history(self, room: str, limit: int = 50) -> list[dict[str, Any]]:
        return (await self.request(T.HISTORY, {"room": room, "limit": limit}))["messages"]
