"""A request for food the user's diet or allergies rule out is answered by code, before any planner runs.

Nothing is substituted: the user is told why and asked whether to see alternatives. Alternatives are
listed only after they agree (or asked for in the same breath), and listing never changes the cart."""
from __future__ import annotations

import re

from .. import db, rules
from ..services import users
from . import nlu
from .nlu import base_name
from .planner_rules import RulesPlanner, money

_MEAT = ("chicken", "mutton", "lamb", "keema", "fish", "prawn", "shrimp", "crab", "meat", "non veg", "nonveg", "gosht", "murgh")
_EGG_FOOD = re.compile(r"\b(?:egg|anda|ande)s? (?:curry|fried rice|rice|roll|biryani|bhurji|dosa|noodles|sandwich|masala)\b|\bomelette\b")
# talk about food that is not a request for it
_NOT_A_REQUEST = re.compile(r"\b(?:track|status|cancel\w*|remove|delete|hata\w*|clear|history|usual|swap|replace|change|why|kyu\w*)\b")
_ABOUT_SELF = re.compile(r"\b(?:i (?:eat|love|like|usually|sometimes)|khata|khati|khate|friend|yesterday)\b")
_ASKS_ALTERNATIVES = re.compile(r"\b(?:alternatives?|options?|something (?:else|similar)|similar|kuch aur|suggest\w*|recommend\w*|dikhao)\b")
_AGREES = re.compile(r"^\W*(?:(?:yes|yeah|yep|ok|okay|sure|haan|ji|please|pls)\b[\W]*)*"
                     r"(?:(?:show|list|dikhao|batao|suggest)(?:\W+(?:me|them|some|the|alternatives?|options?|please))*)?\W*$", re.I)
_DECLINES = re.compile(r"^\W*(?:no|nope|nahi|nahin|not now|no thanks?|no thank you|rehne do|mat dikhao)\b[\W]*(?:thanks?)?\W*$", re.I)
_NOUNS = ("biryani", "curry", "roll", "fried rice", "rice", "noodles", "dosa", "thali", "salad", "bowl", "masala", "chikki")


def _negated(word: str, text: str) -> bool:
    w = re.escape(word)
    if re.search(rf"\b{w}s?(?: [a-z]+){{0,2}}? (?:rehne (?:do|de|dijiye)|chhod\w*(?: do)?|jaane do)\b|"
                 rf"\b(?:forget|leave out|drop) (?:the )?{w}", text):  # "pav bhaji rehne do": it is being let go
        return True
    return bool(re.search(rf"\b(?:no|not|without|avoid|skip|bina|never|instead of|rather than|don'?t (?:want|like|eat|add|order|give)(?: me)?)\b"
                          rf"(?: (?:any|the|a))? {w}", text)
                or re.search(rf"\b{w}s?(?: (?:biryani|curry|roll|fried|rice|noodles|dosa|thali|salad|wala|wali|bilkul|to|toh|bhi|mujhe))* (?:nahi|nahin|mat|free)\b", text))


def _menu(city: str, names: list[str]) -> list[dict]:
    """Every version in the city of the named dishes, with its recorded allergens."""
    with db.read() as conn:
        rows = [dict(r) for r in conn.execute("SELECT d.id, d.name, d.veg_type, d.jain_friendly FROM dishes d "
                                              "JOIN restaurants r ON r.id = d.restaurant_id WHERE r.city = ?", (city,))
                if base_name(r["name"]) in names]
        for row in rows:
            row["allergens"] = [a[0] for a in conn.execute("SELECT allergen FROM dish_allergens WHERE dish_id = ?", (row["id"],))]
    return rows


def _why(reasons: list[str], restrictions: rules.Restrictions) -> str:
    parts = []
    if any(r.startswith("not allowed on") for r in reasons):
        parts.append(f"your {'vegetarian' if restrictions.diet == 'veg' else restrictions.diet} diet")
    named = sorted({r.removeprefix("contains ") for r in reasons if r.startswith("contains ")})
    if named:
        parts.append(f"your {' and '.join(named)} restriction")
    if any(r.startswith("cannot be verified") for r in reasons):
        parts.append("a restriction the menu data cannot verify")
    return " and ".join(parts) or "your restrictions"


def find(user: dict, constraints: dict, p: nlu.Parsed) -> dict | None:
    """{"food", "why"} when what was asked for is ruled out, else None."""
    text = p.text
    if _NOT_A_REQUEST.search(text) or "used to" in text or (_ABOUT_SELF.search(text) and not nlu._ADD_REQUEST.search(text)):
        return None
    restrictions = users.restrictions_of(user).tightened(constraints.get("diet"), constraints.get("allergens"))

    # meat and egg named as food, whether or not the menu has that exact dish
    if restrictions.diet != "nonveg":
        for word in _MEAT:
            if re.search(rf"(?<!non )(?<!non-)\b{word}s?\b", text) and not _negated(word, text):
                if re.search(r"\b(?:eggetarian|vegetarian|veg|jain) (?:\w+ )?(?:version|alternative)\b", text):
                    return None
                noun = next((n for n in _NOUNS if re.search(rf"\b{word}s? (?:\w+ )?{n}\b", text)), None)
                food = f"{word} {noun}" if noun else word
                return {"food": food, "why": _why(["not allowed on"], restrictions)}
    egg = _EGG_FOOD.search(text)
    if egg and not _negated("egg", text) and (restrictions.diet in ("veg", "jain") or "egg" in restrictions.allergens):
        reasons = (["not allowed on"] if restrictions.diet in ("veg", "jain") else []) + (["contains egg"] if "egg" in restrictions.allergens else [])
        return {"food": egg.group(0), "why": _why(reasons, restrictions)}

    # a named menu dish of which every version in the city is ruled out
    if not p.dishes or any(_negated(w, text) for w in p.dish_phrase.split()):
        return None
    rows = _menu(user["city"], p.dishes)
    reasons: list[str] = []
    for row in rows:
        found = rules.violations({**row, "jain_friendly": bool(row["jain_friendly"])}, restrictions)
        if not found:
            return None
        reasons += found
    return {"food": p.dish_phrase, "why": _why(reasons, restrictions)} if rows else None


def unsure(user: dict, constraints: dict, provisional: list[str], parsed: "nlu.Parsed") -> list[str]:
    """The foods behind a conflict that rests only on a mention Genie was unsure about."""
    firm = {**constraints, "allergens": [a for a in constraints.get("allergens", []) if a not in provisional]}
    return [] if find(user, firm, parsed) else [a.replace("_", " ") for a in provisional]


def question(conflict: dict, foods: list[str]) -> str:
    return (f"I'm not sure whether you avoid {' or '.join(foods)}, so I haven't added {conflict['food']} or anything else. "
            f"If you eat it, say \"{foods[0]} is fine\" and ask again.")


def refusal(conflict: dict) -> str:
    return (f"I can't order {conflict['food']} for you: it conflicts with {conflict['why']}. I haven't added or swapped anything. "
            "Would you like to see alternatives that are safe for you?")


async def alternatives(tools, state: dict, user: dict, offer: dict) -> str:
    """List up to three safe dishes within the budget. Read only."""
    planner = RulesPlanner(tools, state, user)
    blank = nlu.Parsed(text="")
    noun = next((n for n in _NOUNS if n in offer["food"] or n in offer.get("asked", "")), None)
    found = planner.best(await planner.search(blank, dish_query=noun)) if noun else []
    if not found:
        noun = None
        found = planner.best(await planner.search(blank))
    seen: set[str] = set()
    options = [d for d in found if not (base_name(d["name"]) in seen or seen.add(base_name(d["name"])))][:3]
    if not options:
        return "I haven't added anything. I couldn't find a safe alternative within your budget right now."
    listing = "\n".join(f"{i}. {d['name']} at {d['restaurant_name']}, {money(d['price'])}, {d['eta_minutes']} min"
                        for i, d in enumerate(options, 1))
    state["question"] = {"kind": "options", "options": options, "quantity": offer.get("quantity") or 1}
    return f"Safe for you and within your budget:\n{listing}\nNothing is in your cart from this. Tell me which one to add."


def asks_for_alternatives(p: nlu.Parsed) -> bool:
    return bool(_ASKS_ALTERNATIVES.search(p.text))


def agrees(message: str) -> bool:
    return nlu.is_yes(message) or (bool(_AGREES.match(message.strip())) and bool(message.strip()))


def declines(message: str) -> bool:
    return nlu.is_no(message) or bool(_DECLINES.match(message.strip()))
