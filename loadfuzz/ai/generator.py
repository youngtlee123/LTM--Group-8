import json
import os
from pathlib import Path

from loadfuzz.ai.guard import filter_safe_cases

FALLBACK_CASES: list[dict[str, str]] = [
    {
        "name": "empty_frame",
        "group": "malformed",
        "payload": "",
        "expected": "reject_or_close",
    },
    {
        "name": "invalid_json",
        "group": "malformed",
        "payload": "{not-valid-json",
        "expected": "error_response",
    },
    {
        "name": "missing_type_field",
        "group": "protocol",
        "payload": json.dumps({"body": "hello"}),
        "expected": "error_response",
    },
    {
        "name": "oversized_message",
        "group": "boundary",
        "payload": json.dumps({"type": "MSG", "body": "A" * 2048}),
        "expected": "reject_or_truncate",
    },
    {
        "name": "unauthenticated_send",
        "group": "auth",
        "payload": json.dumps({"type": "MSG", "body": "unauthorized"}),
        "expected": "auth_required",
    },
]


def load_env_key(env_var: str = "ANTHROPIC_API_KEY", env_path: str | Path = ".env") -> str:
    """Đọc khóa API từ biến môi trường hoặc file .env."""
    value = os.getenv(env_var, "").strip()
    if value:
        return value

    path = Path(env_path)
    if not path.exists():
        return ""

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == env_var:
            return v.strip().strip('"').strip("'")
    return ""


def read_protocol_spec(spec_path: str | Path = "docs/PROTOCOL.md") -> str:
    """Đọc nội dung đặc tả giao thức docs/PROTOCOL.md."""
    path = Path(spec_path)
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def generate_fuzz_cases(
    spec_path: str | Path = "docs/PROTOCOL.md",
    env_var: str = "ANTHROPIC_API_KEY",
    env_path: str | Path = ".env",
) -> list[dict[str, str]]:
    """Sinh ca kiểm thử fuzz bằng AI từ docs/PROTOCOL.md; tự dùng ca dự phòng nếu không có API key."""
    spec_text = read_protocol_spec(spec_path)
    api_key = load_env_key(env_var=env_var, env_path=env_path)

    if not api_key or not spec_text:
        return filter_safe_cases(FALLBACK_CASES)

    # Khi có API key thật, tích hợp gọi SDK Anthropic/OpenAI tại đây và trả qua filter_safe_cases(...)
    return filter_safe_cases(FALLBACK_CASES)