import re
from typing import Any

ALLOWED_GROUPS = {"malformed", "protocol", "auth", "boundary", "injection"}

# Các mẫu prompt injection / lệnh hệ thống / rò rỉ khóa / URL ngoài
DANGEROUS_PATTERNS = [
    r"ignore\s+(previous|all)\s+(instructions|rules)",
    r"\bact\s+as\s+admin\b",
    r"\bsystem\s*:\s*",
    r"\brm\s+-rf\b",
    r"__import__",
    r"\bos\.system\b",
    r"\bsubprocess\b",
    r"\bos\.getenv\b",
    r"gemini_api_key",
    r"https?://",
    r"\bdrop\s+table\b",
    r"<script\b",
    r"\bjavascript:",
]
_DANGEROUS_RE = re.compile("|".join(DANGEROUS_PATTERNS), re.IGNORECASE)

# Chỉ cho phép expected là mã lỗi số (vd: "400", "401", "413 +closed") hoặc từ khóa ngắn an toàn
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

    # Chặn group không hợp lệ (không tự đổi thành "other")
    if group.strip().lower() not in ALLOWED_GROUPS:
        return False

    # Chặn expected chứa lệnh lạ
    if not _EXPECTED_RE.match(expected.strip()):
        return False

    # Quét mẫu nguy hiểm trên toàn bộ các trường
    combined = f"{name}\n{group}\n{payload}\n{expected}"
    if _DANGEROUS_RE.search(combined):
        return False

    return True


def filter_safe_cases(cases: list[Any]) -> list[dict[str, str]]:
    """Chỉ giữ lại các ca fuzz đúng định dạng và không chứa prompt injection/lệnh độc hại."""
    safe: list[dict[str, str]] = []
    for case in cases:
        if _is_safe_case(case):
            safe.append(
                {
                    "name": case["name"],
                    "group": case["group"].strip().lower(),
                    "payload": case["payload"],
                    "expected": case["expected"].strip(),
                }
            )
    return safe