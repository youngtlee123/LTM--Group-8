"""Lõi chat của máy chủ mẫu: phiên kết nối, phòng, xử lý lệnh và phát tán tin.

Mỗi kết nối TCP/TLS tạo một Session, rồi đưa từng thông điệp đã giải mã vào
ChatService.handle(). Đây là "máy chủ cần kiểm thử" của đề B16.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from common.protocol import T, ErrorCode, ProtocolError, dumps, error, make, now_ms, require_str
from target.auth import AuthService
from target.config import Config

log = logging.getLogger(__name__)
ROOM_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_session_ids = itertools.count(1)


class TokenBucket:
    def __init__(self, rate: float, burst: int):
        self.rate, self.capacity = rate, float(burst)
        self.tokens, self.last = float(burst), time.monotonic()

    def allow(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


class Session:
    """Một kết nối client. Tin gửi đi qua hàng đợi riêng để client chậm không làm chậm cả phòng."""

    def __init__(self, transport: str, peer: str, send_raw: Callable[[dict], Awaitable[None]],
                 abort: Callable[[], None], cfg: Config):
        self.id = next(_session_ids)
        self.transport, self.peer = transport, peer
        self.username: str | None = None
        self.rooms: set[str] = set()
        self._send_raw, self._abort = send_raw, abort
        self.queue: asyncio.Queue[dict | None] = asyncio.Queue(cfg.send_queue)
        self.bucket = TokenBucket(cfg.rate_per_sec, cfg.rate_burst)
        self.closed = False

    def push(self, msg: dict) -> None:
        if self.closed:
            return
        try:
            self.queue.put_nowait(msg)
        except asyncio.QueueFull:
            log.warning("session %s (%s) too slow, disconnecting", self.id, self.username)
            self.closed = True
            self._abort()

    async def writer_loop(self) -> None:
        while True:
            msg = await self.queue.get()
            if msg is None:
                return
            try:
                await self._send_raw(msg)
            except Exception:
                self.closed = True
                return

    def close(self) -> None:
        self.closed = True
        try:
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


@dataclass
class Room:
    name: str
    history: deque = field(default_factory=deque)
    members: dict[int, Session] = field(default_factory=dict)
    seq: int = 0

    def usernames(self) -> list[str]:
        return sorted({s.username for s in self.members.values() if s.username})


class ChatService:
    def __init__(self, cfg: Config, auth: AuthService):
        self.cfg, self.auth = cfg, auth
        self.rooms: dict[str, Room] = {}
        self.sessions: dict[int, Session] = {}
        self.stats = {"messages": 0, "deliveries": 0, "errors": 0, "internal_errors": 0}
        for name in cfg.default_rooms:
            self._room(name, create=True)

    # ---------- tiện ích ----------
    def _room(self, name: Any, create: bool = False) -> Room:
        if not isinstance(name, str) or not ROOM_RE.fullmatch(name):
            raise ProtocolError(ErrorCode.BAD_REQUEST, "room must match [a-z0-9_-]{1,32}")
        room = self.rooms.get(name)
        if room is None:
            if not create:
                raise ProtocolError(ErrorCode.NOT_FOUND, f"room '{name}' not found")
            room = self.rooms[name] = Room(name, deque(maxlen=self.cfg.history_size))
        return room

    def _member_room(self, session: Session, name: Any) -> Room:
        room = self._room(name)
        if session.id not in room.members:
            raise ProtocolError(ErrorCode.NOT_IN_ROOM, f"join '{name}' first")
        return room

    def _broadcast(self, room: Room, msg: dict, exclude: Session | None = None) -> int:
        n = 0
        for s in list(room.members.values()):
            if s is not exclude:
                s.push(msg)
                n += 1
        self.stats["deliveries"] += n
        return n

    def register(self, session: Session) -> None:
        self.sessions[session.id] = session

    def disconnect(self, session: Session) -> None:
        for name in list(session.rooms):
            self._leave(session, self.rooms[name])
        self.sessions.pop(session.id, None)

    def _leave(self, session: Session, room: Room) -> None:
        room.members.pop(session.id, None)
        session.rooms.discard(room.name)
        if session.username not in room.usernames():
            self._broadcast(room, make(T.PRESENCE, {"room": room.name, "user": session.username, "event": "leave"}))

    # ---------- gửi tin và lịch sử ----------
    def post_message(self, username: str, room: Room, text: str, client_ts: Any = None) -> dict:
        room.seq += 1
        item = {
            "room": room.name, "msg_id": room.seq, "from": username, "text": text,
            "client_ts": client_ts if isinstance(client_ts, (int, float)) else None,
            "server_ts": now_ms(),
        }
        room.history.append(item)
        self.stats["messages"] += 1
        self._broadcast(room, make(T.MSG, item))
        return item

    def history(self, room: Room, limit: Any = 50) -> list[dict]:
        limit = limit if isinstance(limit, int) and 0 < limit <= 200 else 50
        items = list(room.history)[-limit:]
        if not self.cfg.strict:
            return items
        # Trả lời phải vừa một khung: bỏ bớt tin cũ nhất khi vượt max_frame.
        left, kept = self.cfg.max_frame - 8192, []
        for item in reversed(items):
            left -= len(dumps(item)) + 1
            if left < 0:
                break
            kept.append(item)
        return kept[::-1]

    # ---------- xử lý lệnh ----------
    async def handle(self, session: Session, msg: dict) -> None:
        type_, id_, data = msg["type"], msg.get("id"), msg.get("data", {})
        try:
            if type_ == T.PING:
                session.push(make(T.PONG, {"server_ts": now_ms()}, id_))
            elif session.username is None:
                if type_ != T.AUTH:
                    raise ProtocolError(ErrorCode.UNAUTHENTICATED, "send AUTH first")
                await self._auth(session, data, id_)
            elif type_ == T.AUTH:
                raise ProtocolError(ErrorCode.BAD_REQUEST, "already authenticated")
            elif type_ == T.JOIN:
                self._join(session, data, id_)
            elif type_ == T.LEAVE:
                room = self._member_room(session, data.get("room"))
                self._leave(session, room)
                session.push(make(T.LEFT, {"room": room.name}, id_))
            elif type_ == T.SEND:
                self._send(session, data, id_)
            elif type_ == T.LIST_ROOMS:
                rooms = [{"name": r.name, "members": len(r.usernames())} for r in self.rooms.values()]
                session.push(make(T.ROOMS, {"rooms": rooms}, id_))
            elif type_ == T.HISTORY:
                room = self._member_room(session, data.get("room"))
                session.push(make(T.HISTORY_RESULT, {"room": room.name, "messages": self.history(room, data.get("limit"))}, id_))
            else:
                raise ProtocolError(ErrorCode.BAD_REQUEST, f"unknown type '{type_}'")
        except ProtocolError as exc:
            self.stats["errors"] += 1
            session.push(error(exc.code, exc.message, id_ if isinstance(id_, int) else None))
        except Exception:
            if not self.cfg.strict:
                raise  # v0: lỗi lạ làm rơi kết nối mà không báo ERROR (lỗi cài sẵn)
            # v1: không để một thông điệp lạ làm rơi kết nối; trả 500 và ghi log để sửa.
            self.stats["internal_errors"] += 1
            log.exception("unexpected error handling %r", type_)
            session.push(error(ErrorCode.INTERNAL, "internal error", id_ if isinstance(id_, int) else None))

    async def _auth(self, session: Session, data: dict, id_: int | None) -> None:
        username = require_str(data, "username", 64)
        password = require_str(data, "password", 256)
        session.username = await self.auth.login(username, password)
        token = self.auth.issue_token(session.username)
        session.push(make(T.AUTH_OK, {"username": session.username, "token": token,
                                      "rooms": sorted(self.rooms)}, id_))
        log.info("login %s from %s via %s", username, session.peer, session.transport)

    def _join(self, session: Session, data: dict, id_: int | None) -> None:
        room = self._room(data.get("room"), create=self.cfg.allow_create_rooms)
        first_time = session.username not in room.usernames()
        room.members[session.id] = session
        session.rooms.add(room.name)
        session.push(make(T.JOINED, {"room": room.name, "members": room.usernames(),
                                     "history": self.history(room, 20)}, id_))
        if first_time:
            self._broadcast(room, make(T.PRESENCE, {"room": room.name, "user": session.username, "event": "join"}),
                            exclude=session)

    def _send(self, session: Session, data: dict, id_: int | None) -> None:
        room = self._member_room(session, data.get("room"))
        text = require_str(data, "text", 2000)
        client_ts = data.get("client_ts")
        # v0: nhận cả NaN/Infinity rồi phát tán thành JSON không hợp lệ (L13).
        if self.cfg.strict and isinstance(client_ts, float) and not math.isfinite(client_ts):
            raise ProtocolError(ErrorCode.BAD_REQUEST, "'client_ts' must be a finite number")
        # v0: không giới hạn tốc độ gửi tin, một client spam làm ngập cả phòng (lỗi cài sẵn L7).
        if self.cfg.strict and not session.bucket.allow():
            raise ProtocolError(ErrorCode.RATE_LIMITED, "slow down")
        item = self.post_message(session.username, room, text, client_ts)
        session.push(make(T.ACK, {"room": room.name, "msg_id": item["msg_id"], "server_ts": item["server_ts"]}, id_))
