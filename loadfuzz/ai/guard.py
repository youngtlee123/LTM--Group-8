import re
from typing import Any

REQUIRED_KEYS = {"name", "group", "payload", "expected"}
ALLOWED_GROUPS = {"malformed", "boundary", "auth", "injection", "protocol", "other"}
FORBIDDEN_PATTERNS = (
    re.compile(r"(?i)\b(rm\s+-rf|subprocess|os\.system|eval\(|exec\()"),
    re.compile(r"(?i)<script\b"),
)


def validate_case(case: Any) -> bool:
    """Kiểm tra 1 ca fuzz sinh ra có đúng mẫu và không chứa nội dung lạ nguy hiểm."""
    if not isinstance(case, dict):
        return False
    if not REQUIRED_KEYS.issubset(case.keys()):
        return False
    if not all(
        isinstance(case[k], str) and case[k].strip()
        for k in ("name", "group", "expected")
    ):
        return False
    if not isinstance(case["payload"], str):
        return False

    combined = f"{case['name']} {case['payload']} {case['expected']}"
    for pattern in FORBIDDEN_PATTERNS:
        if pattern.search(combined):
            return False
    return True


def filter_safe_cases(cases: list[Any]) -> list[dict[str, str]]:
    """Lọc giữ lại các ca hợp lệ và an toàn, chuẩn hóa group."""
    safe: list[dict[str, str]] = []
    for item in cases:
        if not validate_case(item):
            continue
        group = item["group"].strip().lower()
        if group not in ALLOWED_GROUPS:
            group = "other"
        safe.append(
            {
                "name": item["name"].strip(),
                "group": group,
                "payload": item["payload"],
                "expected": item["expected"].strip(),
            }
        )
    return safe