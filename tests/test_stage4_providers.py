"""Stage 4 provider compatibility contract tests (mocked — NOT live API verification)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.config import OPENAI_COMPATIBLE, settings
from app.genie import claude_cli, llm, providers, structured
from app.genie.intent_frame import IntentFrame
from app.genie.model_config import PROVIDERS, ModelConfig

EXPECTED_PROVIDERS = {"openai", "anthropic", "gemini", "groq", "openrouter", "nvidia", "claude_cli"}


def test_capability_registry_covers_all_configured_providers():
    assert set(providers.PROVIDER_CAPABILITIES) == EXPECTED_PROVIDERS
    assert set(PROVIDERS) == EXPECTED_PROVIDERS
    for name in EXPECTED_PROVIDERS:
        cap = providers.capability_for(name)
        assert cap is not None and cap.provider == name
        # Mocked tests NEVER justify claiming live structured-output verification.
        assert cap.verified_live_structured is (cap.provider == "claude_cli")  # the only one run for real: evals/shadow_run.py


def test_unknown_provider_returns_none_and_never_falls_back():
    assert providers.capability_for("mystery_llm") is None
    cfg = ModelConfig(provider="mystery_llm", model="m", api_key="sk-1234567890")
    res = asyncio.run(
        structured.structured_call(
            cfg, system_prompt="p", user_prompt="u", model_cls=IntentFrame
        )
    )
    assert not res.ok and res.error_code == "PROVIDER_UNAVAILABLE"


@pytest.mark.parametrize(
    "provider,expected_mode,expected_rf_type",
    [
        ("openai", "json_schema_strict", "json_schema"),
        ("nvidia", "json_schema_strict", "json_schema"),
        ("gemini", "json_object", "json_object"),
        ("groq", "json_object", "json_object"),
        ("openrouter", "json_object", "json_object"),
    ],
)
def test_openai_compatible_providers_use_declared_structured_mode(provider, expected_mode, expected_rf_type):
    assert provider in OPENAI_COMPATIBLE
    seen_urls: list[str] = []
    seen_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": f"{provider}-model",
                "choices": [{"message": {"content": '{"intent":"view_cart","confidence":0.9}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    cfg = ModelConfig(provider=provider, model=f"{provider}-model", api_key="sk-test-key-123456")
    res = asyncio.run(
        structured.structured_call(
            cfg,
            system_prompt="parse",
            user_prompt="cart",
            model_cls=IntentFrame,
            transport=httpx.MockTransport(handler),
        )
    )
    assert res.ok and res.structured_mode == expected_mode
    assert seen_urls[0].startswith(OPENAI_COMPATIBLE[provider])
    assert seen_bodies[0]["response_format"]["type"] == expected_rf_type


def test_anthropic_uses_output_config_json_schema():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("x-api-key"), json.loads(request.content)))
        return httpx.Response(
            200,
            json={
                "model": "claude-test",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": '{"intent":"view_cart","confidence":0.9}'}],
                "usage": {"input_tokens": 12, "output_tokens": 6},
            },
        )

    cfg = ModelConfig(provider="anthropic", model="claude-test", api_key="sk-ant-1234567890")
    res = asyncio.run(
        structured.structured_call(
            cfg,
            system_prompt="parse",
            user_prompt="cart",
            model_cls=IntentFrame,
            transport=httpx.MockTransport(handler),
        )
    )
    assert res.ok and res.structured_mode == "json_schema_strict"
    assert seen[0][0] == f"{llm.ANTHROPIC_URL}/v1/messages"
    assert seen[0][1] == "sk-ant-1234567890"
    assert seen[0][2]["output_config"]["format"]["type"] == "json_schema"


def test_claude_cli_capability_and_blocked_when_disabled(monkeypatch):
    cap = providers.capability_for("claude_cli")
    assert cap is not None and cap.structured_mode == "cli_json_schema"
    assert cap.transport == "claude_cli"
    monkeypatch.delenv("TWIGGY_LOCAL_CLAUDE", raising=False)
    monkeypatch.delenv("TWIGGY_ENV", raising=False)
    cfg = ModelConfig(provider="claude_cli", model=claude_cli.MODEL)
    assert cfg.problem() is not None
    res = asyncio.run(structured.structured_call(cfg, system_prompt="p", user_prompt="u", model_cls=IntentFrame))
    assert not res.ok and res.error_code == "PROVIDER_UNAVAILABLE"


def test_claude_cli_structured_call_mocked_process(monkeypatch, tmp_path):
    fake_script = tmp_path / "fake_claude_struct.py"
    fake_script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type':'system','subtype':'init','apiKeySource':'none','model':'claude-haiku-5-5'}))\n"
        "print(json.dumps({'type':'result','subtype':'success','is_error':False,"
        "'modelUsage':{'claude-haiku-5-5':{}},'usage':{'input_tokens':5,'output_tokens':3},"
        "'structured_output':{'intent':'view_cart','confidence':0.91}}))\n",
        encoding="utf-8",
    )
    import sys

    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("TWIGGY_ENV", "development")
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", json.dumps([sys.executable, str(fake_script)]))
    cfg = ModelConfig(provider="claude_cli", model=claude_cli.MODEL)
    res = asyncio.run(
        structured.structured_call(cfg, system_prompt="parse", user_prompt="cart", model_cls=IntentFrame)
    )
    assert res.ok and res.value and res.value.intent == "view_cart"
    assert res.structured_mode == "cli_json_schema"


def test_no_silent_provider_fallback_on_error():
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(str(request.url))
        return httpx.Response(503, text="service unavailable")

    cfg = ModelConfig(provider="groq", model="llama-3.3-70b-versatile", api_key="gsk_testsecret12345678")
    res = asyncio.run(
        structured.structured_call(
            cfg, system_prompt="p", user_prompt="u", model_cls=IntentFrame,
            transport=httpx.MockTransport(handler),
        )
    )
    assert not res.ok and res.error_code == "HTTP_503"
    assert res.provider == "groq"
    assert len(called) == 1
    assert all("api.groq.com" in u for u in called)


def test_model_config_repr_and_malformed_key_do_not_leak():
    secret = "sk-leak-check-1234567890"
    cfg = ModelConfig(provider="openai", model="gpt-test", api_key=secret)
    assert secret not in repr(cfg)
    bad = ModelConfig(provider="openai", model="gpt-test", api_key="sk-bad key\nwith newline")
    problem = bad.problem()
    assert problem is not None and "sk-bad" not in problem


def test_nvidia_base_url_isolation(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-secret-key-123")
    monkeypatch.setenv("LLM_API_KEY", "other-provider-key")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.delenv("NVIDIA_BASE_URL", raising=False)
    assert settings.llm_base_url == ""
    assert llm.base_url(ModelConfig(provider="nvidia", model="m", api_key="nvapi-x")) == OPENAI_COMPATIBLE["nvidia"]


# --- Remediation tests: P1-13, P2-2, P2-3, P2-4 -----------------------------

def test_p1_13_anthropic_wire_schema_within_complexity_limits():
    from app.genie.intent_frame import IntentFrameWire, count_schema_complexity

    wire = structured.prepare_wire_schema(
        IntentFrameWire.model_json_schema(),
        transport="anthropic",
        mode="json_schema_strict",
    )
    optional_count, union_count = count_schema_complexity(wire)
    assert optional_count <= 24, f"too many optional params: {optional_count}"
    assert union_count <= 16, f"too many union params: {union_count}"

    # Verify structured_call actually sends the compact wire schema on anthropic
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "claude-haiku-5-5",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": '{"intent":"view_cart","confidence":0.9}'}],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    cfg = ModelConfig(provider="anthropic", model="claude-haiku-5-5", api_key="sk-ant-test-key-123456")
    res = asyncio.run(
        structured.structured_call(
            cfg, system_prompt="s", user_prompt="u", model_cls=IntentFrame, transport=httpx.MockTransport(handler)
        )
    )
    assert res.ok and isinstance(res.value, IntentFrame) and res.value.intent == "view_cart"
    sent_opt, sent_union = count_schema_complexity(seen[0]["output_config"]["format"]["schema"])
    assert sent_opt <= 24 and sent_union <= 16


def test_p2_2_openai_refusal_not_retried():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(1)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": None, "refusal": "I cannot do that."}, "finish_reason": "stop"}],
                "usage": {},
            },
        )

    cfg = ModelConfig(provider="openai", model="gpt-test", api_key="sk-test-key-123456")
    res = asyncio.run(
        structured.structured_call(
            cfg, system_prompt="s", user_prompt="u", model_cls=IntentFrame, transport=httpx.MockTransport(handler)
        )
    )
    assert not res.ok
    assert res.error_code == "PROVIDER_REFUSAL"
    assert res.repair_attempted is False
    assert len(seen) == 1


def test_p2_2_and_p2_3_cli_strict_mcp_config_refusal_and_truncation(monkeypatch, tmp_path):
    import sys

    arg_file = tmp_path / "argv.json"
    fake = tmp_path / "fake_cli_check.py"
    fake.write_text(
        "import json, os, sys\n"
        f"open({str(arg_file)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
        "mode = os.environ.get('FAKE_CLI_MODE', 'ok')\n"
        "if mode == 'refusal':\n"
        "    print(json.dumps({'type':'result','subtype':'success','is_error':False,'stop_reason':'refusal','modelUsage':{'claude-haiku-5-5':{}},'usage':{}}))\n"
        "elif mode == 'truncated':\n"
        "    print(json.dumps({'type':'result','subtype':'success','is_error':False,'stop_reason':'max_tokens','modelUsage':{'claude-haiku-5-5':{}},'usage':{}}))\n"
        "else:\n"
        "    print(json.dumps({'type':'result','subtype':'success','is_error':False,'stop_reason':'end_turn','modelUsage':{'claude-haiku-5-5':{}},'usage':{},'structured_output':{'intent':'view_cart','confidence':0.9}}))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("TWIGGY_ENV", "development")
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", json.dumps([sys.executable, str(fake)]))
    cfg = ModelConfig(provider="claude_cli", model=claude_cli.MODEL)

    monkeypatch.setenv("FAKE_CLI_MODE", "ok")
    ok_res = asyncio.run(structured.structured_call(cfg, system_prompt="s", user_prompt="u", model_cls=IntentFrame))
    assert ok_res.ok
    argv = json.loads(arg_file.read_text(encoding="utf-8"))
    assert "--strict-mcp-config" in argv

    monkeypatch.setenv("FAKE_CLI_MODE", "refusal")
    ref_res = asyncio.run(structured.structured_call(cfg, system_prompt="s", user_prompt="u", model_cls=IntentFrame))
    assert not ref_res.ok and ref_res.error_code == "PROVIDER_REFUSAL" and ref_res.repair_attempted is False

    monkeypatch.setenv("FAKE_CLI_MODE", "truncated")
    tr_res = asyncio.run(structured.structured_call(cfg, system_prompt="s", user_prompt="u", model_cls=IntentFrame))
    assert not tr_res.ok and tr_res.error_code == "TRUNCATED_RESPONSE" and tr_res.repair_attempted is False


def test_p2_4_provider_request_configuration_forwarded(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[str(request.url)] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"intent":"view_cart","confidence":0.9}'}, "finish_reason": "stop"}],
                "usage": {},
            },
        )

    monkeypatch.setenv("NVIDIA_MAX_TOKENS", "8192")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("LLM_EXTRA_BODY", '{"top_p": 0.9}')

    nv = ModelConfig(provider="nvidia", model="m", api_key="nvapi-1234567890", effort="low", source="server")
    res_nv = asyncio.run(
        structured.structured_call(nv, system_prompt="s", user_prompt="u", model_cls=IntentFrame, transport=httpx.MockTransport(handler))
    )
    assert res_nv.ok
    nv_body = next(v for k, v in seen.items() if "nvidia" in k)
    assert nv_body["max_tokens"] == 8192
    assert nv_body["reasoning_effort"] == "low"
    assert nv_body["temperature"] == 0.2
    assert nv_body["top_p"] == 0.9

    # User-source openai call must NOT force temperature=0 or leak server LLM_EXTRA_BODY
    oa = ModelConfig(provider="openai", model="m", api_key="sk-1234567890", source="user")
    res_oa = asyncio.run(
        structured.structured_call(oa, system_prompt="s", user_prompt="u", model_cls=IntentFrame, transport=httpx.MockTransport(handler))
    )
    assert res_oa.ok
    oa_body = next(v for k, v in seen.items() if "openai" in k)
    assert "temperature" not in oa_body
    assert "top_p" not in oa_body
