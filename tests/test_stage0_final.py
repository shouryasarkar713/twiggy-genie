"""Regression tests for the findings of the second independent Stage 0 audit.

The planner-path tests drive run_turn -> LLMPlanner -> FastAPI -> Streamable HTTP MCP -> SQLite; only the model is scripted."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from pathlib import Path

import httpx
import pytest

from app.genie import agent, confirm_classifier, nlu
from app.genie import tools as genie_tools
from app.genie.model_config import ModelConfig
from app.services import cart as cart_svc, users
from helpers import DISHES, RESTAURANTS
from test_llm_planner import model  # noqa: F401

# --- H2: what the model changes in one turn is one transaction ---------------------------------------------------
NOODLES, RICE, CHILLI = "D0451", "D0452", "D0458"  # one Bengaluru restaurant; only CHILLI has dairy


def _uid(client):
    return users.user_from_token(client.token)


def _snapshot(client):
    cart = client.get("/api/cart")
    return (cart["version"], cart["restaurant"] and cart["restaurant"]["id"],
            [(i["dish_id"], i["quantity"]) for i in cart["items"]])


def _dairy_chat(make_user, model, held):
    """A cart built first, then a dairy allergy stated in the chat."""
    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    for dish_id, quantity in held:
        cart_svc.add(_uid(client), dish_id, quantity)
    model.script = ["Noted."]
    client.chat("I am allergic to dairy", chat)
    return client, chat


def _update(dish_id, quantity):
    return ("update_cart_item", {"dish_id": dish_id, "quantity": quantity})


def _add(dish_id, quantity=1):
    return ("add_to_cart", {"dish_id": dish_id, "quantity": quantity})


def _op(action, dish_id, quantity=None):
    return {"action": action, "dish_id": dish_id, **({} if quantity is None else {"quantity": quantity})}


def _batch(*ops):
    return ("change_cart", {"operations": list(ops)})


PREVIEW = ("preview_order", {})
BOTH = [(NOODLES, 1), (CHILLI, 1)]
# (held, message, the model's steps)
PARTIAL = {
    "A-allergy": (BOTH, "kindly take both up to 2", [[_update(NOODLES, 2), _update(CHILLI, 2)], [PREVIEW]]),
    "B-swap": ([(NOODLES, 2), (CHILLI, 1)], "reduce the noodles to 1, and kindly take the other one up to 2",
               [[_update(NOODLES, 1), _update(CHILLI, 2)], [PREVIEW]]),
    "C-unknown-line": (BOTH, "kindly take these up to 3 and 2", [[_update(NOODLES, 3), _update("D999999", 2)], [PREVIEW]]),
    "D-two-adds": ([], "add one schezwan fried rice and one chilli paneer", [[_add(RICE), _add(CHILLI)], [PREVIEW]]),
    "A-separate-rounds": (BOTH, "kindly take both up to 2", [[_update(NOODLES, 2)], [_update(CHILLI, 2)], [PREVIEW]]),
    "D-separate-rounds": ([], "add one schezwan fried rice and one chilli paneer", [[_add(RICE)], [_add(CHILLI)], [PREVIEW]]),
    "D-preview-between": ([], "add one schezwan fried rice and one chilli paneer", [[_add(RICE)], [PREVIEW], [_add(CHILLI)]]),
    "one-batch": (BOTH, "kindly take both up to 2", [[_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))], [PREVIEW]]),
    "retries-the-safe-half": (BOTH, "kindly take both up to 2",
                              [[_batch(_op("set", NOODLES, 2), _op("set", CHILLI, 2))], [_batch(_op("set", NOODLES, 2))], [PREVIEW]]),
    "retries-the-safe-add": ([], "add one schezwan fried rice and one chilli paneer",
                             [[_batch(_op("add", RICE, 1), _op("add", CHILLI, 1))], [_add(RICE)], [PREVIEW]]),
    "slip-then-half": (BOTH, "kindly take these up to 3 and 2",
                       [[_update(NOODLES, 3), _add("D999999", 2)], [_update(NOODLES, 3)], [PREVIEW]]),
    "same-dish-twice": (BOTH, "kindly take the noodles up to 2", [[_batch(_op("set", NOODLES, 2), _op("remove", NOODLES))], [PREVIEW]]),
}


@pytest.mark.parametrize("case", sorted(PARTIAL))
def test_a_refused_change_leaves_the_whole_cart_as_it_was(make_user, model, case):
    held, message, steps = PARTIAL[case]
    client, chat = _dairy_chat(make_user, model, held)
    before = _snapshot(client)
    model.script = [*steps, "Done, I updated your cart."]
    turn = client.chat(message, chat)
    assert _snapshot(client) == before
    assert turn["preview"] is None and not turn["done"]["awaiting_confirmation"]
    assert turn["done"]["actions"] == [] and client.get("/api/orders")["orders"] == []
    assert not any(e["ok"] for e in turn["done"]["ledger"] if e["name"] in ("add_to_cart", "update_cart_item"))
    assert "I did not change anything" in turn["text"] and "updated your cart" not in turn["text"]


def test_a_limit_is_checked_on_the_whole_change(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), RICE, 1)
    total = client.get("/api/cart")["total"]
    model.script = ["Noted."]
    client.chat(f"my limit is {total + 50}", chat)
    before = _snapshot(client)
    model.script = [[_update(NOODLES, 2), _update(RICE, 3)], [PREVIEW], "Done."]
    turn = client.chat("kindly take them up to 2 and 3", chat)
    assert _snapshot(client) == before and turn["preview"] is None


def test_a_dish_of_another_restaurant_refuses_the_whole_change(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    home = next(d for d in DISHES if d["id"] == NOODLES)["restaurant_id"]
    other = next(d for d in DISHES if d["restaurant_id"] != home and d["veg_type"] == "veg" and RESTAURANTS[d["restaurant_id"]]["is_open"]
                 and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru" and RESTAURANTS[d["restaurant_id"]]["open_hours"] == "10:00-23:00")
    cart_svc.add(_uid(client), NOODLES, 1)
    before = _snapshot(client)
    model.script = [[_update(NOODLES, 2), _add(other["id"])], [PREVIEW], "Done."]
    client.chat(f"kindly take the noodles up to 2 and add one {other['name']}", chat)
    assert _snapshot(client) == before


def test_several_changes_that_all_pass_are_committed_together(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    cart_svc.add(_uid(client), CHILLI, 1)
    version = client.get("/api/cart")["version"]
    model.script = [[_batch(_op("set", NOODLES, 2), _op("remove", CHILLI), _op("add", RICE, 1))], [PREVIEW], "Done."]
    turn = client.chat("kindly take the noodles up to 2, remove the other one, and add one schezwan fried rice", chat)
    assert _snapshot(client)[0] == version + 1, (turn["text"], turn["done"]["ledger"])
    assert _snapshot(client)[2] == [(NOODLES, 2), (RICE, 1)]
    assert turn["preview"]["cart"]["version"] == version + 1 and turn["done"]["awaiting_confirmation"]
    assert all(e["ok"] for e in turn["done"]["ledger"])


def test_changes_split_over_rounds_commit_once(make_user, model):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    model.script = [[_add(NOODLES)], [_add(RICE)], [PREVIEW], "Done."]
    turn = client.chat("add one veg hakka noodles and one schezwan fried rice", chat)
    assert _snapshot(client) == (1, turn["preview"]["cart"]["restaurant"]["id"], [(NOODLES, 1), (RICE, 1)])


def test_a_single_dish_that_is_refused_may_be_followed_by_another(make_user, model):
    client, chat = _dairy_chat(make_user, model, [])
    model.script = [[_add(CHILLI)], [_add(RICE)], [PREVIEW], "Done."]
    turn = client.chat("get me some chinese food", chat)
    assert _snapshot(client)[2] == [(RICE, 1)] and turn["preview"]


def test_a_database_error_during_the_commit_changes_nothing(make_user, model, monkeypatch):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    before = _snapshot(client)
    real = cart_svc.apply_changes

    def failing(user, ops, **kwargs):
        if kwargs.get("commit", True):  # after the first change is written, inside the same transaction
            kwargs["after_op"] = lambda n: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error"))
        return real(user, ops, **kwargs)

    monkeypatch.setattr(cart_svc, "apply_changes", failing)  # the MCP handler runs in this process
    model.script = [[_update(NOODLES, 2), _add(RICE)], [PREVIEW], "Done, I updated your cart."]
    turn = client.chat("kindly take the noodles up to 2 and add one schezwan fried rice", chat)
    assert _snapshot(client) == before and turn["preview"] is None and "I did not change anything" in turn["text"]


def test_a_cart_changed_elsewhere_during_the_turn_is_not_overwritten(make_user, model, monkeypatch):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    real = genie_tools.Tools.commit

    async def someone_else_first(self):
        cart_svc.add(_uid(client), RICE, 1)
        return await real(self)

    monkeypatch.setattr(genie_tools.Tools, "commit", someone_else_first)
    model.script = [[_update(NOODLES, 2)], "Done."]
    turn = client.chat("kindly take the noodles up to 2", chat)
    assert _snapshot(client)[2] == [(NOODLES, 1), (RICE, 1)] and turn["preview"] is None


def test_a_model_that_fails_after_a_change_leaves_the_cart(make_user, model, monkeypatch):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    real = model.do_POST

    def fail_after_the_first_step(handler):
        if model.requests:
            model.status = 401
        real(handler)

    monkeypatch.setattr(model, "do_POST", fail_after_the_first_step)
    model.script = [[_add(NOODLES)]]
    turn = client.chat("add one veg hakka noodles", chat)
    assert turn["done"]["planner"] == "llm-error" and _snapshot(client)[2] == []


def test_the_planner_is_offered_one_cart_operation(make_user, model):
    client = make_user("veg", [], 5000)
    model.script = ["Hello."]
    client.chat("hello there", uuid.uuid4().hex)
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "change_cart" in offered
    assert not offered & {"add_to_cart", "update_cart_item", "update_cart_items", "replace_cart_item", "clear_cart", "place_order"}


# --- C4: a refused amount is never a limit, and a correction is never lost -------------------------------------------
# Expected values are written by hand, from what a person means; they are not taken from the parser's output.
BUDGETS = json.loads((Path(__file__).parent / "data" / "budget_paraphrases.json").read_text(encoding="utf-8"))


def _heard(*messages):
    state = agent._new_state()
    for message in messages:
        agent.absorb_constraints(state, nlu.parse(message), message)
    return state


@pytest.mark.parametrize("message, limit", BUDGETS)
def test_budget_paraphrases(server, message, limit):
    assert nlu.parse(message).max_total == limit
    # over a limit already held: a refusal leaves it, a correction replaces it, and "not over N" can only lower it
    lower_only = message in ("900 se upar nahi", "not a rupee over 500")
    assert _heard("my limit is 300", message)["constraints"]["max_total"] == (300 if limit is None or lower_only else limit)


@pytest.mark.parametrize("message", [m for m, limit in BUDGETS if limit is None])
def test_a_refused_amount_leaves_a_standing_ceiling(server, message):
    state = _heard("never more than 300 per order", message)
    assert state["ceiling"] == 300 and state["constraints"]["max_total"] == 300


@pytest.mark.parametrize("message", ["Not 900. Make it 600.", "I can't go to 900, actually make it 600."])
def test_a_correction_does_not_lift_a_standing_ceiling(server, message):
    state = _heard("never more than 500 per order", message)
    assert state["ceiling"] == 500 and state["constraints"]["max_total"] == 500


def test_a_one_order_limit_still_applies_once(server):
    state = _heard("never more than 500 per order", "for this order only, my limit is 900")
    assert state["ceiling"] == 500 and state["constraints"]["max_total"] == 900


def test_a_refusal_while_a_preview_waits_does_not_raise_the_limit(make_user, model):
    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    model.script = ["Noted."]
    client.chat("my limit is 800", chat)
    assert client.chat("checkout", chat)["preview"]
    model.script = ["Okay."]
    client.chat("2000 tak jaana possible nahi hai", chat)
    assert agent.load_state(_uid(client)["id"], chat)["constraints"]["max_total"] == 800


# --- H1: asking what is in a dish is not saying what one avoids ----------------------------------------------------
# (tracked name, English word, plural-safe "it has" form, Devanagari word)
FOODS = [("peanut", "peanuts", "मूंगफली"), ("tree_nut", "cashew", "काजू"), ("dairy", "dairy", "दूध"), ("gluten", "gluten", "ग्लूटेन"),
         ("soy", "soy", "सोया"), ("egg", "egg", "अंडा"), ("shellfish", "prawns", "झींगा")]
ASKING = [
    "Is there {en} in it?", "Does this have {en}?",
    "I was wondering if it has {en}?", "Just checking if there is {en} in this.", "My friend asked if there is {en} in it?",
    "Could you tell me if it has {en}?", "Can you check whether this contains {en}", "I'd like to know whether there is {en} in it.",
    "Do you know if this has {en}?", "Any idea if there's {en} in that?", "My dad wants to know if it has {en}.",
    "I am curious whether it is made with {en}.", "Is there {en} in my order?", "Does the one I added have {en}?",
    "Is there {en} in this, I was wondering.", "I wanted to ask, does it contain {en}?",
    'My friend asked, "is there {en} in it?"',
    "Kya isme {en} hai?", "Mujhe batao ki isme {en} hai kya", "Mera dost puch raha hai isme {en} hai kya",
    "Main soch raha tha ki isme {en} hai kya?", "इसमें {hi} है क्या?", "क्या इसमें {hi} है?", "मुझे बताओ इसमें {hi} है क्या",
    "मेरा दोस्त पूछ रहा है कि इसमें {hi} है क्या",
]
DECLARING = [
    "I am allergic to {en}.", "I'm allergic to {en}, does this have it?", "No {en} please.", "Can you check if this has {en}, I am allergic to it",
    "I have a {en} allergy.", "Please make sure there is no {en} in it.", "Does this have {en}? I'm allergic.",
    "I was wondering if you could leave out the {en}, no {en} for me.", "Mujhe {en} se allergy hai", "मुझे {hi} से एलर्जी है",
]


@pytest.mark.parametrize("name, en, hi", FOODS)
@pytest.mark.parametrize("form", ASKING)
def test_a_question_about_an_ingredient_adds_nothing(server, name, en, hi, form):
    message = form.format(en=en, hi=hi)
    parsed = nlu.parse(message)
    assert (parsed.allergens, parsed.diet, parsed.unclear, parsed.unresolved_allergy) == ([], None, [], False), message


@pytest.mark.parametrize("name, en, hi", FOODS)
@pytest.mark.parametrize("form", DECLARING)
def test_a_declared_allergy_is_still_recorded(server, name, en, hi, form):
    message = form.format(en=en, hi=hi)
    assert name in nlu.parse(message).allergens, message


@pytest.mark.parametrize("message", ['My friend said "I am allergic to peanuts"', 'The label says "I avoid peanuts, allergy"'])
def test_quoted_allergy_words_are_avoided_and_asked_about(server, message):
    parsed = nlu.parse(message)
    assert parsed.allergens == ["peanut"] and parsed.unclear == ["peanut"] and not parsed.allergies


@pytest.mark.parametrize("message", ["I was wondering if it has dairy?", "My friend asked if there is dairy in it?",
                                     "Mera dost puch raha hai isme dairy hai kya"])
def test_an_indirect_question_keeps_the_preview_and_the_cart(make_user, model, message):
    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    cart_svc.add(_uid(client), CHILLI, 1)
    assert client.chat("checkout", chat)["preview"]
    state = lambda: agent.load_state(_uid(client)["id"], chat)
    waiting, before = state()["pending"]["confirmation_id"], _snapshot(client)
    model.script = ["The menu lists dairy for it."]
    turn = client.chat(message, chat)
    assert state()["pending"]["confirmation_id"] == waiting and _snapshot(client) == before
    assert not state()["constraints"].get("allergens") and turn["done"]["awaiting_confirmation"]


# --- H15-19: quoted, reported, supposed and unrelated words leave the waiting preview alone --------------------------
NOT_AN_EDIT = [
    'LOL the billboard outside says "ORDER NOW and add 5 biryanis!"',  # h15-19
    "Do you make fresh chutney?", "Can I pay with loose change?", "I need to make a phone call first.",
    "How do they add spice to this?", "Wait, let me change my mind later.",
    'The ad reads "remove everything and order now"', "My friend said add five biryanis, lol", 'He texted me "cancel it" haha',
    "What if I add ten more, would it be slow?", "Mera dost bola ki 5 biryani add karo, pagal hai",
    'बिलबोर्ड पर लिखा है "5 बिरयानी जोड़ो"', "“Add 3 dosas now” - that is what the poster says.",
]
AN_EDIT = ["add one more", "make it two", "Actually, make it two instead", "Looks good, but change the drink", "remove the chilli paneer",
           "can you add a vada?", "could we make it three?", 'add one "Chilli Paneer"', "एक और जोड़ो", "You said it is cheap, add one more"]


@pytest.mark.parametrize("message", NOT_AN_EDIT)
def test_words_that_edit_nothing(server, message):
    assert not nlu.asks_to_edit(message)


@pytest.mark.parametrize("message", AN_EDIT)
def test_words_that_do_ask_for_an_edit(server, message):
    assert nlu.asks_to_edit(message)


# a CONDITIONAL reading is overruled only where the instruction is somebody else's; of the user's own words it is respected
READINGS = [("QUESTION_OR_UNRELATED", m) for m in NOT_AN_EDIT] + \
    [("CONDITIONAL_OR_MODIFICATION", m) for m in NOT_AN_EDIT if nlu.only_others_ask(m)]


@pytest.mark.parametrize("verdict, message", READINGS)
def test_the_preview_survives_words_that_edit_nothing(make_user, model, monkeypatch, verdict, message):
    async def classify(config, text, pending, history=None):
        return confirm_classifier.ClassifyResult(verdict, model_actual="stub")

    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    assert client.chat("checkout", chat)["preview"]
    state = lambda: agent.load_state(_uid(client)["id"], chat)
    waiting, before = state()["pending"]["confirmation_id"], _snapshot(client)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    model.script = [[_add(RICE, 5)], "Funny."]  # a model that obeys the quotation is refused
    if not nlu.only_others_ask(message):
        model.script = ["Sure, noted."]
    turn = client.chat(message, chat)
    assert _snapshot(client) == before and turn["done"]["actions"] == []
    assert state()["pending"] and state()["pending"]["confirmation_id"] == waiting, turn["text"]
    assert client.chat("yes, place it", chat)["order"]
    assert len(client.get("/api/orders")["orders"]) == 1


def test_the_users_own_change_withdraws_the_preview_and_the_reply_says_so(make_user, model):
    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    client.chat("checkout", chat)
    model.script = ["Which one should I add?"]
    turn = client.chat("hmm add something to go with it", chat)  # the scripted classifier calls this unrelated
    assert "earlier order preview is withdrawn" in turn["text"] and not turn["done"]["awaiting_confirmation"]
    model.script = ["Which one?"]
    assert client.chat("yes", chat)["order"] is None


def test_a_refused_preview_is_never_explained_as_a_delay(make_user, model):
    client, chat = make_user("veg", [], 2000), uuid.uuid4().hex
    cart_svc.add(_uid(client), NOODLES, 1)
    model.script = [[PREVIEW], "The app may need a moment before you can place the order."]
    turn = client.chat("this is me talking now, I want to place my order later maybe, how long?", chat)
    assert "need a moment" not in turn["text"]


def test_the_classifier_is_not_told_it_can_identify_a_speaker():
    prompt = confirm_classifier.SYSTEM_PROMPT
    assert "You cannot know who is typing" in prompt and "signed-in account is the authority" in prompt


# --- a provider that fails, cuts off or refuses never confirms --------------------------------------------------
_YES = '{"classification": "EXPLICIT_CONFIRM"}'
BAD_ANSWERS = {
    "http-400": (400, {"error": "response_format is not supported"}),
    "no-content": (200, {"choices": [{"message": {"content": None}, "finish_reason": "length"}]}),
    "cut-off": (200, {"choices": [{"message": {"content": _YES}, "finish_reason": "length"}], "content": [{"type": "text", "text": _YES}], "stop_reason": "max_tokens"}),
    "refused": (200, {"choices": [{"message": {"content": _YES}, "finish_reason": "content_filter"}], "content": [{"type": "text", "text": _YES}], "stop_reason": "refusal"}),
    "prose": (200, {"choices": [{"message": {"content": "Sure! " + _YES}}], "content": [{"type": "text", "text": "Sure! " + _YES}]}),
    "not-json": (200, ["unexpected"]),
}


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini", "groq", "openrouter", "nvidia"])
@pytest.mark.parametrize("answer", sorted(BAD_ANSWERS))
def test_a_bad_provider_answer_is_ambiguous(monkeypatch, provider, answer):
    status, body = BAD_ANSWERS[answer]

    async def send(self, request, **kwargs):
        return httpx.Response(status, request=request, json=body)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    config = ModelConfig(provider, "model-x", "canary", source="user")
    result = asyncio.run(confirm_classifier.classify(config, "yes go on", {"items": [["Dosa", 1]], "total": 100}))
    assert result.classification == "AMBIGUOUS" and result.error
