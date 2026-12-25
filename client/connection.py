"""Thư viện client bất đồng bộ cho máy chủ mẫu (xem docs/PROTOCOL.md).

Dùng chung common.protocol (định khung, mã lỗi) và common.tls (TLS 1.3, kiểm tra
chứng chỉ và hostname) với máy chủ, nên hai bên luôn khớp nhau.

Sau connect(), một task đọc nền nhận mọi khung từ máy chủ:
  - trả lời mang id của một yêu cầu đang chờ  -> trao cho request() tương ứng;
  - MSG, PRESENCE, và ERROR không có id        -> đẩy vào hàng đợi `events`;
  - máy chủ đóng kết nối                       -> đẩy sự kiện {"type": "CLOSED"} vào `events`
    và làm mọi request đang chờ báo ConnectionError.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from typing import Any

from common import protocol
from common.protocol import ErrorCode, ProtocolError, T
from common.tls import client_context

CLOSED = "CLOSED"  # sự kiện nội bộ của client: máy chủ đã đóng kết nối


class ChatError(ProtocolError):
    """Lỗi do máy chủ trả về (ERROR 400, 401, 403...); `code` là mã lỗi theo PROTOCOL.md."""


def error_from(msg: dict[str, Any]) -> ChatError:
    data = msg.get("data", {})
    try:
        code = ErrorCode(data.get("code"))
    except ValueError:
        code = ErrorCode.INTERNAL
    return ChatError(code, data.get("message", ""))


class ChatClient:
    def __init__(self, host: str = "localhost", port: int = 9443, cafile: str | None = None,
                 timeout: float = 30.0, reader=None, writer=None):
        self.host, self.port, self.cafile, self.timeout = host, port, cafile, timeout
        self._reader, self._writer = reader, writer  # cho phép tiêm stream giả khi test
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.token: str | None = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._task: asyncio.Task | None = None
        self._closing = False
        self._closed = False

    @property
    def tls_version(self) -> str | None:
        """Phiên bản TLS đã thương lượng, ví dụ "TLSv1.3" (None nếu chưa kết nối)."""
        ssl_object = self._writer.get_extra_info("ssl_object") if self._writer else None
        return ssl_object.version() if ssl_object else None

    async def connect(self) -> None:
        if not self.cafile:
            raise ValueError("cần cafile (chứng chỉ của máy chủ) để kiểm tra TLS")
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, ssl=client_context(self.cafile)),
            self.timeout,
        )
        self.start()

    def start(self) -> None:
        """Chạy task đọc nền. connect() tự gọi; chỉ gọi tay khi dùng stream giả."""
        self._closing = self._closed = False
        self._task = asyncio.create_task(self._read_loop())

    async def close(self) -> None:
        self._closing = True
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._writer is not None:
            self._writer.close()
            with contextlib.suppress(ConnectionError, OSError):
                await self._writer.wait_closed()
        self._writer = None
        self._closed = True

    # --- task đọc nền ---
    async def _read_loop(self) -> None:
        reason = "máy chủ đã đóng kết nối"
        try:
            while True:
                msg = await protocol.read_frame(self._reader)
                if msg is None:
                    break
                self._dispatch(msg)
        except (ProtocolError, asyncio.IncompleteReadError, OSError, ssl.SSLError) as exc:
            reason = f"mất kết nối: {exc}"
        finally:
            self._closed = True
            self._fail_pending(ConnectionError(reason))
            if not self._closing:
                self.events.put_nowait(protocol.make(CLOSED, {"reason": reason}))

    def _dispatch(self, msg: dict[str, Any]) -> None:
        rid = msg.get("id")
        waiter = self._pending.pop(rid, None) if rid is not None else None
        if waiter is not None:
            if waiter.done():
                return None
            if msg["type"] == T.ERROR:
                waiter.set_exception(error_from(msg))
            else:
                waiter.set_result(msg)                     
        elif rid is not None:
            return None  # trả lời đến muộn (yêu cầu đã hết giờ): bỏ, không vào events
        else:
            self.events.put_nowait(msg)  # không có id = sự kiện từ máy chủ, kể cả loại mới
        return None

    def _fail_pending(self, exc: Exception) -> None:
        for waiter in self._pending.values():
            if not waiter.done():
                waiter.set_exception(exc)
        self._pending.clear()

    # --- yêu cầu / sự kiện ---
    async def request(self, type_: str, **data: Any) -> dict[str, Any]:
        """Gửi một yêu cầu và chờ trả lời mang cùng id (tối đa `timeout` giây)."""
        if self._closed or self._writer is None:
            raise ConnectionError("chưa kết nối hoặc máy chủ đã đóng kết nối")
        self._id += 1
        rid = self._id
        waiter = asyncio.get_running_loop().create_future()
        self._pending[rid] = waiter
        try:
            self._writer.write(protocol.encode(protocol.make(type_, data, rid)))
            await self._writer.drain()
            return await asyncio.wait_for(waiter, self.timeout)
        finally:
            self._pending.pop(rid, None)

    async def next_event(self, timeout: float | None = None) -> dict[str, Any]:
        """Lấy sự kiện kế tiếp; timeout=None nghĩa là chờ mãi."""
        event = await asyncio.wait_for(self.events.get(), timeout)
        if event["type"] == CLOSED:
            self.events.put_nowait(event)  # giữ lại để lần gọi sau cũng thấy
        return event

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
