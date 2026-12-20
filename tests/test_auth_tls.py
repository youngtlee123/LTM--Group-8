import asyncio
import json
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtensionOID

from scripts.gen_cert import generate
from target.auth import AuthError, AuthService, hash_password, verify_password
from target.config import Config, load_env_file


def test_hash_and_verify_password_ok():
    hashed = hash_password("secret123")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("secret123", hashed) is True


def test_verify_password_wrong():
    hashed = hash_password("secret123")
    assert verify_password("wrong", hashed) is False


def test_verify_password_malformed():
    assert verify_password("secret123", "not-a-valid-hash") is False


def test_hash_password_unique_salt():
    h1 = hash_password("same")
    h2 = hash_password("same")
    assert h1 != h2


def test_auth_service_login_success():
    users = {"alice": hash_password("pw123")}
    svc = AuthService(users)
    token = asyncio.run(svc.login("alice", "pw123"))
    assert isinstance(token, str) and len(token) > 10
    assert svc.resolve_token(token) == "alice"


def test_auth_service_login_wrong_password_403():
    users = {"alice": hash_password("pw123")}
    svc = AuthService(users)
    with pytest.raises(AuthError) as exc:
        asyncio.run(svc.login("alice", "bad"))
    assert exc.value.code == 403


def test_auth_service_login_unknown_user_403():
    svc = AuthService({})
    with pytest.raises(AuthError) as exc:
        asyncio.run(svc.login("ghost", "bad"))
    assert exc.value.code == 403


def test_auth_service_lockout_after_5_failures_423():
    users = {"alice": hash_password("pw123")}
    svc = AuthService(users, max_attempts=5, lockout_seconds=60)
    for _ in range(4):
        with pytest.raises(AuthError) as exc:
            asyncio.run(svc.login("alice", "wrong"))
        assert exc.value.code == 403

    with pytest.raises(AuthError) as exc:
        asyncio.run(svc.login("alice", "wrong"))
    assert exc.value.code == 423


def test_auth_service_locked_even_with_correct_password():
    users = {"alice": hash_password("pw123")}
    svc = AuthService(users, max_attempts=5, lockout_seconds=60)
    for _ in range(5):
        with pytest.raises(AuthError):
            asyncio.run(svc.login("alice", "wrong"))

    with pytest.raises(AuthError) as exc:
        asyncio.run(svc.login("alice", "pw123"))
    assert exc.value.code == 423


def test_auth_service_from_file(tmp_path: Path):
    users_file = tmp_path / "users.json"
    users_file.write_text(json.dumps({"bob": hash_password("bobpw")}), encoding="utf-8")
    svc = AuthService.from_file(users_file)
    token = asyncio.run(svc.login("bob", "bobpw"))
    assert svc.resolve_token(token) == "bob"


def test_issue_and_resolve_token():
    svc = AuthService({})
    token = svc.issue_token("alice")
    assert svc.resolve_token(token) == "alice"


def test_resolve_unknown_token_returns_none():
    svc = AuthService({})
    assert svc.resolve_token("does-not-exist") is None


def test_resolve_expired_token_returns_none():
    svc = AuthService({}, token_ttl=-1)
    token = svc.issue_token("alice")
    assert svc.resolve_token(token) is None


def test_load_env_file(tmp_path: Path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("TEST_PORT=9999\n# comment\nTEST_HOST=0.0.0.0\n", encoding="utf-8")
    monkeypatch.delenv("TEST_PORT", raising=False)
    monkeypatch.delenv("TEST_HOST", raising=False)
    loaded = load_env_file(env_file)
    assert loaded["TEST_PORT"] == "9999"
    assert loaded["TEST_HOST"] == "0.0.0.0"


def test_config_from_env_defaults(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SERVER_PORT", raising=False)
    cfg = Config.from_env(env_file=tmp_path / "missing.env")
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8443


def test_config_strict_requires_gemini_key(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError):
        Config.from_env(env_file=tmp_path / "missing.env", strict=True)


def test_gen_cert_creates_valid_san(tmp_path: Path):
    crt_path, key_path = generate(out_dir=str(tmp_path))
    assert crt_path.exists()
    assert key_path.exists()

    cert = x509.load_pem_x509_certificate(crt_path.read_bytes())
    san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
    dns_names = san.get_values_for_type(x509.DNSName)
    ips = [str(ip) for ip in san.get_values_for_type(x509.IPAddress)]
    assert "localhost" in dns_names
    assert "127.0.0.1" in ips