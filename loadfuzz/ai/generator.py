import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

from loadfuzz.ai.guard import filter_safe_cases

logger = logging.getLogger(__name__)

OVERSIZE_TEXT = "A" * (65 * 1024)  # Vượt 64 KiB
SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "PROTOCOL.md"
DEFAULT_MODEL = "gemini-3.8-flash"
FALLBACK_MODEL = "gemini-3.5-flash-lite"

FALLBACK_CASES: list[dict[str, str]] = [
    {
        "name": "send_missing_room",
        "group": "malformed",
        "payload": json.dumps(
            {"v": 1, "id": 1, "type": "SEND", "data": {"text": "hello"}}
        ),
        "expected": "400",
    },
    {
        "name": "send_invalid_version",
        "group": "protocol",
        "payload": json.dumps(
            {
                "v": 999,
                "id": 2,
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
                "id": 3,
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
                "id": 4,
                "type": "SEND",
                "data": {"room": "general", "text": OVERSIZE_TEXT},
            }
        ),
        "expected": "413 +closed",
    },
]


def _build_default_prompt() -> str:
    spec = SPEC_PATH.read_text(encoding="utf-8")
    return (
        "Đọc đặc tả giao thức dưới đây và sinh 10 ca dữ liệu sai. "
        "Chỉ trả về một mảng JSON, mỗi phần tử có name, group, payload, expected.\n\n"
        + spec
    )


def _call_gemini(
    prompt: str,
    api_key: str,
    model: str,
    timeout: float,
) -> tuple[list[Any], dict[str, Any]]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    start = time.perf_counter()
    response = httpx.post(
        url,
        headers={"x-goog-api-key": api_key},
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=timeout,
    )
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
    response.raise_for_status()
    data = response.json()

    usage = data.get("usageMetadata", {})
    meta = {
        "model": model,
        "elapsed_ms": elapsed_ms,
        "prompt_tokens": usage.get("promptTokenCount"),
        "output_tokens": usage.get("candidatesTokenCount"),
        "total_tokens": usage.get("totalTokenCount"),
    }

    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("AI response is not a JSON list")
    return parsed, meta


def generate_fuzz_cases(
    prompt: str | None = None,
    api_key: str | None = None,
    timeout: float | None = None,
) -> list[dict[str, str]]:
    """Sinh ca fuzz bằng Gemini API; lỗi 429 thì đổi sang gemini-3.5-flash-lite; lỗi khác thì fallback."""
    key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return filter_safe_cases(FALLBACK_CASES)

    model = os.getenv("AI_MODEL", DEFAULT_MODEL)
    fallback_model = os.getenv("AI_FALLBACK_MODEL", FALLBACK_MODEL)
    req_timeout = timeout if timeout is not None else float(os.getenv("AI_TIMEOUT", "60"))

    try:
        final_prompt = prompt if prompt is not None else _build_default_prompt()
        try:
            raw_cases, meta = _call_gemini(final_prompt, key, model=model, timeout=req_timeout)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429 and model != fallback_model:
                raw_cases, meta = _call_gemini(
                    final_prompt, key, model=fallback_model, timeout=req_timeout
                )
            else:
                raise
        logger.info(
            "[AI] model=%s time=%sms tokens(in=%s, out=%s, total=%s)",
            meta["model"],
            meta["elapsed_ms"],
            meta["prompt_tokens"],
            meta["output_tokens"],
            meta["total_tokens"],
        )
    except (OSError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return filter_safe_cases(FALLBACK_CASES)

    safe_cases = filter_safe_cases(raw_cases)
    if not safe_cases:
        return filter_safe_cases(FALLBACK_CASES)
    return safe_cases