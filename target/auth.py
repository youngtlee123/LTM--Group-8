from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

from common.protocol import ErrorCode, ProtocolError

_ITERATIONS = 100_000


def hash_password(
    password: str, salt: bytes | None = None, iterations: int = ITERATIONS
) -> str:
    salt_bytes = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iterations)
    return (
        f"pbkdf2_sha256${iterations}$"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, hash_hex = stored_hash.split(":", 1)
        salt_bytes = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, _ITERATIONS)
    return hmac.compare_digest(dk, expected)


_DUMMY = hash_password("dummy")


class AuthService:
    def __init__(
        self,
        users_file: str | Path = "data/users.json",
        max_attempts: int = 5,
        lockout_seconds: float = 30.0,
    ) -> None:
        self.users_file = Path(users_file)
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self._users: dict[str, str] = {}
        self._failed_attempts: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self.load_users()

    def load_users(self) -> None:
        if self.users_file.exists():
            raw = json.loads(self.users_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._users = {str(k): str(v) for k, v in raw.items()}
                return
        self._users = {}

    def _is_locked(self, username: str) -> bool:
        until = self._locked_until.get(username, 0.0)
        if until > time.monotonic():
            return True
        if username in self._locked_until:
            del self._locked_until[username]
            self._failed_attempts.pop(username, None)
        return False

    def _record_failure(self, username: str) -> None:
        count = self._failed_attempts.get(username, 0) + 1
        self._failed_attempts[username] = count
        if count >= self.max_attempts:
            self._locked_until[username] = time.monotonic() + self.lockout_seconds

    async def login(self, username: str, password: str) -> str:
        if self._is_locked(username):
            raise ProtocolError(ErrorCode.LOCKED, "too many failed attempts")

        stored_hash = self._users.get(username)
        ok = await asyncio.to_thread(verify_password, password, stored_hash or _DUMMY)
        is_valid = stored_hash is not None and ok

        if not is_valid:
            self._record_failure(username)
            raise ProtocolError(ErrorCode.AUTH_FAILED, "invalid username or password")

        self._failed_attempts.pop(username, None)
        self._locked_until.pop(username, None)
        return username