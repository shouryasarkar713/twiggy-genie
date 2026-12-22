"""Regressions for the independent audit (docs/SECURITY_AUDIT.md)."""
import uuid

import httpx
import pytest

from helpers import call, dish
from test_llm_planner import model  # noqa: F401  (scripted stand-in for the model API)

from app import rules
from app.genie import nlu
from app.limits import client_ip


@pytest.mark.parametrize("message", ["place order?", "confirm?", "ok?", "sure?", "yes?", "haan?"])
def test_a_question_is_never_consent(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("message", ["cancel", "cancel my order", "Please cancel the order.", "cancel it", "order cancel kar do",
                                     "can you cancel my order?", "cancel my order because it is late"])
def test_cancel_instructions(message):
    assert nlu.wants_cancel(message)


@pytest.mark.parametrize("message", ["please don't cancel my order, where is it?", "what is your cancellation policy?",
                                     "can I cancel later?", "do not cancel", "cancel?"])
def test_not_cancel_instructions(message):
    assert not nlu.wants_cancel(message)


def test_question_does_not_order_and_model_cannot_cancel_unasked(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [[("add_to_cart", {"dish_id": good["id"]}), ("preview_order", {})], "Ok?", "You tell me."]
    client.chat("a snack", conversation)
    assert not client.chat("place order?", conversation)["order"]
    model.script = [[("add_to_cart", {"dish_id": good["id"]}), ("preview_order", {})], "Ok?"]
    client.chat("same again", conversation)
    order = client.chat("yes", conversation)["order"]
    model.script = [[("cancel_order", {"order_id": order["id"]})], "Not cancelled."]
    client.chat("please don't cancel my order, where is it?", conversation)
    assert client.get("/api/orders")["orders"][0]["status"] != "CANCELLED"


@pytest.mark.parametrize("bad", [{"name": "x"}, {"self": 1}, {"exclude_allergens": 5}, {"max_total": "lots"}])
def test_odd_model_arguments_do_not_break_the_turn(make_user, model, bad):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [[("add_to_cart", {"dish_id": good["id"]}), ("preview_order", {})], [("preview_order", bad)], "Done."]
    turn = client.chat("a snack", conversation)
    assert not turn["error"] and turn["done"]["planner"] == "llm"


@pytest.mark.parametrize("message", ["nothing with peanuts please", "anything with peanuts will kill me"])
def test_negated_with_is_an_allergy(server, message):
    assert "peanut" in nlu.parse(message).allergens


def test_a_single_string_is_one_allergen():
    assert rules.normalize_allergens("peanut") == ["peanut"] and rules.normalize_allergens(5) == []


def test_forged_forwarded_header_is_ignored(monkeypatch):
    class Request:
        headers = {"x-forwarded-for": "6.6.6.6, 10.0.0.9"}
        client = type("C", (), {"host": "127.0.0.1"})

    assert client_ip(Request) == "127.0.0.1"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert client_ip(Request) == "10.0.0.9"


def test_huge_bodies_and_allergens_are_refused(make_user, server):
    body = {"diet": "veg", "allergens": ["x" * 41], "city": "Pune"}
    assert httpx.post(f"{server}/api/eval/token", json=body).status_code == 422
    client = make_user()
    assert client.http.post("/api/cart/items", content=b"x" * 200_000).status_code == 413
    assert httpx.post(f"{server}/mcp", content=b"x" * 200_000).status_code == 413


def test_raising_quantity_respects_restrictions_said_in_chat(make_user):
    client = make_user(budget=1500)
    food = dish(veg_type="veg", allergens=lambda a: "dairy" in a, price=lambda p: p < 200)
    assert call(client, "add_to_cart", dish_id=food["id"])["ok"]
    result = call(client, "update_cart_item", dish_id=food["id"], quantity=3, exclude_allergens=["dairy"])
    assert result["error"]["code"] == "UNSAFE_DISH"


def test_password_spraying_is_limited(server):
    codes = [httpx.post(f"{server}/api/auth/login", json={"email": f"spray{i}@example.com", "password": "wrong-password"}).status_code
             for i in range(40)]
    assert codes[-1] == 429
