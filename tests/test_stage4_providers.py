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
        assert cap.verified_live_structured is False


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
