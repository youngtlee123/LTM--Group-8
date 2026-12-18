from __future__ import annotations

import asyncio
import socket
import time

from common.protocol import T, dumps, make, now_ms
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