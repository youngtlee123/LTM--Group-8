# loadfuzz/load.py
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import math
import time
from typing import Any

from common.protocol import T, encode, make, now_ms, read_frame
from common.tls import client_context


@dataclass
class RunMetrics:
    mode: str
    total_requests: int = 0
    errors: int = 0
    duration_s: float = 0.0
    latencies_ms: list[float] = field(default_factory=list)
    step_peaks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def throughput_rps(self) -> float:
        return self.total_requests / self.duration_s if self.duration_s > 0 else 0.0

    @property
    def p50_ms(self) -> float:
        return percentile(self.latencies_ms, 50)

    @property
    def p95_ms(self) -> float:
        return percentile(self.latencies_ms, 95)

    @property
    def p99_ms(self) -> float:
        return percentile(self.latencies_ms, 99)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "total_requests": self.total_requests,
            "errors": self.errors,
            "duration_s": round(self.duration_s, 4),
            "throughput_rps": round(self.throughput_rps, 2),
            "p50_ms": round(self.p50_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "p99_ms": round(self.p99_ms, 3),
            "step_peaks": self.step_peaks,
        }


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = math.ceil((pct / 100.0) * len(ordered)) - 1
    idx = max(0, min(len(ordered) - 1, idx))
    return ordered[idx]


def format_report(metrics: RunMetrics) -> str:
    d = metrics.to_dict()
    return (
        f"[{d['mode']}] req={d['total_requests']} err={d['errors']} "
        f"dur={d['duration_s']}s rps={d['throughput_rps']} "
        f"p50={d['p50_ms']}ms p95={d['p95_ms']}ms p99={d['p99_ms']}ms"
    )


async def _single_client_worker(
    host: str,
    port: int,
    messages_per_client: int,
    room: str,
    username: str,
    password: str,
    cafile: str | None,
    use_tls: bool,
    metrics: RunMetrics,
    lock: asyncio.Lock,
) -> None:
    ssl_ctx = client_context(cafile) if (use_tls and cafile) else None
    req_id = 1
    try:
        reader, writer = await asyncio.open_connection(
            host, port, ssl=ssl_ctx, server_hostname=host if ssl_ctx else None
        )
        try:
            # AUTH
            writer.write(encode(make(T.AUTH, {"username": username, "password": password}, id_=req_id)))
            await writer.drain()
            await read_frame(reader)
            req_id += 1

            # JOIN
            writer.write(encode(make(T.JOIN, {"room": room}, id_=req_id)))
            await writer.drain()
            await read_frame(reader)
            req_id += 1

            for i in range(messages_per_client):
                t0 = time.perf_counter()
                payload = make(T.SEND, {"room": room, "text": f"msg-{i}", "ts_ms": now_ms()}, id_=req_id)
                req_id += 1
                try:
                    writer.write(encode(payload))
                    await writer.drain()
                    resp = await read_frame(reader)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    async with lock:
                        metrics.total_requests += 1
                        if resp is None or resp.get("type") == T.ERROR:
                            metrics.errors += 1
                        else:
                            metrics.latencies_ms.append(elapsed_ms)
                except Exception:
                    async with lock:
                        metrics.total_requests += 1
                        metrics.errors += 1
        finally:
            writer.close()
            await writer.wait_closed()
    except Exception:
        async with lock:
            metrics.total_requests += messages_per_client
            metrics.errors += messages_per_client


async def run_load(
    host: str,
    port: int,
    clients: int = 50,
    messages: int = 20,
    room: str = "general",
    username: str = "demo",
    password: str = "",
    cafile: str | None = None,
    use_tls: bool = True,
) -> RunMetrics:
    metrics = RunMetrics(mode="load")
    lock = asyncio.Lock()
    start = time.perf_counter()
    tasks = [
        asyncio.create_task(
            _single_client_worker(
                host, port, messages, room, username, password, cafile, use_tls, metrics, lock
            )
        )
        for _ in range(clients)
    ]
    await asyncio.gather(*tasks)
    metrics.duration_s = max(time.perf_counter() - start, 1e-9)
    return metrics


async def run_ramp(
    host: str,
    port: int,
    steps: list[int],
    messages_per_step: int = 10,
    step_delay_s: float = 0.2,
    room: str = "general",
    username: str = "demo",
    password: str = "",
    cafile: str | None = None,
    use_tls: bool = True,
) -> RunMetrics:
    metrics = RunMetrics(mode="ramp")
    lock = asyncio.Lock()
    start = time.perf_counter()

    for step_clients in steps:
        step_start = time.perf_counter()
        before_req = metrics.total_requests
        before_err = metrics.errors
        tasks = [
            asyncio.create_task(
                _single_client_worker(
                    host, port, messages_per_step, room, username, password, cafile, use_tls, metrics, lock
                )
            )
            for _ in range(step_clients)
        ]
        await asyncio.gather(*tasks)
        step_dur = max(time.perf_counter() - step_start, 1e-9)
        added_req = metrics.total_requests - before_req
        added_err = metrics.errors - before_err
        metrics.step_peaks.append(
            {
                "clients": step_clients,
                "duration_s": round(step_dur, 4),
                "rps": round(added_req / step_dur, 2),
                "errors": added_err,
            }
        )
        if step_delay_s > 0:
            await asyncio.sleep(step_delay_s)

    metrics.duration_s = max(time.perf_counter() - start, 1e-9)
    return metrics
    # loadfuzz/udp_load.py
from __future__ import annotations

import asyncio
import socket
import time

from common.protocol import dumps, make, now_ms, T
from loadfuzz.load import RunMetrics


async def run_udp_load(
    host: str,
    port: int,
    packets: int = 200,
    interval_s: float = 0.005,
    timeout_s: float = 0.5,
) -> RunMetrics:
    metrics = RunMetrics(mode="udp")
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    sock.settimeout(timeout_s)

    start = time.perf_counter()
    try:
        for i in range(packets):
            payload = dumps(make(T.PING, {"seq": i, "ts_ms": now_ms()}, id_=i + 1))
            t0 = time.perf_counter()
            try:
                await loop.sock_sendto(sock, payload, (host, port))
                # Thử đọc phản hồi nếu server có trả lời; nếu không phản hồi (UDP fire-and-forget) vẫn tính gửi thành công
                try:
                    await asyncio.wait_for(loop.sock_recvfrom(sock, 2048), timeout=timeout_s)
                except (asyncio.TimeoutError, OSError):
                    pass
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                metrics.total_requests += 1
                metrics.latencies_ms.append(elapsed_ms)
            except OSError:
                metrics.total_requests += 1
                metrics.errors += 1
            if interval_s > 0:
                await asyncio.sleep(interval_s)
    finally:
        sock.close()

    metrics.duration_s = max(time.perf_counter() - start, 1e-9)
    return metrics
