import json

import httpx

from loadfuzz.ai.generator import FALLBACK_CASES, generate_fuzz_cases


class _DummyResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "error", request=httpx.Request("POST", "[https://example.com](https://example.com)"), response=self
            )

    def json(self) -> dict:
        return self._payload


def _wrap_gemini(text: str) -> _DummyResponse:
    return _DummyResponse({"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_fallback_when_no_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    cases = generate_fuzz_cases()
    assert len(cases) == len(FALLBACK_CASES)
    assert any(len(c["payload"]) > 64 * 1024 for c in cases)
    assert {c["expected"] for c in cases}.issubset({"400", "401", "413 +closed"})


def test_ai_returns_valid_cases(monkeypatch):
    valid_case = [
        {
            "name": "valid_send_fuzz",
            "group": "protocol",
            "payload": json.dumps(
                {"v": 1, "id": "ai-1", "type": "SEND", "data": {"room": "r", "text": "x"}}
            ),
            "expected": "400",
        }
    ]
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _wrap_gemini(json.dumps(valid_case)))
    cases = generate_fuzz_cases(api_key="fake-key")
    assert len(cases) == 1
    assert cases[0]["name"] == "valid_send_fuzz"


def test_ai_returns_garbage_falls_back(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _wrap_gemini("not valid json {{{"))
    cases = generate_fuzz_cases(api_key="fake-key")
    assert len(cases) == len(FALLBACK_CASES)


def test_ai_returns_unsafe_content_filtered(monkeypatch):
    unsafe_cases = [
        {
            "name": "bad_cmd",
            "group": "injection",
            "payload": "rm -rf /",
            "expected": "400",
        },
        {
            "name": "bad_xss_<script>alert(1)</script>",
            "group": "injection",
            "payload": '{"v":1,"id":2,"type":"SEND","data":{"text":"hi"}}',
            "expected": "400",
        },
    ]
    monkeypatch.setattr(
        httpx, "post", lambda *args, **kwargs: _wrap_gemini(json.dumps(unsafe_cases))
    )
    cases = generate_fuzz_cases(api_key="fake-key")
    assert len(cases) == len(FALLBACK_CASES)


def test_ai_timeout_falls_back(monkeypatch):
    def _raise_timeout(*args, **kwargs):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(httpx, "post", _raise_timeout)
    cases = generate_fuzz_cases(api_key="fake-key")
    assert len(cases) == len(FALLBACK_CASES)