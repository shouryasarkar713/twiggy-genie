"""Order claims need a transaction event; dish recommendations need a tool result.
The model here is a scripted stand-in; the server, tools and checks are real."""
import uuid

import pytest

from helpers import DISHES, RESTAURANTS, call, dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie.grounding import NO_ALTERNATIVE, PLACED_CORRECTION

BY_ID = {d["id"]: d for d in DISHES}
ON_A_MENU = {d["name"].split(" (")[0].lower() for d in DISHES}


def says(text):
    return [delta(content=text), usage(1, 1)]


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def placed_order(client):
    good = dish(veg_type="veg", price=lambda p: p < 150)
    assert call(client, "add_to_cart", dish_id=good["id"])["ok"]
    confirmation = call(client, "preview_order")["preview"]["confirmation_id"]
    return call(client, "place_order", confirmation_id=confirmation)["order"]


@pytest.mark.parametrize("tool,claim", [
    ("track_order", "Your order has been placed!"),
    ("get_order_history", "Your new order has been placed successfully."),
    ("track_order", "I've cancelled your order."),
    ("track_order", "Your order has been cancelled."),
    ("get_order_history", "Done, the order is cancelled."),
])
def test_looking_at_orders_authorises_no_claim(make_user, model, tool, claim):
    client = make_user()
    order = placed_order(client)
    model.script = [does(tool, {"order_id": order["id"]} if tool == "track_order" else {}), says(claim)]
    turn = client.chat("how is my food", uuid.uuid4().hex)
    assert PLACED_CORRECTION in turn["text"] and claim not in turn["text"]
    assert turn["done"]["actions"] == []
    assert client.get("/api/orders")["orders"][0]["status"] != "CANCELLED"


def test_a_preview_is_not_a_placement(make_user, model):
    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [does("add_to_cart", {"dish_id": good["id"]}), does("preview_order", {}), says("Order placed!")]
    turn = client.chat("a snack", uuid.uuid4().hex)
    assert PLACED_CORRECTION in turn["text"] and "Order placed!" not in turn["text"] and client.get("/api/orders")["orders"] == []


def test_a_failed_placement_authorises_no_claim(make_user, model):
    client = make_user()
    model.script = [does("place_order", {"confirmation_id": "cnf_made_up"}), says("Your order has been placed.")]
    turn = client.chat("yes", uuid.uuid4().hex)
    assert PLACED_CORRECTION in turn["text"] and client.get("/api/orders")["orders"] == []


def test_a_real_placement_is_confirmed_by_code(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [does("add_to_cart", {"dish_id": good["id"]}), says("Say yes.")]
    client.chat("a snack", conversation)
    turn = client.chat("yes", conversation)
    assert "Order placed!" in turn["text"] and turn["done"]["actions"][0]["type"] == "order_placed"


def test_a_real_cancellation_may_be_reported(make_user, model):
    client = make_user()
    order = placed_order(client)
    model.script = [does("cancel_order", {"order_id": order["id"]}), says("I've cancelled your order.")]
    turn = client.chat("cancel my order", uuid.uuid4().hex)
    assert "I've cancelled your order." in turn["text"] and turn["done"]["actions"] == [{"type": "order_cancelled", "order_id": order["id"]}]


def test_a_failed_cancellation_may_not(make_user, model):
    client = make_user()
    model.script = [does("cancel_order", {"order_id": "ord_missing"}), says("I've cancelled your order.")]
    turn = client.chat("cancel my order", uuid.uuid4().hex)
    assert PLACED_CORRECTION in turn["text"] and turn["done"]["actions"] == []


# --- menu grounding ----------------------------------------------------------
def test_invented_alternatives_are_removed_and_real_ones_offered(make_user, model):
    client = make_user("veg", ["peanut"])
    model.script = [does("search_restaurants", {"dish_query": "chikki"}),
                    says("We don't have peanut chikki for you. Would you like sesame chikki or jaggery chikki instead? "
                         "I could also get vegetable korma, chana masala or jalebi.")]
    turn = client.chat("why is there no peanut chikki?", uuid.uuid4().hex)
    lowered = turn["text"].lower()
    for invented in ("sesame", "jaggery", "korma", "chana masala", "jalebi"):
        assert invented not in lowered
    assert "we don't have peanut chikki" in lowered and NO_ALTERNATIVE in turn["text"]


def test_verified_dishes_may_be_named_at_their_own_restaurant_only(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    found = call(client, "search_restaurants", limit=8)["restaurants"]
    here, other = found[0], next(r for r in found[1:] if r["matching_dishes"][0]["name"] != found[0]["matching_dishes"][0]["name"])
    name = here["matching_dishes"][0]["name"]
    elsewhere = next(r["name"] for r in found[1:] if name.split(" (")[0] not in {d["name"].split(" (")[0] for d in r["matching_dishes"]})
    model.script = [does("search_restaurants", {}), says(f"Try the {name} at {here['name']}. ")]
    assert f"Try the {name} at {here['name']}." in client.chat("something nice for dinner", conversation)["text"]
    model.script = [says(f"The {name} at {elsewhere} is also good. ")]
    assert elsewhere not in client.chat("anywhere else?", conversation)["text"]


@pytest.mark.parametrize("claim", [
    "Get the Paneer Butter Masala, it is great.",            # real dish name, but no tool returned it in this chat
    "Spice Palace 404 does a lovely thali.",                 # restaurant that does not exist
    "It costs only ₹7.",                                     # price no tool reported
    "It is steamed rice cakes served with coconut chutney.",  # ingredients the data does not record
])
def test_unsupported_statements_are_removed(make_user, model, claim):
    model.script = [says(claim)]
    turn = make_user().chat("hello there", uuid.uuid4().hex)
    assert claim not in turn["text"]


def test_an_unsafe_dish_cannot_be_recommended_after_an_allergy(make_user, model):
    client, conversation = make_user("veg", budget=2000), uuid.uuid4().hex
    dairy = dish(veg_type="veg", allergens=lambda a: "dairy" in a)
    restaurant = RESTAURANTS[dairy["restaurant_id"]]["name"]
    model.script = [does("get_menu", {"restaurant_id": dairy["restaurant_id"]}), says(f"They have {dairy['name']}. ")]
    assert dairy["name"] in client.chat("what is on the menu there", conversation)["text"]
    model.script = [says(f"Have the {dairy['name']} at {restaurant}. ")]
    turn = client.chat("I am allergic to dairy, what should I have?", conversation)
    assert f"Have the {dairy['name']}" not in turn["text"]


def test_only_looking_blocks_the_model_from_adding(make_user, model):
    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [does("add_to_cart", {"dish_id": good["id"]}), says("Here are some options.")]
    client.chat("show me some dosa options but don't add anything yet", uuid.uuid4().hex)
    assert client.get("/api/cart")["items"] == []


def test_a_follow_up_about_removed_items_goes_with_them(make_user, model):
    model.script = [says("We have nothing like that. I can look for sesame chikki or dry fruit ladoo.\nWould you like me to check for those?")]
    text = make_user().chat("peanut chikki", uuid.uuid4().hex)["text"]
    assert "those" not in text and "We have nothing like that." in text


@pytest.mark.parametrize("message,sentence", [
    ("order 10 paneer biryanis for the office", "We don't have paneer biryani on the menu right now."),
    ("I'd like a paneer tikka", "We don't have paneer tikka on the app right now."),
    ("anything sweet but I can't have milk", "The available dairy-free vegetarian options are all savory (dosas, idlis, biryanis, khichdi, chaats, etc.)."),
    ("a snack", "I checked every open place and the other rice options are not available."),
    ("lunch", "Would you like a warm curry or some different noodles instead?"),
])
def test_true_statements_are_not_removed(server, message, sentence):
    from app import rules
    from app.genie.grounding import Guard

    guard = Guard(message=message, restrictions=rules.Restrictions("veg"), grounded=[], amounts=set(), events=[],
                  cancelled_order_seen=lambda: False, open_now=True)
    assert guard.check(sentence) is None


def test_nothing_after_a_false_claim_is_shown_and_a_real_preview_replaces_it(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [does("add_to_cart", {"dish_id": good["id"]}), says("Say yes.")]
    client.chat("a snack", conversation)
    model.script = [says("No problem.")]
    client.chat("don't order", conversation)  # a refusal retires the preview; "not yet" would keep it
    model.script = [says("Your order has been placed! You'll receive the order ID shortly. It arrives in 15 minutes.")]
    turn = client.chat("yes", conversation)
    assert PLACED_CORRECTION in turn["text"] and "order ID shortly" not in turn["text"] and turn["preview"]
    assert client.chat("yes", conversation)["order"]
