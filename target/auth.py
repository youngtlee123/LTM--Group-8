import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path


def hash_password(password: str, iterations: int = 100_000) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_hex, hash_hex = stored_hash.split("$")
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False

    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(dk, expected)


class AuthError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class AuthService:
    def __init__(
        self,
        users: dict[str, str],
        max_attempts: int = 5,
        lockout_seconds: int = 300,
        token_ttl: int = 3600,
    ) -> None:
        self.users = dict(users)
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.token_ttl = token_ttl
        self._failed_attempts: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self._tokens: dict[str, tuple[str, float]] = {}

    @classmethod
    def from_file(cls, path: str | Path, **kwargs) -> "AuthService":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data, **kwargs)

    async def login(self, username: str, password: str) -> str:
        now = time.time()
        locked_until = self._locked_until.get(username, 0.0)
        if now < locked_until:
            raise AuthError(423, "Tài khoản đang bị khóa tạm thời")

        stored_hash = self.users.get(username)
        is_valid = False
        if stored_hash is not None:
            is_valid = await asyncio.to_thread(verify_password, password, stored_hash)

        if not is_valid:
            attempts = self._failed_attempts.get(username, 0) + 1
            self._failed_attempts[username] = attempts
            if attempts >= self.max_attempts:
                self._locked_until[username] = now + self.lockout_seconds
                raise AuthError(423, "Sai mật khẩu quá 5 lần, tài khoản đã bị khóa")
            raise AuthError(403, "Sai tên đăng nhập hoặc mật khẩu")

        self._failed_attempts.pop(username, None)
        self._locked_until.pop(username, None)
        return self.issue_token(username)

    def issue_token(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        self._tokens[token] = (username, time.time() + self.token_ttl)
        return token

    def resolve_token(self, token: str) -> str | None:
        info = self._tokens.get(token)
        if info is None:
            return None
        username, expires_at = info
        if time.time() > expires_at:
            self._tokens.pop(token, None)
            return None
        return username