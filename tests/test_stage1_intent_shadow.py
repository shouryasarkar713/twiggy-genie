"""Stage 1 tests: IntentFrame schema, structured_call(), and shadow-mode isolation."""
from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest
from pydantic import ValidationError

from app import db
from app.config import settings
from app.genie import intent_frame, nlu, shadow, structured, telemetry
from app.genie.intent_frame import (
    INTENT_FRAME_SCHEMA_VERSION,
    BudgetConstraint,
    CartOperation,
    ConversationRef,
    DietaryStatement,
    IntentFrame,
)
from app.genie.model_config import ModelConfig
from app.services import cart as cart_svc, users


def _mock_transport(handler):
    return httpx.MockTransport(handler)


def _openai_ok(content: object, *, finish_reason: str = "stop", model: str = "gpt-test") -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 20},
        },
    )


def _anthropic_ok(content: object, *, stop_reason: str = "end_turn", model: str = "claude-test") -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return httpx.Response(
        200,
        json={
            "model": model,
            "stop_reason": stop_reason,
            "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 40, "output_tokens": 15},
        },
    )


def _cfg(provider: str = "openai", key: str = "sk-test-secret-1234567890", model: str = "test-model") -> ModelConfig:
    return ModelConfig(provider=provider, model=model, api_key=key)


# --- Schema coverage --------------------------------------------------------

ALL_INTENTS = [
    "search_restaurants",
    "get_menu",
    "get_suggestions",
    "cart_edit",
    "view_cart",
    "preview_order",
    "confirm_order",
    "decline_order",
    "postpone_order",
    "track_order",
    "cancel_order",
    "get_order_history",
    "set_constraint",
    "question",
    "clarification",
    "unknown",
]


@pytest.mark.parametrize("category", ALL_INTENTS)
def test_intent_frame_accepts_every_supported_category(category):
    frame = IntentFrame(intent=category, confidence=0.85)
    assert frame.schema_version == INTENT_FRAME_SCHEMA_VERSION
    assert frame.intent == category
    assert frame.extraction_errors == []


def test_intent_frame_multiple_cart_operations_in_one_request():
    frame = IntentFrame(
        intent="cart_edit",
        language="en",
        cart_operations=[
            CartOperation(action="add", item_name="Masala Dosa", quantity=2),
            CartOperation(action="remove", item_name="Jeera Rice"),
            CartOperation(action="replace", item_name="Chilli Paneer", replacement_item_name="Veg Noodles"),
            CartOperation(action="set", item_name="Idli Sambar", quantity=3),
        ],
        confidence=0.9,
    )
    assert len(frame.cart_operations) == 4
    assert [op.action for op in frame.cart_operations] == ["add", "remove", "replace", "set"]


def test_intent_frame_missing_quantity_auto_flagged():
    op = CartOperation(action="add", item_name="Paneer Butter Masala")
    assert op.quantity is None
    assert op.quantity_missing is True


def test_intent_frame_ambiguous_reference_forces_clarification():
    frame = IntentFrame(
        intent="cart_edit",
        cart_operations=[CartOperation(action="remove", reference="the second one", is_ambiguous=True)],
        references=[ConversationRef(kind="ordinal", value="the second one")],
        confidence=0.45,
    )
    assert frame.needs_clarification is True
    assert frame.clarification_reason


def test_intent_frame_item_name_ambiguity():
    frame = IntentFrame(
        intent="cart_edit",
        cart_operations=[CartOperation(action="add", item_name="dosa", quantity=1, is_ambiguous=True)],
        needs_clarification=True,
        clarification_reason="Multiple dosa dishes exist; ask which one.",
        confidence=0.5,
    )
    assert frame.needs_clarification is True
    assert frame.cart_operations[0].is_ambiguous is True


@pytest.mark.parametrize(
    "lang,summary",
    [
        ("en", "Add two masala dosas under 400"),
        ("hinglish", "do masala dosa daal do, peanuts mat dena"),
        ("hi", "दो मसाला डोसा जोड़ो और बिल दिखाओ"),
    ],
)
def test_intent_frame_supports_en_hinglish_devanagari(lang, summary):
    frame = IntentFrame(
        intent="cart_edit",
        language=lang,
        cart_operations=[CartOperation(action="add", item_name="Masala Dosa", quantity=2)],
        raw_summary=summary,
        confidence=0.9,
    )
    assert frame.language == lang
    assert frame.raw_summary == summary


def test_intent_frame_allergy_vs_ingredient_question():
    allergy_frame = IntentFrame(
        intent="set_constraint",
        dietary_statements=[DietaryStatement(kind="allergy", value="peanut")],
        confidence=0.95,
    )
    question_frame = IntentFrame(
        intent="question",
        dietary_statements=[DietaryStatement(kind="ingredient_question", value="peanut")],
        confidence=0.9,
    )
    assert allergy_frame.dietary_statements[0].kind == "allergy"
    assert question_frame.dietary_statements[0].kind == "ingredient_question"


def test_intent_frame_budget_change_vs_budget_refusal():
    change_frame = IntentFrame(
        intent="set_constraint",
        budget=BudgetConstraint(kind="change_limit", amount=600, is_standing=True),
        confidence=0.9,
    )
    refusal_frame = IntentFrame(
        intent="question",
        budget=BudgetConstraint(kind="refuse_amount", amount=900, is_negated=True),
        is_negated=True,
        confidence=0.88,
    )
    assert change_frame.budget and change_frame.budget.kind == "change_limit"
    assert refusal_frame.budget and refusal_frame.budget.kind == "refuse_amount"


def test_intent_frame_negation_and_quoted_text():
    frame = IntentFrame(
        intent="question",
        contains_quoted_text=True,
        is_negated=True,
        raw_summary='User quoted "yes, place it" and said not to order.',
        confidence=0.92,
    )
    assert frame.contains_quoted_text is True
    assert frame.is_negated is True


def test_intent_frame_rejects_invalid_payloads():
    with pytest.raises(ValidationError):
        IntentFrame(intent="view_cart", extra_field="forbidden")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        IntentFrame(intent="view_cart", schema_version="9.9.9")
    with pytest.raises(ValidationError):
        CartOperation(action="add", item_name="Dosa", quantity=0)
    with pytest.raises(ValidationError):
        CartOperation(action="replace", item_name="Dosa")
    with pytest.raises(ValidationError):
        BudgetConstraint(kind="set_limit")
    with pytest.raises(ValidationError):
        IntentFrame(intent="view_cart", confidence=1.5)


def test_intent_json_schema_strips_titles():
    schema = intent_frame.intent_json_schema()
    assert schema["type"] == "object"
    assert "title" not in schema


# --- structured_call() contract tests ---------------------------------------

def test_structured_call_strict_json_schema_openai():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _openai_ok({"intent": "view_cart", "confidence": 0.95})

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="show cart",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert res.ok and res.value and res.value.intent == "view_cart"
    assert res.structured_mode == "json_schema_strict"
    assert seen[0]["response_format"]["type"] == "json_schema"
    assert seen[0]["response_format"]["json_schema"]["strict"] is True


def test_structured_call_json_object_mode_gemini():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _openai_ok({"intent": "search_restaurants", "cuisine": "South Indian", "confidence": 0.8})

    res = asyncio.run(
        structured.structured_call(
            _cfg("gemini", model="gemini-test"),
            system_prompt="parse",
            user_prompt="south indian food",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert res.ok and res.value and res.value.cuisine == "South Indian"
    assert res.structured_mode == "json_object"
    assert seen[0]["response_format"] == {"type": "json_object"}


def test_structured_call_prompt_json_mode_with_fenced_json():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "response_format" not in body
        return _openai_ok('Here is the JSON:\n```json\n{"intent": "preview_order", "confidence": 0.88}\n```')

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="show bill",
            model_cls=IntentFrame,
            mode_override="prompt_json",
            transport=_mock_transport(handler),
        )
    )
    assert res.ok and res.value and res.value.intent == "preview_order"
    assert res.structured_mode == "prompt_json"


def test_structured_call_repair_succeeds_once():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return _openai_ok({"intent": "view_cart", "confidence": 2.5})  # invalid confidence
        return _openai_ok({"intent": "view_cart", "confidence": 0.9})

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="show cart",
            model_cls=IntentFrame,
            max_repairs=5,  # must be capped at 1!
            transport=_mock_transport(handler),
        )
    )
    assert len(calls) == 2
    assert res.ok and res.repair_attempted is True and res.value and res.value.intent == "view_cart"


def test_structured_call_repair_capped_at_one_and_fails_closed():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _openai_ok("not json at all")

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="hello",
            model_cls=IntentFrame,
            max_repairs=10,
            transport=_mock_transport(handler),
        )
    )
    assert len(calls) == 2  # initial + exactly 1 repair
    assert not res.ok and res.value is None and res.repair_attempted is True
    assert res.error_code == "INVALID_JSON"


@pytest.mark.parametrize(
    "status,expected_code",
    [(401, "AUTH_ERROR"), (403, "AUTH_ERROR"), (429, "HTTP_429"), (500, "HTTP_500")],
)
def test_structured_call_http_errors_do_not_retry_and_redact_keys(status, expected_code):
    secret = "sk-supersecretkey-987654321"
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, text=f"bad key {secret}")

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai", key=secret),
            system_prompt="parse",
            user_prompt="hi",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert len(calls) == 1
    assert not res.ok and res.error_code == expected_code
    assert secret not in (res.error_message or "")


def test_structured_call_rejects_truncated_and_filtered_responses():
    for reason, expected in (("length", "TRUNCATED_RESPONSE"), ("content_filter", "PROVIDER_REFUSAL")):
        res = asyncio.run(
            structured.structured_call(
                _cfg("openai"),
                system_prompt="parse",
                user_prompt="hi",
                model_cls=IntentFrame,
                max_repairs=1,
                transport=_mock_transport(lambda r, fr=reason: _openai_ok({"intent": "view_cart"}, finish_reason=fr)),
            )
        )
        assert not res.ok and res.error_code == expected


def test_structured_call_timeout_fails_closed():
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1.0)
        return _openai_ok({"intent": "view_cart"})

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="hi",
            model_cls=IntentFrame,
            timeout_seconds=0.05,
            transport=_mock_transport(slow),
        )
    )
    assert not res.ok and res.error_code == "TIMEOUT"


def test_structured_call_anthropic_output_config():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), json.loads(request.content)))
        return _anthropic_ok({"intent": "cancel_order", "order_id": "ord_abc", "confidence": 0.9})

    res = asyncio.run(
        structured.structured_call(
            _cfg("anthropic", key="sk-ant-test-key-123456"),
            system_prompt="parse",
            user_prompt="cancel ord_abc",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert res.ok and res.value and res.value.order_id == "ord_abc"
    assert seen[0][0].endswith("/v1/messages")
    assert seen[0][1]["output_config"]["format"]["type"] == "json_schema"


def test_redact_secrets_strips_key_and_bearer():
    cfg = _cfg("openai", key="my-explicit-key-xyz")
    out = structured.redact_secrets("error with my-explicit-key-xyz and Bearer abcdefghijklmnop", cfg)
    assert "my-explicit-key-xyz" not in out
    assert "abcdefghijklmnop" not in out
    assert "[REDACTED]" in out


# --- Shadow-mode isolation --------------------------------------------------

def test_shadow_flag_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GENIE_INTENT_SHADOW", raising=False)
    assert settings.intent_shadow_enabled is False


def test_shadow_mode_cannot_mutate_cart_or_orders(make_user, monkeypatch):
    """Even when the shadow interpreter claims confirm_order/cart_edit, state is untouched."""
    client = make_user("veg", [], 1000)
    user = users.user_from_token(client.token)
    cart_svc.add(user, "D0451", 1)
    before_cart = client.get("/api/cart")
    before_orders = client.get("/api/orders")["orders"]

    # Force shadow mode ON with a mock frame trying to confirm an order
    monkeypatch.setenv("GENIE_INTENT_SHADOW", "1")
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", "a-telemetry-key-for-tests")
    convo = uuid.uuid4().hex
    res = asyncio.run(
        shadow.run_shadow(
            config=_cfg("openai"),
            user_id=user["id"],
            conversation_id=convo,
            message="show my cart",
            parsed=nlu.parse("show my cart"),
            history_snapshot=[],
            pending_snapshot=None,
            legacy_planner="rules",
            legacy_tools=["view_cart"],
            awaiting_confirmation=False,
            transport=_mock_transport(
                lambda r: _openai_ok(
                    {
                        "intent": "confirm_order",
                        "cart_operations": [{"action": "clear"}],
                        "confidence": 0.99,
                    }
                )
            ),
        )
    )
    assert res is not None and res.ok and res.frame.intent == "confirm_order"
    assert client.get("/api/cart") == before_cart
    assert client.get("/api/orders")["orders"] == before_orders

    # Verify shadow comparison row was logged without storing raw secrets
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM intent_shadow_logs WHERE conversation_id = ?", (telemetry.chat_ref(convo),)
        ).fetchone()
    assert row is not None
    assert row["intent_category"] == "confirm_order"
    assert row["user_ref"].startswith("uh_")
    assert "sk-test-secret" not in json.dumps(dict(row))


def test_shadow_failure_never_fails_user_turn(make_user, monkeypatch):
    client = make_user("veg", [], 1000)
    monkeypatch.setenv("GENIE_INTENT_SHADOW", "1")
    monkeypatch.setenv("GENIE_INTENT_SHADOW_TIMEOUT", "0.05")
    # Invalid/unreachable model config causes shadow extraction to fail closed cleanly
    turn = client.chat("show my cart", uuid.uuid4().hex)
    assert turn["done"]["planner"] in ("rules", "code")
    assert turn["error"] is None


# --- Regression tests for review findings -----------------------------------

def test_openai_strict_wire_schema_requires_every_property():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _openai_ok({"intent": "view_cart", "confidence": 0.9})

    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="cart",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert res.ok
    wire = seen[0]["response_format"]["json_schema"]["schema"]

    def assert_strict(node: dict, label: str) -> None:
        if isinstance(node.get("properties"), dict):
            assert node.get("additionalProperties") is False, label
            assert set(node.get("required") or []) == set(node["properties"].keys()), label
            assert "default" not in node, label
            for pk, pv in node["properties"].items():
                if isinstance(pv, dict):
                    assert "default" not in pv, f"{label}.{pk}"

    assert_strict(wire, "ROOT")
    for def_name, def_schema in (wire.get("$defs") or {}).items():
        assert_strict(def_schema, def_name)


def test_anthropic_wire_schema_strips_unsupported_keywords():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _anthropic_ok({"intent": "view_cart", "confidence": 0.9})

    res = asyncio.run(
        structured.structured_call(
            _cfg("anthropic", key="sk-ant-test-key-123456"),
            system_prompt="parse",
            user_prompt="cart",
            model_cls=IntentFrame,
            transport=_mock_transport(handler),
        )
    )
    assert res.ok
    wire = seen[0]["output_config"]["format"]["schema"]
    forbidden = {"default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength", "maxItems"}

    def assert_clean(node: object, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                assert k not in forbidden, f"{path}.{k}"
                if k == "minItems":
                    assert v in (0, 1), f"{path}.minItems={v}"
                assert_clean(v, f"{path}.{k}")
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                assert_clean(item, f"{path}[{idx}]")

    assert_clean(wire, "ROOT")


@pytest.mark.parametrize(
    "bad_body",
    [
        [],
        "oops",
        {"choices": ["not-a-dict"]},
        {"choices": [{"message": "not-a-dict"}]},
    ],
)
def test_structured_call_malformed_openai_body_fails_closed(bad_body):
    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="hi",
            model_cls=IntentFrame,
            transport=_mock_transport(lambda r: httpx.Response(200, json=bad_body)),
        )
    )
    assert not res.ok
    assert res.error_code in ("INVALID_PROVIDER_RESPONSE", "EMPTY_RESPONSE")


def test_structured_call_malformed_anthropic_body_fails_closed():
    for bad_body in ([], {"content": "not-a-list"}):
        res = asyncio.run(
            structured.structured_call(
                _cfg("anthropic", key="sk-ant-test-key-123456"),
                system_prompt="parse",
                user_prompt="hi",
                model_cls=IntentFrame,
                transport=_mock_transport(lambda r, b=bad_body: httpx.Response(200, json=b)),
            )
        )
        assert not res.ok
        assert res.error_code == "INVALID_PROVIDER_RESPONSE"


def test_structured_call_total_timeout_budget_shared_with_repair():
    import time as _time

    calls = []

    async def slow_invalid(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        await asyncio.sleep(0.18)
        return _openai_ok("not json")

    started = _time.monotonic()
    res = asyncio.run(
        structured.structured_call(
            _cfg("openai"),
            system_prompt="parse",
            user_prompt="hi",
            model_cls=IntentFrame,
            max_repairs=1,
            timeout_seconds=0.25,
            transport=_mock_transport(slow_invalid),
        )
    )
    elapsed = _time.monotonic() - started
    assert not res.ok and res.error_code == "TIMEOUT"
    assert elapsed < 0.45


def test_redact_secrets_avoids_false_positives_on_normal_words():
    assert structured.redact_secrets("task-management-tool") == "task-management-tool"
    assert structured.redact_secrets("risk_assessment_v2") == "risk_assessment_v2"
    assert structured.redact_secrets("asked_confirmation_1") == "asked_confirmation_1"
    for secret in (
        "sk-proj1234567890",
        "nvapi-1234567890ab",
        "gsk_1234567890abcd",
        "AIza1234567890abcd",
        "xai-1234567890abcd",
        "Bearer abcdefghijklmnop",
        "eyJhbGciOiJIUzI1NiJ9.abc",
    ):
        assert secret not in structured.redact_secrets(f"err {secret}")


def test_run_turn_shadow_enabled_failing_or_slow_never_breaks_turn(make_user, monkeypatch):
    """Shadow hook is removed from live run_turn(): even with GENIE_INTENT_SHADOW=1,
    no shadow or structured extraction call is ever executed."""
    import time as _time
    from app.genie import agent

    client = make_user("veg", [], 1000)
    user = users.user_from_token(client.token)
    cart_svc.add(user, "D0451", 1)
    before_cart = client.get("/api/cart")

    monkeypatch.setenv("GENIE_PLANNER", "rules")
    monkeypatch.setenv("GENIE_INTENT_SHADOW", "1")
    monkeypatch.setenv("GENIE_INTENT_SHADOW_TIMEOUT", "0.1")

    called = []

    async def forbidden_shadow_call(*args, **kwargs):
        called.append("structured")
        raise AssertionError("live run_turn must not call structured_call")

    async def forbidden_run_shadow(*args, **kwargs):
        called.append("run_shadow")
        raise AssertionError("live run_turn must not call shadow.run_shadow")

    monkeypatch.setattr(structured, "structured_call", forbidden_shadow_call)
    monkeypatch.setattr(shadow, "run_shadow", forbidden_run_shadow)

    async def run():
        return [ev async for ev in agent.run_turn(user, uuid.uuid4().hex, "show my cart", address="127.0.0.1")]

    started = _time.monotonic()
    events = asyncio.run(run())
    elapsed = _time.monotonic() - started

    assert called == []
    assert elapsed < 3.0
    assert any(e.get("type") == "done" for e in events)
    assert not any(e.get("type") == "error" for e in events)
    assert client.get("/api/cart") == before_cart
    assert client.get("/api/orders")["orders"] == []


def test_run_turn_shadow_hook_exception_does_not_drop_done_event(make_user, monkeypatch):
    """With the shadow hook removed, live run_turn never triggers shadow work across remote,
    rules, or exhausted-budget turns, and still withdraws abandoned previews on disconnect."""
    from app.genie import agent

    client = make_user("veg", [], 1000)
    user = users.user_from_token(client.token)
    cart_svc.add(user, "D0451", 1)
    monkeypatch.setenv("GENIE_INTENT_SHADOW", "1")

    called = []

    async def forbidden(*args, **kwargs):
        called.append(True)
        raise AssertionError("shadow must not run during live turns")

    monkeypatch.setattr(structured, "structured_call", forbidden)
    monkeypatch.setattr(shadow, "run_shadow", forbidden)

    # 1. Remote request with rules planner
    monkeypatch.setenv("GENIE_PLANNER", "rules")
    events_remote = asyncio.run(_collect_turn(agent.run_turn(user, uuid.uuid4().hex, "show my cart", address="203.0.113.9", local=False)))
    assert any(e.get("type") == "done" for e in events_remote)

    # 2. Exhausted model budget
    monkeypatch.setenv("GENIE_PLANNER", "llm")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_API_KEY", "gsk_" + "x" * 20)
    monkeypatch.setenv("LLM_TURNS_PER_USER_PER_HOUR", "0")
    events_budget = asyncio.run(_collect_turn(agent.run_turn(user, uuid.uuid4().hex, "dinner please", address="127.0.0.1")))
    assert any(e.get("type") == "done" for e in events_budget)

    # 3. Disconnect before done still withdraws pending preview (P1-3)
    monkeypatch.setenv("GENIE_PLANNER", "rules")
    convo = uuid.uuid4().hex

    async def disconnect_test():
        gen = agent.run_turn(user, convo, "checkout", address="127.0.0.1")
        async for ev in gen:
            if ev.get("type") == "text":
                break
        await gen.aclose()

    asyncio.run(disconnect_test())
    assert agent.load_state(user["id"], convo).get("pending") is None
    assert called == []


async def _collect_turn(gen):
    return [ev async for ev in gen]


@pytest.mark.parametrize("bad_timeout", ["-5", "0", "inf", "-inf", "nan", "abc"])
def test_shadow_timeout_rejects_invalid_values(monkeypatch, bad_timeout):
    monkeypatch.setenv("GENIE_INTENT_SHADOW_TIMEOUT", bad_timeout)
    with pytest.raises(ValueError):
        _ = settings.intent_shadow_timeout_seconds
