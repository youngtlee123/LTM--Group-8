"""Fuzz kênh TCP/TLS (31 ca + L7): gửi dữ liệu sai, phân loại phản ứng, kiểm tra máy chủ còn sống."""
from __future__ import annotations

import asyncio
import csv
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from common import protocol as P

from .session import make_ssl_context
from .settings import Settings
from .udp_fuzz import CASES as UDP_CASES, run_udp_fuzz

MAX_FRAME = 64 * 1024
ANY = "error"          # phải trả ERROR (mã nào cũng được)
SURVIVE = "survive"    # chỉ cần máy chủ còn sống


@dataclass
class Case:
    name: str
    group: str
    frames: tuple = ()
    expect: object = ANY       # ANY | SURVIVE | tên ErrorCode | loại trả lời (T.*)
    close: bool = False        # máy chủ phải đóng kết nối
    login: bool = False
    hangup: bool = False       # client ngắt ngay sau khi gửi
    wait_auth: bool = False    # chờ hết AUTH_TIMEOUT
    keepalive: bool = False    # gửi PING định kỳ trong lúc chờ


def header(length: int) -> bytes:
    """Lấy header từ P.encode (giả định trường độ dài là 4 byte big-endian cuối header)."""
    raw = P.encode(P.make(P.T.PING, None, 1))
    for i in range(4, len(raw)):
        try:
            json.loads(raw[i:])
        except ValueError:
            continue
        if int.from_bytes(raw[i - 4:i], "big") == len(raw) - i:
            return raw[:i - 4] + length.to_bytes(4, "big")
    raise RuntimeError("Định dạng khung khác giả định, cần sửa fuzz.header()")


def frame(body) -> bytes:
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    return header(len(body)) + body


def msg(type_, data=None, id_=7) -> bytes:
    return frame({"v": 1, "id": id_, "type": type_, "data": {} if data is None else data})


def build_cases() -> list[Case]:
    T = P.T
    deep = b'{"v":1,"id":7,"type":"AUTH","data":' + b"[" * 20000 + b"]" * 20000 + b"}"
    ghost = {"username": "fuzz_ghost", "password": "x"}
    big = dict(expect="FRAME_TOO_LARGE", close=True)
    late = dict(expect="TIMEOUT", close=True, wait_auth=True)
    long_int = b'{"v":1,"id":7,"type":"PING","data":{"n":' + b"1" * 5000 + b"}}"
    # 17 tin x 2000 ký tự 3 byte = 102 KB, vượt một khung 64 KiB; dưới RATE_BURST (20) nên không bị 429
    fill = tuple(msg(T.SEND, {"room": "fuzz-history", "text": "ế" * 2000}, 100 + i) for i in range(17))
    return [
        Case("01_len_over_max", "khung", (header(MAX_FRAME + 1),), **big),
        Case("02_len_huge", "khung", (header(0xFFFFFFFF),), **big),
        Case("03_len_zero", "khung", (header(0),)),
        Case("04_header_cut", "khung", (header(10)[:-2],), SURVIVE, hangup=True),
        Case("05_body_cut", "khung", (header(100) + b"{",), SURVIVE, hangup=True),
        Case("06_not_json", "khung", (frame(b"not json"),)),
        Case("07_not_utf8", "khung", (frame(b"\xff\xfe\xfd"),)),
        Case("08_root_array", "cấu trúc", (frame([1, 2]),)),
        Case("09_no_type", "cấu trúc", (frame({"v": 1, "id": 7}),)),
        Case("10_type_number", "cấu trúc", (msg(5),)),
        Case("11_data_string", "cấu trúc", (msg(T.SEND, "x"),), login=True),
        Case("12_data_array", "cấu trúc", (msg(T.JOIN, [1]),), login=True),
        Case("13_id_string", "cấu trúc", (msg(T.PING, id_="abc"),)),
        Case("14_deep_json", "cấu trúc", (frame(deep),)),
        Case("15_silent", "xác thực", **late),
        Case("16_ping_only", "xác thực", keepalive=True, **late),
        Case("17_join_before_auth", "xác thực", (msg(T.JOIN, {"room": "general"}),), "UNAUTHENTICATED"),
        Case("18_bad_credentials", "xác thực", (msg(T.AUTH, ghost),), "AUTH_FAILED"),
        Case("19_username_number", "xác thực", (msg(T.AUTH, {"username": 1, "password": "x"}),)),
        Case("20_auth_twice", "xác thực", (msg(T.AUTH, ghost),), "BAD_REQUEST", login=True),
        Case("21_unknown_type", "lệnh", (msg("NOPE"),), "BAD_REQUEST", login=True),
        Case("22_room_traversal", "lệnh", (msg(T.JOIN, {"room": "../x"}),), "BAD_REQUEST", login=True),
        Case("23_room_newline", "lệnh", (msg(T.JOIN, {"room": "general\n"}),), "BAD_REQUEST", login=True),
        Case("24_send_not_joined", "lệnh", (msg(T.SEND, {"room": "general", "text": "a"}),), "NOT_IN_ROOM", login=True),
        Case("25_text_too_long", "lệnh", (msg(T.JOIN, {"room": "general"}),
             msg(T.SEND, {"room": "general", "text": "a" * 2001})), login=True),
        # 26, 27 là ca UDP (thêm trong run_fuzz)
        Case("28_int_5000_digits", "cấu trúc", (frame(long_int),), "BAD_REQUEST"),
        Case("29_lone_surrogate", "lệnh", (msg(T.JOIN, {"room": "fuzz-unicode"}),
             msg(T.SEND, {"room": "fuzz-unicode", "text": "\ud800"})), "BAD_REQUEST", login=True),
        Case("30_history_over_frame", "tài nguyên", (msg(T.JOIN, {"room": "fuzz-history"}), *fill,
             msg(T.HISTORY, {"room": "fuzz-history", "limit": 200})), T.HISTORY_RESULT, login=True),
        Case("31_ts_nan", "lệnh", (msg(T.JOIN, {"room": "fuzz-ts"}),
             msg(T.SEND, {"room": "fuzz-ts", "text": "a", "client_ts": float("nan")})), "BAD_REQUEST", login=True),
    ]


def rate_case() -> Case:
    send = tuple(msg(P.T.SEND, {"room": "general", "text": "spam"}, 100 + i) for i in range(40))
    return Case("L7_rate_limit", "tốc độ", (msg(P.T.JOIN, {"room": "general"}), *send), "RATE_LIMITED", login=True)


async def _connect(s: Settings, ctx):
    return await asyncio.wait_for(
        asyncio.open_connection(s.host, s.tcp_port, ssl=ctx, server_hostname=s.server_name or s.host), 5)


async def _read(reader, timeout):
    """Trả thông điệp, "closed" hoặc None (hết giờ)."""
    try:
        m = await asyncio.wait_for(P.read_frame(reader, strict=False), timeout)
    except asyncio.TimeoutError:
        return None
    except (OSError, EOFError, P.ProtocolError):
        return "closed"
    return "closed" if m is None else m


async def _alive(s, ctx) -> bool:
    try:
        reader, writer = await _connect(s, ctx)
        writer.write(msg(P.T.PING))
        reply = await _read(reader, 3)
        writer.close()
        return isinstance(reply, dict) and reply.get("type") == P.T.PONG
    except (OSError, asyncio.TimeoutError):
        return False


async def _observe(case: Case, s, ctx, user, wait, auth_timeout):
    """Trả (mã lỗi đầu tiên hoặc None, máy chủ đã đóng chưa, loại trả lời cuối)."""
    reader, writer = await _connect(s, ctx)
    code, closed, pinger, last = None, False, None, None
    loop = asyncio.get_running_loop()
    try:
        if case.login:
            writer.write(msg(P.T.AUTH, {"username": user, "password": s.password}, 1))
            reply = await _read(reader, 10)
            if not isinstance(reply, dict) or reply.get("type") != P.T.AUTH_OK:
                raise RuntimeError(f"Không đăng nhập được bằng {user}: {reply}")
        writer.write(b"".join(case.frames))
        if case.hangup:
            return None, False, None
        if case.keepalive:
            async def ping():
                while True:
                    writer.write(msg(P.T.PING))
                    await asyncio.sleep(auth_timeout / 3)
            pinger = asyncio.create_task(ping())
        deadline = loop.time() + (auth_timeout + 3 if case.wait_auth else wait)
        while (left := deadline - loop.time()) > 0:
            reply = await _read(reader, left)
            if reply is None:
                break
            if reply == "closed":
                closed = True
                break
            if reply.get("id") is not None:
                last = reply.get("type")
            if reply.get("type") == P.T.ERROR and code is None:
                code = int(reply.get("data", {}).get("code", 0))
                if not case.close:
                    break
    finally:
        if pinger:
            pinger.cancel()
        writer.close()
    return code, closed, last


async def run_case(case, s, ctx, user, wait, auth_timeout) -> dict:
    code, closed, last = await _observe(case, s, ctx, user, wait, auth_timeout)
    reaction = (f"ERROR {code}" if code is not None else "đóng" if closed
                else "ngắt từ client" if case.hangup
                else f"trả {last}" if last and not case.wait_auth else "không báo lỗi/treo")
    if code is not None and closed:
        reaction += " + đóng"
    if case.expect == SURVIVE:
        ok = True
    elif case.expect == ANY:
        ok = code is not None
    elif case.expect == P.T.HISTORY_RESULT:
        ok = code is None and last == case.expect
    else:
        want = case.expect if isinstance(case.expect, int) else int(getattr(P.ErrorCode, case.expect))
        ok = code == want
    ok = ok and (closed or not case.close)
    if not await _alive(s, ctx):
        reaction, ok = "máy chủ không phản hồi", False
    expected = f"{case.expect}{' + đóng' if case.close else ''}"
    return {"name": case.name, "group": case.group, "expected": expected, "reaction": reaction, "ok": ok}


def ai_cases(raw: list[dict]) -> list[Case]:
    """Đổi ca do AI sinh ({name, group, payload, expected}) thành Case."""
    out = []
    for i, c in enumerate(raw, 1):
        m = re.match(r"\s*(\d{3})", c["expected"])
        out.append(Case(f"AI{i:02d}_{c['name']}", c["group"], (frame(c["payload"].encode()),),
                        int(m.group(1)) if m else ANY, close="closed" in c["expected"],
                        login=c["group"] != "auth"))
    return out


async def run_fuzz(s: Settings, cases: list[Case] | None = None, user: str = "load01",
                   wait: float = 3.0, auth_timeout: float | None = None, on_result=None) -> dict:
    auth_timeout = auth_timeout or float(os.getenv("AUTH_TIMEOUT", "10"))
    ctx = make_ssl_context(s.cafile)
    if not await _alive(s, ctx):
        raise RuntimeError(f"Không PING được {s.host}:{s.tcp_port}")
    default = cases is None
    results = []
    for c in (build_cases() + [rate_case()] if default else cases):
        results.append(await run_case(c, s, ctx, user, wait, auth_timeout))
        if on_result:
            on_result(results[-1])
    if default:
        picked = [c for c in UDP_CASES if c.name in ("wrong_magic", "short_by_one")]
        udp = await run_udp_fuzz(s, cases=picked)
        if udp["unreachable"]:
            raise RuntimeError("Không nhận được ECHO UDP")
        udp_results = [{**r, "name": f"{n}_udp_{r['name']}", "group": "UDP"}
                       for n, r in zip((26, 27), udp["results"])]
        for r in udp_results:
            if on_result:
                on_result(r)
        results += udp_results
        results.sort(key=lambda r: (r["name"].startswith("L"), r["name"]))
    return {"cases": len(results), "bugs": sum(not r["ok"] for r in results), "results": results}


def write_table(v0_json: str, v1_json: str, out: str = "results/cases.csv") -> Path:
    v0, v1 = (json.loads(Path(p).read_text(encoding="utf-8"))["results"] for p in (v0_json, v1_json))
    after = {r["name"]: r for r in v1}
    cell = lambda r: f"{'Đạt' if r['ok'] else 'LỖI'}: {r['reaction']}" if r else "-"  # noqa: E731
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Tên ca", "Nhóm", "Kỳ vọng", "Kết quả v0", "Kết quả v1"])
        for r in v0:
            w.writerow([r["name"], r["group"], r["expected"], cell(r), cell(after.get(r["name"]))])
    return path
