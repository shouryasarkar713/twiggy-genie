"""What the user's own words support, asked before a dish the model proposes is put in the cart.

A proposal is not a request. These functions read only the message and dish names; they change nothing. Where the
words could mean two things the callers ask the user instead of choosing."""
from __future__ import annotations

import re

from . import nlu

# "also", "one more", "aur ek ..." put something beside what is there
_ADDITIVE = re.compile(r"\b(?:also|another|more|extra|plus|bhi|saath|add\w*|jod\w*|dal do|daal(?!\s+(?:makhani|tadka|fry)\b)\w*)\b|"
                       r"\bas well\b|\btoo(?! (?:much|many|spicy|hot|big|little)\b)\b|"
                       r"\b(?:and|aur) (?=(?:a|an|one|two|three|four|five|ek|do|teen|\d)\b)")
_BILL_TOO = re.compile(r"\b(?:and|aur) (?:phir )?(?:the )?(?:bill|total)\b")

# words that say "I am hungry" or "something nice" and name nothing that could be searched for
_VAGUE_WORDS = frozenset("""i i'm im am so very really super hungry starving famished get me us something good nice tasty great yummy
    delicious sort out feed please pls some food to eat for want need just now kuch khana khane ko hai chahiye bhook bhookh lagi rahi
    yaar bhai mujhe accha acha achha mangwa do de ok okay hey hi the a""".split())
_VAGUE_MARKER = frozenset("hungry starving famished something bhook bhookh kuch".split())

# anything that asks for, chooses or agrees to something; a message with none of these and no food in it is talk
_REQUESTS = re.compile(r"\b(?:add\w*|order|get|send|bring|buy|put|have|take|want|need|give|go with|go for|do it|make|swap|replace|instead|"
                       r"chahiye|mangwa\w*|mangao|bhej\w*|lagao|laga|daal\w*|dal do|de do|dena|karo|kar do|kardo|yes|yeah|yep|ok|okay|sure|haan|"
                       r"theek|chalo|first|second|third|1st|2nd|3rd|one|that|this|same|usual|both|either|any|anything|whichever|choose|pick|"
                       r"decide|surprise|wala|wali|wahi|plates?|portions?|feed me|let'?s|sounds good|please)\b")


def additive(text: str) -> bool:
    """Do the words put something beside what is already there?"""
    return bool(_ADDITIVE.search(_BILL_TOO.sub(" ", text)))


def only_vague(text: str) -> bool:
    """"I'm starving, sort me out": hunger or a wish for something nice, and nothing to search on."""
    words = re.findall(r"[a-z']+", text)
    return bool(words) and set(words) <= _VAGUE_WORDS and bool(set(words) & _VAGUE_MARKER)


def asks_for_something(parsed: nlu.Parsed) -> bool:
    """Does the message name food, a limit or a wish to search on, or ask, choose or agree? "It's just me" does none."""
    if (parsed.dishes or parsed.cuisine or parsed.category or parsed.meal or parsed.quantities or parsed.quantity
            or parsed.diet or parsed.allergens or parsed.min_spice is not None or parsed.max_spice is not None
            or parsed.max_total is not None or parsed.max_eta is not None):
        return True
    if _REQUESTS.search(parsed.text):
        return True
    return any(name in parsed.text for name in nlu.restaurant_names())


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower())}


def kind(name: str) -> str:
    """What sort of dish this is: the last word of its name ("Mutton Biryani" and "Veg Dum Biryani" are both biryani)."""
    words = re.findall(r"[a-z]+", nlu.base_name(name).lower())
    return words[-1].rstrip("s") if words else ""


def distinctive(name: str) -> set[str]:
    """The words that pick this dish out from others of its kind ("mutton"); the whole name if there are none."""
    words = _words(nlu.base_name(name)) - {"veg"}
    return words - {kind(name)} or words


def names_it(name: str, text: str) -> bool:
    """The words pick out this particular dish, not merely its kind."""
    return bool(distinctive(name) & _words(text))


def mentions_it(name: str, text: str) -> bool:
    """The words speak of this dish or its kind."""
    return bool((distinctive(name) | {kind(name)}) & _words(text))
