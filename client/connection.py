"""Thư viện client bất đồng bộ cho máy chủ mẫu (xem docs/PROTOCOL.md).

Dùng chung common.protocol (định khung, mã lỗi) và common.tls (TLS 1.3, kiểm tra
chứng chỉ và hostname) với máy chủ, nên hai bên luôn khớp nhau.
"""

from __future__ import annotations

import asyncio
import collections
from typing import Any

from common import protocol
from common.protocol import ErrorCode, ProtocolError, T
from common.tls import client_context


class ChatError(ProtocolError):
    """Lỗi do máy chủ trả về (ERROR 400, 401, 403...); `code` là mã lỗi theo PROTOCOL.md."""


class ChatClient:
    def __init__(self, host: str = "localhost", port: int = 9443, cafile: str | None = None,
                 timeout: float = 30.0, reader=None, writer=None):
        self.host, self.port, self.cafile, self.timeout = host, port, cafile, timeout
        self.reader, self.writer = reader, writer  # cho phép tiêm stream giả khi test
        self.events: collections.deque[dict[str, Any]] = collections.deque()  # MSG, PRESENCE
        self.token: str | None = None
        self._id = 0

    async def connect(self) -> None:
        if not self.cafile:
            raise ValueError("cần cafile (chứng chỉ của máy chủ) để kiểm tra TLS")
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, ssl=client_context(self.cafile)),
            self.timeout,
        )

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except (ConnectionError, OSError):
                self.writer = None
        self.writer = None

    async def _read(self, timeout: float | None) -> dict[str, Any]:
        msg = await asyncio.wait_for(protocol.read_frame(self.reader), timeout)
        if msg is None:
            raise ConnectionError("máy chủ đã đóng kết nối")
        return msg

    async def request(self, type_: str, **data: Any) -> dict[str, Any]:
        """Gửi một yêu cầu và chờ trả lời mang cùng id; sự kiện đến trước được giữ lại."""
        self._id += 1
        rid = self._id
        self.writer.write(protocol.encode(protocol.make(type_, data, rid)))
        await self.writer.drain()
        while True:
            msg = await self._read(self.timeout)
            if msg["type"] == T.ERROR and msg.get("id") in (rid, None):
                err = msg["data"]
                raise ChatError(ErrorCode(err["code"]), err.get("message", ""))
            if msg.get("id") == rid:
                return msg
            self.events.append(msg)

    async def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        if self.events:
            return self.events.popleft()
        return await self._read(timeout if timeout is not None else self.timeout)

    # --- các lệnh theo PROTOCOL.md ---
    async def auth(self, username: str, password: str) -> dict[str, Any]:
        reply = await self.request(T.AUTH, username=username, password=password)
        self.token = reply["data"]["token"]
        return reply["data"]

    login = auth  # tên gọi khác của auth

    async def join(self, room: str) -> dict[str, Any]:
        return (await self.request(T.JOIN, room=room))["data"]

    async def leave(self, room: str) -> dict[str, Any]:
        return (await self.request(T.LEAVE, room=room))["data"]

    async def list_rooms(self) -> list[dict[str, Any]]:
        return (await self.request(T.LIST_ROOMS))["data"]["rooms"]

    async def ping(self) -> dict[str, Any]:
        return (await self.request(T.PING))["data"]

    async def send(self, room: str, text: str, client_ts: float | None = None) -> dict[str, Any]:
        ts = protocol.now_ms() if client_ts is None else client_ts
        return (await self.request(T.SEND, room=room, text=text, client_ts=ts))["data"]

    async def history(self, room: str, limit: int = 50) -> list[dict[str, Any]]:
        return (await self.request(T.HISTORY, room=room, limit=limit))["data"]["messages"]
