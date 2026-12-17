"""Tạo SSLContext bắt buộc TLS 1.3 cho server và client."""

from __future__ import annotations

import os
import ssl


def server_context(certfile: str, keyfile: str) -> ssl.SSLContext:
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(certfile, keyfile)
    return ctx


def client_context(cafile: str) -> ssl.SSLContext:
    """Client tin chứng chỉ tự ký của server (cafile) và kiểm tra hostname.

    Nếu có biến môi trường SSLKEYLOGFILE, khóa phiên TLS được ghi ra file đó để
    Wireshark giải mã gói tin khi chụp ảnh cho báo cáo (chỉ dùng trong lab).
    """
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=cafile)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    keylog = os.getenv("SSLKEYLOGFILE")
    if keylog:
        ctx.keylog_filename = keylog
    return ctx
