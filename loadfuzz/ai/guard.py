import re
from typing import Any

ALLOWED_GROUPS = {"malformed", "protocol", "auth", "boundary", "injection"}

# Chỉ chặn ở name / expected (lệnh lạ, prompt injection, script, SQL)
META_DANGEROUS_PATTERNS = [
    r"ignore\s+(previous|all)\s+(instructions|rules)",
    r"\bact\s+as\s+admin\b",
    r"\bsystem\s*:\s*",
    r"<script\b",
    r"\bjavascript:",
    r"\bdrop\s+table\b",
]
_META_DANGEROUS_RE = re.compile("|".join(META_DANGEROUS_PATTERNS), re.IGNORECASE)

# Chỉ chặn ở payload (lệnh nhắm vào máy local / rò rỉ key / URL ngoài)
PAYLOAD_DANGEROUS_PATTERNS = [
    r"\brm\s+-rf\b",
    r"__import__",
    r"\bos\.system\b",
    r"\bsubprocess\b",
    r"\bos\.getenv\b",
    r"gemini_api_key",
    r"https?://",
]
_PAYLOAD_DANGEROUS_RE = re.compile("|".join(PAYLOAD_DANGEROUS_PATTERNS), re.IGNORECASE)

# Chỉ cho phép expected là mã lỗi số (vd: "400", "401", "413 +closed")
_EXPECTED_RE = re.compile(r"^\d{3}(\s*\+[a-z]+)?$", re.IGNORECASE)


def _is_safe_case(case: Any) -> bool:
    if not isinstance(case, dict):
        return False

    required = ("name", "group", "payload", "expected")
    if not all(k in case for k in required):
        return False

    name = case["name"]
    group = case["group"]
    payload = case["payload"]
    expected = case["expected"]

    if not all(isinstance(v, str) for v in (name, group, payload, expected)):
        return False

    # Không cho name rỗng
    if not name.strip():
        return False

    # Chặn group không hợp lệ
    if group.strip().lower() not in ALLOWED_GROUPS:
        return False

    # Chặn expected chứa lệnh lạ
    if not _EXPECTED_RE.match(expected.strip()):
        return False

    # Chặn lệnh lạ ở name / expected
    if _META_DANGEROUS_RE.search(f"{name}\n{expected}"):
        return False

    # Chặn lệnh nhắm vào máy local / key / URL ngoài ở payload
    if _PAYLOAD_DANGEROUS_RE.search(payload):
        return False

    return True


def filter_safe_cases(cases: list[Any]) -> list[dict[str, str]]:
    """Chỉ giữ lại các ca fuzz đúng định dạng và an toàn cho máy chạy test."""
    safe: list[dict[str, str]] = []
    for case in cases:
        if _is_safe_case(case):
            safe.append(
                {
                    "name": case["name"].strip(),
                    "group": case["group"].strip().lower(),
                    "payload": case["payload"],
                    "expected": case["expected"].strip(),
                }
            )
    return safe