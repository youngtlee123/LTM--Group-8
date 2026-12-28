"""Điểm vào của đề B16: Bộ kiểm thử tải và fuzzing cho giao thức tự thiết kế.

Chạy (mỗi lệnh một terminal):
    python main.py target                 # máy chủ mẫu: TCP/TLS :9443 + UDP probe :9444 (bản v1, đã sửa lỗi)
    python main.py target --mode v0       # máy chủ mẫu bản v0 có lỗi cài sẵn (để demo fuzzing tìm ra)
    python main.py dashboard              # dashboard HTTPS/WSS :8443 (REST + WebSocket)
    python -m loadfuzz --help             # chạy đo tải / fuzzing bằng dòng lệnh

Trước khi chạy lần đầu:
    python scripts/gen_cert.py                          # chứng chỉ tự ký vào certs/
    python scripts/seed_users.py alice bob carol        # tài khoản mô phỏng vào data/users.json
    python scripts/seed_users.py --prefix load --count 99
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger("b16")


def _need_certs(cert: str, key: str) -> None:
    for path in (cert, key):
        if not Path(path).exists():
            sys.exit(f"Missing {path}. Run: python scripts/gen_cert.py")


async def run_target(mode: str | None) -> None:
    from common.tls import server_context
    from target.auth import AuthService
    from target.chat import ChatService
    from target.config import Config
    from target.tcp_server import start_tcp_server
    from target.udp_probe import start_udp_probe

    cfg = Config.from_env()
    if mode:
        cfg.mode = mode
    _need_certs(cfg.tls_cert, cfg.tls_key)
    service = ChatService(cfg, AuthService.from_file(cfg.users_file))
    tcp = await start_tcp_server(service, server_context(cfg.tls_cert, cfg.tls_key), cfg.host, cfg.tcp_port)
    await start_udp_probe(cfg.host, cfg.udp_port)
    if not cfg.strict:
        log.warning("TARGET_MODE=v0: lỗi cài sẵn đang BẬT, chỉ dùng để demo fuzzing trong lab")
    await tcp.serve_forever()


async def run_dashboard() -> None:
    import uvicorn

    from dashboard.app import build_app_from_env

    cert, key = os.getenv("TLS_CERT", "certs/server.crt"), os.getenv("TLS_KEY", "certs/server.key")
    _need_certs(cert, key)
    host, port = os.getenv("DASHBOARD_HOST", "127.0.0.1"), int(os.getenv("DASHBOARD_PORT", "8443"))
    server = uvicorn.Server(uvicorn.Config(build_app_from_env(), host=host, port=port, log_level="info",
                                           ssl_certfile=cert, ssl_keyfile=key))
    log.info("Dashboard: https://%s:%s/  (API: /docs, WebSocket: wss://%s:%s/ws/runs/<id>)", host, port, host, port)
    await server.serve()


def main() -> None:
    parser = argparse.ArgumentParser(description="B16 load & fuzz testing toolkit")
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("target", help="run the sample server under test")
    t.add_argument("--mode", choices=["v0", "v1"], help="v0 = planted bugs, v1 = fixed (default from TARGET_MODE)")
    sub.add_parser("dashboard", help="run the REST + WebSocket dashboard")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    load_dotenv()
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(run_target(args.mode) if args.cmd == "target" else run_dashboard())
    except KeyboardInterrupt:
        log.info("stopped")


if __name__ == "__main__":
    main()
