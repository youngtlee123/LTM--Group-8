import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path

from common.protocol import ErrorCode, ProtocolError

ITERATIONS = 100_000


def hash_password(
    password: str, salt: bytes | None = None, iterations: int = ITERATIONS
) -> str:
    salt_bytes = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iterations)
    return (
        f"pbkdf2_sha256${iterations}$"
        f"{base64.b64encode(salt_bytes).decode('ascii')}$"
        f"{base64.b64encode(dk).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_b64, dk_b64 = stored_hash.split("$")
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected_dk = base64.b64decode(dk_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False

    actual_dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual_dk, expected_dk)


_DUMMY = hash_password("dummy")


class AuthService:
    def __init__(
        self,
        users: dict[str, str],
        max_attempts: int = 5,
        lockout_seconds: float = 60.0,
        token_ttl: float = 3600.0,
    ) -> None:
        self._users = dict(users)
        self._max_attempts = max_attempts
        self._lockout_seconds = lockout_seconds
        self._token_ttl = token_ttl
        self._failed_attempts: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._tokens: dict[str, tuple[str, float]] = {}

    @classmethod
    def from_file(cls, path: str | Path = "data/users.json", **kwargs) -> "AuthService":
        users_path = Path(path)
        data = json.loads(users_path.read_text(encoding="utf-8"))
        return cls(data, **kwargs)

    async def login(self, username: str, password: str) -> str:
        now = time.monotonic()
        locked_until = self._locked_until.get(username, 0.0)
        if now < locked_until:
            raise ProtocolError(ErrorCode.LOCKED, "too many failed attempts")

        stored_hash = self._users.get(username)
        ok = await asyncio.to_thread(verify_password, password, stored_hash or _DUMMY)
        is_valid = stored_hash is not None and ok

        if not is_valid:
            # Chỉ đếm các lần sai trong lockout_seconds gần nhất
            recent = [t for t in self._failed_attempts.get(username, []) if now - t < self._lockout_seconds]
            recent.append(now)
            if len(recent) >= self._max_attempts:
                self._failed_attempts.pop(username, None)
                self._locked_until[username] = now + self._lockout_seconds
                raise ProtocolError(ErrorCode.LOCKED, "too many failed attempts")
            self._failed_attempts[username] = recent
            raise ProtocolError(ErrorCode.AUTH_FAILED, "invalid username or password")

        self._failed_attempts.pop(username, None)
        self._locked_until.pop(username, None)
        return username

    def issue_token(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        self._tokens[token] = (username, time.monotonic() + self._token_ttl)
        return token

    def resolve_token(self, token: str) -> str | None:
        entry = self._tokens.get(token)
        if entry is None:
            return None
        username, expires_at = entry
        if time.monotonic() > expires_at:
            self._tokens.pop(token, None)
            return None
        return username