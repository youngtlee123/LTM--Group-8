"""Sinh tải TCP/TLS đúng giao thức: `load` (nhiều client gửi tin cùng lúc) và `ramp` (tăng dần kết nối).

Mỗi client là một coroutine `asyncio` (không cần một thread mỗi kết nối). Công cụ chỉ nói đúng
giao thức để đo; phần nói sai giao thức nằm ở loadfuzz/fuzz.py.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from common import protocol as P

from .sampler import Sampler
from .server_monitor import ServerMonitor, find_server_pid
from .session import ServerError, Session, error_key, make_ssl_context
from .settings import Settings
from .stats import summarize

DEFAULT_USERS = 99  # scripts/seed_users.py --prefix load --count 99 -> load01..load99
CONNECT_CONCURRENCY = 50  # số kết nối bắt tay + đăng nhập cùng lúc (PBKDF2 tốn CPU phía máy chủ)


def username_for(index: int, users: int = DEFAULT_USERS, prefix: str = "load") -> str:
    """Client thứ index (từ 0) dùng tài khoản load01..; vượt số tài khoản thì dùng lại vòng quanh."""
    return f"{prefix}{index % users + 1:02d}"


def raise_fd_limit() -> int | None:
    """Nâng giới hạn file descriptor của tiến trình lên mức tối đa cho phép (chỉ Linux/macOS)."""
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = hard if hard != resource.RLIM_INFINITY else 65536
        if soft < target:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        return resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except (ImportError, ValueError, OSError):  # Windows hoặc không được phép
        return None


# --------------------------------------------------------------------------- load


@dataclass
class _Client:
    index: int
    room: str
    username: str
    session: Session | None = None
    sent: int = 0
    acked: int = 0
    received_others: int = 0
    errors: Counter = field(default_factory=Counter)


async def run_load(settings: Settings, clients: int = 50, rooms: int = 5, messages: int = 20,
                   interval: float = 0.15, users: int = DEFAULT_USERS, drain: float = 3.0,
                   concurrency: int = CONNECT_CONCURRENCY, progress=None, on_sample=None) -> dict[str, Any]:
    """Mở `clients` kết nối, chia vào `rooms` phòng, mỗi client gửi `messages` tin cách nhau `interval` giây.

    Độ trễ phát tán = thời điểm nhận MSG - client_ts do người gửi ghi (cùng đồng hồ khi chạy một máy).
    Tỷ lệ giao tin = số MSG nhận được từ client khác / số MSG đáng lẽ phải nhận (mỗi tin đã ACK gửi tới
    mọi thành viên khác trong phòng). `interval` nên >= 1/RATE_PER_SEC (0,1 s) để không bị 429.
    """
    raise_fd_limit()
    ctx = make_ssl_context(settings.cafile)
    rooms = max(1, min(rooms, clients))
    members = [_Client(i, f"load-room-{i % rooms}", username_for(i, users)) for i in range(clients)]
    room_size = Counter(c.room for c in members)

    broadcast_ms: list[float] = []
    connect_ms: list[float] = []
    auth_ms: list[float] = []
    ack_ms: list[float] = []
    failures: Counter = Counter()
    server_errors: Counter = Counter()
    sem = asyncio.Semaphore(concurrency)

    def make_handler(c: _Client):
        def on_event(msg: dict[str, Any], recv_ms: float) -> None:
            if msg.get("type") != P.T.MSG:
                return
            d = msg.get("data", {})
            ts = d.get("client_ts")
            if isinstance(ts, (int, float)):
                broadcast_ms.append(max(0.0, recv_ms - ts))
            text = str(d.get("text", ""))
            if not text.startswith(f"c{c.index}:"):  # tin do client khác gửi
                c.received_others += 1

        return on_event

    async def setup(c: _Client) -> bool:
        s = Session(make_handler(c))
        opened.append(s)
        try:
            async with sem:
                await s.open(settings.host, settings.tcp_port, ctx, settings.server_name)
                connect_ms.append(s.connect_ms)
                t0 = time.perf_counter()
                await s.login(c.username, settings.password)
                auth_ms.append((time.perf_counter() - t0) * 1000.0)
            await s.request(P.T.JOIN, {"room": c.room})
        except Exception as exc:  # noqa: BLE001 - mọi lỗi đều phải đếm, không làm dừng cả đợt
            failures[error_key(exc)] += 1
            await s.close()
            return False
        c.session = s
        return True

    async def send_loop(c: _Client) -> None:
        s = c.session
        assert s is not None
        for n in range(messages):
            t_start = time.perf_counter()
            ts = P.now_ms()
            c.sent += 1
            try:
                await s.request(P.T.SEND, {"room": c.room, "text": f"c{c.index}:{n}", "client_ts": ts})
                c.acked += 1
                ack_ms.append(P.now_ms() - ts)
            except ServerError as exc:
                server_errors[f"ERROR {exc.code}"] += 1
            except Exception as exc:  # noqa: BLE001
                failures[error_key(exc)] += 1
                if s.closed:
                    return
            wait = interval - (time.perf_counter() - t_start)
            if wait > 0:
                await asyncio.sleep(wait)

    opened: list[Session] = []
    live: list[_Client] = []
    sampler = Sampler(on_sample, lambda: {"acked": sum(c.acked for c in live),
                                          "delivered": sum(c.received_others for c in live)}, broadcast_ms)
    try:
        t_all = time.perf_counter()
        ok = await asyncio.gather(*(setup(c) for c in members))
        setup_s = time.perf_counter() - t_all
        live.extend(c for c, good in zip(members, ok) if good)
        if progress:
            progress(f"đã vào phòng: {len(live)}/{clients} client ({setup_s:.1f}s)")

        sampler.start()
        t_send = time.perf_counter()
        await asyncio.gather(*(send_loop(c) for c in live))
        send_s = time.perf_counter() - t_send

        # Chờ phần phát tán còn lại về tới nơi (tối đa `drain` giây)
        expected = sum(c.acked * (room_size[c.room] - 1) for c in live)
        deadline = time.perf_counter() + drain
        while time.perf_counter() < deadline and sum(c.received_others for c in live) < expected:
            await asyncio.sleep(0.05)
        delivered = sum(c.received_others for c in live)
    finally:
        await sampler.stop()
        await asyncio.gather(*(s.close() for s in opened))

    acked = sum(c.acked for c in live)
    sent = sum(c.sent for c in live)
    return {
        "kind": "load",
        "params": {"clients": clients, "rooms": rooms, "messages": messages, "interval": interval,
                   "host": settings.host, "port": settings.tcp_port},
        "connected": len(live),
        "connect_failures": dict(failures),
        "setup_seconds": round(setup_s, 3),
        "connect_ms": summarize(connect_ms),
        "auth_ms": summarize(auth_ms),
        "sent": sent,
        "acked": acked,
        "server_errors": dict(server_errors),
        "expected_deliveries": expected,
        "delivered": delivered,
        "delivery_rate": round(delivered / expected, 4) if expected else 0.0,
        "send_seconds": round(send_s, 3),
        "throughput_msgs_per_s": round(acked / send_s, 2) if send_s > 0 else 0.0,
        "deliveries_per_s": round(delivered / send_s, 2) if send_s > 0 else 0.0,
        "ack_rtt_ms": summarize(ack_ms),
        "broadcast_latency_ms": summarize(broadcast_ms),
        "_latencies_ms": broadcast_ms,
    }


# --------------------------------------------------------------------------- ramp


def explain_limit(errors: dict[str, int]) -> str:
    """Đoán nguyên nhân chạm ngưỡng từ loại lỗi nhiều nhất (để ghi vào báo cáo, cần kiểm chứng thêm)."""
    if not errors:
        return "không có lỗi cụ thể"
    key = max(errors, key=errors.get)  # type: ignore[arg-type]
    if "503" in key:
        return f"{key}: máy chủ chạm MAX_CONNECTIONS"
    if "errno=24" in key or "errno=23" in key:
        return f"{key}: hết file descriptor (tăng ulimit -n)"
    if key == "Timeout":
        return "Timeout: máy chủ quá tải (thường do CPU băm mật khẩu PBKDF2 hoặc bắt tay TLS)"
    if "errno=111" in key or "ConnectionRefused" in key:
        return f"{key}: hàng đợi listen đầy hoặc máy chủ từ chối kết nối"
    return key


async def _open_many(settings: Settings, ctx, n: int, users: int, concurrency: int, timeout: float):
    """Mở n kết nối, đăng nhập và PING; trả (các phiên còn sống, độ trễ kết nối, lỗi)."""
    sem = asyncio.Semaphore(concurrency)
    errors: Counter = Counter()
    connect_ms: list[float] = []
    alive: list[Session] = []
    opened: list[Session] = []

    async def one(i: int) -> None:
        s = Session()
        opened.append(s)
        try:
            async with sem:
                await s.open(settings.host, settings.tcp_port, ctx, settings.server_name, timeout)
                await s.login(username_for(i, users), settings.password)
            reply = await s.request(P.T.PING, timeout=timeout)
            if reply.get("type") != P.T.PONG:
                raise ValueError(f"unexpected reply {reply.get('type')}")
            connect_ms.append(s.connect_ms)
            alive.append(s)
        except Exception as exc:  # noqa: BLE001
            errors[error_key(exc)] += 1
            await s.close()

    try:
        await asyncio.gather(*(one(i) for i in range(n)))
    except asyncio.CancelledError:
        await asyncio.gather(*(s.close() for s in opened))
        raise
    return alive, connect_ms, errors


async def run_ramp(settings: Settings, steps: list[int], users: int = DEFAULT_USERS, threshold: float = 0.99,
                   hold: float = 0.5, concurrency: int = CONNECT_CONCURRENCY, timeout: float = 20.0,
                   progress=None, server_pid: int | None = None, on_step=None) -> dict[str, Any]:
    """Tăng dần số kết nối đồng thời theo `steps`; dừng ở bước đầu tiên có tỷ lệ thành công < `threshold`.

    Thành công = bắt tay TLS + AUTH + PING/PONG xong và kết nối vẫn mở. Mỗi bước mở lại từ đầu.
    CPU/RAM của máy chủ mẫu được ghi theo từng bước khi nó chạy cùng máy (hoặc truyền server_pid).
    """
    pid = server_pid or find_server_pid(settings.host, settings.tcp_port)
    if progress and pid is None:
        progress("không thấy tiến trình máy chủ trên máy này: bỏ qua CPU/RAM")
    fd_limit = raise_fd_limit()
    ctx = make_ssl_context(settings.cafile)
    results: list[dict[str, Any]] = []
    max_ok = 0
    stopped_at = None
    reason = ""
    for n in steps:
        async with ServerMonitor(pid) as monitor:
            t0 = time.perf_counter()
            alive, connect_ms, errors = await _open_many(settings, ctx, n, users, concurrency, timeout)
            elapsed = time.perf_counter() - t0
            try:
                await asyncio.sleep(hold)
            except asyncio.CancelledError:
                await asyncio.gather(*(s.close() for s in alive))
                raise
        still = sum(1 for s in alive if not s.closed)  # kết nối bị máy chủ ngắt trong lúc giữ
        rate = still / n if n else 0.0
        step = {
            "connections": n,
            "ok": still,
            "success_rate": round(rate, 4),
            "seconds": round(elapsed, 3),
            "connect_ms": summarize(connect_ms),
            "errors": dict(errors),
            "server": monitor.summary,
        }
        results.append(step)
        if progress:
            progress(f"{n:>5} kết nối: ok {still}/{n} ({rate:.1%}) trong {elapsed:.1f}s, lỗi: {dict(errors) or '-'}")
        if on_step:
            on_step(step)
        await asyncio.gather(*(s.close() for s in alive))
        if rate < threshold:
            stopped_at = n
            reason = explain_limit(step["errors"])
            break
        max_ok = n
    return {
        "kind": "ramp",
        "params": {"steps": steps, "threshold": threshold, "host": settings.host, "port": settings.tcp_port},
        "fd_limit": fd_limit,
        "server_pid": pid,
        "steps": results,
        "max_ok_connections": max_ok,
        "stopped_at": stopped_at,
        "limit_reason": reason,
    }
