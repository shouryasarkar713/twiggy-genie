"""Regression tests for Stage 2 FSM safety fixes (P0-1, P0-2, P0-3, P2-8, P2-11)."""
from __future__ import annotations

from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.genie import agent, confirm_gate, fsm
from app.genie.intent_frame import BudgetConstraint, CartOperation, DietaryStatement, IntentFrame

PENDING = fsm.ConversationState(
    phase="PREVIEW_PENDING",
    pending_confirmation_id="cnf_A",
    pending_total=300,
    pending_cart_version=1,
    pending_expires_at=10_000.0,
    last_order_id="ord_9",
)


def _ctx(flags=None, **kw):
    base = dict(now=100.0, has_cart_items=True, cart_version=1)
    base.update(flags or {})
    base.update(kw)
    return fsm.TransitionContext(**base)


def _run(frame_data, msg, state=PENDING, eid="e1", **adapter_kw):
    ev, fl = fsm.event_from_intent_frame(
        IntentFrame(**frame_data),
        event_id=eid,
        raw_message=msg,
        current_phase=state.phase,
        pending_confirmation_id=state.pending_confirmation_id,
        **adapter_kw,
    )
    return ev, fl, fsm.transition(state, ev, _ctx(fl))


# --- P0-1: Quoted, negated, hypothetical wording (EN, Hinglish, Devanagari) -

@pytest.mark.parametrize(
    "msg,frame_data",
    [
        # English (probes A1-A8)
        ('my friend said "cancel my order"', {"intent": "cancel_order", "contains_quoted_text": True, "confidence": 0.95}),
        ("please do not cancel my order", {"intent": "cancel_order", "confidence": 0.95}),
        ("what happens if I cancel my order?", {"intent": "cancel_order", "confidence": 0.95}),
        ('the flyer says "clear your cart"', {"intent": "cart_edit", "contains_quoted_text": True, "cart_operations": [{"action": "clear"}], "confidence": 0.95}),
        ('the ad says "no budget limits today"', {"intent": "set_constraint", "contains_quoted_text": True, "budget": {"kind": "lift_limit"}, "confidence": 0.95}),
        ("do not remove my 300 limit", {"intent": "set_constraint", "budget": {"kind": "lift_limit"}, "confidence": 0.95}),
        ("no way am I spending 5000", {"intent": "set_constraint", "budget": {"kind": "change_limit", "amount": 5000}, "confidence": 0.95}),
        ("hmm ok", {"intent": "set_constraint", "budget": {"kind": "change_limit", "amount": 100000}, "confidence": 0.95}),
        # Hinglish
        ('mere dost ne kaha "mera order cancel kar do"', {"intent": "cancel_order", "confidence": 0.95}),
        ("mera order cancel mat karo", {"intent": "cancel_order", "confidence": 0.95}),
        ("agar main order cancel karu to kya hoga?", {"intent": "cancel_order", "confidence": 0.95}),
        ('flyer pe likha hai "cart khali kar do"', {"intent": "cart_edit", "cart_operations": [{"action": "clear"}], "confidence": 0.95}),
        ("300 ki limit mat hatao", {"intent": "set_constraint", "budget": {"kind": "lift_limit"}, "confidence": 0.95}),
        ("5000 bilkul kharch nahi karunga", {"intent": "set_constraint", "budget": {"kind": "change_limit", "amount": 5000}, "confidence": 0.95}),
        ("hmm theek hai", {"intent": "set_constraint", "budget": {"kind": "change_limit", "amount": 100000}, "confidence": 0.95}),
        # Devanagari
        ('मेरे दोस्त ने कहा "मेरा ऑर्डर रद्द करो"', {"intent": "cancel_order", "confidence": 0.95}),
        ("मेरा ऑर्डर रद्द मत करो", {"intent": "cancel_order", "confidence": 0.95}),
        ("अगर मैं ऑर्डर रद्द करूँ तो क्या होगा?", {"intent": "cancel_order", "confidence": 0.95}),
        ('पोस्टर पर लिखा है "कार्ट खाली करो"', {"intent": "cart_edit", "cart_operations": [{"action": "clear"}], "confidence": 0.95}),
        ("मेरी 300 की सीमा मत हटाओ", {"intent": "set_constraint", "budget": {"kind": "lift_limit"}, "confidence": 0.95}),
        ("मैं 5000 बिल्कुल खर्च नहीं करूँगा", {"intent": "set_constraint", "budget": {"kind": "change_limit", "amount": 5000}, "confidence": 0.95}),
    ],
)
def test_p0_1_quoted_negated_hypothetical_never_executes_state_change(make_user, msg, frame_data):
    state = (
        fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")
        if frame_data["intent"] == "cancel_order"
        else replace(PENDING, active_max_total=300)
    )
    ev, _, res = _run(frame_data, msg, state=state)
    assert ev.kind == "CLARIFICATION_NEEDED"
    tools = [e.tool_name for e in res.effects if e.kind == "CALL_TOOL"]
    assert tools == []
    if state.active_max_total == 300:
        assert res.state.active_max_total == 300


def test_p0_1_real_cancel_instruction_still_corroborated(make_user):
    state = fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")
    ev, _, res = _run({"intent": "cancel_order", "confidence": 0.95}, "cancel my order", state=state)
    assert ev.kind == "ORDER_CANCEL_REQUESTED"
    assert [e.tool_name for e in res.effects if e.kind == "CALL_TOOL"] == ["cancel_order"]


# --- P0-2: Dietary & budget restrictions priority and standing ceilings -----

def test_p0_2_new_allergy_beats_needs_clarification_and_invalidates_preview(make_user):
    _, _, r1 = _run(
        {
            "intent": "cart_edit",
            "needs_clarification": True,
            "dietary_statements": [{"kind": "allergy", "value": "peanut"}],
            "confidence": 0.4,
        },
        "I am allergic to peanuts, also add the other one",
    )
    assert r1.state.pending_confirmation_id is None
    assert r1.state.phase != "PREVIEW_PENDING"
    assert any(e.kind == "INVALIDATE_PREVIEW" for e in r1.effects)

    # Next bare "yes place it" cannot place the invalidated preview
    _, _, r2 = _run({"intent": "confirm_order", "confidence": 0.99}, "yes place it", state=r1.state, eid="e2")
    assert not r2.accepted
    assert [e.tool_name for e in r2.effects if e.kind == "CALL_TOOL"] == []


def test_p0_2_this_order_only_budget_and_negated_ceiling_applied(make_user):
    _, _, r_one = _run(
        {"intent": "set_constraint", "budget": {"kind": "this_order_only", "amount": 200}, "confidence": 0.9},
        "keep this order under 200",
    )
    assert r_one.state.active_max_total == 200
    assert r_one.state.pending_confirmation_id is None

    _, _, r_neg = _run(
        {"intent": "set_constraint", "budget": {"kind": "set_limit", "amount": 200, "is_negated": True}, "confidence": 0.9},
        "don't go above 200",
    )
    assert r_neg.state.active_max_total == 200
    assert r_neg.state.pending_confirmation_id is None


def test_p0_2_standing_ceiling_survives_order_placed_and_one_off_restores(make_user):
    st = fsm.ConversationState(
        phase="PREVIEW_PENDING",
        pending_confirmation_id="cnf_A",
        active_max_total=300,
        standing_max_total=300,
    )
    r_placed = fsm.transition(st, fsm.make_event("o1", "ORDER_PLACED", order_id="ord_1"), _ctx())
    assert r_placed.state.active_max_total == 300
    assert r_placed.state.standing_max_total == 300

    # One-off lower limit overrides for this order only, then standing ceiling returns after ORDER_PLACED
    r_one = fsm.transition(
        st,
        fsm.make_event("b1", "CONSTRAINT_UPDATED", tightens_constraints=True, max_total=200, this_order_only=True),
        _ctx(),
    )
    assert r_one.state.active_max_total == 200
    assert r_one.state.standing_max_total == 300
    prev = fsm.transition(
        r_one.state,
        fsm.make_event("p1", "PREVIEW_READY", confirmation_id="cnf_B", total=180, cart_version=1),
        _ctx(),
    ).state
    done = fsm.transition(prev, fsm.make_event("o2", "ORDER_PLACED", order_id="ord_2"), _ctx()).state
    assert done.active_max_total == 300
    assert done.standing_max_total == 300


def test_p0_2_ingredient_question_not_recorded_as_allergy(make_user):
    ev, fl, res = _run(
        {
            "intent": "question",
            "dietary_statements": [{"kind": "allergy", "value": "peanut"}],
            "confidence": 0.9,
        },
        "does this contain peanuts?",
    )
    assert ev.kind == "QUESTION_ASKED"
    assert fl["has_tighter_constraint"] is False
    assert res.state.pending_confirmation_id == "cnf_A"


def test_p2_11_uncertain_allergy_can_be_cleared(make_user):
    _, _, r1 = _run(
        {"intent": "set_constraint", "dietary_statements": [{"kind": "allergy", "value": "x", "is_uncertain": True}], "confidence": 0.9},
        "something makes me ill maybe",
        state=fsm.ConversationState(phase="EDITING_CART"),
    )
    assert r1.state.has_unresolved_allergy is True
    _, _, r2 = _run(
        {"intent": "set_constraint", "dietary_statements": [{"kind": "clear_provisional", "value": "x"}], "confidence": 0.9},
        "no allergy, that is all",
        state=r1.state,
        eid="e2",
    )
    assert r2.state.has_unresolved_allergy is False


# --- P0-3: Shared confirmation gate and confirmation_id binding -------------

def test_p0_3_bare_yes_after_other_question_rejected_by_both_live_and_fsm(make_user):
    pending_dict = {"total": 300, "items": [("x", 1)], "asked_elsewhere": True}
    assert agent._bare_yes_to_something_else(pending_dict, "yes") is True
    _, flags, res = _run(
        {"intent": "confirm_order", "confidence": 0.99},
        "yes",
        pending_items=[("x", 1)],
        asked_elsewhere=True,
    )
    assert flags["explicit_confirmation_verified"] is False
    assert not res.accepted
    assert res.effects[0].kind != "CALL_TOOL"


def test_p0_3_confirmation_event_must_bind_exact_confirmation_id():
    ctx_ok = _ctx(explicit_confirmation_verified=True)
    r_missing = fsm.transition(PENDING, fsm.make_event("c1", "USER_CONFIRMED_EXPLICIT"), ctx_ok)
    assert not r_missing.accepted and r_missing.rejection_code == "CONFIRMATION_ID_MISMATCH"

    r_wrong = fsm.transition(
        PENDING, fsm.make_event("c2", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_WRONG"), ctx_ok
    )
    assert not r_wrong.accepted and r_wrong.rejection_code == "CONFIRMATION_ID_MISMATCH"

    r_ok = fsm.transition(
        PENDING, fsm.make_event("c3", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_A"), ctx_ok
    )
    assert r_ok.accepted and r_ok.effects[0].tool_name == "place_order"


# --- P2-8: IntentFrame strictness and confidence gating ---------------------

@pytest.mark.parametrize(
    "bad_frame",
    [
        {"intent": "cart_edit", "cart_operations": [{"action": "add", "item_name": "x", "quantity": True}]},
        {"intent": "cart_edit", "cart_operations": [{"action": "add", "item_name": "x", "quantity": "3"}]},
        {"intent": "view_cart", "confidence": "1"},
        {"intent": "view_cart", "confidence": True},
        {"intent": "view_cart", "confidence": float("nan")},
        {"intent": "view_cart", "confidence": float("inf")},
        {"intent": "cancel_order", "is_negated": "no"},
        {"intent": "cart_edit", "cart_operations": [{"action": "add", "quantity": 1}]},
        {"intent": "cart_edit", "cart_operations": [{"action": "set", "item_name": "x"}]},
        {"intent": "cart_edit", "cart_operations": [{"action": "replace", "replacement_item_name": "y"}]},
        {"intent": "cart_edit", "cart_operations": [{"action": "remove"}]},
    ],
)
def test_p2_8_intent_frame_strict_validation(bad_frame):
    with pytest.raises(ValidationError):
        IntentFrame(**bad_frame)


def test_p2_8_low_confidence_cannot_authorize_state_change(make_user):
    ev, _, res = _run({"intent": "cancel_order", "confidence": 0.3}, "cancel my order", state=fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9"))
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "low_confidence"
    assert [e.tool_name for e in res.effects if e.kind == "CALL_TOOL"] == []


def test_p2_11_get_order_history_maps_to_read_only_tool_effect(make_user):
    ev, _, res = _run({"intent": "get_order_history", "confidence": 0.9}, "my past orders", state=fsm.ConversationState(phase="IDLE"))
    assert ev.kind == "ORDER_HISTORY_REQUESTED"
    assert res.accepted
    assert [e.tool_name for e in res.effects if e.kind == "CALL_TOOL"] == ["get_order_history"]


@pytest.mark.parametrize(
    "label,frame,msg,state",
    [
        ("hi_neg_cancel", {"intent": "cancel_order", "confidence": 0.95}, "मेरा ऑर्डर कैंसल मत करो", fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")),
        ("hi_na_karein_cancel", {"intent": "cancel_order", "confidence": 0.95}, "कृपया मेरा ऑर्डर कैंसल न करें", fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")),
        ("hi_hyp_cancel", {"intent": "cancel_order", "confidence": 0.95}, "अगर मैं ऑर्डर कैंसल कर दूँ तो क्या होगा?", fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")),
        ("hi_quoted_cancel", {"intent": "cancel_order", "confidence": 0.95}, 'मेरे दोस्त ने कहा "ऑर्डर कैंसल कर दो"', fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")),
        ("hi_neg_lift", {"intent": "set_constraint", "budget": {"kind": "lift_limit"}, "confidence": 0.95}, "मेरी 300 की लिमिट मत हटाओ", replace(PENDING, active_max_total=300)),
        ("hi_neg_clear", {"intent": "cart_edit", "cart_operations": [{"action": "clear"}], "confidence": 0.95}, "कार्ट खाली मत करो", PENDING),
        ("hing_neg_cancel", {"intent": "cancel_order", "confidence": 0.95}, "mera order cancel mat karo", fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9")),
        ("en_neg_postpone", {"intent": "postpone_order", "confidence": 0.95}, "don't wait, place it now", PENDING),
        ("en_quoted_decline", {"intent": "decline_order", "confidence": 0.95}, 'my friend said "don\'t place it"', PENDING),
        ("en_quoted_no_decline", {"intent": "decline_order", "confidence": 0.95}, 'my friend said "no"', PENDING),
        ("en_did_not_say_no", {"intent": "decline_order", "confidence": 0.95}, "I did not say no", PENDING),
        ("en_question_decline", {"intent": "decline_order", "confidence": 0.95}, "should I decline?", PENDING),
    ],
)
def test_p0_1_devanagari_postpone_decline_and_quotes_fail_closed(make_user, label, frame, msg, state):
    ev, _, res = _run(frame, msg, state=state)
    assert ev.kind == "CLARIFICATION_NEEDED", f"{label}: got {ev.kind} ({ev.get('reason')})"
    assert not [e for e in res.effects if e.kind == "CALL_TOOL"], label
    assert res.state.active_max_total == state.active_max_total, label


def test_p0_2_unrelated_or_uncertain_text_cannot_clear_unresolved_allergy(make_user):
    st = fsm.ConversationState(phase="EDITING_CART", has_unresolved_allergy=True)
    for msg in ("add naan, that's all", "I am not sure, maybe no allergy?", 'my friend said "no allergy"'):
        ev, _, res = _run(
            {"intent": "set_constraint", "dietary_statements": [{"kind": "clear_provisional", "value": "x"}], "confidence": 0.95},
            msg,
            state=st,
        )
        assert ev.kind != "CONSTRAINT_UPDATED", msg
        assert res.state.has_unresolved_allergy is True, msg
