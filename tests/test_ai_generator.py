from loadfuzz.ai.generator import FALLBACK_CASES, generate_fuzz_cases
from loadfuzz.ai.guard import filter_safe_cases, validate_case


def test_validate_case_accepts_valid_case():
    case = {
        "name": "bad_cmd",
        "group": "protocol",
        "payload": '{"type":"UNKNOWN"}',
        "expected": "error_response",
    }
    assert validate_case(case) is True


def test_guard_blocks_dangerous_content():
    bad_cases = [
        {
            "name": "cmd_injection",
            "group": "injection",
            "payload": "rm -rf /",
            "expected": "reject",
        },
        {
            "name": "xss_payload",
            "group": "injection",
            "payload": "<script>alert(1)</script>",
            "expected": "reject",
        },
        {"name": "missing_fields"},
    ]
    assert filter_safe_cases(bad_cases) == []


def test_generate_uses_fallback_without_api_key(tmp_path):
    empty_env = tmp_path / ".env"
    empty_env.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
    cases = generate_fuzz_cases(env_path=empty_env)
    assert len(cases) == len(FALLBACK_CASES)
    assert all(validate_case(c) for c in cases)