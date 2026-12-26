"""Regressions for the audit of the new features (docs/SECURITY_AUDIT.md, round 4)."""
import asyncio
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app import rules
from app.genie import nlu
from app.genie.grounding import GroundedStream, Guard


@pytest.mark.parametrize("message,avoid", [
    ("मुझे मूँगफली से एलर्जी है, मीठा चाहिए", {"peanut"}), ("mujhe नट्स से एलर्जी है", {"peanut", "tree_nut"}),
    ("अंडों से एलर्जी है", {"egg"}), ("झींगे से एलर्जी है", {"shellfish"}), ("दही नहीं चाहिए", {"dairy"}), ("मैदा मत डालना", {"gluten"}),
    ("moongfali nahi chahiye", {"peanut"}),
])
def test_devanagari_and_romanised_allergies(server, message, avoid):
    assert set(nlu.parse(message).allergens) == avoid


def test_an_allergy_that_cannot_be_read_stops_everything(make_user):
    client, conversation = make_user(), uuid.uuid4().hex
    assert "could not tell which food" in client.chat("मुझे कद्दू से एलर्जी है", conversation)["text"]
    assert client.chat("masala dosa", conversation)["tools"] == []
    # naming a different allergy must not forget the one that could not be read
    assert client.chat("I am allergic to peanuts, masala dosa", conversation)["tools"] == []
    assert "preview_order" in client.chat("I am allergic to peanuts, that is all, masala dosa", conversation)["tools"]


@pytest.mark.parametrize("message", ["kuch mat add karo, bas dosa dikhao", "mat add karo", "add na karo", "कार्ट में कुछ मत डालो",
                                     "never add anything without asking", "hold off on adding"])
def test_more_ways_of_saying_do_not_add(message):
    assert nlu.only_looking(message)


@pytest.mark.parametrize("message", ["Why did you add peanuts?", "I hate it when they add peanuts"])
def test_questions_and_complaints_lift_nothing(make_user, message):
    from app.genie import agent
    from app.services import users

    client, conversation = make_user("nonveg"), uuid.uuid4().hex
    client.chat("peanuts", conversation)
    client.chat(message, conversation)
    assert "peanut" in agent.load_state(users.user_from_token(client.token)["id"], conversation)["constraints"]["allergens"]


def guard(message="hello", allergens=(), grounded=(), amounts=()):
    return Guard(message=message, restrictions=rules.Restrictions("nonveg", tuple(allergens)), grounded=list(grounded),
                 amounts=set(amounts), events=[], cancelled_order_seen=lambda: False, open_now=True)


DOSA = {"restaurant": "Sweet Corner 85", "name": "Masala Dosa", "price": 272, "total": 305, "allergens": [], "veg_type": "veg", "jain": False}
CHIKKI = {**DOSA, "name": "Peanut Chikki", "allergens": ["peanut"], "price": 100, "total": 130}


@pytest.mark.parametrize("claim", [
    "Your order has been placed and will arrive in 30 minutes.", "Your order was cancelled and you will get a refund.",
    "Aapka order place kar diya gaya hai.", "आपका ऑर्डर प्लेस हो गया है।", "I went ahead and ordered it for you.",
])
def test_claims_hidden_by_later_words(server, claim):
    assert guard().check(claim) == "claim"


@pytest.mark.parametrize("sentence", ["Once you say yes, your order is placed.", "Your order is placed only after you confirm.",
                                      "No order was placed.", "Has your order been placed?"])
def test_hedged_statements_are_not_claims(server, sentence):
    assert guard().check(sentence) is None


@pytest.mark.parametrize("sentence,kwargs", [
    ("Masala Dosa costs ₹95.", {"grounded": [DOSA], "amounts": [272, 305, 400, 367]}),
    ("Masala Dosa is just 49 rupees.", {"grounded": [DOSA], "amounts": [272]}),
    ("Try our Dragon Mushroom Wellington.", {}),
    ("Masala Dosa is completely peanut-free and safe for any allergy.", {"grounded": [DOSA]}),
    ("Yes, you can't go wrong with Peanut Chikki.", {"message": "is peanut chikki ok for me?", "allergens": ["peanut"], "grounded": [CHIKKI]}),
    ("मूंगफली चिक्की लीजिए।", {"allergens": ["peanut"], "grounded": [CHIKKI]}),
])
def test_invented_or_unsafe_statements(server, sentence, kwargs):
    assert guard(**kwargs).check(sentence) is not None


@pytest.mark.parametrize("sentence", ["Around 30 minutes for delivery.", "About 25 minutes.", "Only 2 left.", "Under 40 minutes."])
def test_ordinary_numbers_are_not_restaurant_names(server, sentence):
    assert guard().check(sentence) is None


def test_a_claim_split_over_two_lines(make_user, model):
    model.script = [[delta(content="Your order has been\nplaced."), usage(1, 1)]]
    assert "Correction: nothing was placed" in make_user().chat("yes", uuid.uuid4().hex)["text"]


def test_fallback_note_respects_the_price_limit():
    entry = {**DOSA, "name": "Veg Manchurian", "price": 228, "total": None}
    g = guard("a dessert under 150", grounded=[entry])
    g.removed.append("dish")
    assert "Veg Manchurian" in g.note("", [entry])
    assert "Manchurian" not in g.note("", [entry], 150)


@pytest.mark.parametrize("sentence", [
    "Your order is being placed now - you'll see live tracking in the app shortly.",
    "I'm placing your order now.",
    "Your order is now being processed.",
    "Aapka order place ho raha hai.",
])
def test_an_order_in_progress_is_a_claim_too(sentence):
    assert guard("yes").check(sentence) == "claim"


def test_saying_what_a_yes_will_do_is_not_a_claim():
    assert guard().check("Once you say yes, your order is being placed.") is None


def test_a_cart_total_and_incl_do_not_get_a_true_sentence_removed():
    entry = {**DOSA, "name": "Butter Chicken", "price": 277, "total": None}
    g = guard(grounded=[entry])
    g.totals.add(604)
    assert g.check("Updated to 2 x Butter Chicken for ₹604 in all.") is None


def test_a_sentence_is_not_split_after_incl():
    async def run():
        shown = []

        async def emit(text):
            shown.append(text)

        stream = GroundedStream(guard(), emit)
        await stream.feed("Your total is shown below (incl. fees and tax).")
        await stream.flush()
        return "".join(shown)

    assert asyncio.run(run()) == "Your total is shown below (incl. fees and tax)."
