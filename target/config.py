import os
from dataclasses import dataclass, field
from pathlib import Path


def load_env_file(path: str | Path = ".env") -> dict[str, str]:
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
    tcp_port: int = 9443
    udp_port: int = 9444
    tls_cert: str = "certs/server.crt"
    tls_key: str = "certs/server.key"
    users_file: str = "data/users.json"
    mode: str = "v1"
    default_rooms: list[str] = field(default_factory=lambda: ["general", "dev", "random"])
    allow_create_rooms: bool = True
    max_frame: int = 64 * 1024
    auth_timeout: float = 10.0
    idle_timeout: float = 90.0
    history_size: int = 200
    send_queue: int = 256
    rate_per_sec: float = 10.0
    rate_burst: int = 20
    max_connections: int = 2000

    @property
    def strict(self) -> bool:
        return self.mode != "v0"

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "Config":
        load_env_file(env_file)
        rooms_raw = os.getenv("CHAT_ROOMS", "general,dev,random")
        rooms = [r.strip() for r in rooms_raw.split(",") if r.strip()]
        return cls(
            host=os.getenv("TARGET_HOST", "127.0.0.1"),
            tcp_port=int(os.getenv("TARGET_TCP_PORT", "9443")),
            udp_port=int(os.getenv("TARGET_UDP_PORT", "9444")),
            mode=os.getenv("TARGET_MODE", "v1"),
            tls_cert=os.getenv("TLS_CERT", "certs/server.crt"),
            tls_key=os.getenv("TLS_KEY", "certs/server.key"),
            users_file=os.getenv("USERS_FILE", "data/users.json"),
            default_rooms=rooms or ["general", "dev", "random"],
            allow_create_rooms=os.getenv("ALLOW_CREATE_ROOMS", "1") not in ("0", "false", "False"),
            auth_timeout=float(os.getenv("AUTH_TIMEOUT", "10.0")),
            idle_timeout=float(os.getenv("IDLE_TIMEOUT", "90.0")),
            rate_per_sec=float(os.getenv("RATE_PER_SEC", "10.0")),
            rate_burst=int(os.getenv("RATE_BURST", "20")),
            max_connections=int(os.getenv("MAX_CONNECTIONS", "2000")),
        )