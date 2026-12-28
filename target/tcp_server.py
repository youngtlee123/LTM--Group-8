"""Kênh socket chính của máy chủ mẫu: TCP + TLS 1.3, giao thức tự thiết kế (common/protocol.py).

Bản v1 có ba lớp bảo vệ mà bản v0 cố tình thiếu (để công cụ fuzzing tìm ra):
1. Từ chối khung lớn hơn max_frame ngay khi đọc header (v0: tin độ dài và chờ mãi).
2. Hết AUTH_TIMEOUT mà chưa đăng nhập thì đóng kết nối (v0: giữ kết nối treo vô hạn).
3. Kiểm tra kiểu "data"/"id" và bắt mọi lỗi lạ, trả ERROR thay vì rơi kết nối.
"""

from __future__ import annotations

import asyncio
import logging
import ssl

from common import protocol
from common.protocol import ErrorCode, ProtocolError, error
from target.chat import ChatService, Session

log = logging.getLogger(__name__)


async def start_tcp_server(service: ChatService, ssl_ctx: ssl.SSLContext, host: str, port: int) -> asyncio.Server:
    cfg = service.cfg

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = "%s:%s" % writer.get_extra_info("peername")[:2]

        async def send_raw(msg: dict) -> None:
            writer.write(protocol.encode(msg, cfg.max_frame))
            await writer.drain()

        if len(service.sessions) >= cfg.max_connections:
            writer.write(protocol.encode(error(ErrorCode.SERVER_BUSY, "too many connections")))
            writer.close()
            return
        session = Session("tcp", peer, send_raw, writer.transport.abort, cfg)
        service.register(session)
        writer_task = asyncio.create_task(session.writer_loop())
        loop = asyncio.get_running_loop()
        auth_deadline = loop.time() + cfg.auth_timeout
        try:
            while not session.closed:
                timeout = max(0.0, auth_deadline - loop.time()) if session.username is None else cfg.idle_timeout
                if session.username is None and not cfg.strict:
                    timeout = None  # v0: không giới hạn thời gian chờ AUTH (lỗi cài sẵn)
                try:
                    msg = await asyncio.wait_for(protocol.read_frame(reader, cfg.max_frame, cfg.strict), timeout)
                except asyncio.TimeoutError:
                    session.push(error(ErrorCode.TIMEOUT, "auth timeout" if session.username is None else "idle timeout"))
                    break
                except ProtocolError as exc:
                    session.push(error(exc.code, exc.message))
                    if exc.code == ErrorCode.FRAME_TOO_LARGE:
                        break  # mất đồng bộ ranh giới khung: phải đóng kết nối
                    continue
                if msg is None:
                    break
                await service.handle(session, msg)
        except (asyncio.IncompleteReadError, ConnectionError, ssl.SSLError) as exc:
            log.debug("connection %s closed: %s", peer, exc)
        finally:
            service.disconnect(session)
            session.close()
            try:
                await asyncio.wait_for(writer_task, 2)
            except (asyncio.TimeoutError, Exception):
                writer_task.cancel()
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 2)
            except (asyncio.TimeoutError, Exception):
                pass

    server = await asyncio.start_server(handle, host, port, ssl=ssl_ctx, ssl_handshake_timeout=10, backlog=512)
    log.info("Target TCP/TLS (mode %s) listening on %s", cfg.mode, ", ".join(str(s.getsockname()) for s in server.sockets))
    return server
