"""Multi-turn conversations with the built-in planner, through the real chat endpoint and MCP server."""
import uuid

from helpers import DISHES

BY_ID = {d["id"]: d for d in DISHES}


class Chat:
    def __init__(self, client):
        self.client, self.id = client, uuid.uuid4().hex

    def __call__(self, message):
        turn = self.client.chat(message, self.id)
        assert not turn["error"], turn["error"]
        return turn

    def cart(self):
        return self.client.get("/api/cart")

    def orders(self):
        return self.client.get("/api/orders")["orders"]


def test_order_edit_confirm_track_cancel(make_user):
    chat = Chat(make_user("veg", ["peanut"], 500))
    first = chat("order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian")
    item = BY_ID[chat.cart()["items"][0]["dish_id"]]
    assert item["spice_level"] >= 3 and item["veg_type"] == "veg" and "peanut" not in item["allergens"]
    assert first["preview"]["cart"]["total"] <= 300 and first["preview"]["cart"]["eta_minutes"] <= 30
    assert first["done"]["awaiting_confirmation"] and not chat.orders()

    two = chat("make it two")
    assert chat.cart()["items"][0]["quantity"] == 2 and two["preview"]["cart"]["total"] <= 300 and not chat.orders()

    placed = chat("yes")
    assert placed["order"] and len(chat.orders()) == 1
    assert "placed" in chat("track my order")["text"].lower() or "accepted" in chat("track my order")["text"].lower()
    assert "Cancelled" in chat("cancel my order")["text"]
    assert chat.orders()[0]["status"] == "CANCELLED"


def test_qualified_yes_does_not_order(make_user):
    chat = Chat(make_user(budget=2000))
    chat("masala dosa")
    chat("yes but make it two")
    assert not chat.orders()


def test_yes_without_preview_does_not_order(make_user):
    chat = Chat(make_user())
    chat("yes")
    assert not chat.orders() and not chat.cart()["items"]


def test_preview_is_withdrawn_by_another_message(make_user):
    chat = Chat(make_user())
    chat("masala dosa")
    chat("what will arrive fastest?")
    chat("no")
    assert not chat.orders()


def test_clarifies_instead_of_guessing(make_user):
    for message in ("something nice", "make it two"):
        chat = Chat(make_user())
        turn = chat(message)
        assert "?" in turn["text"] and turn["text"].count("?") == 1 and not chat.cart()["items"]


def test_remove_last_and_swap_for_less_spicy(make_user):
    chat = Chat(make_user("veg", budget=3000))
    chat("chilli paneer")
    before = chat.cart()["items"][0]
    swapped = chat("swap the paneer for something less spicy")
    items = chat.cart()["items"]
    assert len(items) == 1 and items[0]["spice_level"] < before["spice_level"] and swapped["preview"]
    chat("remove the last item")
    assert chat.cart()["items"] == []


def test_show_cart_and_quantity_budget_warning(make_user):
    chat = Chat(make_user(budget=400, city="Mumbai"))  # Bengaluru has no biryani in the dataset
    turn = chat("order 10 paneer biryanis for the office")
    assert chat.cart()["items"][0]["quantity"] == 10 and turn["preview"]["needs_reconfirmation"]
    assert "Total" in chat("show me my cart")["text"]
    chat("checkout")
    again = chat("yes")
    assert not chat.orders() and "once more" in again["text"]
    chat("yes")
    assert len(chat.orders()) == 1


def test_allergy_said_in_chat_is_enforced_for_the_whole_conversation(make_user):
    chat = Chat(make_user("nonveg", budget=2000))
    chat("I am allergic to shellfish, show me something for dinner")
    turn = chat("I want prawn curry")
    assert "can't offer" in turn["text"]
    for item in chat.cart()["items"]:
        assert "shellfish" not in item["allergens"]
    args = [e["args"] for e in turn["events"] if e["type"] == "tool_call"]
    assert args and all(a.get("exclude_allergens") == ["shellfish"] for a in args)


def test_offers_alternatives_and_adds_only_when_asked(make_user):
    chat = Chat(make_user("nonveg", ["egg"], 1000))
    turn = chat("egg fried rice please")
    assert "conflicts with your egg restriction" in turn["text"] and not chat.cart()["items"]
    assert "1. " not in turn["text"]  # nothing is listed until the user asks to see it
    assert "Safe for you" in chat("yes")["text"] and not chat.cart()["items"]
    chat("the first one")
    assert "egg" not in chat.cart()["items"][0]["allergens"]


def test_usual_order_comes_from_history(make_user):
    chat = Chat(make_user())
    chat("masala dosa")
    chat("yes")
    turn = chat("my usual please")
    assert "usual" in turn["text"] and "Masala Dosa" in chat.cart()["items"][0]["name"] and len(chat.orders()) == 1


def test_hinglish(make_user):
    chat = Chat(make_user("veg", budget=1000))
    turn = chat("kuch teekha chahiye 300 ke andar")
    assert turn["preview"]["cart"]["total"] <= 300 and turn["preview"]["cart"]["items"][0]["spice_level"] >= 3
    chat("haan kar do")
    assert len(chat.orders()) == 1


def test_conversations_are_private(make_user):
    alice, bob = make_user(), make_user()
    chat = Chat(alice)
    chat("masala dosa")
    bob.chat("yes", chat.id)
    assert not alice.get("/api/orders")["orders"] and not bob.get("/api/orders")["orders"]
