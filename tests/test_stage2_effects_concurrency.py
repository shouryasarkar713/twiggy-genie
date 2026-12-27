"""Tests for durable FSM effect lifecycle, executor semantics, and cross-writer CAS (P1-8, P1-9, P1-10)."""
from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from app.genie import agent, fsm, fsm_store
from app.services import cart as cart_svc, orders as order_svc, users
from helpers import dish

PENDING = fsm.ConversationState(
    phase="PREVIEW_PENDING",
    pending_confirmation_id="cnf_A",
    pending_total=300,
    pending_cart_version=1,
    pending_expires_at=10_000.0,
    last_order_id="ord_9",
)


def _ctx(**kw):
    base = dict(now=100.0, has_cart_items=True, cart_version=1, explicit_confirmation_verified=True)
    base.update(kw)
    return fsm.TransitionContext(**base)


# --- P1-8: Consistent state writers and ownership failures ------------------

def test_p1_8_legacy_writer_cannot_overwrite_fsm_state(make_user):
    alice = users.user_from_token(make_user().token)
    bob = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex

    agent.save_state(alice["id"], convo, {"pending": {"confirmation_id": "cnf_legacy"}, "history": []})
    snap, snap_ver = agent.load_state_with_version(alice["id"], convo)
    _, v_fsm = fsm_store.load_fsm_state(alice["id"], convo)
    v2 = fsm_store.save_fsm_state(
        alice["id"], convo, replace(PENDING, phase="ORDER_COMPLETED", last_order_id="ord_77"), expected_version=v_fsm
    )
    assert v2 == snap_ver + 1

    # Stale legacy CAS save MUST fail
    with pytest.raises(fsm_store.OptimisticConcurrencyError):
        agent.save_state(alice["id"], convo, snap, expected_version=snap_ver)

    # Even a 3-arg legacy save without 'fsm' preserves the newer FSM state
    agent.save_state(alice["id"], convo, snap)
    reloaded, _ = fsm_store.load_fsm_state(alice["id"], convo)
    assert reloaded.phase == "ORDER_COMPLETED" and reloaded.last_order_id == "ord_77"

    # Ownership mismatch MUST raise (never silently report success)
    with pytest.raises(fsm_store.OptimisticConcurrencyError):
        agent.save_state(bob["id"], convo, {"history": ["intruder"]})
    assert agent.load_state(alice["id"], convo)["history"] == []


def test_p1_8_concurrent_legacy_writers_allow_one_winner(make_user):
    alice = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex
    v1 = agent.save_state(alice["id"], convo, {"history": [], "tag": "init"})

    def write(tag: str) -> str:
        try:
            agent.save_state(alice["id"], convo, {"history": [], "tag": tag}, expected_version=v1)
            return "ok"
        except fsm_store.OptimisticConcurrencyError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, ["a", "b"])) == ["conflict", "ok"]


# --- P1-9: Durable pending effects, conflict blocking, crash recovery -------

def test_p1_9_conflicting_events_rejected_while_effect_in_flight():
    r1 = fsm.transition(PENDING, fsm.make_event("c1", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_A"), _ctx())
    assert r1.accepted and r1.state.pending_effect is not None
    assert r1.state.pending_effect.status == "pending"
    assert r1.state.pending_effect.confirmation_id == "cnf_A"

    # Second confirm while place_order is in flight -> rejected (C1)
    r2 = fsm.transition(r1.state, fsm.make_event("c2", "USER_CONFIRMED_EXPLICIT", confirmation_id="cnf_A"), _ctx())
    assert not r2.accepted and r2.rejection_code == "EFFECT_IN_FLIGHT"
    assert not any(e.kind == "CALL_TOOL" for e in r2.effects)

    # Cart edit while place_order is in flight -> rejected (C2)
    r3 = fsm.transition(r1.state, fsm.make_event("x1", "CART_EDIT_REQUESTED", operations=()), _ctx())
    assert not r3.accepted and r3.rejection_code == "EFFECT_IN_FLIGHT"

    # Matching ORDER_PLACED settles effect cleanly
    r4 = fsm.transition(r1.state, fsm.make_event("o1", "ORDER_PLACED", order_id="ord_1"), _ctx())
    assert r4.accepted and r4.state.phase == "ORDER_COMPLETED"
    assert r4.state.pending_effect is not None and r4.state.pending_effect.status == "completed"


def test_p1_9_cart_edit_and_cancel_set_durable_pending_effects_and_dedupe(make_user):
    alice = users.user_from_token(make_user().token)
    convo = uuid.uuid4().hex

    ev_edit = fsm.make_event("edit-durable-1", "CART_EDIT_REQUESTED", operations=(), expected_version=3)
    r_edit = fsm.transition(fsm.ConversationState(), ev_edit, _ctx(cart_version=3))
    assert r_edit.accepted and r_edit.state.pending_effect is not None
    assert r_edit.state.pending_effect.expected_cart_version == 3

    v1 = fsm_store.save_fsm_state(alice["id"], convo, r_edit.state, expected_version=0)
    assert v1 == 1
    assert fsm_store.has_recorded_effect_event(convo, "edit-durable-1") is True

    # Reload auto-applies recovery: marks pending -> unknown, keeps confirmation/cart info (C5, E4, E5)
    loaded, _ = fsm_store.load_fsm_state(alice["id"], convo)
    assert loaded.phase == "ERROR_RECOVERY"
    assert loaded.pending_effect is not None and loaded.pending_effect.status == "unknown"
    assert loaded.pending_effect.expected_cart_version == 3

    # Cannot recover without reconciliation flag
    r_rec_no = fsm.transition(loaded, fsm.make_event("rec1", "RECOVER"), _ctx())
    assert not r_rec_no.accepted and r_rec_no.rejection_code == "EFFECT_UNRESOLVED"

    # Cancel also creates a pending_effect
    r_cancel = fsm.transition(
        fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_9"),
        fsm.make_event("canc-1", "ORDER_CANCEL_REQUESTED", order_id="ord_9"),
        _ctx(),
    )
    assert r_cancel.accepted and r_cancel.state.pending_effect is not None
    assert r_cancel.state.pending_effect.effect_type == "cancel_order"


def test_p1_9_place_order_and_cart_reconciliation_never_blind_replay(make_user):
    client = make_user("veg", [], 500)
    user = users.user_from_token(client.token)
    item = dish(veg_type="veg", price=lambda p: p < 200)
    c0 = cart_svc.add(user, item["id"], 1)
    prev = order_svc.preview(user)

    # Before placement: not_committed (do NOT auto-replay)
    assert fsm_store.reconcile_place_order(user, prev["confirmation_id"])["status"] == "not_committed"
    # Cart changed check
    assert fsm_store.reconcile_cart_effect(user, c0["version"])["status"] == "unchanged"
    assert fsm_store.reconcile_cart_effect(user, c0["version"] - 1)["status"] == "changed"

    # After placement: authoritative orders table resolves order_id
    placed = order_svc.place(user, prev["confirmation_id"])
    rec = fsm_store.reconcile_place_order(user, prev["confirmation_id"])
    assert rec["status"] == "completed" and rec["order_id"] == placed["id"]


# --- P1-10: Executor result semantics ---------------------------------------

def test_p1_10_missing_ok_is_unknown_never_success():
    async def no_ok(effect):
        return {"error": {"code": "TIMEOUT", "message": "lost reply"}}

    summary = asyncio.run(fsm_store.execute_effects([fsm._tool_effect("place_order", confirmation_id="c")], no_ok))
    assert summary.ok is False
    assert summary.outcome == "unknown"
    assert summary.error_code == "MISSING_OK_FIELD"


def test_p1_10_reconfirmation_is_continuation_timeout_is_unknown_refusal_is_failed():
    async def reconf(effect):
        return {"ok": False, "error": {"code": "RECONFIRMATION_REQUIRED", "message": "confirm again"}}

    async def timeout(effect):
        return {"ok": False, "error": {"code": "TIMEOUT", "message": "timed out"}}

    async def refused(effect):
        return {"ok": False, "error": {"code": "UNSAFE_DISH", "message": "contains peanut"}}

    s_rec = asyncio.run(fsm_store.execute_effects([fsm._tool_effect("place_order", confirmation_id="c")], reconf))
    assert s_rec.ok is False and s_rec.outcome == "continuation" and s_rec.error_code == "RECONFIRMATION_REQUIRED"

    s_to = asyncio.run(fsm_store.execute_effects([fsm._tool_effect("place_order", confirmation_id="c")], timeout))
    assert s_to.ok is False and s_to.outcome == "unknown"

    s_ref = asyncio.run(fsm_store.execute_effects([fsm._tool_effect("add_to_cart", dish_id="D1")], refused))
    assert s_ref.ok is False and s_ref.outcome == "failed"


def test_p1_10_refuses_multiple_mutating_effects():
    called = []

    async def handler(effect):
        called.append(effect.tool_name)
        return {"ok": True}

    summary = asyncio.run(
        fsm_store.execute_effects(
            [fsm._tool_effect("add_to_cart", dish_id="A"), fsm._tool_effect("add_to_cart", dish_id="B")],
            handler,
        )
    )
    assert summary.ok is False
    assert summary.outcome == "failed"
    assert summary.error_code == "MULTIPLE_MUTATIONS_REFUSED"
    assert called == []


def test_p1_8_legacy_save_with_stale_fsm_key_without_expected_version_preserves_fsm(make_user):
    alice = users.user_from_token(make_user("veg", [], 1000).token)
    convo = uuid.uuid4().hex
    agent.save_state(alice["id"], convo, {"history": []})
    _, v0 = fsm_store.load_fsm_state(alice["id"], convo)
    fsm_store.save_fsm_state(
        alice["id"], convo, fsm.ConversationState(phase="PREVIEW_PENDING", pending_confirmation_id="cnf_1"), expected_version=v0
    )
    stale_legacy_snap = agent.load_state(alice["id"], convo)  # includes 'fsm' key!
    _, v1 = fsm_store.load_fsm_state(alice["id"], convo)
    fsm_store.save_fsm_state(
        alice["id"], convo, fsm.ConversationState(phase="ORDER_COMPLETED", last_order_id="ord_99"), expected_version=v1
    )
    # Non-CAS legacy write carrying stale 'fsm' must NOT clobber ORDER_COMPLETED.
    agent.save_state(alice["id"], convo, stale_legacy_snap)
    after_state, _ = fsm_store.load_fsm_state(alice["id"], convo)
    assert after_state.phase == "ORDER_COMPLETED"
    assert after_state.last_order_id == "ord_99"


def test_p1_9_cart_edit_completed_exits_error_recovery_and_duplicate_event_id_rolls_back(make_user):
    alice = users.user_from_token(make_user("veg", [], 1000).token)
    ce = fsm.transition(
        fsm.ConversationState(phase="EDITING_CART"),
        fsm.make_event("ce1", "CART_EDIT_REQUESTED", operations=(), expected_version=1),
        fsm.TransitionContext(now=10.0, has_cart_items=True, cart_version=1),
    )
    recovered = fsm_store.recover_interrupted(ce.state)
    assert recovered.phase == "ERROR_RECOVERY" and recovered.pending_effect.status == "unknown"
    completed = fsm.transition(
        recovered,
        fsm.make_event("cd1", "CART_EDIT_COMPLETED"),
        fsm.TransitionContext(now=20.0, has_cart_items=True, cart_version=2),
    )
    assert completed.accepted
    assert completed.state.phase == "EDITING_CART"
    assert completed.state.last_error_code is None
    assert completed.state.in_flight_event_id is None
    assert completed.state.pending_effect.status == "completed"

    # Duplicate event_id with a different effect_id raises DuplicateEffectEventError and rolls back atomically.
    convo = uuid.uuid4().hex
    _, v = fsm_store.load_fsm_state(alice["id"], convo)
    v = fsm_store.save_fsm_state(alice["id"], convo, ce.state, expected_version=v)
    bad_state = replace(ce.state, phase="IDLE", pending_effect=replace(ce.state.pending_effect, effect_id="eff_other"))
    with pytest.raises(fsm_store.DuplicateEffectEventError):
        fsm_store.save_fsm_state(alice["id"], convo, bad_state, expected_version=v)
    reloaded, v_after = fsm_store.load_fsm_state(alice["id"], convo, auto_recover=False)
    assert v_after == v
    assert reloaded.phase == "EDITING_CART"
