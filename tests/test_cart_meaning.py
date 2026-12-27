"""What a message asks of the cart: adding against setting the total, taking away, and looking against ordering.

Every expected value is written by hand from what a person means, not taken from the code's output."""
from __future__ import annotations

import uuid

import pytest

from app.genie import agent, cart_commands, conflicts, nlu
from app.services import cart as cart_svc
from helpers import DISHES
from test_llm_planner import model  # noqa: F401
from test_stage0_final import CHILLI, NOODLES, PREVIEW, RICE, _add, _batch, _op, _snapshot, _uid

MORE = ["add two more veg hakka noodles", "two more veg hakka noodles", "another two plates of veg hakka noodles",
        "add 2 veg hakka noodles", "veg hakka noodles do aur daal do", "aur do plate veg hakka noodles",
        "veg hakka noodles 2 aur mangwa lo", "extra two veg hakka noodles", "वेज हक्का नूडल्स दो और डाल दीजिए",
        "और दो प्लेट वेज हक्का नूडल्स"]
TOTAL = ["make the veg hakka noodles two", "veg hakka noodles two in total", "keep the veg hakka noodles at two",
         "just two veg hakka noodles", "veg hakka noodles do kar do", "veg hakka noodles sirf do plate",
         "veg hakka noodles do hi rakho", "वेज हक्का नूडल्स दो कर दीजिए", "वेज हक्का नूडल्स सिर्फ़ दो प्लेट",
         "two of each, please"]
UNCLEAR = ["two veg hakka noodles as well", "veg hakka noodles bhi do plate",
           "aur veg hakka noodles bhi do plate", "वेज हक्का नूडल्स भी दो प्लेट", "veg hakka noodles too, two",
           "daal makhani bhi do plate"]


@pytest.mark.parametrize("message, meaning", [(m, "more") for m in MORE] + [(m, "total") for m in TOTAL]
                         + [(m, None) for m in UNCLEAR])
def test_how_a_number_is_meant(server, message, meaning):
    assert nlu.count_reading(message) == meaning


@pytest.mark.parametrize("message", UNCLEAR)
def test_the_unclear_ones_are_the_ones_asked_about(server, message):
    assert nlu.count_unclear(message)


@pytest.mark.parametrize("message", MORE + TOTAL + [
    "actually one veg hakka noodles will do", "can we settle on two", "i reckon a pair is too much, one is fine for me",
    "one veg hakka noodles is enough for me", "i think i can manage with one", "two veg hakka noodles, that should cover it",
    "veg hakka noodles two plates", "2 veg hakka noodles"])
def test_wording_that_says_what_to_do_with_the_number_is_not_questioned(server, message):
    assert not nlu.count_unclear(message)


def _holding_one(make_user):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    return client, chat


@pytest.mark.parametrize("message", ["veg hakka noodles bhi do plate", "two veg hakka noodles as well"])
@pytest.mark.parametrize("guess", [_add(NOODLES, 2), _batch({"action": "set_total", "dish_id": NOODLES, "total_quantity": 2})],
                         ids=["adds", "sets"])
def test_an_unclear_number_is_asked_about_not_guessed(make_user, model, message, guess):
    client, chat = _holding_one(make_user)
    before = _snapshot(client)
    model.script = [[guess], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client) == before and turn["preview"] is None and not turn["done"]["awaiting_confirmation"]
    assert "2 in total" in turn["text"] and "2 more" in turn["text"]


@pytest.mark.parametrize("reply, quantity", [("2 in total", 2), ("2 more", 3), ("do aur", 3), ("total do hi", 2)])
def test_the_answer_to_that_question_is_carried_out_by_code(make_user, model, reply, quantity):
    client, chat = _holding_one(make_user)
    model.script = [[_add(NOODLES, 2)], "Done."]
    client.chat("veg hakka noodles bhi do plate", chat)
    calls = len(model.requests)
    turn = client.chat(reply, chat)
    assert _snapshot(client)[2] == [(NOODLES, quantity)] and turn["preview"] and len(model.requests) == calls, turn["text"]


@pytest.mark.parametrize("message, call, quantity", [
    ("add two more veg hakka noodles", _add(NOODLES, 2), 3),
    ("make the veg hakka noodles two", _batch({"action": "set_total", "dish_id": NOODLES, "total_quantity": 2}), 2),
    ("veg hakka noodles do kar do", _batch(_op("set", NOODLES, 2)), 2),
])
def test_clear_wording_is_carried_out_and_ordered_as_it_was(make_user, model, message, call, quantity):
    client, chat = _holding_one(make_user)
    model.script = [[call], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client)[2] == [(NOODLES, quantity)], (turn["text"], turn["done"]["ledger"])
    order = client.chat("yes, place it", chat)["order"]
    assert [(i["dish_id"], i["quantity"]) for i in order["items"]] == [(NOODLES, quantity)]


@pytest.mark.parametrize("action, field", [("add", "total_quantity"), ("set_total", "quantity_to_add")])
def test_a_number_in_the_other_actions_field_is_not_read(make_user, model, action, field):
    client, chat = _holding_one(make_user)
    before = _snapshot(client)
    model.script = [[_batch({"action": action, "dish_id": NOODLES, field: 3})], "Done."]
    client.chat("kindly take the veg hakka noodles up to 3", chat)
    assert _snapshot(client) == before


# --- an order with the total asked for is an order; a price question is not -----------------------------------------
ORDERS = ["line up two veg hakka noodles and show me the price", "a pani puri then, and show me the total",
          "two schezwan fried rice instead, and tell me the total", "then two gulab jamun, and what's the total?",
          "add three vada pav and tell me the total. i'm not ordering yet", "masala dosa, one plate. let me see the total",
          "okay, one jeera rice and show me the bill"]
NOT_ORDERS = ["how much are two gulab jamun?", "what's the price of two veg hakka noodles", "show me the total for one dosa",
              "don't add anything, just tell me the total for two pani puri", "if i take two vada pav what's the total",
              "show me veg hakka noodles options and prices"]


@pytest.mark.parametrize("message", ORDERS)
def test_an_order_with_its_total_is_not_looking(server, message):
    text = nlu.normalise(message)
    assert not nlu.only_looking(message) and not nlu.is_remark(text) and not nlu.is_price_question(text)


@pytest.mark.parametrize("message", NOT_ORDERS)
def test_a_price_question_is_still_not_an_order(server, message):
    assert not nlu.orders_and_asks_total(nlu.normalise(message))


def test_a_greeting_does_not_turn_a_question_into_an_order(server):
    assert nlu.is_remark(nlu.normalise("Hello! What Jain food can I get for dinner?"))


# --- asking for fewer, in the user's own words, lowers the line ------------------------------------------------------
LOWER = ["one rice is enough after all", "ek kaafi hai actually", "arre three zyada ho jayega, do hi rakh",
         "rahul can't come, so one less", "neha nahi aa rahi, do hi rakho", "back to two of each",
         "एक ही प्लेट रखिए और बिल दिखाइए", "three is too many, keep two", "do hi rakh"]


@pytest.mark.parametrize("message", LOWER)
def test_fewer_is_heard(make_user, model, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), RICE, 3)
    two = any(w in message for w in ("do hi", "two", "one less"))
    wanted = 2 if two else 1
    model.script = [[_batch({"action": "set_total", "dish_id": RICE, "total_quantity": wanted})], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client)[2] == [(RICE, wanted)], (turn["text"], turn["done"]["ledger"])


@pytest.mark.parametrize("message", ["don't reduce the rice", "one rice was enough yesterday", "is one rice enough?",
                                     "rahul can't come, don't change anything"])
def test_words_that_do_not_ask_for_fewer_change_nothing(make_user, model, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), RICE, 3)
    before = _snapshot(client)
    model.script = [[_batch({"action": "set_total", "dish_id": RICE, "total_quantity": 1})], "Okay."]
    client.chat(message, chat)
    assert _snapshot(client) == before


def test_dropping_one_leaves_the_others(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 2)
    cart_svc.add(_uid(client), RICE, 1)
    client.chat("drop one noodles", chat)
    assert _snapshot(client)[2] == [(NOODLES, 1), (RICE, 1)]
    client.chat("drop one noodles", chat)
    assert _snapshot(client)[2] == [(RICE, 1)]


def test_instead_of_a_refused_dish_keeps_what_is_in_the_cart(make_user, model):
    client, chat = make_user("veg", ["dairy"], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    agent.save_state(_uid(client)["id"], chat, {**agent._new_state(), "instead_next": True})  # as after a refusal
    model.script = [[_batch(_op("remove", NOODLES), _op("add", RICE, 1))], [_add(RICE)], [PREVIEW], "Done."]
    turn = client.chat("add a schezwan fried rice instead", chat)
    assert _snapshot(client)[2] == [(NOODLES, 1), (RICE, 1)], (turn["text"], turn["done"]["ledger"])


@pytest.mark.parametrize("message", ["pav bhaji rehne do. dosa do kar do", "pav bhaji chhod do, dosa do",
                                     "forget the pav bhaji, two dosa"])
def test_a_dish_that_is_let_go_raises_no_conflict(server, message):
    user = {"diet": "veg", "allergens": [], "city": "Bengaluru", "default_budget": 900}
    assert conflicts.find(user, {"allergens": ["gluten"]}, nlu.parse(message)) is None


@pytest.mark.parametrize("message", ["दाल मखनी हटाकर कड़ाही पनीर कर दीजिए", "दाल मखनी की जगह एक कड़ाही पनीर रखिए",
                                     "dal makhani hata kar kadai paneer kar do"])
def test_a_hindi_swap_is_read_as_a_swap(server, message):
    assert cart_commands.is_swap_instruction(message)


@pytest.mark.parametrize("message, dishes", [("दो मसाला डोसा और एक मेदू वड़ा", {"Masala Dosa", "Medu Vada"}),
                                             ("एक मेदु वड़ा", {"Medu Vada"})])
def test_a_dish_named_in_devanagari_is_recognised(server, message, dishes):
    text = nlu.parse(message).text
    assert all(d.lower() in text for d in dishes), text


# --- found by the independent review of this change ----------------------------------------------------------------
NOT_ANSWERS = ["rehne do", "keep it", "just checkout", "only show the cart", "leave it, just show the total",
               "bas order kar do", "total", "what is the total", "no", "haan"]


@pytest.mark.parametrize("reply", NOT_ANSWERS)
def test_a_reply_that_does_not_say_which_changes_nothing(make_user, model, reply):
    client, chat = _holding_one(make_user)
    model.script = [[_add(NOODLES, 2)], "Done."]
    client.chat("veg hakka noodles bhi do plate", chat)
    before = _snapshot(client)
    model.script = ["Okay."]
    turn = client.chat(reply, chat)
    assert _snapshot(client) == before, turn["text"]


@pytest.mark.parametrize("message", [
    "skip the explanation and tell me what is in my cart", "skip the preview and just order it",
    "let's not skip the noodles, what is my total?", "skip the small talk, show my order"])
def test_skipping_something_else_removes_no_dish(make_user, model, message):
    client, chat = _holding_one(make_user)
    before = _snapshot(client)
    model.script = [[_batch(_op("remove", NOODLES))], "Done."]
    client.chat(message, chat)
    assert _snapshot(client) == before


def test_skipping_a_named_dish_removes_it(make_user, model):
    client, chat = _holding_one(make_user)
    cart_svc.add(_uid(client), RICE, 1)
    model.script = [[_batch(_op("remove", RICE))], [PREVIEW], "Done."]
    client.chat("skip the schezwan fried rice", chat)
    assert _snapshot(client)[2] == [(NOODLES, 1)]


@pytest.mark.parametrize("message", [
    "two veg hakka noodles? tell me the price", "one plate veg hakka noodles. tell me the price",
    "a veg hakka noodles, tell me the price", "two veg hakka noodles, what's the total going to be"])
def test_a_price_question_adds_nothing(make_user, model, message):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    model.script = [[_add(NOODLES, 2 if "two" in message else 1)], [PREVIEW], "Done."]
    turn = client.chat(message, chat)
    assert _snapshot(client) == (0, None, []) and not turn["done"]["awaiting_confirmation"], turn["text"]


def test_skipping_an_ingredient_that_shares_a_word_removes_no_dish(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), RICE, 1)
    before = _snapshot(client)
    model.script = [[_batch(_op("remove", RICE))], "Done."]
    client.chat("skip the schezwan sauce, show my order", chat)
    assert _snapshot(client) == before
