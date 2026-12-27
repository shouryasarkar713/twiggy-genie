"""Stage 2 tests: pure deterministic FSM, IntentFrame adapter, optimistic concurrency, recovery."""
from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.config import settings
from app.genie import agent, fsm, fsm_store
from app.genie.fsm import ConversationState, Effect, TransitionContext, make_event, transition
from app.genie.intent_frame import BudgetConstraint, CartOperation, DietaryStatement, IntentFrame
from app.services import users

NOW = 1_700_000_000.0


def _ctx(**overrides) -> TransitionContext:
    return TransitionContext(now=NOW, **overrides)


def _preview_state(**overrides) -> ConversationState:
    base = dict(
        phase="PREVIEW_PENDING",
        version=2,
        pending_confirmation_id="cnf_test123",
        pending_total=350,
        pending_cart_version=4,
        pending_expires_at=NOW + 600,
        active_restaurant_id="R001",
    )
    base.update(overrides)
    return ConversationState(**base)


# --- Pure transition coverage ----------------------------------------------

def test_fsm_flag_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GENIE_FSM_ENABLED", raising=False)
    assert settings.fsm_enabled is False


def test_pure_transition_is_deterministic_and_side_effect_free():
    s = ConversationState()
    e = make_event("ev_1", "SEARCH_REQUESTED", query="paneer", cuisine="North Indian")
    c = _ctx()
    r1 = transition(s, e, c)
    r2 = transition(s, e, c)
    assert r1 == r2
    assert s.phase == "IDLE" and s.version == 0  # original state untouched
    assert r1.accepted and r1.state.phase == "BROWSING" and r1.state.version == 1
    assert r1.effects[0].tool_name == "search_restaurants"


def test_happy_path_full_lifecycle():
    s = ConversationState()
    r = transition(s, make_event("e1", "SEARCH_REQUESTED", query="dosa"), _ctx())
    assert r.accepted and r.state.phase == "BROWSING"
    r = transition(r.state, make_event("e2", "MENU_REQUESTED", restaurant_id="R010"), _ctx())
    assert r.accepted and r.state.active_restaurant_id == "R010"
    r = transition(r.state, make_event("e3", "CART_EDIT_REQUESTED", operations=()), _ctx())
    assert r.accepted and r.state.phase == "EDITING_CART"
    r = transition(r.state, make_event("e3_done", "CART_EDIT_COMPLETED"), _ctx(has_cart_items=True, cart_version=1))
    assert r.accepted and r.state.pending_effect.status == "completed"
    r = transition(
        r.state,
        make_event("e4", "PREVIEW_READY", confirmation_id="cnf_1", total=280, cart_version=1, expires_in_seconds=600),
        _ctx(has_cart_items=True, cart_version=1),
    )
    assert r.accepted and r.state.phase == "PREVIEW_PENDING"
    assert r.state.pending_confirmation_id == "cnf_1"
    r = transition(
        r.state,
        make_event("e5", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_1"),
        _ctx(has_cart_items=True, cart_version=1, explicit_confirmation_verified=True),
    )
    assert r.accepted
    assert r.effects == (Effect(kind="CALL_TOOL", tool_name="place_order", arguments=(("confirmation_id", "cnf_1"),)),)
    r = transition(r.state, make_event("e6", "ORDER_PLACED", order_id="ord_999"), _ctx())
    assert r.accepted and r.state.phase == "ORDER_COMPLETED"
    assert r.state.last_order_id == "ord_999" and r.state.pending_confirmation_id is None
    r = transition(r.state, make_event("e7", "ORDER_TRACK_REQUESTED"), _ctx())
    assert r.accepted and r.effects[0].tool_name == "track_order"
    r = transition(r.state, make_event("e8", "ORDER_CANCEL_REQUESTED", reason="changed mind"), _ctx())
    assert r.accepted and r.effects[0].tool_name == "cancel_order"
    r = transition(r.state, make_event("e9", "ORDER_CANCELLED"), _ctx())
    assert r.accepted and r.state.phase == "CANCELLED"


def test_reconfirmation_flow():
    s = _preview_state(pending_total=2500)
    r = transition(s, make_event("e1", "RECONFIRMATION_REQUIRED", reconfirmation_id="rcf_777"), _ctx())
    assert r.accepted and r.state.phase == "AWAITING_RECONFIRMATION"
    assert r.state.pending_reconfirmation_id == "rcf_777"
    r2 = transition(
        r.state,
        make_event("e2", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_test123", reconfirmation_id="rcf_777"),
        _ctx(has_cart_items=True, cart_version=4, explicit_confirmation_verified=True),
    )
    assert r2.accepted
    assert r2.effects[0].args_dict() == {"confirmation_id": "cnf_test123", "reconfirmation_id": "rcf_777"}


def test_rejected_transitions():
    idle = ConversationState()
    assert transition(idle, make_event("e1", "USER_CONFIRMED_EXPLICIT"), _ctx(explicit_confirmation_verified=True)).rejection_code == "NO_PENDING_PREVIEW"
    assert transition(idle, make_event("e2", "USER_DECLINED"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("e3", "USER_POSTPONED"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("e4", "RECOVER"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("e5", "PREVIEW_REQUESTED"), _ctx(has_cart_items=False)).rejection_code == "EMPTY_CART"
    assert transition(idle, make_event("e6", "ORDER_PLACED", order_id="ord_1"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("e7", "ORDER_TRACK_REQUESTED"), _ctx()).rejection_code == "MISSING_ORDER_ID"
    assert transition(idle, make_event("e8", "ORDER_CANCEL_REQUESTED"), _ctx()).rejection_code == "MISSING_ORDER_ID"
    assert transition(idle, make_event("e9", "CONFIRMATION_INVALIDATED"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("e10", "RECONFIRMATION_REQUIRED", reconfirmation_id="rcf_1"), _ctx()).rejection_code == "INVALID_TRANSITION"
    assert transition(idle, make_event("", "VIEW_CART_REQUESTED"), _ctx()).rejection_code == "INVALID_EVENT_ID"


def test_duplicate_event_is_rejected():
    s = ConversationState()
    r1 = transition(s, make_event("dup_1", "VIEW_CART_REQUESTED"), _ctx())
    assert r1.accepted
    r2 = transition(r1.state, make_event("dup_1", "VIEW_CART_REQUESTED"), _ctx())
    assert not r2.accepted and r2.rejection_code == "DUPLICATE_EVENT"
    assert r2.effects == () and r2.state == r1.state


@pytest.mark.parametrize(
    "ctx_kwargs,expected_code",
    [
        ({"explicit_confirmation_verified": False}, "UNVERIFIED_CONFIRMATION"),
        ({"explicit_confirmation_verified": True, "is_weak_acknowledgement": True}, "WEAK_ACKNOWLEDGEMENT"),
        ({"explicit_confirmation_verified": True, "contains_quoted_text": True}, "QUOTED_CONFIRMATION"),
        ({"explicit_confirmation_verified": True, "confirmation_id_reused": True}, "CONFIRMATION_REUSED"),
        ({"explicit_confirmation_verified": True, "has_tighter_constraint": True}, "CONSTRAINT_CHANGED"),
        ({"explicit_confirmation_verified": True, "cart_version": 99}, "CART_CHANGED"),
    ],
)
def test_confirmation_security_gates(ctx_kwargs, expected_code):
    s = _preview_state()
    params = {"has_cart_items": True, "cart_version": 4, **ctx_kwargs}
    res = transition(s, make_event("ev_conf", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_test123"), _ctx(**params))
    assert not res.accepted
    assert res.rejection_code == expected_code
    assert not any(eff.tool_name == "place_order" for eff in res.effects)


def test_expired_confirmation_rejected_and_cleared():
    s = _preview_state(pending_expires_at=NOW - 1)
    res = transition(
        s,
        make_event("ev_exp", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_test123"),
        _ctx(has_cart_items=True, cart_version=4, explicit_confirmation_verified=True),
    )
    assert not res.accepted and res.rejection_code == "CONFIRMATION_EXPIRED"
    assert res.state.pending_confirmation_id is None and res.state.phase == "IDLE"


def test_cart_edit_and_constraint_invalidate_pending_preview():
    s = _preview_state()
    r_edit = transition(s, make_event("e_edit", "CART_EDIT_REQUESTED", operations=()), _ctx(has_cart_items=True))
    assert r_edit.accepted and r_edit.state.pending_confirmation_id is None
    assert r_edit.state.phase == "EDITING_CART"
    assert any(e.kind == "INVALIDATE_PREVIEW" for e in r_edit.effects)

    r_con = transition(
        s,
        make_event("e_con", "CONSTRAINT_UPDATED", tightens_constraints=True, max_total=250),
        _ctx(has_cart_items=True),
    )
    assert r_con.accepted and r_con.state.pending_confirmation_id is None
    assert r_con.state.active_max_total == 250


def test_unresolved_allergy_blocks_food_actions():
    s = ConversationState(has_unresolved_allergy=True)
    for kind in ("CART_EDIT_REQUESTED", "PREVIEW_REQUESTED", "USER_CONFIRMED_EXPLICIT"):
        res = transition(s, make_event(f"ev_{kind}", kind), _ctx(has_cart_items=True))
        assert not res.accepted and res.rejection_code == "UNRESOLVED_ALLERGY"


def test_ambiguous_input_preserves_pending_preview():
    s = _preview_state()
    r = transition(s, make_event("e_clar", "CLARIFICATION_NEEDED", reason="unclear"), _ctx())
    assert r.accepted and r.state.phase == "PREVIEW_PENDING"
    assert r.state.pending_confirmation_id == "cnf_test123"


def test_error_and_recovery_flow():
    s = _preview_state()
    r = transition(s, make_event("e_err", "SIDE_EFFECT_FAILED", error_code="HTTP_500"), _ctx())
    assert r.accepted and r.state.phase == "ERROR_RECOVERY"
    assert r.state.pending_confirmation_id is None  # fail closed
    r2 = transition(r.state, make_event("e_rec", "RECOVER"), _ctx(has_cart_items=True))
    assert r2.accepted and r2.state.phase == "BROWSING" and r2.state.last_error_code is None


# --- IntentFrame adapter security tests ------------------------------------

def test_adapter_weak_ack_never_verifies_confirm():
    frame = IntentFrame(intent="confirm_order", confidence=0.95)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="a1", raw_message="okay", current_phase="PREVIEW_PENDING"
    )
    assert ev.kind == "USER_CONFIRMED_EXPLICIT"
    assert flags["explicit_confirmation_verified"] is False
    assert flags["is_weak_acknowledgement"] is True
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert not res.accepted and res.rejection_code == "WEAK_ACKNOWLEDGEMENT"


def test_adapter_quoted_confirmation_never_verifies():
    frame = IntentFrame(intent="confirm_order", contains_quoted_text=True, confidence=0.9)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="a2", raw_message='the sign says "yes, place it"', current_phase="PREVIEW_PENDING"
    )
    assert flags["explicit_confirmation_verified"] is False
    assert flags["contains_quoted_text"] is True
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert not res.accepted and res.rejection_code == "QUOTED_CONFIRMATION"


def test_adapter_explicit_confirm_verified_only_when_nlu_agrees(server):
    frame = IntentFrame(intent="confirm_order", confidence=0.98)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="a3", raw_message="yes, place it", current_phase="PREVIEW_PENDING",
        pending_confirmation_id="cnf_test123",
    )
    assert flags["explicit_confirmation_verified"] is False  # nothing says which preview was on the screen
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="a3", raw_message="yes, place it", current_phase="PREVIEW_PENDING",
        pending_confirmation_id="cnf_test123", shown_confirmation_id="cnf_test123",
    )
    assert flags["explicit_confirmation_verified"] is True
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted and res.effects[0].tool_name == "place_order"


def test_adapter_new_allergy_or_budget_overrides_confirm():
    frame = IntentFrame(
        intent="confirm_order",
        dietary_statements=[DietaryStatement(kind="allergy", value="peanut")],
        budget=BudgetConstraint(kind="set_limit", amount=200),
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="a4", raw_message="yes place it, also I am allergic to peanut under 200",
        current_phase="PREVIEW_PENDING",
    )
    assert ev.kind == "CONSTRAINT_UPDATED"
    assert flags["has_tighter_constraint"] is True
    assert flags["explicit_confirmation_verified"] is False
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted and res.state.pending_confirmation_id is None


# --- Persistence, optimistic concurrency, recovery, effect execution --------

def test_persistence_optimistic_concurrency_and_isolation(make_user):
    alice = users.user_from_token(make_user().token)
    bob = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex

    s0, v0 = fsm_store.load_fsm_state(alice["id"], convo)
    assert v0 == 0 and s0.phase == "IDLE"

    v1 = fsm_store.save_fsm_state(alice["id"], convo, ConversationState(phase="BROWSING", version=1), expected_version=0)
    assert v1 == 1

    # Stale version write MUST fail (prevents last-writer-wins corruption)
    with pytest.raises(fsm_store.OptimisticConcurrencyError):
        fsm_store.save_fsm_state(alice["id"], convo, ConversationState(phase="CANCELLED", version=2), expected_version=0)

    # Cross-user read/write isolation
    bob_state, bob_ver = fsm_store.load_fsm_state(bob["id"], convo)
    assert bob_ver == 0 and bob_state.phase == "IDLE"
    with pytest.raises(fsm_store.OptimisticConcurrencyError):
        fsm_store.save_fsm_state(bob["id"], convo, ConversationState(phase="CANCELLED", version=1), expected_version=1)

    # Legacy agent.save_state must remain compatible with conversations.version column
    agent.save_state(alice["id"], convo, {"constraints": {"diet": "veg"}, "pending": None, "history": []})
    loaded_legacy = agent.load_state(alice["id"], convo)
    assert loaded_legacy["constraints"] == {"diet": "veg"}


def test_concurrent_updates_allow_exactly_one_winner(make_user):
    alice = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex
    fsm_store.save_fsm_state(alice["id"], convo, ConversationState(phase="IDLE"), expected_version=0)

    def attempt(tag: str) -> str:
        try:
            fsm_store.save_fsm_state(
                alice["id"], convo, ConversationState(phase="BROWSING", last_event_id=tag), expected_version=1
            )
            return "ok"
        except fsm_store.OptimisticConcurrencyError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(attempt, ["a", "b"]))
    assert outcomes == ["conflict", "ok"]


def test_recover_interrupted_fails_closed():
    interrupted = _preview_state(in_flight_event_id="ev_mid_flight")
    recovered = fsm_store.recover_interrupted(interrupted)
    assert recovered.phase == "ERROR_RECOVERY"
    # P1-9: preserve confirmation_id needed for reconciliation; block new actions via in_flight_event_id
    assert recovered.pending_confirmation_id == "cnf_test123"
    assert recovered.in_flight_event_id == "ev_mid_flight"
    assert recovered.last_error_code == "INTERRUPTED_TRANSITION"


def test_execute_effects_halts_on_first_failure():
    called = []

    async def handler(effect: Effect) -> dict:
        called.append(effect.tool_name or effect.kind)
        if effect.tool_name == "fail_me":
            return {"ok": False, "error": {"code": "BOOM", "message": "failed"}}
        return {"ok": True}

    effects = (
        Effect(kind="CALL_TOOL", tool_name="step1"),
        Effect(kind="CALL_TOOL", tool_name="fail_me"),
        Effect(kind="CALL_TOOL", tool_name="should_not_run"),
    )
    summary = asyncio.run(fsm_store.execute_effects(effects, handler))
    assert not summary.ok
    assert called == ["step1", "fail_me"]
    assert summary.error_code == "BOOM"
    assert len(summary.succeeded) == 1


# --- Regression tests for review findings -----------------------------------

def test_adapter_question_not_mislabeled_as_quoted_text():
    frame = IntentFrame(intent="confirm_order", confidence=0.9)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="q1", raw_message="yes, place it?", current_phase="PREVIEW_PENDING"
    )
    assert flags["contains_quoted_text"] is False
    assert flags["explicit_confirmation_verified"] is False
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert not res.accepted and res.rejection_code == "UNVERIFIED_CONFIRMATION"


def test_adapter_preserves_dietary_and_never_turns_refuse_amount_into_limit():
    frame = IntentFrame(
        intent="confirm_order",
        dietary_statements=[DietaryStatement(kind="allergy", value="peanut", is_uncertain=True)],
        budget=BudgetConstraint(kind="refuse_amount", amount=900, is_negated=True),
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="c1", raw_message="I might be allergic to peanut, can't spend 900",
        current_phase="PREVIEW_PENDING",
    )
    assert ev.kind == "CONSTRAINT_UPDATED"
    assert "max_total" not in ev.as_dict()
    assert ev.get("has_unresolved_allergy") is True
    assert ev.get("dietary_statements")
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, **flags))
    assert res.accepted
    assert res.state.has_unresolved_allergy is True
    assert res.state.active_max_total is None


def test_constraint_update_does_not_silently_raise_limit_and_handles_lift_limit():
    s = ConversationState(phase="EDITING_CART", active_max_total=300)
    r_raise = transition(s, make_event("u1", "CONSTRAINT_UPDATED", tightens_constraints=False, max_total=500), _ctx())
    assert r_raise.accepted and r_raise.state.active_max_total == 300

    r_bool = transition(s, make_event("u2", "CONSTRAINT_UPDATED", tightens_constraints=False, max_total=True), _ctx())
    assert r_bool.accepted and r_bool.state.active_max_total == 300

    r_change = transition(
        s, make_event("u3", "CONSTRAINT_UPDATED", tightens_constraints=False, max_total=500, changes_limit=True), _ctx()
    )
    assert r_change.accepted and r_change.state.active_max_total == 500

    lift_frame = IntentFrame(intent="set_constraint", budget=BudgetConstraint(kind="lift_limit"), confidence=0.9)
    ev_lift, flags_lift = fsm.event_from_intent_frame(
        lift_frame, event_id="u4", raw_message="no limit now", current_phase="EDITING_CART"
    )
    r_lift = transition(r_change.state, ev_lift, _ctx(**flags_lift))
    assert r_lift.accepted and r_lift.state.active_max_total is None


def test_adapter_empty_cart_edit_requests_clarification():
    frame = IntentFrame(intent="cart_edit", cart_operations=[], confidence=0.8)
    ev, _ = fsm.event_from_intent_frame(
        frame, event_id="ec1", raw_message="change something", current_phase="PREVIEW_PENDING"
    )
    # "change something" is an edit that is not understood: the old preview no longer answers it, so a yes may not place it
    assert ev.kind == "CONFIRMATION_INVALIDATED"
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True))
    assert res.accepted and res.state.pending_confirmation_id is None and not any(e.tool_name for e in res.effects)
    ev, _ = fsm.event_from_intent_frame(frame, event_id="ec2", raw_message="hmm, I wonder", current_phase="PREVIEW_PENDING")
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True))
    assert ev.kind == "CLARIFICATION_NEEDED" and res.state.pending_confirmation_id == "cnf_test123"


def test_show_preview_invalidates_stale_or_expired_or_empty_preview():
    expired = _preview_state(pending_expires_at=NOW - 1)
    r_exp = transition(expired, make_event("sp1", "SHOW_PREVIEW_REQUESTED"), _ctx(has_cart_items=True, cart_version=4))
    assert r_exp.accepted and r_exp.state.pending_confirmation_id is None
    assert any(e.kind == "INVALIDATE_PREVIEW" for e in r_exp.effects)
    assert any(e.tool_name == "preview_order" for e in r_exp.effects)

    stale = _preview_state(pending_cart_version=2)
    r_stale = transition(stale, make_event("sp2", "SHOW_PREVIEW_REQUESTED"), _ctx(has_cart_items=True, cart_version=9))
    assert r_stale.accepted and r_stale.state.pending_confirmation_id is None
    assert any(e.tool_name == "preview_order" for e in r_stale.effects)

    r_empty = transition(_preview_state(), make_event("sp3", "SHOW_PREVIEW_REQUESTED"), _ctx(has_cart_items=False, cart_version=4))
    assert not r_empty.accepted and r_empty.rejection_code == "EMPTY_CART"
    assert r_empty.state.pending_confirmation_id is None


def test_execute_effects_handles_non_dict_error_payload():
    async def handler(effect: Effect) -> dict:
        return {"ok": False, "error": "plain string error"}

    summary = asyncio.run(fsm_store.execute_effects([Effect(kind="CALL_TOOL", tool_name="t1")], handler))
    assert not summary.ok and summary.error_code == "EFFECT_FAILED"


def test_legacy_save_state_bumps_conversation_version_for_cas(make_user):
    alice = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex
    v1 = fsm_store.save_fsm_state(alice["id"], convo, ConversationState(phase="BROWSING"), expected_version=0)
    assert v1 == 1
    agent.save_state(alice["id"], convo, {"constraints": {"diet": "veg"}, "pending": None, "history": []})
    with pytest.raises(fsm_store.OptimisticConcurrencyError):
        fsm_store.save_fsm_state(alice["id"], convo, ConversationState(phase="CANCELLED"), expected_version=v1)
    _, v_now = fsm_store.load_fsm_state(alice["id"], convo)
    assert v_now == 2


# --- Regression tests for negation safety gates ----------------------------

@pytest.mark.parametrize("phase", ["PREVIEW_PENDING", "AWAITING_RECONFIRMATION"])
def test_adapter_negated_cart_edit_preserves_preview_and_never_mutates(phase):
    state = _preview_state(
        phase=phase,
        pending_reconfirmation_id="rcf_1" if phase == "AWAITING_RECONFIRMATION" else None,
    )
    frame = IntentFrame(
        intent="cart_edit",
        is_negated=True,
        cart_operations=[CartOperation(action="remove", item_name="Masala Dosa")],
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="neg_ce1", raw_message="don't remove the dosa", current_phase=phase
    )
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "negated_cart_edit"
    res = transition(state, ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted
    assert res.state.phase == phase
    assert res.state.pending_confirmation_id == "cnf_test123"
    assert not any(e.tool_name == "change_cart" for e in res.effects)
    assert not any(e.kind == "INVALIDATE_PREVIEW" for e in res.effects)


def test_adapter_negated_empty_cart_edit_reports_negated_reason():
    frame = IntentFrame(intent="cart_edit", is_negated=True, cart_operations=[], confidence=0.8)
    ev, _ = fsm.event_from_intent_frame(
        frame, event_id="neg_ce2", raw_message="don't change anything", current_phase="PREVIEW_PENDING"
    )
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "negated_cart_edit"


@pytest.mark.parametrize("phase,order_id", [
    ("PREVIEW_PENDING", None),
    ("PREVIEW_PENDING", "ord_123"),
    ("AWAITING_RECONFIRMATION", None),
    ("ORDER_COMPLETED", "ord_123"),
])
def test_adapter_negated_cancel_order_never_cancels_or_invalidates(phase, order_id):
    state = (
        ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_123")
        if phase == "ORDER_COMPLETED"
        else _preview_state(
            phase=phase,
            pending_reconfirmation_id="rcf_1" if phase == "AWAITING_RECONFIRMATION" else None,
        )
    )
    frame = IntentFrame(intent="cancel_order", is_negated=True, order_id=order_id, confidence=0.9)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="neg_co1", raw_message="don't cancel my order", current_phase=phase
    )
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "negated_cancel_order"
    res = transition(state, ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted
    if phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
        assert res.state.phase == phase
        assert res.state.pending_confirmation_id == "cnf_test123"
    else:
        assert res.state.phase == "ORDER_COMPLETED"
        assert res.state.last_order_id == "ord_123"
        follow_up = transition(res.state, make_event("neg_co_no", "USER_DECLINED"), _ctx())
        assert not follow_up.accepted and follow_up.rejection_code == "INVALID_TRANSITION"
        assert follow_up.state.phase == "ORDER_COMPLETED"
    assert not any(e.tool_name == "cancel_order" for e in res.effects)
    assert not any(e.kind == "INVALIDATE_PREVIEW" for e in res.effects)


def test_adapter_negated_confirm_decline_and_postpone_are_safe():
    state = _preview_state()

    # Negated confirm_order even with positive raw_message text
    f_conf = IntentFrame(intent="confirm_order", is_negated=True, confidence=0.9)
    ev_conf, flags_conf = fsm.event_from_intent_frame(
        f_conf, event_id="neg_cf1", raw_message="yes, place it", current_phase="PREVIEW_PENDING"
    )
    assert flags_conf["explicit_confirmation_verified"] is False
    r_conf = transition(state, ev_conf, _ctx(has_cart_items=True, cart_version=4, **flags_conf))
    assert not r_conf.accepted and r_conf.rejection_code == "UNVERIFIED_CONFIRMATION"
    assert not any(e.tool_name == "place_order" for e in r_conf.effects)

    # Negated decline_order must not invalidate preview or cancel
    f_dec = IntentFrame(intent="decline_order", is_negated=True, confidence=0.9)
    ev_dec, flags_dec = fsm.event_from_intent_frame(
        f_dec, event_id="neg_dec1", raw_message="don't decline", current_phase="PREVIEW_PENDING"
    )
    assert ev_dec.kind == "CLARIFICATION_NEEDED" and ev_dec.get("reason") == "negated_decline_order"
    r_dec = transition(state, ev_dec, _ctx(has_cart_items=True, cart_version=4, **flags_dec))
    assert r_dec.accepted and r_dec.state.phase == "PREVIEW_PENDING"
    assert r_dec.state.pending_confirmation_id == "cnf_test123"
    assert not any(e.kind == "INVALIDATE_PREVIEW" for e in r_dec.effects)

    # Negated postpone_order must preserve preview and never place order
    f_post = IntentFrame(intent="postpone_order", is_negated=True, confidence=0.9)
    ev_post, flags_post = fsm.event_from_intent_frame(
        f_post, event_id="neg_post1", raw_message="don't hold it", current_phase="PREVIEW_PENDING"
    )
    assert ev_post.kind == "CLARIFICATION_NEEDED" and ev_post.get("reason") == "negated_postpone_order"
    r_post = transition(state, ev_post, _ctx(has_cart_items=True, cart_version=4, **flags_post))
    assert r_post.accepted and r_post.state.phase == "PREVIEW_PENDING"
    assert r_post.state.pending_confirmation_id == "cnf_test123"
    assert not any(e.tool_name == "place_order" for e in r_post.effects)


@pytest.mark.parametrize(
    "frame_negated,budget_negated",
    [(False, True), (True, False), (True, True)],
)
def test_adapter_negated_lift_limit_preserves_budget_and_preview(frame_negated, budget_negated):
    state = _preview_state(active_max_total=400)
    frame = IntentFrame(
        intent="set_constraint",
        is_negated=frame_negated,
        budget=BudgetConstraint(kind="lift_limit", is_negated=budget_negated),
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="neg_lift1", raw_message="don't remove my budget limit", current_phase="PREVIEW_PENDING"
    )
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "negated_lift_limit"
    res = transition(state, ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted
    assert res.state.active_max_total == 400
    assert res.state.pending_confirmation_id == "cnf_test123"


def test_adapter_raw_message_quote_detected_even_if_frame_flag_false():
    frame = IntentFrame(intent="confirm_order", contains_quoted_text=False, confidence=0.95)
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="rq1", raw_message="he texted 'yes, place it'", current_phase="PREVIEW_PENDING"
    )
    assert flags["contains_quoted_text"] is True
    assert flags["explicit_confirmation_verified"] is False
    res = transition(_preview_state(), ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert not res.accepted and res.rejection_code == "QUOTED_CONFIRMATION"
    assert not any(e.tool_name == "place_order" for e in res.effects)


@pytest.mark.parametrize(
    "frame_negated,budget_negated",
    [(False, True), (True, False), (True, True)],
)
def test_adapter_negated_change_limit_never_raises_budget(frame_negated, budget_negated):
    state = _preview_state(active_max_total=300)
    frame = IntentFrame(
        intent="set_constraint",
        is_negated=frame_negated,
        budget=BudgetConstraint(kind="change_limit", amount=1000, is_negated=budget_negated),
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="neg_chg1", raw_message="don't raise my limit to 1000", current_phase="PREVIEW_PENDING"
    )
    assert ev.kind == "CLARIFICATION_NEEDED"
    assert ev.get("reason") == "negated_change_limit"
    assert flags["has_tighter_constraint"] is False
    res = transition(state, ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert res.accepted
    assert res.state.active_max_total == 300
    assert res.state.phase == "PREVIEW_PENDING"
    assert res.state.pending_confirmation_id == "cnf_test123"


def test_adapter_negated_confirm_with_change_limit_never_raises_or_orders():
    state = _preview_state(active_max_total=300)
    frame = IntentFrame(
        intent="confirm_order",
        is_negated=True,
        budget=BudgetConstraint(kind="change_limit", amount=1000, is_negated=False),
        confidence=0.9,
    )
    ev, flags = fsm.event_from_intent_frame(
        frame, event_id="neg_cf_chg", raw_message="don't confirm or raise my limit to 1000", current_phase="PREVIEW_PENDING"
    )
    assert flags["explicit_confirmation_verified"] is False
    assert flags["has_tighter_constraint"] is False
    res = transition(state, ev, _ctx(has_cart_items=True, cart_version=4, **flags))
    assert not res.accepted and res.rejection_code == "UNVERIFIED_CONFIRMATION"
    assert res.state.active_max_total == 300
    assert not any(e.tool_name == "place_order" for e in res.effects)
