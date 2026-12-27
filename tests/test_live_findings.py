"""Found by the live run of this change: what the model really did, replayed with a scripted model."""
from __future__ import annotations

import uuid

import pytest

from app.genie import nlu
from app.services import cart as cart_svc
from test_llm_planner import model  # noqa: F401
from test_stage0_final import CHILLI, NOODLES, PREVIEW, RICE, _add, _batch, _op, _snapshot, _uid


def _swap(old, new):
    return ("change_cart", {"operations": [{"action": "replace", "dish_id": old, "new_dish_id": new}]})


# a swap said in words the strict swap check does not accept, so the model's "replace" is refused first
SWAPS = ["can you trade the veg hakka noodles for a schezwan fried rice? leave the rest alone",
         "hmm, on second thought give me schezwan fried rice in place of the noodles"]


def _holding(make_user):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    return client, chat


@pytest.mark.parametrize("message", SWAPS)
def test_a_swap_resent_as_remove_and_add_is_the_same_swap(make_user, model, message):
    client, chat = _holding(make_user)
    model.script = [[_swap(NOODLES, RICE)], [_batch(_op("remove", NOODLES), _op("add", RICE, 1))], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client)[2] == [(CHILLI, 1), (RICE, 1)], (turn["text"], turn["done"]["ledger"])
    assert turn["preview"]


@pytest.mark.parametrize("half", [_add(RICE), _batch(_op("remove", NOODLES))], ids=["only-add", "only-remove"])
def test_half_of_a_refused_swap_is_not_saved_and_is_recorded(make_user, model, half):
    client, chat = _holding(make_user)
    before = _snapshot(client)
    model.script = [[_swap(NOODLES, RICE)], [half], "Done."]
    turn = client.chat(SWAPS[0], chat)
    assert _snapshot(client) == before and turn["preview"] is None
    assert [e["code"] for e in turn["done"]["ledger"]] == ["REPLACE_OR_ADD", "INCOMPLETE_CHANGE"]


@pytest.mark.parametrize("message", ["he just texted that he's cancelled. back to one of each", "one of each is plenty now"])
def test_one_of_each_lowers_both_lines(make_user, model, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 2)
    cart_svc.add(_uid(client), RICE, 2)
    model.script = [[_batch({"action": "set_total", "dish_id": NOODLES, "total_quantity": 1},
                            {"action": "set_total", "dish_id": RICE, "total_quantity": 1})], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client)[2] == [(NOODLES, 1), (RICE, 1)], (turn["text"], turn["done"]["ledger"])


@pytest.mark.parametrize("message", ["theek hai, noodles do kar do aur total batao", "make that two and show me again",
                                     "one veg hakka noodles from royal point 3, and what's the total?"])
def test_a_change_with_the_total_asked_for_is_not_a_question(server, message):
    text = nlu.normalise(message)
    assert not nlu.only_looking(message) and not nlu.is_remark(text) and not nlu.is_price_question(text)


@pytest.mark.parametrize("message", ["never mind, cancel the whole thing and clear the cart", "no thanks, empty my cart"])
def test_clearing_the_cart_is_done_while_a_preview_waits(make_user, model, message):
    client, chat = _holding(make_user)
    assert client.chat("checkout", chat)["preview"]
    turn = client.chat(message, chat)
    assert _snapshot(client)[2] == [] and not turn["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["don't clear the cart, just don't order", "should i clear the cart?",
                                     'the sign says "clear the cart"'])
def test_words_that_do_not_ask_to_clear_keep_the_cart(make_user, model, message):
    client, chat = _holding(make_user)
    client.chat("checkout", chat)
    before = _snapshot(client)
    model.script = ["Okay."]
    client.chat(message, chat)
    assert _snapshot(client) == before
