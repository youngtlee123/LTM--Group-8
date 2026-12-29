"""Giao thức tự thiết kế của máy chủ mẫu (đề B16) trên TCP + TLS 1.3.

Công cụ kiểm thử tải và fuzzing của nhóm (loadfuzz/) nói đúng giao thức này để
sinh tải, và cố tình nói SAI giao thức này để tìm lỗi.

Định khung (framing): mỗi thông điệp = 4 byte độ dài (unsigned, big-endian)
+ thân JSON mã hóa UTF-8. Xem docs/PROTOCOL.md để biết đầy đủ.

    +----------------+-----------------------------------------+
    | length (4 B)   | body: {"v":1,"type":"SEND","id":7,...}  |
    +----------------+-----------------------------------------+

Module này dùng chung cho máy chủ mẫu (target/), client và công cụ loadfuzz/.

strict=False chỉ dùng cho bản máy chủ mẫu "v0" có lỗi cài sẵn (TARGET_MODE=v0)
để công cụ fuzzing có lỗi thật mà tìm. Bản "v1" (mặc định) luôn strict=True.
"""

from __future__ import annotations

import asyncio
import json
import struct
import time
from enum import IntEnum
from typing import Any

VERSION = 1
HEADER = struct.Struct("!I")  # 4 byte, big-endian, unsigned
MAX_FRAME_SIZE = 64 * 1024  # 64 KiB cho phần thân


class T:
    """Các loại thông điệp (trường "type") của máy chủ mẫu."""

    # Client -> Server
    AUTH = "AUTH"
    JOIN = "JOIN"
    LEAVE = "LEAVE"
    SEND = "SEND"
    LIST_ROOMS = "LIST_ROOMS"
    HISTORY = "HISTORY"
    PING = "PING"
    # Server -> Client (trả lời có cùng "id" với yêu cầu)
    AUTH_OK = "AUTH_OK"
    JOINED = "JOINED"
    LEFT = "LEFT"
    ACK = "ACK"
    ROOMS = "ROOMS"
    HISTORY_RESULT = "HISTORY_RESULT"
    PONG = "PONG"
    ERROR = "ERROR"
    # Server -> Client (sự kiện, không có "id")
    MSG = "MSG"
    PRESENCE = "PRESENCE"


class ErrorCode(IntEnum):
    BAD_REQUEST = 400  # JSON sai, thiếu trường, sai kiểu
    UNAUTHENTICATED = 401  # chưa AUTH mà gửi lệnh khác
    AUTH_FAILED = 403  # sai tên đăng nhập hoặc mật khẩu
    NOT_FOUND = 404  # phòng không tồn tại
    TIMEOUT = 408  # quá thời gian đăng nhập hoặc không hoạt động
    NOT_IN_ROOM = 409  # thao tác trên phòng chưa tham gia
    FRAME_TOO_LARGE = 413  # khung vượt MAX_FRAME_SIZE (đóng kết nối)
    LOCKED = 423  # tài khoản tạm khóa do sai mật khẩu nhiều lần
    RATE_LIMITED = 429  # gửi quá nhanh
    INTERNAL = 500
    SERVER_BUSY = 503  # quá số kết nối tối đa


class ProtocolError(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.code = ErrorCode(code)
        self.message = message


def now_ms() -> float:
    """Thời gian hiện tại (ms, epoch) dùng để đo độ trễ phát tin."""
    return time.time() * 1000.0


def make(type_: str, data: dict[str, Any] | None = None, id_: int | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"v": VERSION, "type": type_, "data": data or {}}
    if id_ is not None:
        msg["id"] = id_
    return msg


def error(code: ErrorCode, message: str, id_: int | None = None) -> dict[str, Any]:
    return make(T.ERROR, {"code": int(code), "message": message}, id_)


def dumps(msg: dict[str, Any]) -> bytes:
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def encode(msg: dict[str, Any], max_size: int = MAX_FRAME_SIZE) -> bytes:
    """Đóng khung một thông điệp: header 4 byte + thân JSON."""
    body = dumps(msg)
    if len(body) > max_size:
        raise ProtocolError(ErrorCode.FRAME_TOO_LARGE, f"frame {len(body)} B > {max_size} B")
    return HEADER.pack(len(body)) + body


def decode_body(body: bytes, strict: bool = True) -> dict[str, Any]:
    """Kiểm tra và giải mã phần thân JSON."""
    try:
        msg = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(ErrorCode.BAD_REQUEST, f"invalid JSON: {exc}") from None
    except ValueError:
        # JSON có số nguyên hơn 4300 chữ số: json.loads ném ValueError thường.
        if not strict:
            raise
        raise ProtocolError(ErrorCode.BAD_REQUEST, "number too long") from None
    except RecursionError:
        # Lỗi thật do fuzzing tìm ra trên khung A05: JSON lồng ~2000 tầng làm
        # json.loads ném RecursionError (không phải JSONDecodeError) và rơi kết nối.
        if not strict:
            raise
        raise ProtocolError(ErrorCode.BAD_REQUEST, "JSON nested too deeply") from None
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError(ErrorCode.BAD_REQUEST, "body must be an object with a string 'type'")
    if msg.get("v", VERSION) != VERSION:
        raise ProtocolError(ErrorCode.BAD_REQUEST, f"unsupported version {msg.get('v')}")
    data = msg.setdefault("data", {})
    if not strict:
        return msg  # v0: không kiểm tra kiểu của "data" và "id" (lỗi cài sẵn)
    if not isinstance(data, dict):
        raise ProtocolError(ErrorCode.BAD_REQUEST, "'data' must be an object")
    if "id" in msg and not isinstance(msg["id"], int):
        raise ProtocolError(ErrorCode.BAD_REQUEST, "'id' must be an integer")
    if b"\\u" in body:
        # "\ud800" đứng lẻ giải mã được nhưng không mã hóa lại UTF-8 được khi phát tán.
        try:
            dumps(msg)
        except (UnicodeEncodeError, RecursionError):
            raise ProtocolError(ErrorCode.BAD_REQUEST, "invalid unicode") from None
    return msg


async def read_frame(reader: asyncio.StreamReader, max_size: int = MAX_FRAME_SIZE,
                     strict: bool = True) -> dict[str, Any] | None:
    """Đọc đúng một khung từ stream. Trả về None khi bên kia đóng kết nối gọn gàng.

    - Khung quá lớn hoặc độ dài 0: ProtocolError(413/400). Server nên đóng kết nối
      vì không thể đồng bộ lại ranh giới khung.
    - JSON sai: ProtocolError(400). Ranh giới khung vẫn đúng nên có thể đọc tiếp.
    """
    try:
        header = await reader.readexactly(HEADER.size)
    except asyncio.IncompleteReadError as exc:
        if not exc.partial:
            return None
        raise
    (length,) = HEADER.unpack(header)
    if length == 0:
        raise ProtocolError(ErrorCode.FRAME_TOO_LARGE, "empty frame")
    if length > max_size and strict:  # v0 bỏ qua kiểm tra này: tin độ dài khai báo và chờ mãi
        raise ProtocolError(ErrorCode.FRAME_TOO_LARGE, f"frame {length} B > {max_size} B")
    body = await reader.readexactly(length)
    return decode_body(body, strict)


def require_str(data: dict[str, Any], key: str, max_len: int = 2000) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(ErrorCode.BAD_REQUEST, f"'{key}' must be a non-empty string")
    if len(value) > max_len:
        raise ProtocolError(ErrorCode.BAD_REQUEST, f"'{key}' longer than {max_len} characters")
    return value
