import os
from dataclasses import dataclass
from pathlib import Path


def load_env_file(path: str | Path = ".env") -> dict[str, str]:
    """Đọc các biến từ file .env và nạp vào os.environ nếu chưa có."""
    env_path = Path(path)
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        loaded[key] = value
        os.environ.setdefault(key, value)
    return loaded


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8443
    users_file: str = "data/users.json"
    tls_cert: str = "certs/server.crt"
    tls_key: str = "certs/server.key"
    max_login_attempts: int = 5
    lockout_seconds: int = 300
    token_ttl_seconds: int = 3600
    ai_provider: str = "gemini"
    gemini_api_key: str = ""
    strict: bool = False

    @classmethod
    def from_env(cls, env_file: str | Path | None = ".env", strict: bool = False) -> "Config":
        """Tạo Config từ biến môi trường (tùy chọn đọc .env trước)."""
        if env_file is not None:
            load_env_file(env_file)

        host = os.getenv("SERVER_HOST", "127.0.0.1")
        port_raw = os.getenv("SERVER_PORT", "8443")
        try:
            port = int(port_raw)
        except ValueError as exc:
            raise ValueError(f"SERVER_PORT không hợp lệ: {port_raw}") from exc

        cfg = cls(
            host=host,
            port=port,
            users_file=os.getenv("USERS_FILE", "data/users.json"),
            tls_cert=os.getenv("TLS_CERT", "certs/server.crt"),
            tls_key=os.getenv("TLS_KEY", "certs/server.key"),
            max_login_attempts=int(os.getenv("MAX_LOGIN_ATTEMPTS", "5")),
            lockout_seconds=int(os.getenv("LOCKOUT_SECONDS", "300")),
            token_ttl_seconds=int(os.getenv("TOKEN_TTL_SECONDS", "3600")),
            ai_provider=os.getenv("AI_PROVIDER", "gemini"),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            strict=strict,
        )

        if strict and not cfg.gemini_api_key:
            raise ValueError("Chế độ strict yêu cầu GEMINI_API_KEY")
        return cfg