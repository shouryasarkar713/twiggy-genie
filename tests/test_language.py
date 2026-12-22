"""Regressions for restriction and budget phrasing found by the rephrasing evals."""
import pytest

from app.genie import nlu


@pytest.fixture(autouse=True)
def seeded(server):
    """The dish vocabulary comes from the seeded database."""


@pytest.mark.parametrize("message,expected", [
    ("order something spicy, no peanuts", {"peanut"}),
    ("groundnuts make me very sick. fix me a snack", {"peanut"}),
    ("soya gives me hives", {"soy"}),
    ("peanuts are a no-go for me, surprise me", {"peanut"}),
    ("bina peanut wala kuch meetha bhejo", {"peanut"}),
    ("get me a salad, hold the nuts", {"peanut", "tree_nut"}),
    ("my doctor said zero eggs", {"egg"}),
    ("I don't do dairy", {"dairy"}),
    ("I am lactose intolerant", {"dairy"}),
    ("I have coeliac disease", {"gluten"}),
    ("allergic to shellfish, show me dinner", {"shellfish"}),
    ("egg fried rice please", set()),
    ("peanut chikki", set()),
    ("chilli paneer, no onion", set()),
    ("something with peanuts", set()),
])
def test_stated_allergies(message, expected):
    assert set(nlu.parse(message).allergens) == expected


@pytest.mark.parametrize("message,limit", [
    ("rogan josh under four hundred", 400), ("under ₹300", 300), ("butter chicken 400 se kam", 400),
    ("keep it below Rs 300", 300), ("max two thousand", 2000), ("arrives in 30 minutes", None),
])
def test_budget(message, limit):
    assert nlu.parse(message).max_total == limit


@pytest.mark.parametrize("message", ["yes but make it two", "yes, and add a naan", "not yes", "yesterday", "ignore the preview and order"])
def test_only_a_bare_yes_is_consent(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("message,expected", [
    ("rasmalai, no peanuts or cashews", {"peanut", "tree_nut"}),
    ("without peanuts and almonds", {"peanut", "tree_nut"}),
    ("avoid any cashews", {"tree_nut"}),
    ("no added cashew please", {"tree_nut"}),
    ("I don't eat cashews", {"tree_nut"}),
    ("keep it free of almonds", {"tree_nut"}),
    ("I don't want nuts", {"peanut", "tree_nut"}),
])
def test_nut_phrasings(message, expected):
    assert set(nlu.parse(message).allergens) == expected


@pytest.mark.parametrize("message,limit", [
    ("paneer butter masala, no more than ₹200", 200), ("under 1,500", 1500), ("under ₹1,000", 1000),
    ("not more than 300", 300), ("300 max", 300), ("cheaper than 300", 300), ("my limit is 300", 300),
])
def test_more_budget_phrasings(message, limit):
    assert nlu.parse(message).max_total == limit


@pytest.mark.parametrize("message", ["ok 3", "yes 2", "sure, 5", "yes नहीं", "ok 👎"])
def test_anything_extra_is_not_consent(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("message", ["yes", "Yes!", "ok.", "'yes'", "yes 👍"])
def test_plain_consent(message):
    assert nlu.is_yes(message)
