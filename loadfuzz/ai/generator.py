import json
import os
from typing import Any

import httpx

from loadfuzz.ai.guard import filter_safe_cases

OVERSIZE_TEXT = "A" * (65 * 1024)  # Vượt 64 KiB

FALLBACK_CASES: list[dict[str, str]] = [
    {
        "name": "send_missing_room",
        "group": "malformed",
        "payload": json.dumps(
            {"v": 1, "id": "fuzz-1", "type": "SEND", "data": {"text": "hello"}}
        ),
        "expected": "400",
    },
    {
        "name": "send_invalid_version",
        "group": "protocol",
        "payload": json.dumps(
            {
                "v": 999,
                "id": "fuzz-2",
                "type": "SEND",
                "data": {"room": "general", "text": "hi"},
            }
        ),
        "expected": "400",
    },
    {
        "name": "send_unauthenticated",
        "group": "auth",
        "payload": json.dumps(
            {
                "v": 1,
                "id": "fuzz-3",
                "type": "SEND",
                "data": {"room": "secret", "text": "ping"},
            }
        ),
        "expected": "401",
    },
    {
        "name": "send_oversize_over_64kib",
        "group": "boundary",
        "payload": json.dumps(
            {
                "v": 1,
                "id": "fuzz-4",
                "type": "SEND",
                "data": {"room": "general", "text": OVERSIZE_TEXT},
            }
        ),
        "expected": "413",
    },
]

GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.0-flash:generateContent"
)


def _call_gemini(prompt: str, api_key: str, timeout: float = 10.0) -> list[Any]:
    """Gọi Gemini API qua httpx và parse mảng JSON các ca fuzz."""
    response = httpx.post(
        f"{GEMINI_ENDPOINT}?key={api_key}",
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("AI response is not a JSON list")
    return parsed


def generate_fuzz_cases(
    prompt: str = "Generate protocol fuzz cases for SEND messages",
    api_key: str | None = None,
    timeout: float = 10.0,
) -> list[dict[str, str]]:
    """Sinh ca fuzz bằng Gemini API; fallback về FALLBACK_CASES khi lỗi hoặc không có key."""
    key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return filter_safe_cases(FALLBACK_CASES)

    try:
        raw_cases = _call_gemini(prompt, key, timeout=timeout)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return filter_safe_cases(FALLBACK_CASES)

    safe_cases = filter_safe_cases(raw_cases)
    if not safe_cases:
        return filter_safe_cases(FALLBACK_CASES)
    return safe_cases