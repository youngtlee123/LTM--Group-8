"""Cấu hình phía công cụ, đọc từ .env / biến môi trường (xem .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass

try:  # python-dotenv có trong requirements.txt, nhưng không bắt buộc khi chạy test
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


@dataclass
class Settings:
    host: str = "127.0.0.1"
    tcp_port: int = 9443
    udp_port: int = 9444
    cafile: str = "certs/server.crt"
    password: str = ""
    server_name: str | None = None  # tên dùng kiểm tra chứng chỉ; mặc định = host

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("TARGET_HOST", "127.0.0.1"),
            tcp_port=int(os.getenv("TARGET_TCP_PORT", "9443")),
            udp_port=int(os.getenv("TARGET_UDP_PORT", "9444")),
            cafile=os.getenv("TLS_CERT", "certs/server.crt"),
            password=os.getenv("DEMO_PASSWORD", ""),
        )
