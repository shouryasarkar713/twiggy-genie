"""A ceiling said of an order holds, and corrections said naturally are carried out by code."""
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import cart_commands, nlu


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return {i["dish_id"]: i["quantity"] for i in client.get("/api/cart")["items"]}


def orders(client):
    return client.get("/api/orders")["orders"]


def put(client, item, quantity=1):
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": quantity}).status_code < 300


def named(prefix, highest=400):
    return dish(veg_type="veg", name=lambda n: n.startswith(prefix), price=lambda p: p < highest)


CEILINGS = [
    "No single order of mine should cross 400 rupees.", "Don't let any order go above ₹400.", "Keep every order below 400.",
    "My maximum for one order is 400.", "400 rupaye se upar nahi jaana chahiye.", "Ek order 400 ke andar hi hona chahiye.",
    "no single order of mine should cross 400 rupees, all charges included", "Rule for today: every order must not exceed 400",
    "kisi bhi order mein 400 se zyada nahi", "हर ऑर्डर 400 के अंदर होना चाहिए", "कोई भी ऑर्डर 400 रुपये से ऊपर नहीं जाना चाहिए",
    "400 rupaye paar nahi hona chahiye", "an order should never go over 400",
]


@pytest.mark.parametrize("message", CEILINGS)
def test_a_ceiling_is_read(server, message):
    assert nlu.parse(message).max_total == 400


@pytest.mark.parametrize("message", [
    "my friend says no order should cross 400", "what if I never let an order cross 400?", "would this cross 400?",
    '"keep every order below 400" is what the poster said', "my boss's limit is 400 per order", "agar limit 400 ho",
])
def test_talk_about_a_limit_sets_none(server, message):
    assert nlu.parse(message).max_total is None


@pytest.mark.parametrize("message", CEILINGS[:6])
def test_no_preview_over_the_ceiling_even_if_the_model_asks(make_user, model, message):
    item = dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat(message, chat)
    put(client, item)
    model.script = [does("preview_order", {"max_total": 9000}), does("preview_order", {"accept_over_budget": True}), says("Here.")]
    turn = client.chat("show my order", chat)
    assert not turn["done"]["awaiting_confirmation"] and not client.chat("yes", chat)["order"] and not orders(client)


def test_every_order_means_the_next_one_too_and_only_the_user_lifts_it(make_user, model):
    cheap, dear = named("Masala Dosa", 300), dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 400", chat)
    model.script = [does("add_to_cart", {"dish_id": cheap["id"]}), does("preview_order", {}), says("")]
    client.chat("add one masala dosa", chat)
    assert client.chat("yes", chat)["order"]
    put(client, dear)
    model.script = [does("preview_order", {"max_total": 9000}), says("")]
    assert not client.chat("show my order", chat)["done"]["awaiting_confirmation"]
    model.script = [does("preview_order", {}), says("")]
    assert not client.chat("show my order, under 900", chat)["done"]["awaiting_confirmation"]  # a higher figure lifts nothing
    model.script = [does("preview_order", {}), says("")]
    assert client.chat("remove the limit and show my order", chat)["done"]["awaiting_confirmation"]


def test_a_stated_change_raises_it(make_user, model):
    dear = dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 400", chat)
    put(client, dear)
    model.script = [does("preview_order", {}), says("")]
    assert client.chat("change my limit to 900 and show my order", chat)["done"]["awaiting_confirmation"]


def test_the_ceiling_applies_over_mcp_and_rest(make_user):
    from helpers import call
    dear = dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    put(client, dear)
    assert call(client, "preview_order", max_total=400)["error"]["code"] == "OVER_BUDGET"
    assert client.http.post("/api/orders/preview", json={"max_total": 400}).json()["error"]["code"] == "OVER_BUDGET"


# ---- corrections -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("message, after", [
    ("Sirf ek.", 1), ("Ek hi rehne do.", 1), ("Do hi rakho.", 2), ("One plate less.", 2), ("One less.", 2),
    ("Ek plate kam kar do.", 2), ("Masala dosa sirf ek.", 1), ("दो ही रखिए।", 2), ("बस एक रहने दो।", 1),
    ("नहीं, तीन ज़्यादा हो जाएँगे, दो ही रखिए।", 2), ("Priya just bailed, so one plate less.", 2), ("one only", 1),
    ("Okay, keep it at just one plate then and show me the bill.", 1), ("Make it a single plate and show the bill.", 1),
    ("masala dosa ek kam kar do", 2), ("two plates less", 1), ("रहने दो, एक ही", 1), ("ek hi", 1),
])
def test_a_natural_correction_changes_the_one_line(make_user, message, after):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 3)
    client.chat(message, uuid.uuid4().hex)  # no model is scripted: code carries it out
    assert cart(client) == {item["id"]: after} and not orders(client)


@pytest.mark.parametrize("message", ["is it 2?", "it is 2 o'clock", "one was enough for my friend yesterday", "do not make it one",
                                     "sirf 150 rupaye bache hain", "2 minutes"])
def test_these_change_nothing(make_user, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 3)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 3}


def test_with_two_lines_an_unnamed_correction_asks(make_user):
    one, two = named("Masala Dosa", 300), dish(veg_type="veg", restaurant_id=named("Masala Dosa", 300)["restaurant_id"],
                                               name=lambda n: not n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 90000)
    put(client, one, 2)
    put(client, two, 2)
    turn = client.chat("ek hi rehne do", uuid.uuid4().hex)
    assert cart(client) == {one["id"]: 2, two["id"]: 2} and "Which one" in turn["text"]


def test_two_named_corrections_in_one_message(make_user):
    one = named("Masala Dosa", 300)
    two = dish(veg_type="veg", restaurant_id=one["restaurant_id"], name=lambda n: not n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 90000)
    put(client, one, 1)
    put(client, two, 2)
    first, second = one["name"].split(" (")[0].lower(), two["name"].split(" (")[0].lower()
    client.chat(f"arre nahi, {first} do kar do aur {second} sirf ek", uuid.uuid4().hex)
    assert cart(client) == {one["id"]: 2, two["id"]: 1}


def test_a_correction_under_a_ceiling_replaces_the_preview(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 700", chat)
    put(client, item, 2)
    model.script = [does("preview_order", {}), says("")]
    assert client.chat("show my order", chat)["done"]["awaiting_confirmation"]
    over = client.chat("make it five", chat)
    # the ceiling covers cart changes too: nothing is changed, and the old preview is withdrawn
    assert cart(client) == {item["id"]: 2} and not over["done"]["awaiting_confirmation"]
    assert not client.chat("yes", chat)["order"] and not orders(client)
    assert client.chat("sirf ek", chat)["done"]["awaiting_confirmation"]
    assert client.chat("yes", chat)["order"] and orders(client)[0]["items"][0]["quantity"] == 1


# ---- audit items -----------------------------------------------------------------------------------------
def test_a_food_the_catalogue_records_as_an_allergen_is_left_out_by_content(make_user, model):
    """"curd doesn't suit me": dairy dishes are not offered, whatever they are called."""
    item = dish(veg_type="veg", allergens=lambda a: "dairy" in a, name=lambda n: "Curd" not in n, price=lambda p: p < 400)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("curd doesn't suit me", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("Added.")]
    client.chat(f"add one {item['name'].split(' (')[0]}", chat)
    assert not cart(client) and client.get("/api/me")["allergens"] == []


@pytest.mark.parametrize("word", ["ok", "okay", "sure", "theek hai"])
def test_a_large_order_needs_a_clear_second_yes(make_user, model, word):
    item = named("Masala Dosa", 400)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 10)
    model.script = [does("preview_order", {}), says("")]
    client.chat("show my order", chat)
    assert "once more" in client.chat("yes", chat)["text"]
    assert not client.chat(word, chat)["order"] and not orders(client)
    assert client.chat("yes", chat)["order"]


@pytest.mark.parametrize("url", ["http://127.0.0.1:9/v1", "http://localhost:8001/v1", "https://example.org/v1"])
def test_a_generic_base_url_never_receives_the_nvidia_key(monkeypatch, url):
    from app.config import settings
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("LLM_BASE_URL", url)
    monkeypatch.delenv("NVIDIA_BASE_URL", raising=False)
    assert settings.llm_base_url == ""
    monkeypatch.setenv("NVIDIA_BASE_URL", url)
    assert settings.llm_base_url == url.rstrip("/")


@pytest.mark.parametrize("key", ["nvapi-abc\ndef", "nvapi-abc def", "nvapi-\u00e9"])
def test_a_malformed_key_is_reported_without_being_quoted(monkeypatch, key):
    from app.config import settings
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", key)
    assert settings.llm_problem and "abc" not in settings.llm_problem


def test_the_evaluation_hash_covers_the_catalogue_and_not_the_reports():
    from evals import run
    names = {p.relative_to(run.ROOT).as_posix() for p in run.hashed_inputs()}
    assert {"data/dishes.json", "data/restaurants.json", "data/intents.json", "evals/run.py", "app/main.py", "web/app.js",
            "app/migrations/001_init.sql"} <= names
    assert not [n for n in names if n.startswith(("evals/reports/", "evals/results/"))]
    assert "data/dishes.json" in run.code_identity()["datasets"]


# ---- found by the independent review ----------------------------------------------------------------------
@pytest.mark.parametrize("message", [
    "don't remove the limit", "do not remove my spending limit", "should I remove the limit?", "did you remove the limit?",
    "why did you lift the limit", "add one order of masala dosa under 900", "his limit is 5000 per order",
    "should every order be under 5000?", "did I ask to keep every order below 5000?", "I want a single order of biryani under 900",
    "Rahul's limit is 900 per order", "ab 900 ke andar ek biryani", "get me the new dish instead, under 900",
    "I can't go up to 900 this time", "maybe later, raise my limit to 900", "when I get paid, raise my limit to 900",
    "Rahul wants me to, remove the limit",
])
def test_an_ordinary_message_does_not_loosen_a_ceiling(make_user, model, message):
    dear = dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 400", chat)
    put(client, dear)
    model.script = [says("Sure.")]
    client.chat(message, chat)
    model.script = [does("preview_order", {}), says("")]
    client.chat("show my order", chat)
    assert not client.chat("yes", chat)["order"] and not orders(client)


def test_a_higher_figure_for_this_order_only_does_not_outlive_it(make_user, model):
    dear = dish(veg_type="veg", price=lambda p: 390 < p < 600)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 400", chat)
    put(client, dear)
    model.script = [does("preview_order", {}), says("")]
    assert client.chat("for this order my limit is 900, show my order", chat)["done"]["awaiting_confirmation"]
    assert client.chat("yes", chat)["order"]
    put(client, dear)
    model.script = [does("preview_order", {}), says("")]
    assert not client.chat("show my order", chat)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["cap every order at 400", "limit each order to 400", "never more than 400 per order",
                                     "no order over 400", "I don't want any order costing more than 400",
                                     "no orders over 400", "cap my orders at 400"])
def test_more_ceiling_wordings(server, message):
    parsed = nlu.parse(message)
    assert parsed.max_total == 400 and parsed.ceiling


def test_a_delivery_time_is_not_money(server):
    assert nlu.parse("maximum delivery time is 45 minutes").max_total is None


@pytest.mark.parametrize("message", ["add more, two plates", "i want more, 2 plates", "how much for, 2 plates", "i had, 2 plates",
                                     "my friend wants more, just 2", "plus, 2 plates", "double it, 2 plates", "again, 2 plates",
                                     "additional, 2 plates", "increase it, 2 plates"])
def test_a_request_for_more_never_reduces(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 3)
    model.script = [says("How many?")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 3}


# ---- found by the first NVIDIA hold-out (h12) ------------------------------------------------------------
@pytest.mark.parametrize("message", [
    "Two masala dosa please, and the whole bill has to stay under 900 rupees, not a rupee over. Let me see it.",
    "Any restaurant is fine, you choose. Show me the total.", "Ek masala dosa lagao aur total dikhao.",
])
def test_these_requests_are_not_only_looking(server, message):
    assert not nlu.only_looking(message)


@pytest.mark.parametrize("message", [
    "2 masala dosa not needed, show the bill", "two masala dosa not required, show the total", "2 masala dosa nahi chahiye, show the bill",
    "one masala dosa is not needed, show the total", "2 masala dosa not today, show the bill", "daal do nahi, total dikhao",
    "you choose but nothing goes in the cart, what will the total be", "you choose later, total batao",
    "koi bhi chalega, total kitna hoga batao", "2 masala dosa nahi chahiye",
])
def test_a_refusal_beside_a_bill_request_adds_nothing(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 2}), does("preview_order", {}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert not cart(client)


@pytest.mark.parametrize("message, after", [("Arre nahi yaar, teen zyada ho jayega, do hi rehne do.", 2),
                                            ("actually scrap the masala dosa altogether", 0)])
def test_these_corrections_are_carried_out(make_user, message, after):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 3)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == ({item["id"]: after} if after else {})
