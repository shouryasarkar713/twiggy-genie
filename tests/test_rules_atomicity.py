"""The offline rules planner changes the cart under the same all-or-nothing contract as the model planner."""
from __future__ import annotations

import uuid

import pytest

from app.genie import agent
from app.services import cart as cart_svc
from helpers import call, dish
from test_stage0_final import CHILLI, NOODLES, RICE, _snapshot, _uid


def _order(client, *wanted):
    for dish_id, quantity in wanted:
        assert call(client, "add_to_cart", dish_id=dish_id, quantity=quantity)["ok"]
    preview = call(client, "preview_order", accept_over_budget=True)["preview"]
    placed = call(client, "place_order", confirmation_id=preview["confirmation_id"])
    if not placed["ok"]:
        placed = call(client, "place_order", confirmation_id=preview["confirmation_id"],
                      reconfirmation_id=placed["error"]["details"]["reconfirmation_id"])
    assert placed["ok"], placed


def test_my_usual_replaces_the_cart_in_one_write(make_user):
    client = make_user("veg", [], 5000)
    _order(client, (NOODLES, 2), (RICE, 1))
    cart_svc.add(_uid(client), CHILLI, 1)
    version = client.get("/api/cart")["version"]
    turn = client.chat("my usual", uuid.uuid4().hex)
    assert turn["preview"] and _snapshot(client)[0] == version + 1
    assert sorted(_snapshot(client)[2]) == [(NOODLES, 2), (RICE, 1)]


def test_my_usual_with_a_dish_now_ruled_out_leaves_the_cart_as_it_was(make_user):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    _order(client, (NOODLES, 2), (CHILLI, 1))
    cart_svc.add(_uid(client), RICE, 1)
    client.chat("I am allergic to dairy", chat)
    before = _snapshot(client)
    turn = client.chat("my usual", chat)
    assert _snapshot(client) == before and turn["preview"] is None, turn["text"]


def test_a_swap_is_one_write(make_user):
    client = make_user("veg", [], 5000)
    cart_svc.add(_uid(client), NOODLES, 2)
    version = client.get("/api/cart")["version"]
    turn = client.chat("swap the noodles for fried rice", uuid.uuid4().hex)
    assert _snapshot(client)[0] == version + 1, turn["text"]
    assert [q for _, q in _snapshot(client)[2]] == [2] and _snapshot(client)[2][0][0] != NOODLES


@pytest.mark.parametrize("message", ["remove the noodles and add a schezwan fried rice",
                                     "add a schezwan fried rice and remove the noodles",
                                     "make the noodles two, add a schezwan fried rice"])
def test_two_changes_in_one_message_are_not_half_done(make_user, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    before = _snapshot(client)
    turn = client.chat(message, chat)
    assert _snapshot(client) == before, turn["text"]
    assert not agent.load_state(_uid(client)["id"], chat)["pending"]


def test_accepting_another_restaurant_is_one_write(make_user):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    home = dish(city="Bengaluru", veg_type="veg", price=lambda p: p < 200)
    state = agent.load_state(_uid(client)["id"], chat)
    state["question"] = {"kind": "replace", "dish": {"id": home["id"], "name": home["name"]}, "quantity": 2, "explicit": True}
    agent.save_state(_uid(client)["id"], chat, state)
    version = client.get("/api/cart")["version"]
    client.chat("yes", chat)
    assert _snapshot(client)[0] == version + 1 and _snapshot(client)[2] == [(home["id"], 2)]


@pytest.mark.parametrize("message", [
    "remove the veg hakka noodles and get me a schezwan fried rice", "remove the veg hakka noodles and order one schezwan fried rice",
    "remove the veg hakka noodles and i want a schezwan fried rice", "can you remove the noodles and add a schezwan fried rice",
    "i want you to remove the noodles and add a schezwan fried rice",
    "get me a schezwan fried rice and remove the veg hakka noodles",
    "veg hakka noodles hata do aur ek schezwan fried rice bhi"])
def test_taking_out_and_putting_in_is_never_half_done(make_user, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    before = _snapshot(client)
    turn = client.chat(message, chat)
    assert _snapshot(client) == before, turn["text"]


@pytest.mark.parametrize("message", [
    "take the veg hakka noodles out and add a schezwan fried rice",
    "get rid of the veg hakka noodles and add a schezwan fried rice",
    "veg hakka noodles 2 kar do aur ek schezwan fried rice bhi",
    "noodles do kar do aur ek schezwan fried rice bhi"])
def test_more_ways_of_asking_two_changes_are_not_half_done(make_user, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    before = _snapshot(client)
    turn = client.chat(message, chat)
    assert _snapshot(client) == before, turn["text"]


@pytest.mark.parametrize("message", ["remove the veg hakka noodles from my order", "please delete the veg hakka noodles from the order"])
def test_a_plain_removal_from_the_order_is_still_done(make_user, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    client.chat(message, chat)
    assert _snapshot(client)[2] == [(CHILLI, 1)]
