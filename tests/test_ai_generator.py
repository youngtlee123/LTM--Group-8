import json

import httpx
import pytest

from loadfuzz.ai.generator import FALLBACK_CASES, _build_default_prompt, generate_fuzz_cases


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


@pytest.mark.parametrize("status", [429, 503])
def test_generate_fuzz_cases_switches_model(monkeypatch, status):
    calls: list[str] = []

    class DummyResponse:
        def __init__(self, status_code: int, url: str, data: dict | None = None):
            self.status_code = status_code
            self.request = httpx.Request("POST", url)
            self._data = data or {}

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"HTTP {self.status_code}",
                    request=self.request,
                    response=self,
                )

        def json(self) -> dict:
            return self._data

    def fake_post(url: str, *args, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return DummyResponse(status, url)
        return DummyResponse(
            200,
            url,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        [
                                            {
                                                "name": "fallback_case",
                                                "group": "malformed",
                                                "payload": '{"v":1,"id":1,"type":"SEND","data":{}}',
                                                "expected": "400",
                                            }
                                        ]
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 50,
                    "totalTokenCount": 150,
                },
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setenv("AI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("AI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

    cases = generate_fuzz_cases(api_key="fake-key")
    assert len(calls) == 2
    assert "gemini-3.8-flash" in calls[0]
    assert "gemini-3.5-flash-lite" in calls[1]
    assert len(cases) == 1
    assert cases[0]["name"] == "fallback_case"


def test_prompt_keeps_only_tcp_part_of_spec():
    prompt = _build_default_prompt()
    assert "## 4." in prompt and "RATE_LIMITED" in prompt and "AUTH_TIMEOUT" in prompt
    assert "## 6." not in prompt and "Wireshark" not in prompt


def test_ai_error_reason_is_logged_without_key(monkeypatch, caplog):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _DummyResponse({}, 403))
    cases = generate_fuzz_cases(api_key="secret-key")
    assert len(cases) == len(FALLBACK_CASES)
    assert "HTTP 403" in caplog.text and "secret-key" not in caplog.text
