import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

PBKDF2_ITERATIONS = 100_000
SALT_BYTES = 16


def load_env_file(env_path: str | Path = ".env") -> dict[str, str]:
    """Đọc các biến cấu hình từ file .env (không ghi đè biến môi trường đã có)."""
    path = Path(env_path)
    loaded: dict[str, str] = {}
    if not path.exists():
        return loaded

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)
        loaded[key] = value
    return loaded


def hash_password(password: str, salt: bytes | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    """Băm mật khẩu bằng PBKDF2-HMAC-SHA256. Trả về chuỗi 'pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>'."""
    if salt is None:
        salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Kiểm tra mật khẩu người dùng nhập vào so với chuỗi băm PBKDF2 đã lưu."""
    try:
        algorithm, iterations_str, salt_hex, hash_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_str)
        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)
    except (ValueError, TypeError):
        return False

    actual_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual_hash, expected_hash)


def load_users(users_file: str | Path | None = None) -> dict[str, str]:
    """Đọc danh sách user (username -> password_hash) từ file JSON cấu hình qua .env."""
    load_env_file()
    path = Path(users_file or os.getenv("USERS_FILE", "data/users.json"))
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_users(users: dict[str, str], users_file: str | Path | None = None) -> Path:
    """Lưu danh sách user (username -> password_hash) ra file JSON."""
    load_env_file()
    path = Path(users_file or os.getenv("USERS_FILE", "data/users.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(users, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def authenticate(username: str, password: str, users_file: str | Path | None = None) -> bool:
    """Xác thực đăng nhập cho username và password."""
    users = load_users(users_file)
    stored_hash = users.get(username)
    if not stored_hash:
        return False
    return verify_password(password, stored_hash)