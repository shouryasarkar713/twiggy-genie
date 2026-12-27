"""One user message, one plan: everything the model proposes across its rounds is saved together, or nothing is.

Every test drives run_turn -> LLMPlanner -> FastAPI -> Streamable HTTP MCP -> SQLite; only the model is scripted."""
from __future__ import annotations

import uuid

import pytest

from app.genie import agent
from app.services import cart as cart_svc
from test_llm_planner import model  # noqa: F401
from test_stage0_final import (BOTH, CHILLI, NOODLES, PREVIEW, RICE, _add, _batch, _dairy_chat, _op, _snapshot, _uid,
                               _update)

VIEW = ("view_cart", {})
TWO_ADDS = "add one schezwan fried rice and one chilli paneer"
BOTH_UP = "kindly take both up to 2"


def _nothing_happened(client, chat, turn, before):
    """Lines, quantities, restaurant and version unchanged; no preview, no order, nothing waiting for a yes."""
    assert _snapshot(client) == before, (turn["text"], turn["done"]["ledger"])
    assert turn["preview"] is None and not turn["done"]["awaiting_confirmation"], turn["text"]
    assert not agent.load_state(_uid(client)["id"], chat)["pending"]
    assert turn["done"]["actions"] == [] and client.get("/api/orders")["orders"] == []
    assert not any(e["ok"] for e in turn["done"]["ledger"] if e["name"] in ("add_to_cart", "update_cart_item"))


# (held, message, the model's steps). CHILLI contains dairy, which the chat has ruled out.
REFUSED = {
    "safe-first": (BOTH, BOTH_UP, [[_update(NOODLES, 2)], [_update(CHILLI, 2)]]),
    "refused-first": (BOTH, BOTH_UP, [[_update(CHILLI, 2)], [_update(NOODLES, 2)], [PREVIEW]]),
    "refused-first-then-looking": (BOTH, BOTH_UP, [[_update(CHILLI, 2)], [VIEW], [_update(NOODLES, 2)], [PREVIEW]]),
    "refused-add-first": ([], TWO_ADDS, [[_add(CHILLI)], [_add(RICE)], [PREVIEW]]),
    "refused-add-first-unnamed-pair": ([], "get me both of those chinese dishes", [[_add(CHILLI)], [_add(RICE)], [PREVIEW]]),
    "remainder-after-refusal": (BOTH, BOTH_UP, [[_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))],
                                                [_batch(_op("set", NOODLES, 2))], [_batch(_op("set", NOODLES, 2))], [PREVIEW]]),
    "malformed-then-half": (BOTH, BOTH_UP, [[("change_cart", {"operations": [{"action": "set"}, _op("set", CHILLI, 2)]})],
                                            [_update(NOODLES, 2)], [PREVIEW]]),
    "unknown-line-then-half": (BOTH, "kindly take these up to 3 and 2",
                               [[_update(NOODLES, 3), _update("D999999", 2)], [_update(NOODLES, 3)], [PREVIEW]]),
    "preview-first-then-refused": (BOTH, BOTH_UP, [[PREVIEW], [_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))]]),
    "two-refusals": (BOTH, BOTH_UP, [[_update(CHILLI, 2)], [_update(CHILLI, 2)], [_update(NOODLES, 2)]]),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_a_refused_part_leaves_every_part_unsaved(make_user, model, case):
    held, message, steps = REFUSED[case]
    client, chat = _dairy_chat(make_user, model, held)
    before = _snapshot(client)
    model.script = [*steps, "Done, I updated your cart."]
    turn = client.chat(message, chat)
    _nothing_happened(client, chat, turn, before)


def test_a_failed_change_withdraws_the_preview_that_was_waiting(make_user, model):
    client, chat = _dairy_chat(make_user, model, [(NOODLES, 1), (RICE, 1)])
    assert client.chat("checkout", chat)["preview"]
    before = _snapshot(client)
    model.script = [[_update(NOODLES, 2), _add(CHILLI)], "Sorry."]
    turn = client.chat("kindly take the noodles up to 2 and add one chilli paneer", chat)
    _nothing_happened(client, chat, turn, before)
    model.script = ["There is nothing to confirm."]
    assert client.chat("yes", chat)["order"] is None
    assert client.get("/api/orders")["orders"] == []


def test_a_corrected_complete_plan_is_saved_once(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    version = client.get("/api/cart")["version"]
    model.script = [[("change_cart", {"operations": [{"action": "set"}, _op("set", CHILLI, 2)]})],
                    [_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))], [PREVIEW], "Done."]
    turn = client.chat(BOTH_UP, chat)
    assert _snapshot(client)[0] == version + 1, (turn["text"], turn["done"]["ledger"])
    assert _snapshot(client)[2] == [(NOODLES, 2), (CHILLI, 2)] and turn["preview"]


def test_a_removal_the_user_did_not_ask_for_may_be_left_out_of_the_second_plan(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    model.script = [[_batch(_op("remove", NOODLES), _op("add", RICE, 1))], [_add(RICE)], [PREVIEW], "Done."]
    turn = client.chat("add one schezwan fried rice", chat)
    assert _snapshot(client)[2] == [(NOODLES, 1), (RICE, 1)], (turn["text"], turn["done"]["ledger"])
    assert turn["preview"] and "did not" not in turn["text"]


def test_a_removal_the_user_did_ask_for_may_not_be_left_out(make_user, model):
    client, chat = _dairy_chat(make_user, model, [(NOODLES, 1)])
    before = _snapshot(client)
    model.script = [[_batch(_op("remove", NOODLES), _op("add", CHILLI, 1))], [_batch(_op("remove", NOODLES))],
                    [_add(CHILLI)], "Done."]
    turn = client.chat("remove the veg hakka noodles and add one chilli paneer", chat)
    _nothing_happened(client, chat, turn, before)
    assert "chilli paneer" in turn["text"].lower() and "without it" in turn["text"]


def test_rounds_that_add_to_one_line_are_one_write(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    model.script = [[_add(NOODLES)], [_add(NOODLES)], [PREVIEW], "Done."]
    turn = client.chat("add two veg hakka noodles", chat)
    assert _snapshot(client)[0] == 1 and _snapshot(client)[2] == [(NOODLES, 2)], (turn["text"], turn["done"]["ledger"])
    assert turn["preview"]["cart"]["version"] == 1


def test_a_turn_that_runs_out_of_tool_rounds_saves_nothing(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    model.script = [[_add(NOODLES)], *[[VIEW]] * 9]
    turn = client.chat("add one veg hakka noodles", chat)
    assert _snapshot(client) == (0, None, [])
    assert turn["preview"] is None and not turn["done"]["awaiting_confirmation"] and "unchanged" in turn["text"]
    assert not any(e["ok"] for e in turn["done"]["ledger"] if e["name"] == "add_to_cart")


def test_a_failed_model_call_leaves_no_successful_change_in_the_record(make_user, model, monkeypatch):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    real = model.do_POST

    def fail_after_the_first_step(handler):
        if model.requests:
            model.status = 401
        real(handler)

    monkeypatch.setattr(model, "do_POST", fail_after_the_first_step)
    model.script = [[_add(NOODLES)]]
    turn = client.chat("add one veg hakka noodles", chat)
    assert _snapshot(client) == (0, None, [])
    assert not any(e["ok"] for e in turn["done"]["ledger"] if e["name"] == "add_to_cart")


# --- found by the independent review of this change ----------------------------------------------------------------
def test_restating_the_refused_line_at_its_old_number_does_not_save_the_rest(make_user, model):
    client, chat = _dairy_chat(make_user, model, BOTH)
    before = _snapshot(client)
    model.script = [[_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))],
                    [_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 1))], [PREVIEW], "Done, I updated your cart."]
    turn = client.chat(BOTH_UP, chat)
    _nothing_happened(client, chat, turn, before)


@pytest.mark.parametrize("steps", [
    [[_batch(_op("add", CHILLI, 1), _op("add", RICE, 1))], [_add(RICE)], [PREVIEW]],
    [[_add(CHILLI)], [_add(RICE)], [PREVIEW]],
], ids=["one-call", "two-rounds"])
def test_two_picked_options_are_not_reduced_to_the_safe_one(make_user, model, steps):
    client, chat = _dairy_chat(make_user, model, [])
    before = _snapshot(client)
    model.script = [*steps, "Done."]
    turn = client.chat("add the first and the third one", chat)
    _nothing_happened(client, chat, turn, before)


def test_there_is_one_reattempt_in_a_turn_even_when_it_goes_through(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    before = _snapshot(client)
    model.script = [[_batch(_op("remove", NOODLES))], [_add(RICE)], [_batch(_op("remove", CHILLI))], [_add(RICE)],
                    [PREVIEW], "Done."]
    turn = client.chat("add one schezwan fried rice", chat)
    _nothing_happened(client, chat, turn, before)


def test_a_wrong_id_cannot_be_stood_in_for_by_doing_nothing(make_user, model):
    client, chat = _dairy_chat(make_user, model, BOTH)
    before = _snapshot(client)
    model.script = [[_batch(_op("set", NOODLES, 2), _op("set", "D999999", 2))],
                    [_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 1))], [PREVIEW], "Done."]
    turn = client.chat(BOTH_UP, chat)
    _nothing_happened(client, chat, turn, before)


@pytest.mark.parametrize("message", ["add the first one, the last one too", "add the first one, also the last one",
                                     "add the first one, the last one"])
def test_two_picks_without_and_are_not_reduced_to_one(make_user, model, message):
    client, chat = _dairy_chat(make_user, model, [])
    before = _snapshot(client)
    model.script = [[_add(CHILLI)], [_add(RICE)], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    _nothing_happened(client, chat, turn, before)
