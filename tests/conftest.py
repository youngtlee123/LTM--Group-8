"""Fixture dùng chung: chứng chỉ tạm, tài khoản mô phỏng, máy chủ mẫu chạy trên cổng ngẫu nhiên.

Các import nằm trong hàm để từng bước commit (HUONG_DAN_COMMIT.md) chạy pytest được
ngay cả khi các gói phía sau (target/, loadfuzz/, dashboard/) chưa được commit.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading

import pytest

PASSWORD = "test-password-123"  # chỉ dùng trong test, tài khoản mô phỏng
USERS = ["alice", "bob", "carol"] + [f"load{i:02d}" for i in range(1, 100)]


@pytest.fixture(scope="session")
def certs(tmp_path_factory):
    from scripts.gen_cert import generate

    crt, key = generate(tmp_path_factory.mktemp("certs"))
    return str(crt), str(key)


@pytest.fixture(scope="session")
def users():
    from target.auth import hash_password

    # Ít vòng lặp PBKDF2 để test nhanh; máy chủ thật dùng 200.000 vòng.
    return {u: hash_password(PASSWORD, iterations=1000) for u in USERS}


def make_service(users, **cfg_overrides):
    from target.auth import AuthService
    from target.chat import ChatService
    from target.config import Config

    return ChatService(Config(**cfg_overrides), AuthService(dict(users)))


@contextlib.asynccontextmanager
async def running_server(certs, users, **cfg_overrides):
    """Chạy máy chủ mẫu TCP/TLS (và UDP probe) thật trên 127.0.0.1, cổng do hệ điều hành chọn."""
    from common.tls import server_context
    from target.tcp_server import start_tcp_server
    from target.udp_probe import start_udp_probe

    service = make_service(users, **cfg_overrides)
    server = await start_tcp_server(service, server_context(*certs), "127.0.0.1", 0)
    udp, probe = await start_udp_probe("127.0.0.1", 0)
    service.udp_port = udp.get_extra_info("sockname")[1]
    service.udp_stats = probe.stats
    port = server.sockets[0].getsockname()[1]
    try:
        yield service, port
    finally:
        udp.close()
        server.close()
        await server.wait_closed()


@contextlib.contextmanager
def server_in_thread(certs, users, **cfg_overrides):
    """Máy chủ mẫu chạy trong thread riêng (event loop riêng), dùng khi test dashboard."""
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    box: dict = {}
    stop: asyncio.Event | None = None

    async def main():
        nonlocal stop
        stop = asyncio.Event()
        async with running_server(certs, users, **cfg_overrides) as (service, port):
            box.update(service=service, port=port)
            ready.set()
            await stop.wait()

    th = threading.Thread(target=loop.run_until_complete, args=(main(),), daemon=True)
    th.start()
    assert ready.wait(10), "target did not start"
    try:
        yield box["service"], box["port"]
    finally:
        loop.call_soon_threadsafe(stop.set)
        th.join(5)
