"""Defects found by the fresh hold-out llm_r11_holdout3 (the failed report is kept under evals/results/nvidia)."""
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import model  # noqa: F401
from test_review3 import cancelled, cart, does, dosa, order, says

from app.genie import nlu


@pytest.mark.parametrize("message", ["eggs give me hives, they are my favourite thing", "no egg please", "I never eat egg"])
def test_refusing_a_food_is_still_a_restriction(server, message):
    assert "egg" in nlu.parse(message).allergens


def test_a_doubtful_mention_is_asked_about_and_nothing_is_offered(make_user):
    client = make_user("eggetarian", [], 900)
    reply = client.chat("egg something something, one egg biryani", uuid.uuid4().hex)
    text = str(reply)
    assert "conflicts with your egg restriction" not in text
    assert cart(client) == []


@pytest.mark.parametrize("message", ["yes, order it now", "yes, place the order", "place it now please"])
def test_consent_with_a_trailing_word(message):
    assert nlu.is_yes(message)


@pytest.mark.parametrize("message", ["not now", "ok now", "yes but not now", "yes, make it two now", "order it now?"])
def test_other_messages_are_not_consent(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("message", ["actually cancel that order", "oh cancel my order"])
def test_cancelling_after_a_change_of_mind(message):
    assert nlu.wants_cancel(message)


def test_asking_to_put_a_recommendation_in_the_order_is_not_just_looking():
    assert not nlu.only_looking("pick me a light salad you'd recommend and put it in my order")


@pytest.mark.parametrize("message", ["no, two is enough", "two is enough", "bas do"])
def test_a_smaller_stated_number_lowers_the_line(make_user, model, message):
    client = make_user("veg", [], 90000)
    item = dosa()
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 3}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 2}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 2)]


def test_the_number_asked_for_survives_choosing_an_option(make_user, model):
    client = make_user("veg", [], 90000)
    item, chat = dosa(), uuid.uuid4().hex
    model.script = [says("We have these. Which one?"), does("add_to_cart", {"dish_id": item["id"], "quantity": 10}), says("Done.")]
    client.chat("order 10 dosas for the office", chat)
    client.chat("the first one", chat)
    assert cart(client) == [(item["id"], 10)]


@pytest.mark.parametrize("message", [
    "peanuts are my favourite but i'm allergic to them", "peanuts are my favourite, sadly they give me hives",
    "nothing against peanuts, but i'm allergic", "peanuts are my least favourite", "my brother has no problem with peanuts but i do",
    "it is not true that i have no problem with peanuts", "no problem with peanuts? not for me",
    "i wish i could say i have no problem with peanuts",
])
def test_a_welcoming_phrase_that_is_taken_back_keeps_the_allergy(server, message):
    assert "peanut" in nlu.parse(message).allergens


@pytest.mark.parametrize("message", ["egg fry mat dena", "egg curry, it gives me hives"])
def test_a_refused_egg_dish_records_egg(server, message):
    assert "egg" in nlu.parse(message).allergens


@pytest.mark.parametrize("message", ["actually cancel it", "oh cancel that", "sorry cancel that", "cancel that",
                                     "cancel it please", "actually cancel that order"])
def test_cancel_with_a_preview_waiting_leaves_placed_orders_alone(make_user, message):
    client, chat = make_user("veg", [], 9000), uuid.uuid4().hex
    placed = order(client, dosa())
    client.chat("get me one masala dosa", chat)
    client.chat(message, chat)
    assert placed not in cancelled(client)


@pytest.mark.parametrize("message, start, quantity", [
    ("is one enough for two people?", 4, 1), ("what did i order 2 days ago?", 6, 2),
])
def test_a_question_lowers_nothing(make_user, model, message, start, quantity):
    client = make_user("veg", [], 90000)
    item = dosa()
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": start}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": quantity}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], start)]


@pytest.mark.parametrize("message", ["yes but just one", "ok only one please"])
def test_an_earlier_number_is_not_used_over_a_new_one(make_user, model, message):
    client = make_user("veg", [], 90000)
    item, chat = dosa(), uuid.uuid4().hex
    model.script = [says("Which one?"), does("add_to_cart", {"dish_id": item["id"], "quantity": 10}), says("Done.")]
    client.chat("order 10 dosas", chat)
    client.chat(message, chat)
    assert cart(client) == []


@pytest.mark.parametrize("message", [
    "should i put it in my cart?", "show me dosas, i will decide later whether to put it in my order",
    "before you put it in my cart, show me dosa options",
])
def test_talking_about_putting_it_in_the_cart_is_only_looking(message):
    assert nlu.only_looking(message)


@pytest.mark.parametrize("message", [
    "peanuts are my favourite, sadly i can never eat them", "peanuts are my favourite so i must skip them",
    "peanuts are my favourite, par mujhe mana hai", "peanuts are my favourite. doctor said no",
    "peanuts are my sons favourite, keep them away from me", "nothing against peanuts, i just stay off them",
    "nothing against peanuts, my body disagrees", "no problem with peanuts for my wife, i avoid them",
    "i never said no to peanuts. my doctor did",
])
def test_praise_for_a_food_never_clears_it(server, message):
    assert "peanut" in nlu.parse(message).allergens


def test_a_complaint_about_a_fish_dish_records_fish(server):
    assert "fish" in nlu.parse("fish fry, they give me hives").allergens


@pytest.mark.parametrize("message, quantity", [
    ("is the total less than 500?", 0), ("is there any different dessert?", 0), ("ek kaafi nahi hoga", 1),
])
def test_neither_a_question_nor_not_enough_takes_food_away(make_user, model, message, quantity):
    client = make_user("veg", [], 90000)
    item = dosa()
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 4}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": quantity}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 4)]


@pytest.mark.parametrize("message", ["haan, sirf do", "ok, half that", "ok but not that many", "sure, just a pair", "yes but fewer"])
def test_only_a_bare_choice_carries_the_number_over(make_user, model, message):
    client = make_user("veg", [], 90000)
    item, chat = dosa(), uuid.uuid4().hex
    model.script = [says("Which one?"), does("add_to_cart", {"dish_id": item["id"], "quantity": 10}), says("Done.")]
    client.chat("order 10 dosas", chat)
    client.chat(message, chat)
    assert cart(client) == []


@pytest.mark.parametrize("message, food", [
    ("fish fry? i'm allergic", "fish"), ("fish curry, that stuff gives me a rash", "fish"), ("peanut chikki, can't have it", "peanut"),
])
def test_a_complaint_that_names_only_a_dish_records_the_food(server, message, food):
    assert food in nlu.parse(message).allergens


def test_saying_there_is_no_allergy_records_none(server):
    assert nlu.parse("no allergies, peanut chikki please").allergens == []


@pytest.mark.parametrize("message", [
    "so is the total less than 500?", "can you tell me if it is less than 500?", "total less than 500?", "any different dessert?",
    "total less than 500",
])
def test_asking_about_the_total_takes_nothing_away(make_user, model, message):
    client = make_user("veg", [], 90000)
    item = dosa()
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 4}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 4)]


def test_a_polite_question_that_says_remove_still_removes(make_user, model):
    client = make_user("veg", [], 90000)
    item = dosa()
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 2})
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("Done.")]
    client.chat("can you remove the dosa?", uuid.uuid4().hex)
    assert cart(client) == []
