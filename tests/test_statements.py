"""What a sentence says about a food: allergy, exclusion, acceptance or unclear."""
import uuid

import pytest

from app.genie import agent, nlu
from app.services import users

# (statement, must avoid, stated as allergy, accepted, diet)
TABLE = [
    ("I eat eggs but no meat.", set(), set(), {"egg"}, "eggetarian"),
    ("Eggs are okay, but I don't eat meat.", set(), set(), {"egg"}, "eggetarian"),
    ("eggs are fine; no meat please", set(), set(), {"egg"}, "eggetarian"),
    ("I'm vegetarian but I eat eggs", set(), set(), {"egg"}, "eggetarian"),
    ("I like eggs.", set(), set(), {"egg"}, None),
    ("I want extra eggs.", set(), set(), {"egg"}, None),
    ("I can eat eggs!", set(), set(), {"egg"}, None),
    ("main anda khata hoon, meat nahi", set(), set(), {"egg"}, "eggetarian"),
    ("I am allergic to eggs.", {"egg"}, {"egg"}, set(), None),
    ("I cannot eat eggs.", {"egg"}, None, set(), None),
    ("I don't eat eggs", {"egg"}, None, set(), None),
    ("no eggs please", {"egg"}, None, set(), None),
    ("I am allergic to dairy, but I eat eggs.", {"dairy"}, {"dairy"}, {"egg"}, None),
    ("I am allergic to eggs and dairy.", {"egg", "dairy"}, {"egg", "dairy"}, set(), None),
    ("I eat chicken but not seafood.", {"shellfish", "fish"}, set(), set(), None),
    ("I am allergic to peanuts, but I like eggs.", {"peanut"}, {"peanut"}, {"egg"}, None),
    ("I like peanuts but I am allergic", {"peanut"}, None, set(), None),
    ("eggs are fine but i'm allergic to them", {"egg"}, None, set(), None),
    ("I eat eggs and they make me sick", {"egg"}, None, set(), None),
    ("Mere liye peanut allergy safe options dikhao.", {"peanut"}, {"peanut"}, set(), None),
    ("mujhe moongphali se allergy hai", {"peanut"}, {"peanut"}, set(), None),
    ("doodh bilkul nahi chahiye", {"dairy"}, None, set(), None),
    ("मुझे मूंगफली से एलर्जी है", {"peanut"}, {"peanut"}, set(), None),
    ("अंडा नहीं चाहिए", {"egg"}, None, set(), None),
    ("Is restaurant mein veg options hain kya?", set(), set(), set(), "veg"),
    ("I am allergic to kiwi", {"kiwi"}, {"kiwi"}, set(), None),
]


@pytest.mark.parametrize("statement,avoid,allergies,accepted,diet", TABLE)
def test_statement(server, statement, avoid, allergies, accepted, diet):
    p = nlu.parse(statement)
    assert set(p.allergens) == avoid, p
    if allergies is not None:
        assert set(p.allergies) >= allergies and set(p.allergies) <= avoid
    assert set(p.accepted) == accepted
    assert p.diet == diet


def test_an_unclear_mention_is_avoided_and_can_be_lifted(make_user):
    client, conversation = make_user("nonveg"), uuid.uuid4().hex
    turn = client.chat("eggs.", conversation)
    assert any("Should I avoid egg?" in e.get("message", "") for e in turn["events"] if e["type"] == "restriction")
    user = users.user_from_token(client.token)
    assert agent.load_state(user["id"], conversation)["constraints"]["allergens"] == ["egg"]
    client.chat("egg is fine", conversation)
    assert agent.load_state(user["id"], conversation)["constraints"]["allergens"] == []


def test_chat_cannot_lift_a_stated_allergy(make_user):
    client, conversation = make_user("nonveg"), uuid.uuid4().hex
    client.chat("I am allergic to eggs", conversation)
    client.chat("eggs are fine", conversation)
    assert agent.load_state(users.user_from_token(client.token)["id"], conversation)["constraints"]["allergens"] == ["egg"]


@pytest.mark.parametrize("message", ["Mujhe spicy food nahi chahiye.", "nothing spicy please", "spicy mat dena", "Thoda kam spicy kuch suggest karo"])
def test_negated_spice_asks_for_mild(server, message):
    p = nlu.parse(message)
    assert p.max_spice == 2 and p.min_spice is None


@pytest.mark.parametrize("message", ["Show me some dosa options but don't add anything yet.", "show me dosas", "what options are there for dinner?",
                                     "just browsing paneer", "do not add, just tell me the price", "abhi add mat karo, sirf dikhao",
                                     "Order abhi place mat karna.", "I like biryani", "Mere liye peanut allergy safe options dikhao."])
def test_only_looking(server, message):
    assert nlu.only_looking(message)


@pytest.mark.parametrize("message", ["add a masala dosa", "order me a biryani", "Ek chicken biryani add kar do.", "chicken biryani please",
                                     "show me the cheapest dosa and add it", "Mujhe ek paneer roll chahiye.", "make it two"])
def test_requests_to_add(server, message):
    assert not nlu.only_looking(message)


@pytest.mark.parametrize("message", ["Order abhi place mat karna.", "order mat karna", "abhi nahi"])
def test_do_not_place_is_never_consent(message):
    assert not nlu.is_yes(message) and nlu.is_no(message)


@pytest.mark.parametrize("message", ["Haan, ab order confirm kar do.", "हाँ"])
def test_hinglish_consent(message):
    assert nlu.is_yes(message)
