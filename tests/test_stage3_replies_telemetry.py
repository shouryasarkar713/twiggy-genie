"""Stage 3 tests: deterministic reply helpers and dependency-free SQLite telemetry."""
from __future__ import annotations

import asyncio
import json
import time
import uuid

import pytest

from app import db
from app.config import settings
from app.genie import replies, telemetry


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", "a-telemetry-key-for-tests")


# --- Feature flags ----------------------------------------------------------

def test_stage3_flags_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GENIE_TELEMETRY_ENABLED", raising=False)
    assert settings.telemetry_enabled is False


# --- Deterministic replies grounded in authoritative results ----------------

SAMPLE_CART = {
    "version": 3,
    "restaurant": {"id": "R1", "name": "Dosa Plaza"},
    "items": [{"dish_id": "D1", "name": "Masala Dosa", "quantity": 2, "unit_price": 120, "line_total": 240}],
    "subtotal": 240,
    "delivery_fee": 30,
    "platform_fee": 5,
    "gst": 14,
    "total": 289,
    "eta_minutes": 32,
    "warnings": [],
}

SAMPLE_PREVIEW = {
    "confirmation_id": "cnf_abc",
    "expires_in_seconds": 600,
    "cart": SAMPLE_CART,
    "delivery_address": "MG Road, Bengaluru",
    "needs_reconfirmation": True,
    "reconfirmation_reasons": ["the total ₹289 is above your default budget of ₹200"],
}

SAMPLE_ORDER = {
    "id": "ord_1234",
    "status": "PLACED",
    "restaurant_name": "Dosa Plaza",
    "total": 289,
    "eta_minutes": 32,
    "minutes_remaining": 30,
}


def test_reply_helpers_success_paths():
    assert replies.action_success("Done.", details="Saved.").action_succeeded is True
    assert "Options: A, B." in replies.clarification_request("Which dish?", options=["A", "B"]).text
    missing = replies.missing_or_ambiguous_item("Tacos", alternatives=[{"name": "Dosa", "price": 120}])
    assert missing.action_succeeded is False and "Dosa (₹120)" in missing.text
    amb = replies.missing_or_ambiguous_item("Dosa", reason="ambiguous")
    assert "more than one match" in amb.text

    cart_r = replies.cart_summary({"ok": True, "cart": SAMPLE_CART})
    assert cart_r.action_succeeded is True and "2 × Masala Dosa = ₹240" in cart_r.text and "₹289" in cart_r.text

    empty_r = replies.cart_summary({"ok": True, "cart": {"items": []}})
    assert empty_r.text == "Your cart is empty."

    chg_r = replies.cart_change_result({"ok": True, "cart": SAMPLE_CART}, change_description="Updated dosa.")
    assert chg_r.action_succeeded is True and "Updated dosa." in chg_r.text

    prev_r = replies.preview_summary({"ok": True, "preview": SAMPLE_PREVIEW})
    assert prev_r.action_succeeded is True and "Order preview from Dosa Plaza:" in prev_r.text
    assert "confirm twice" in prev_r.text and "₹289" in prev_r.text

    conf_r = replies.confirmation_request({"total": 289})
    assert "₹289" in conf_r.text and conf_r.kind == "confirmation_request"
    reconf_r = replies.confirmation_request({"total": 2500, "reconfirmation_id": "rcf_1"})
    assert reconf_r.kind == "reconfirmation_request" and "second clear confirmation" in reconf_r.text
    assert replies.confirmation_request(None).kind == "no_pending_preview"

    placed_r = replies.order_placed({"ok": True, "order": SAMPLE_ORDER})
    assert placed_r.action_succeeded is True and "ord_1234" in placed_r.text and "₹289" in placed_r.text

    track_r = replies.order_tracking({"ok": True, "order": SAMPLE_ORDER})
    assert track_r.action_succeeded is True and "PLACED" in track_r.text and "30 minutes remaining" in track_r.text

    canc_r = replies.order_cancelled({"ok": True, "order": {**SAMPLE_ORDER, "status": "CANCELLED"}})
    assert canc_r.action_succeeded is True and "cancelled" in canc_r.text.lower()


def test_reply_helpers_never_fake_success_on_failure():
    err = {"ok": False, "error": {"code": "UNSAFE_DISH", "message": "contains peanut", "details": {"alternatives": [{"name": "Idli", "price": 80}]}}}
    assert replies.cart_summary(err).action_succeeded is False
    assert replies.cart_change_result(err).kind == "restriction_refusal"
    assert "Idli (₹80)" in replies.cart_change_result(err).text
    assert replies.preview_summary(err).action_succeeded is False
    assert replies.order_placed(err).action_succeeded is False
    assert "did not place" in replies.order_placed(err).text.lower()
    assert replies.order_cancelled(err).action_succeeded is False
    assert replies.order_tracking(err).action_succeeded is False

    # Incomplete backend payload must not invent success or figures
    assert replies.order_placed({"ok": True, "order": {}}).grounded is False
    assert replies.order_cancelled({"ok": True, "order": {**SAMPLE_ORDER, "status": "PLACED"}}).action_succeeded is False
    assert replies.preview_summary({"ok": True, "preview": {}}).grounded is False
    assert replies.order_tracking({"ok": True, "order": {}}).grounded is False


def test_reconfirmation_and_duplicate_order_replies():
    reconf = replies.order_placed({
        "ok": False,
        "error": {
            "code": "RECONFIRMATION_REQUIRED",
            "message": "confirm again",
            "details": {"total": 2500, "reasons": ["the total ₹2500 is above ₹2000"]},
        },
    })
    assert reconf.kind == "reconfirmation_required" and reconf.action_succeeded is False and "₹2500" in reconf.text

    dup = replies.order_placed({
        "ok": False,
        "error": {"code": "CONFIRMATION_ALREADY_USED", "message": "used", "details": {"order_id": "ord_old"}},
    })
    assert dup.kind == "duplicate_order_prevented" and "ord_old" in dup.text and dup.action_succeeded is False


def test_budget_provider_and_recoverable_failure_redaction():
    budget_r = replies.budget_refusal({"code": "OVER_BUDGET", "details": {"total": 450, "limit": 300}})
    assert "₹450" in budget_r.text and "₹300" in budget_r.text and budget_r.action_succeeded is False
    prov_r = replies.provider_error("bad auth Bearer super-secret-token-1234567890")
    assert "super-secret-token" not in prov_r.text and "[REDACTED]" in prov_r.text
    rec_r = replies.recoverable_failure("boom sk-secretkey1234567890")
    assert "sk-secretkey" not in rec_r.text and rec_r.action_succeeded is False


def test_from_tool_result_dispatcher():
    assert replies.from_tool_result("place_order", {"ok": True, "order": SAMPLE_ORDER}).kind == "order_placed"
    assert replies.from_tool_result("preview_order", {"ok": True, "preview": SAMPLE_PREVIEW}).kind == "preview_summary"
    assert replies.from_tool_result("view_cart", {"ok": True, "cart": SAMPLE_CART}).kind == "cart_summary"
    assert replies.from_tool_result("cancel_order", {"ok": False, "error": {"code": "NOT_CANCELLABLE", "message": "too late"}}).action_succeeded is False


# --- SQLite telemetry -------------------------------------------------------

def test_telemetry_disabled_by_default_does_not_write(server, monkeypatch):
    monkeypatch.delenv("GENIE_TELEMETRY_ENABLED", raising=False)
    rec = telemetry.build_trace(conversation_id="conv_off", user_id="u_raw_123")
    assert telemetry.record_trace(rec) is False
    assert telemetry.query_traces(conversation_id="conv_off") == []


def test_telemetry_writes_correlated_redacted_trace(server, monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    convo = f"conv_{uuid.uuid4().hex[:8]}"
    trace_id = telemetry.new_trace_id()
    eval_id = f"eval_{uuid.uuid4().hex[:6]}"
    ledger = [
        {"name": "search_restaurants", "args": {"api_key": "sk-secret-abc"}, "ok": True, "code": None},
        {"name": "add_to_cart", "args": {"dish_id": "D1"}, "ok": False, "code": "UNSAFE_DISH"},
    ]
    rec = telemetry.build_trace(
        conversation_id=convo,
        user_id="u_sensitive_user_id",
        trace_id=trace_id,
        intent_schema_version="1.0.0",
        intent_category="cart_edit",
        fsm_phase_before="IDLE",
        fsm_phase_after="EDITING_CART",
        event_kind="CART_EDIT_REQUESTED",
        ledger=ledger,
        provider="nvidia",
        model="vendor/model-x",
        planner="llm",
        latency_ms=342,
        error_category="UNSAFE_DISH",
        eval_case_id=eval_id,
        awaiting_confirmation=False,
    )
    assert telemetry.record_trace(rec) is True
    rows = telemetry.query_traces(conversation_id=convo)
    assert len(rows) == 1
    row = rows[0]
    assert row["trace_id"] == trace_id
    assert row["eval_case_id"] == eval_id
    assert row["tool_status"] == "partial_error"
    assert row["latency_ms"] == 342
    assert row["user_ref"].startswith("uh_") and "u_sensitive_user_id" not in row["user_ref"]
    assert row["tools_invoked"] == [
        {"name": "search_restaurants", "ok": True, "code": None},
        {"name": "add_to_cart", "ok": False, "code": "UNSAFE_DISH"},
    ]
    assert "sk-secret-abc" not in json.dumps(row)
    assert telemetry.query_traces(eval_case_id=eval_id)[0]["trace_id"] == trace_id


def test_telemetry_handles_missing_optional_metadata(server, monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    convo = f"conv_{uuid.uuid4().hex[:8]}"
    rec = telemetry.build_trace(conversation_id=convo, user_id="u_min")
    assert telemetry.record_trace(rec) is True
    row = telemetry.query_traces(conversation_id=convo)[0]
    assert row["tool_status"] == "none"
    assert row["tools_invoked"] == []
    assert row["provider"] is None and row["latency_ms"] is None


def test_telemetry_failure_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "write", boom)
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    rec = telemetry.build_trace(conversation_id="conv_fail", user_id="u_fail")
    assert telemetry.record_trace(rec) is False


def test_telemetry_prune_retention(server, monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    now = time.time()
    old = telemetry.build_trace(
        trace_id="trc_old", turn_id=f"trn_{uuid.uuid4().hex[:8]}", conversation_id="c_prune",
        user_id="old", created_at=now - 40 * 86400,
    )
    fresh = telemetry.build_trace(
        trace_id="trc_fresh", turn_id=f"trn_{uuid.uuid4().hex[:8]}", conversation_id="c_prune",
        user_id="fresh", created_at=now - 2 * 86400,
    )
    assert telemetry.record_trace(old) is True
    assert telemetry.record_trace(fresh) is True
    deleted = telemetry.prune_traces(retention_days=30, now=now)
    assert deleted >= 1
    remaining = {r["trace_id"] for r in telemetry.query_traces(conversation_id="c_prune")}
    assert "trc_fresh" in remaining and "trc_old" not in remaining


# --- Regression tests for review findings -----------------------------------

def test_reply_helpers_reject_missing_or_contradictory_payloads():
    # Missing cart must NOT claim "Your cart is empty." with action_succeeded=True
    missing_cart = replies.cart_summary({"ok": True})
    assert missing_cart.grounded is False and missing_cart.action_succeeded is False
    missing_chg = replies.cart_change_result({"ok": True})
    assert missing_chg.grounded is False and missing_chg.action_succeeded is False

    # Partial items/orders/previews must fail ungrounded cleanly without KeyError
    assert replies.cart_summary({"ok": True, "cart": {"items": [{"name": "Dosa"}]}}).grounded is False
    assert replies.preview_summary({"ok": True, "preview": {"cart": {"items": []}}}).grounded is False
    assert replies.order_placed({"ok": True, "order": {"id": "o1", "status": "PLACED"}}).grounded is False
    assert replies.order_placed({"ok": True, "order": {**SAMPLE_ORDER, "status": "CANCELLED"}}).action_succeeded is False
    assert replies.order_cancelled({"ok": True, "order": {"status": "CANCELLED"}}).grounded is False
    assert replies.order_tracking({"ok": True, "order": {"id": "o1", "status": "PLACED"}}).grounded is False
    assert replies.confirmation_request({"total": "not-a-number"}).grounded is False



# --- Remediation tests: P1-12 unknown outcomes, P2-10 dry-run/staged --------

def test_p1_12_unknown_order_outcomes_never_claim_placed_or_not_placed():
    # G1: handler returned None
    r_none = replies.from_tool_result("place_order", None)
    assert r_none.kind == "unknown_outcome"
    assert r_none.action_succeeded is None
    assert "order history" in r_none.text.lower()
    assert "no order was placed" not in r_none.text.lower()
    assert "order placed" not in r_none.text.lower()

    # G2: timeout
    r_to = replies.from_tool_result(
        "place_order", {"ok": False, "error": {"code": "TIMEOUT", "message": "No reply from the server."}}
    )
    assert r_to.kind == "unknown_outcome"
    assert r_to.action_succeeded is None
    assert "order history" in r_to.text.lower()
    assert "did not place" not in r_to.text.lower()

    # Missing ok field
    r_missing = replies.order_placed({"order": SAMPLE_ORDER})
    assert r_missing.kind == "unknown_outcome" and r_missing.action_succeeded is None

    # Cancel timeout
    r_canc = replies.from_tool_result("cancel_order", {"ok": False, "error": {"code": "TIMEOUT", "message": "lost"}})
    assert r_canc.kind == "unknown_outcome" and r_canc.action_succeeded is None


def test_p2_10_distinguishes_dry_run_staged_applied_failed_and_unknown_cart():
    # G3: apply_cart_changes dry run
    r_dry = replies.from_tool_result("apply_cart_changes", {"ok": True, "cart": SAMPLE_CART, "applied": False})
    assert r_dry.kind == "cart_dry_run"
    assert r_dry.action_succeeded is None
    assert "cart updated" not in r_dry.text.lower()
    assert "completed" not in r_dry.text.lower()

    # G4: staged unsaved change_cart / apply_cart_changes without applied=True
    r_staged = replies.from_tool_result("change_cart", {"ok": True, "cart": SAMPLE_CART})
    assert r_staged.kind == "cart_staged"
    assert r_staged.action_succeeded is None
    assert "cart updated" not in r_staged.text.lower()

    # Applied batch with applied=True
    r_app = replies.from_tool_result("apply_cart_changes", {"ok": True, "cart": SAMPLE_CART, "applied": True})
    assert r_app.kind == "cart_updated" and r_app.action_succeeded is True

    # Failed batch
    r_fail = replies.from_tool_result(
        "apply_cart_changes", {"ok": False, "error": {"code": "CART_CHANGED", "message": "version mismatch"}}
    )
    assert r_fail.kind == "cart_change_refused" and r_fail.action_succeeded is False

    # Uncertain cart outcome
    r_unk = replies.from_tool_result(
        "apply_cart_changes", {"ok": False, "error": {"code": "TIMEOUT", "message": "lost reply"}}
    )
    assert r_unk.kind == "unknown_outcome" and r_unk.action_succeeded is None


# --- Remediation tests: P2-5 redaction/allow-list, P2-6 HMAC, P2-7 retention -

SECRETS = ["Bearer abcdef0123456789", "sk-abcdefghijklmno", "nvapi-1234567890", "cnf_Q2hhbmdlTWUtNHh4eHh4", "hunter2pass",
           "https://h/x?api_key=plainvalue123", "postgres://admin:hunter2pass@db/x", "Basic dXNlcjpodW50ZXIy", "someone@example.com",
           "ghp_0123456789abcdefghij0123456789", "12 MG Road", "9876543210", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "MYSECRETPASSWORD",
           "I am allergic to peanuts", ValueError("Bearer abcdef0123456789"), {"api_key": "plainvalue123"}, ("hunter2pass",), 12345, True]


@pytest.mark.parametrize("secret", SECRETS, ids=str)
def test_p2_5_no_text_reaches_the_table_whatever_field_it_is_put_in(server, secret):
    """Not "secrets are recognised": a secret nobody has thought of is left out as well, because only listed words are kept."""
    fields = {f: secret for f in ("trace_id", "turn_id", "intent_schema_version", "intent_category", "fsm_phase_before", "fsm_phase_after",
                                  "event_kind", "provider", "model", "planner", "error_category", "eval_case_id", "latency_ms",
                                  "awaiting_confirmation")}
    ledger = [{"name": secret, "ok": secret, "code": secret, "args": {"x": secret}}]
    rec = telemetry.build_trace(conversation_id=str(secret), user_id=str(secret), ledger=ledger, created_at=1e10, **fields)
    assert telemetry.record_trace(rec, force=True)
    with db.write() as conn:
        row = dict(conn.execute("SELECT * FROM turn_traces WHERE turn_id = ?", (rec.turn_id,)).fetchone())
        conn.execute("DELETE FROM turn_traces WHERE turn_id = ?", (rec.turn_id,))
    if not isinstance(secret, (int, bool)):
        assert str(secret) not in json.dumps(row) and "plainvalue123" not in json.dumps(row) and "hunter2pass" not in json.dumps(row)
    assert row["model"] == "other" and row["provider"] is row["planner"] is row["error_category"] is row["eval_case_id"] is None
    assert json.loads(row["tools_invoked"]) == [{"name": None, "ok": secret is True, "code": None}]


def test_every_code_and_tool_in_use_has_its_place_on_the_list():
    """A new refusal must be put on the list, or its rows would lose it and a reply would call its outcome unknown."""
    import re
    from pathlib import Path

    from app.errors import REFUSALS
    from app.mcp_server import build_mcp

    source = "\n".join(p.read_text(encoding="utf-8") for p in Path("app").rglob("*.py"))
    raised = set(re.findall(r'TwiggyError\(\s*"([A-Z_]+)"', source))
    assert raised <= REFUSALS, raised - REFUSALS
    failed = set(re.findall(r'(?:_failed|_fail|_reject)\(\s*(?:state,\s*)?"([A-Z_]+)"', source))
    assert failed <= telemetry.CODES, failed - telemetry.CODES
    assert {t.name for t in asyncio.run(build_mcp().list_tools())} <= telemetry.TOOLS


@pytest.mark.parametrize("how", ["unset", "blank", "short", "no file", "empty file", "file beside the database"])
def test_without_a_proper_key_rows_name_nobody(server, monkeypatch, tmp_path, how):
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", {"blank": "   ", "short": "abc"}.get(how, ""))
    beside = settings.db_path.parent / "telemetry.key"
    path = {"no file": tmp_path / "missing", "empty file": tmp_path / "empty", "file beside the database": beside}.get(how)
    if path:
        monkeypatch.setenv("TELEMETRY_HMAC_SECRET_FILE", str(path))
    (tmp_path / "empty").write_text("")
    beside.write_text("a-long-enough-key-in-the-wrong-place")
    try:
        assert settings.telemetry_hmac_secret is None
        rec = telemetry.build_trace(conversation_id="some-chat", user_id="some-user")
        assert rec.user_ref == rec.chat == "" and telemetry.record_trace(rec, force=True)
        assert telemetry.query_traces(conversation_id="some-chat") == []
        assert not (settings.db_path.parent / ".telemetry_secret").exists()  # none is made up either
    finally:
        beside.unlink()


def test_a_key_file_outside_the_data_folder_is_used(monkeypatch, tmp_path):
    (tmp_path / "key").write_text("a-long-enough-key-elsewhere\n")
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", "")
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET_FILE", str(tmp_path / "key"))
    assert settings.telemetry_hmac_secret == "a-long-enough-key-elsewhere"


def test_a_slow_database_never_holds_up_the_chat(monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    monkeypatch.setattr(telemetry, "record_trace", lambda record: time.sleep(0.4))

    async def many():
        started = time.perf_counter()
        kept = [telemetry.note_turn("u", "c", {"ledger": []}) for _ in range(50)]
        took = time.perf_counter() - started
        await telemetry.drain()
        return kept, took, len(telemetry._waiting)

    kept, took, left = asyncio.run(many())
    assert took < 0.3 and sum(kept) == telemetry.MAX_WAITING and left == 0


def test_a_chat_turn_leaves_a_row_and_a_broken_one_changes_nothing(make_user, monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    client, convo = make_user(), uuid.uuid4().hex
    client.chat("show my cart", convo)
    for _ in range(50):
        if rows := telemetry.query_traces(conversation_id=convo):
            break
        time.sleep(0.1)
    assert rows[0]["planner"] in telemetry.PLANNERS and convo not in json.dumps(rows)
    monkeypatch.setattr(telemetry, "build_trace", lambda **_: 1 / 0)
    assert client.chat("show my cart", convo)["done"]["type"] == "done"


def test_one_table_failing_to_prune_does_not_stop_the_other(server, monkeypatch):
    monkeypatch.setattr(telemetry, "prune_traces", lambda **_: 1 / 0)
    asked = []
    monkeypatch.setattr(telemetry, "prune_shadow_logs", lambda **kw: asked.append(kw) or (500 if len(asked) < 3 else 7))
    assert telemetry.prune_all() == {"turn_traces": 0, "intent_shadow_logs": 1007} and len(asked) == 3


# --- What a reply may say -------------------------------------------------------------------------------------

def _refused(code, **details):
    return {"ok": False, "error": {"code": code, "message": "Because.", "details": details}}


@pytest.mark.parametrize("tool,result,kind,succeeded,says,never", [
    ("apply_cart_changes", {"ok": True, "cart": SAMPLE_CART}, "cart_updated", True, "Cart updated", "staged"),  # Tools.commit()
    ("apply_cart_changes", {"ok": True, "cart": SAMPLE_CART, "applied": False}, "cart_dry_run", None, "no changes were saved", "updated"),
    ("change_cart", {"ok": True, "cart": SAMPLE_CART}, "cart_staged", None, "NOT been saved", "updated"),
    ("add_to_cart", {"ok": True, "cart": SAMPLE_CART}, "cart_updated", True, "Cart updated", "staged"),
    ("add_to_cart", _refused("CART_CHANGED"), "cart_change_refused", False, "may already have been saved", "nothing was changed"),
    ("add_to_cart", _refused("DISH_NOT_FOUND"), "cart_change_refused", False, "Nothing was changed", "updated"),
    ("add_to_cart", _refused("SOMETHING_NEW"), "unknown_outcome", None, "could not confirm", "nothing was changed"),
    ("place_order", _refused("SOMETHING_NEW"), "unknown_outcome", None, "could not confirm", "did not place"),
    ("place_order", _refused("CONFIRMATION_EXPIRED"), "order_not_placed", False, "did not place", "order placed"),
    ("place_order", {"ok": True, "order": {"id": "ord_1", "status": "PLACED"}}, "order_status_unavailable", None, "may have been placed", "did not"),
    ("place_order", {"ok": True, "order": SAMPLE_ORDER}, "order_placed", True, "Order placed!", "could not"),
    ("cancel_order", _refused("SOMETHING_NEW"), "unknown_outcome", None, "could not confirm", "has been cancelled"),
    ("cancel_order", _refused("NOT_CANCELLABLE"), "cancel_refused", False, "could not cancel", "has been cancelled"),
    ("cancel_order", {"ok": True, "order": {**SAMPLE_ORDER, "status": "CANCELLING"}}, "cancel_in_progress", None, "not cancelled yet", "has been"),
    ("cancel_order", {"ok": True, "order": {**SAMPLE_ORDER, "status": "CANCELLED"}}, "order_cancelled", True, "has been cancelled", "not"),
    ("track_order", {"ok": True, "order": SAMPLE_ORDER}, "order_tracking", True, "currently PLACED", "cancelled"),
    ("track_order", _refused("ORDER_NOT_FOUND"), "tracking_unavailable", False, "could not track", "cancelled"),
    ("get_menu", _refused("SOMETHING_NEW"), "recoverable_failure", False, "Nothing was changed or ordered", "could not confirm"),
    ("get_menu", None, "recoverable_failure", False, "Nothing was changed or ordered", "could not confirm"),
])
def test_every_kind_of_result_is_reported_as_what_it_is(tool, result, kind, succeeded, says, never):
    reply = replies.from_tool_result(tool, result)
    assert (reply.kind, reply.action_succeeded) == (kind, succeeded)
    assert says in reply.text and never not in reply.text.lower()


def test_a_failure_says_nothing_was_done_only_when_told_so():
    for make in (replies.provider_error, replies.recoverable_failure):
        assert "check your cart and your orders" in make("x").text and "Nothing was" not in make("x").text
        assert "Nothing was changed or ordered" in make("x", wrote=False).text
        assert "already carried out" in make("x", wrote=True).text


def test_p2_6_user_ref_uses_keyed_hmac_not_unkeyed_sha256(monkeypatch):
    import hashlib
    from app.genie import shadow

    uid = "u_hmac_test_123"
    plain_sha = "uh_" + hashlib.sha256(uid.encode()).hexdigest()[:16]
    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", "server-secret-key-A")
    ref_a1 = telemetry.hash_user_id(uid)
    ref_a2 = shadow._hash_user(uid)
    assert ref_a1.startswith("uh_")
    assert ref_a1 != plain_sha
    assert ref_a1 == ref_a2  # shadow and telemetry share the same keyed HMAC

    monkeypatch.setenv("TELEMETRY_HMAC_SECRET", "server-secret-key-B-rotated")
    ref_b = telemetry.hash_user_id(uid)
    assert ref_b != ref_a1  # key rotation breaks cross-rotation correlation


def test_p2_7_prune_all_deletes_old_traces_and_shadow_logs(server, monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    now = time.time()
    old_ts = now - 45 * 86400
    fresh_ts = now - 1 * 86400

    # Insert old and fresh turn traces
    for tid, ts in (("trc_p7_old", old_ts), ("trc_p7_new", fresh_ts)):
        telemetry.record_trace(
            telemetry.build_trace(
                trace_id=tid,
                turn_id=f"trn_{uuid.uuid4().hex[:8]}",
                conversation_id="c_p7",
                user_id="p7",
                created_at=ts,
            )
        )
    # Insert old and fresh shadow logs
    with db.write() as conn:
        for sid, ts in (("shd_p7_old", old_ts), ("shd_p7_new", fresh_ts)):
            conn.execute(
                """INSERT INTO intent_shadow_logs (
                    id, conversation_id, user_ref, schema_version, intent_category,
                    language, confidence, needs_clarification, has_error, error_code,
                    provider, model, structured_mode, repair_attempted, latency_ms,
                    legacy_planner, comparison, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid, "c_p7", "uh_p7", "1.0.0", "view_cart", "en", 0.9, 0, 0, None, "openai", "m", "json_schema_strict", 0, 10, "rules", "{}", ts),
            )

    deleted = telemetry.prune_all(retention_days=30, now=now)
    assert deleted["turn_traces"] >= 1
    assert deleted["intent_shadow_logs"] >= 1

    with db.read() as conn:
        shadow_ids = {r[0] for r in conn.execute("SELECT id FROM intent_shadow_logs WHERE conversation_id='c_p7'")}
    assert "shd_p7_new" in shadow_ids and "shd_p7_old" not in shadow_ids


def test_p2_7_bounded_batch_size_pruning(monkeypatch):
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "1")
    now = time.time()
    old_ts = now - (45 * 86400.0)
    for i in range(4):
        telemetry.record_trace(
            telemetry.build_trace(
                trace_id=f"trc_bnd_{i}",
                turn_id=f"trn_bnd_{i}",
                conversation_id="c_bnd",
                user_id="bnd",
                created_at=old_ts + i,
            )
        )
    deleted_first = telemetry.prune_traces(retention_days=30, now=now, batch_size=2)
    assert deleted_first == 2
    deleted_second = telemetry.prune_traces(retention_days=30, now=now, batch_size=2)
    assert deleted_second == 2
