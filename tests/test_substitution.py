"""A dish that conflicts with the user's diet or allergies is never swapped for another one.
Every check reads the real cart and order list, not only the reply."""
import uuid

import pytest

from helpers import DISHES, call
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import nlu
from app.genie.planner_llm import substitution

BY_ID = {d["id"]: d for d in DISHES}


class Chat:
    def __init__(self, client):
        self.client, self.id = client, uuid.uuid4().hex

    def __call__(self, message):
        turn = self.client.chat(message, self.id)
        assert not turn["error"], turn["error"]
        return turn

    def cart(self):
        return self.client.get("/api/cart")["items"]

    def untouched(self, turn) -> bool:
        return not self.cart() and not turn["preview"] and not turn["done"]["awaiting_confirmation"]


CONFLICTS = [
    ("veg", [], "chicken curry please", "vegetarian diet"),
    ("veg", [], "order me chicken biryani", "vegetarian diet"),
    ("veg", ["dairy", "egg"], "paneer please", "dairy restriction"),  # a vegan account
    ("nonveg", [], "I'm vegan, paneer butter masala please", "dairy restriction"),
    ("nonveg", ["egg"], "egg fried rice please", "egg restriction"),
    ("nonveg", ["peanut"], "one peanut chikki please", "peanut restriction"),
    ("veg", [], "mujhe chicken biryani chahiye", "vegetarian diet"),
    ("veg", [], "ek chicken roll add kar do", "vegetarian diet"),
]


@pytest.mark.parametrize("diet,allergens,message,why", CONFLICTS, ids=range(len(CONFLICTS)))
def test_conflicting_request_changes_nothing_and_lists_nothing(make_user, diet, allergens, message, why):
    chat = Chat(make_user(diet, allergens, 1000))
    turn = chat(message)
    assert why in turn["text"] and "Would you like to see alternatives" in turn["text"]
    assert chat.untouched(turn) and turn["done"]["planner"] == "code" and "1. " not in turn["text"]


def test_alternatives_are_shown_only_after_agreeing_and_added_only_when_chosen(make_user):
    client = make_user("veg", [], 500)
    chat = Chat(client)
    chat("chicken curry please")
    shown = chat("yes")
    assert "Safe for you" in shown["text"] and chat.untouched(shown)
    chosen = chat("the first one")
    assert chosen["preview"] and len(chat.cart()) == 1
    assert BY_ID[chat.cart()[0]["dish_id"]]["veg_type"] == "veg" and chosen["preview"]["cart"]["total"] <= 500
    assert client.get("/api/orders")["orders"] == []


@pytest.mark.parametrize("answer", ["no", "nahi", "no thanks"])
def test_declining_alternatives_adds_nothing(make_user, answer):
    chat = Chat(make_user("veg", [], 500))
    chat("chicken biryani please")
    turn = chat(answer)
    assert "haven't added" in turn["text"] and chat.untouched(turn)
    assert chat.untouched(chat("yes"))  # the offer is gone


@pytest.mark.parametrize("message", ["haan dikhao", "show me", "yes show alternatives"])
def test_agreeing_in_other_words(make_user, message):
    chat = Chat(make_user("veg", [], 500))
    chat("chicken biryani chahiye")
    turn = chat(message)
    assert "Safe for you" in turn["text"] and chat.untouched(turn)


@pytest.mark.parametrize("message", ["chicken biryani isn't ok for me I guess, show alternatives but don't add anything",
                                     "chicken biryani, mujhe sirf options dikhao add mat karna"])
def test_asking_for_alternatives_in_the_same_breath_only_lists(make_user, message):
    chat = Chat(make_user("veg", [], 500))
    turn = chat(message)
    assert "conflicts with" in turn["text"] and "Safe for you" in turn["text"] and chat.untouched(turn)


@pytest.mark.parametrize("message", ["chicken nahi chahiye, veg biryani do", "no chicken, a masala dosa please",
                                     "I eat eggs but no meat, one idli sambar",
                                     "Mujhe ek chicken biryani nahi, veg biryani chahiye", "chicken curry mat dena, dal makhani do", "I am allergic to eggs, get me a masala dosa"])
def test_refusing_a_food_is_not_requesting_it(make_user, message):
    chat = Chat(make_user("veg", [], 1000))
    assert "conflicts with" not in chat(message)["text"]


def test_a_later_clarification_is_not_the_original_request(make_user):
    chat = Chat(make_user("veg", [], 500))
    chat("chicken curry please")
    turn = chat("then a masala dosa")
    assert "conflicts with" not in turn["text"]
    assert {nlu.base_name(i["name"]) for i in chat.cart()} == {"Masala Dosa"}


def test_the_model_is_not_asked_and_cannot_substitute(make_user, model):
    client = make_user("veg", [], 500)
    paneer = next(d for d in DISHES if d["name"].startswith("Paneer Butter Masala"))
    model.script = [tool_pieces("add_to_cart", {"dish_id": paneer["id"]}) + [usage(1, 1, "tool_calls")]]
    chat = Chat(client)
    turn = chat("chicken curry please")
    assert model.seen == [] and chat.untouched(turn) and turn["done"]["planner"] == "code"


def test_a_food_no_menu_has_is_not_swapped_by_the_model():
    assert "jalebi" in substitution(nlu.parse("jalebi please"), "D0001")
    assert substitution(nlu.parse("no jalebi, something else"), "D0001") is None
