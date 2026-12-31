import asyncio
import ssl
import subprocess

import pytest

from loadfuzz.fuzz import run_fuzz
from loadfuzz.settings import Settings
from target.auth import AuthService, hash_password
from target.chat import ChatService
from target.config import Config
from target.tcp_server import start_tcp_server
from target.udp_probe import start_udp_probe

# Các ca chắc chắn lộ lỗi ở v0. Bổ sung sau lần chạy đầu với protocol.py thật.
EXPECTED_V0 = {"01_len_over_max", "02_len_huge", "11_data_string", "12_data_array",
               "15_silent", "16_ping_only", "28_int_5000_digits", "29_lone_surrogate",
               "30_history_over_frame", "31_ts_nan", "L7_rate_limit"}


@pytest.fixture(scope="module")
def cert(tmp_path_factory):
    d = tmp_path_factory.mktemp("certs")
    crt, key = str(d / "s.crt"), str(d / "s.key")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
                    "-keyout", key, "-out", crt], check=True, capture_output=True)
    return crt, key


async def _run(mode, cert):
    cfg = Config(mode=mode, auth_timeout=1.0)
    service = ChatService(cfg, AuthService({"load01": hash_password("pw")}))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(*cert)
    server = await start_tcp_server(service, ctx, "127.0.0.1", 0)
    udp, _ = await start_udp_probe("127.0.0.1", 0)
    settings = Settings(tcp_port=server.sockets[0].getsockname()[1],
                        udp_port=udp.get_extra_info("sockname")[1], cafile=cert[0], password="pw")
    try:
        return await run_fuzz(settings, wait=2.0, auth_timeout=1.0)
    finally:
        server.close()
        udp.close()


def _failed(result):
    return {r["name"]: r["reaction"] for r in result["results"] if not r["ok"]}


def test_v0_bi_bat_loi(cert):
    failed = _failed(asyncio.run(_run("v0", cert)))
    assert EXPECTED_V0 <= failed.keys(), failed
    assert failed["13_id_string"] == "trả PONG"


def test_v1_sach(cert):
    result = asyncio.run(_run("v1", cert))
    assert result["cases"] == 32
    assert not _failed(result)
