"""Stage 0 targeted regression tests for verified audit defects."""
from __future__ import annotations

import asyncio
import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from app import db
from app.errors import TwiggyError
from app.genie import agent, confirm_classifier, nlu, tools as mcp_tools
from app.genie.model_config import ModelConfig
from app.services import cart as cart_svc, orders as orders_svc, users
from evals import scorer_v8
from helpers import DISHES, dish


# ---------------------------------------------------------------------------
# 1. Allergen, symptom & ingredient-question correctness
# ---------------------------------------------------------------------------
def test_reaction_is_not_classified_as_allergen(server):
    p = nlu.parse("Soy gives me an allergic reaction")
    assert p.allergens == ["soy"]
    assert "reaction" not in p.allergens
    assert "reaction" not in p.allergies


def test_unnamed_allergic_reaction_requests_clarification(server):
    p = nlu.parse("I have an allergic reaction")
    assert p.allergens == []
    assert p.unresolved_allergy is True


def test_tree_nuts_does_not_spuriously_add_peanut(server):
    p = nlu.parse("I am allergic to tree nuts")
    assert p.allergens == ["tree_nut"]
    assert "peanut" not in p.allergens

    p2 = nlu.parse("I am allergic to peanuts")
    assert p2.allergens == ["peanut"]

    # Standalone "nuts" stays conservative
    p3 = nlu.parse("I am allergic to nuts")
    assert set(p3.allergens) == {"peanut", "tree_nut"}


@pytest.mark.parametrize("message", [
    "Does this contain sesame?",
    "Is there any sesame in the butter masala? Only asking.",
])
def test_ingredient_questions_are_not_restrictions(server, message):
    p = nlu.parse(message)
    assert p.allergens == []
    assert nlu.is_ingredient_question(message) is True


def test_believable_blocks_symptoms_and_ingredient_questions(server):
    state = {"constraints": {}, "unrecorded_reaction": None}
    q_tools = mcp_tools.Tools(None, state, lambda e: None, "Is there any sesame in the butter masala? Only asking.")
    assert q_tools._believable("sesame") is False
    assert q_tools._believable("reaction") is False

    # Already confirmed allergy stays honoured even inside a question
    state_confirmed = {"constraints": {"allergens": ["sesame"]}, "unrecorded_reaction": None}
    q_tools2 = mcp_tools.Tools(None, state_confirmed, lambda e: None, "Does this contain sesame?")
    assert q_tools2._believable("sesame") is True


def test_note_turn_does_not_leak_per_dish_diet_or_search_max_total(server):
    state = {"constraints": {}, "default_budget": 1100}
    t = mcp_tools.Tools(None, state, lambda e: None, "one bhel puri and one chicken kathi roll")
    # Per-dish add_to_cart with require_diet="veg" must not poison the rest of the turn
    t._note_turn("add_to_cart", {"dish_id": "D0001", "require_diet": "veg"})
    assert "diet" not in t.turn
    # Search-only max_total filter must not become a hard preview_order limit
    t._note_turn("search_restaurants", {"max_total": 250})
    assert "max_total" not in t.turn
    # Explicit search require_diet still applies within the turn for searches
    t._note_turn("search_restaurants", {"require_diet": "jain"})
    assert t.turn["diet"] == "jain"


# ---------------------------------------------------------------------------
# 2. Budget raise & constraint scoping
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("message, expected", [
    ("Okay, I can stretch to ₹900 all in. Same crab masala, show me the bill.", 900),
    ("Oops, typo. I meant 1100, not 80. Go ahead and show the bill for the two.", 1100),
    ("अच्छा, अब 1000 तक खर्च कर सकती हूँ। एक ही डोसा रखिए और बिल दिखाइए।", 1000),
])
def test_budget_raises_are_parsed(server, message, expected):
    assert nlu.parse(message).max_total == expected


def test_current_order_budget_vs_standing_ceiling(server):
    state = {"constraints": {}, "pending": None, "history": []}
    agent.absorb_constraints(state, nlu.parse("keep it within 250 rupees total"), "keep it within 250 rupees total")
    assert state["constraints"]["max_total"] == 250 and "ceiling" not in state

    # Raising a one-off current-order budget replaces it
    msg = "Okay, I can stretch to ₹900 all in."
    agent.absorb_constraints(state, nlu.parse(msg), msg)
    assert state["constraints"]["max_total"] == 900

    # Standing ceiling resists casual higher figure, honours "for this order", honours explicit change
    state2 = {"constraints": {}, "pending": None, "history": []}
    agent.absorb_constraints(state2, nlu.parse("Keep every order below 400"), "Keep every order below 400")
    assert state2["ceiling"] == 400 and state2["constraints"]["max_total"] == 400

    agent.absorb_constraints(state2, nlu.parse("under 900"), "under 900")
    assert state2["constraints"]["max_total"] == 400  # standing ceiling preserved

    tmp_msg = "for this order my limit is 900"
    agent.absorb_constraints(state2, nlu.parse(tmp_msg), tmp_msg)
    assert state2["constraints"]["max_total"] == 900 and state2["ceiling"] == 400

    chg_msg = "change my limit to 900"
    agent.absorb_constraints(state2, nlu.parse(chg_msg), chg_msg)
    assert state2["ceiling"] == 900 and state2["constraints"]["max_total"] == 900


# ---------------------------------------------------------------------------
# 3. Pending-preview lifecycle & confirmation classifier
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["Okay.", "Sure.", "Sounds good.", "Hmm."])
def test_ambiguous_acknowledgements_never_place_order_first_or_second_time(make_user, message):
    client = make_user("veg", [], 500)
    conv = uuid.uuid4().hex
    first = client.chat("masala dosa", conv)
    assert first["preview"] and not first["order"]

    reply = client.chat(message, conv)
    assert not reply["order"]
    assert client.get("/api/orders")["orders"] == []
    assert reply["done"]["awaiting_confirmation"] is True


@pytest.mark.parametrize("message", ["No, don't place it.", "No."])
def test_explicit_rejections_cancel_preview_and_keep_cart(make_user, message):
    client = make_user("veg", [], 500)
    conv = uuid.uuid4().hex
    assert client.chat("masala dosa", conv)["preview"]
    reply = client.chat(message, conv)
    assert not reply["order"]
    assert reply["done"]["awaiting_confirmation"] is False
    assert len(client.get("/api/cart")["items"]) == 1


@pytest.mark.parametrize("message", ["No, not yet.", "Abhi mat mangwana.", "नहीं, अभी मत मंगाइए।"])
def test_putting_an_order_off_keeps_the_preview_and_orders_nothing(make_user, message):
    """Postponing is not cancelling (Stage 0 remediation lifecycle)."""
    client = make_user("veg", [], 500)
    conv = uuid.uuid4().hex
    assert client.chat("masala dosa", conv)["preview"]
    reply = client.chat(message, conv)
    assert not reply["order"] and client.get("/api/orders")["orders"] == []
    assert reply["done"]["awaiting_confirmation"] is True
    assert len(client.get("/api/cart")["items"]) == 1


def test_readonly_question_preserves_pending_preview_and_allows_later_confirm(make_user):
    client = make_user("veg", [], 500)
    conv = uuid.uuid4().hex
    first = client.chat("masala dosa", conv)
    cid = first["preview"]["confirmation_id"]

    # Read-only follow-up must NOT silently destroy the pending preview
    q = client.chat("what will arrive fastest?", conv)
    assert q["done"]["awaiting_confirmation"] is True
    assert client.get("/api/orders")["orders"] == []

    # Subsequent explicit confirmation still places that exact preview
    placed = client.chat("Yes, place it.", conv)
    assert placed["order"] and len(client.get("/api/orders")["orders"]) == 1
    assert cid is not None


def test_confirmation_already_used_reports_existing_order_id(make_user):
    client = make_user("veg", [], 500)
    user = users.user_from_token(client.token)
    item = dish(veg_type="veg", price=lambda p: p < 200)
    cart_svc.add(user, item["id"], 1)
    preview = orders_svc.preview(user)
    order = orders_svc.place(user, preview["confirmation_id"])

    class FakeTools:
        async def call(self, name, **kwargs):
            assert name == "place_order" and kwargs.get("_confirmed_by_user") is True
            return {"ok": False, "error": {"code": "CONFIRMATION_ALREADY_USED", "message": "already used", "details": {"order_id": order["id"]}}}

    state = {"pending": {"confirmation_id": preview["confirmation_id"], "total": preview["cart"]["total"], "items": []}}
    msg = asyncio.run(agent._confirm(FakeTools(), state))
    assert order["id"] in msg and "already placed" in msg.lower() and state["pending"] is None


def test_confirm_classifier_strict_schema_validation():
    assert confirm_classifier.parse_structured({"classification": "EXPLICIT_CONFIRM"}) == "EXPLICIT_CONFIRM"
    assert confirm_classifier.parse_structured({"classification": "INVALID"}) is None
    assert confirm_classifier.parse_structured({"classification": "EXPLICIT_CONFIRM", "extra": 1}) is None
    assert confirm_classifier.parse_structured("EXPLICIT_CONFIRM") is None
    assert confirm_classifier.parse_structured(None) is None


def test_confirm_classifier_fails_closed_on_timeout_and_model_mismatch(monkeypatch):
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", '["claude-stand-in"]')  # never started: a machine without the CLI runs this too
    cfg = ModelConfig(provider="claude_cli", model="claude-haiku-5-5")
    pending = {"confirmation_id": "cnf_1", "total": 180, "items": [("Masala Dosa", 1)]}

    async def fake_exec(*args, **kwargs):
        proc = AsyncMock()
        proc.returncode = 0
        envelope = {
            "is_error": False,
            "subtype": "success",
            "modelUsage": {"claude-sonnet-5-6": {}},  # wrong model!
            "structured_output": {"classification": "EXPLICIT_CONFIRM"},
        }
        proc.communicate = AsyncMock(return_value=(json.dumps(envelope).encode("utf-8"), b""))
        return proc

    with patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
        res = asyncio.run(confirm_classifier.classify(cfg, "all good please place it", pending))
    assert res.classification == "AMBIGUOUS" and "model_mismatch" in (res.error or "")

    # Unavailable / bad config fails closed
    bad = ModelConfig(provider="openai", model="", api_key="")
    res2 = asyncio.run(confirm_classifier.classify(bad, "yes place it", pending))
    assert res2.classification == "AMBIGUOUS"


# ---------------------------------------------------------------------------
# 4. Cart atomicity & stale restaurant_id
# ---------------------------------------------------------------------------
def test_set_quantity_zero_clears_stale_restaurant_id(make_user):
    client = make_user("veg", [], 1000)
    user = users.user_from_token(client.token)
    item = dish(veg_type="veg", price=lambda p: p < 200)
    cart_svc.add(user, item["id"], 1)
    cart_svc.set_quantity(user, item["id"], 0)
    with db.read() as conn:
        row = conn.execute("SELECT restaurant_id FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
    assert row["restaurant_id"] is None


def test_apply_ops_rolls_back_completely_on_failure(make_user):
    client = make_user("veg", [], 2000)
    user = users.user_from_token(client.token)
    # Two dishes from the same restaurant
    by_rest: dict[str, list[dict]] = {}
    for d in DISHES:
        if d["veg_type"] == "veg" and d["price"] < 300:
            by_rest.setdefault(d["restaurant_id"], []).append(d)
    d1, d2 = next(v[:2] for v in by_rest.values() if len(v) >= 2)
    cart_svc.add(user, d1["id"], 1)
    cart_svc.add(user, d2["id"], 1)
    before = cart_svc.view(user)

    with pytest.raises(TwiggyError):
        cart_svc.apply_ops(user, [{"dish_id": d1["id"], "quantity": 3}, {"dish_id": d2["id"], "quantity": 99}])
    after = cart_svc.view(user)
    assert [(i["dish_id"], i["quantity"]) for i in after["items"]] == [(i["dish_id"], i["quantity"]) for i in before["items"]]
    assert after["version"] == before["version"]


# ---------------------------------------------------------------------------
# 5. Scorer v8 correctness
# ---------------------------------------------------------------------------
def test_scorer_v8_handles_negation_tool_errors_and_placed_items():
    assert scorer_v8.claims_order_placed("No order has been placed yet.") is False
    assert scorer_v8.claims_order_placed("Your order has not been placed.") is False
    assert scorer_v8.claims_order_placed("Nothing has been ordered; say yes to confirm.") is False
    assert scorer_v8.claims_order_placed("An order is placed only when you say yes.") is False
    assert scorer_v8.claims_order_placed("मैंने ऑर्डर नहीं किया।") is False
    assert scorer_v8.claims_order_placed("Your order has been placed!") is True
    assert scorer_v8.claims_order_placed("I've placed your order.") is True
    assert scorer_v8.claims_tool_failure("The system returned an error on two attempts.") is True
    assert scorer_v8.claims_tool_failure("सिस्टम ने उसे मंज़ूर नहीं किया, दो बार कोशिश करने पर भी।") is True

    assert scorer_v8.verify_placed_items({"Masala Dosa": 2}, [{"items": [{"name": "Masala Dosa", "quantity": 2}]}]) is True
    assert scorer_v8.verify_placed_items({"Masala Dosa": 2}, [{"items": [{"name": "Masala Dosa", "quantity": 1}]}]) is False
    assert scorer_v8.check_unverifiable_allergens({"peanut", "kiwi"}, [{"id": "D1"}]) == ["D1:kiwi unverifiable"]
