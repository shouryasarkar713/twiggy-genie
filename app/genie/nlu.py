"""Deterministic reading of a user message (English and common Hinglish).

Used for two things: the restrictions stated in chat are enforced in code whichever planner is
active, and the offline rule-based planner uses the rest to decide what to do."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import db, rules

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "ek": 1, "teen": 3, "char": 4, "paanch": 5}
CUISINES = {"chinese": "Chinese", "south indian": "South Indian", "north indian": "North Indian", "street food": "Street Food",
            "healthy": "Healthy", "seafood": "Seafood", "biryani": "Biryani"}
# Meal words -> dish names from this menu that fit them.
CATEGORIES = {
    "dessert": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "sweet": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "meetha": ["Gulab Jamun", "Rasmalai", "Fruit Custard", "Chocolate Brownie", "Peanut Chikki"],
    "breakfast": ["Idli Sambar", "Masala Dosa", "Mysore Masala Dosa", "Medu Vada", "Rava Upma", "Aloo Paratha"],
    "light": ["Idli Sambar", "Sprouts Chaat", "Millet Khichdi", "Quinoa Salad", "Paneer Tikka Salad", "Rava Upma", "Jeera Rice", "Fruit Custard"],
    "snack": ["Bhel Puri", "Pani Puri", "Vada Pav", "Dabeli", "Medu Vada", "Sprouts Chaat"],
}
MAIN_MEALS = ("lunch", "dinner", "meal", "khana", "food")
_LIMIT_WORDS = (r"(?:under|below|within|less than|not? more than|cheaper than|at most|max(?:imum)?(?: of| is)?|"
                r"limit(?: is| of)?|budget(?: is| of)?|upto|up to)")
_UNTRACKED_KNOWN = ("fish", "sesame", "mustard")
_ALLERGY_WORD = r"(?:ground\s?nuts?|tree\s?nuts?|dry\s?fruits?|shell\s?fish|sea\s?food|[a-z]+)"

# Words that turn up next to "allergy" without naming a food ("a nut allergy but ...", "a peanut allergy so ...").
NOT_ALLERGENS = frozenset("""a add advice alert also although am an and any anyway anything are as at bad be because been but
    can care careful certain could do does dont dust everything food for free friend from get give got had has have help her his
    however i if in info is issue it its just know known like me mild my need new no not nothing of on one or order our pet please
    pollen problem really season seasonal serious severe should skin so some something spicy strong tell thank thanks that the
    their then these this those though to too very want was we what when which will with without would yet you your""".split())


@dataclass
class Parsed:
    text: str
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    max_total: int | None = None
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    quantity: int | None = None
    cuisine: str | None = None
    category: str | None = None
    meal: bool = False
    dishes: list[str] = field(default_factory=list)  # base dish names this request refers to
    dish_phrase: str = ""


def normalise(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", text)  # 1,500 -> 1500
    return re.sub(r"\s+", " ", text.lower().replace("’", "'").replace("₹", " rs ").replace(",", " , ")).strip()


def base_name(name: str) -> str:
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


_vocabulary: tuple[str, list[str]] | None = None


def dish_vocabulary() -> list[str]:
    global _vocabulary
    key = str(db.settings.db_path)
    if not _vocabulary or _vocabulary[0] != key:
        with db.read() as conn:
            names = sorted({base_name(r[0]) for r in conn.execute("SELECT DISTINCT name FROM dishes")})
        _vocabulary = (key, names)
    return _vocabulary[1]


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") and w not in ("plus",) else w for w in words]


def match_dishes(text: str) -> tuple[list[str], str]:
    """Menu dishes named in the text. A full name wins; otherwise the longest run of words that
    some dish names contain ("paneer biryani", "chicken biryani", "prawn curry", "dosa")."""
    words = _tokens(text)
    names = {n: _tokens(n) for n in dish_vocabulary()}
    full = [n for n, t in names.items() if any(words[i:i + len(t)] == t for i in range(len(words)))]
    if full:
        longest = max(len(names[n]) for n in full)
        keep = [n for n in full if len(names[n]) == longest]
        return keep, " ".join(names[keep[0]])
    head_words = {w for t in names.values() for w in t} - {"veg", "coastal", "bowl", "peanut", "egg"}
    best: tuple[int, int, list[str], str] | None = None
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            run = words[i:i + size]
            if size == 1 and run[0] not in head_words:
                continue
            found = [n for n, t in names.items() if set(run) <= set(t)]
            if found and (best is None or size > best[0]):
                best = (size, i, found, " ".join(run))
        if best:
            break
    return (best[2], best[3]) if best else ([], "")


# Words that say a food harms someone, however the sentence is built ("soya gives me hives").
_HEALTH_CUE = re.compile(r"allerg|intoler|\bhives\b|\brash|\breact|anaphyla|\bsick\b|\bill\b|swell|c(?:oe|e)liac|"
                         r"\bkill|\bdeadly|\bdangerous|"
                         r"(?:can'?t|cannot|can not|mustn'?t|must not) (?:have|eat|take|digest)")


def _known(word: str) -> tuple[str, ...]:
    names = rules.normalize_allergen(word)
    return names if all(n in rules.TRACKED or n in ("fish", "sesame", "mustard") for n in names) else ()


# Allergen category words. Ingredient words (paneer, prawn, butter) are left out on purpose.
_CATEGORY_WORDS = (r"(?:peanuts?|ground ?nuts?|moongphali|mungfali|tree ?nuts?|dry ?fruits?|nuts?|cashews?|kaju|almonds?|badam|"
                   r"walnuts?|pistachios?|pista|hazelnuts?|pecans?|dairy|lactose|milk|gluten|wheat|soy|soya|soybeans?|eggs?|shell ?fish|sea ?food)")


def _mentioned(text: str) -> list[str]:
    """Fail safe: an allergen word that is not part of a dish the user is asking for, and is not
    clearly wanted ("with peanuts"), is treated as something to avoid, however it is phrased."""
    rest = text
    for name in dish_vocabulary():
        rest = re.sub(rf"\b{re.escape(name.lower())}s?\b", " ", rest)
    found: list[str] = []
    for match in re.finditer(rf"\b{_CATEGORY_WORDS}\b", rest):
        before = rest[:match.start()].rstrip()
        after = rest[match.end():].lstrip()
        negated = re.search(r"\b(?:no|not|never|nothing|anything|none|neither|don'?t|can'?t|cannot)\b[^,.;!?]*$", before)
        if not negated and re.search(r"\b(?:with|extra|love|like|want|some|more|add)$", before):
            continue
        if re.match(r"(?:curry|roll|rice|biryani|noodles|chikki)\b", after):
            continue
        found += rules.normalize_allergen(match.group(0))
    return found


def _digits(text: str) -> str:
    """"four hundred" -> "400", "two thousand" -> "2000"."""
    units = "|".join(NUMBER_WORDS)

    def value(match):
        number = match.group(1)
        base = int(number) if number.isdigit() else 1 if number in ("a", "one") else NUMBER_WORDS[number]
        total = base * {"hundred": 100, "sau": 100, "thousand": 1000, "hazaar": 1000}[match.group(2)]
        return str(total + (50 if match.group(3) else 0))

    return re.sub(rf"\b({units}|a|\d+) (hundred|sau|thousand|hazaar)( (?:and )?fifty)?\b", value, text)


def _allergens(text: str) -> list[str]:
    found: list[str] = []
    soft = [rf"({_ALLERGY_WORD})[- ]free\b", rf"({_ALLERGY_WORD}) (?:nahi|mat)\b"]
    # A stated allergy counts even when the menu cannot verify it, but only words that can name a food.
    stated = (rf"(allergic|allergy|allergies)((?: (?:is|are|include|includes))?(?: to| of|:)?) "
              rf"({_ALLERGY_WORD}(?:(?: ,| and| or) {_ALLERGY_WORD})*)")
    for match in re.finditer(stated, text):
        kind, link, listed = match.groups()
        parts = re.split(r"( , | and | or )", listed)
        for position in range(0, len(parts), 2):
            word, names = parts[position], rules.normalize_allergen(parts[position])
            known = all(x in rules.TRACKED or x in _UNTRACKED_KNOWN for x in names)
            # an unfamiliar word counts after "allergic" or "allergy to/is"; later in a list only if it ends the phrase
            rest = text[match.start(3) + len("".join(parts[:position + 1])):]
            plausible = word not in NOT_ALLERGENS and (kind == "allergic" or bool(link)) and (
                position == 0 or bool(re.match(r"\s*($|[.;!?,])", rest)))
            if (known and word not in NOT_ALLERGENS) or plausible:
                found += names
            elif position:
                break  # "allergic to shellfish, show me dinner" is one allergy
    for match in re.finditer(rf"({_ALLERGY_WORD}) allerg(?:y|ies)\b", text):
        if match.group(1) not in NOT_ALLERGENS:
            found += rules.normalize_allergen(match.group(1))
    # every item of "no peanuts, cashews or almonds" counts
    lead = r"\b(?:no|without|avoid|skip)(?: any| added| more| extra| the)* "
    for match in re.finditer(lead + rf"({_ALLERGY_WORD}(?:(?: ,| and| or| nor)(?: no| any)? {_ALLERGY_WORD})*)", text):
        for word in re.split(r"(?: ,| and| or| nor)(?: no| any)? ", match.group(1)):
            names = rules.normalize_allergen(word)
            if not all(x in rules.TRACKED or x == "fish" for x in names):
                break
            found += names
    for pattern in soft:  # "no onion" is a preference; "no peanuts" is a restriction
        for match in re.finditer(pattern, text):
            names = rules.normalize_allergen(match.group(1))
            if all(n in rules.TRACKED or n == "fish" for n in names):
                found += names
    for clause in re.split(r"[.;!?]| , | but ", text):
        if not _HEALTH_CUE.search(clause):
            continue
        if re.search(r"c(?:oe|e)liac", clause):
            found.append("gluten")
        words = re.findall(r"[a-z]+", clause)
        for word in words + [f"{a} {b}" for a, b in zip(words, words[1:])]:
            found += _known(word)
    return list(dict.fromkeys(found))


def parse(message: str) -> Parsed:
    text = _digits(normalise(message))
    p = Parsed(text=text)

    if re.search(r"\bjain\b", text):
        p.diet = "jain"
    elif re.search(r"\b(eggetarian|eggitarian)\b", text):
        p.diet = "eggetarian"
    elif re.search(r"(?<!non[- ])(?<!non)\b(vegetarian|i'?m veg|i am veg|pure veg|veg (?:food|meal|dinner|lunch|only)|shakahari)\b", text):
        p.diet = "veg"
    elif re.search(r"\bvegan\b", text):
        p.diet, p.allergens = "veg", ["dairy", "egg"]
    p.allergens = list(dict.fromkeys(p.allergens + _allergens(text) + _mentioned(text)))

    money = re.search(_LIMIT_WORDS + r"\s*(?:rs\.? ?|inr ?)?(\d{2,6})(?!\s*(?:min|km|\d))", text) \
        or re.search(r"(\d{2,6})\s*(?:rs\b|rupees|rupaye|bucks)?\s*(?:ke andar|se kam|tak\b|or less|budget|max(?:imum)?\b|limit\b)", text)
    if money:
        p.max_total = int(money.group(1))
    eta = re.search(r"(\d{1,3})\s*(?:min(?:ute)?s?\b|mins\b)", text)
    if eta:
        p.max_eta = int(eta.group(1))

    if re.search(r"\b(less spicy|not spicy|not too spicy|mild|kam (?:teekha|tikha|spicy|mirch))\b", text):
        p.max_spice = 2
    elif re.search(r"\b(spicy|teekha|tikha|masaledar|chatpata|fiery)\b", text):
        p.min_spice = 3

    rest = re.sub(_LIMIT_WORDS + r"\s*(?:rs\.? ?)?\d+(?:\s*min\w*)?|\d+\s*(?:min\w*|rs\b|rupees)", " ", text)
    qty = re.search(r"\b(?:for )?(\d{1,2})\b(?!\s*(?:st|nd|rd|th|am|pm))", rest) \
        or re.search(r"\b(" + "|".join(w for w in NUMBER_WORDS if w != "one") + r")\b", rest) \
        or re.search(r"\b(do)\b (?=plate|[a-z]+ (?:dosa|biryani|chahiye|mangao))", rest)
    if qty:
        value = qty.group(1)
        p.quantity = 2 if value == "do" else int(value) if value.isdigit() else NUMBER_WORDS[value]
    elif re.search(r"\ba couple\b", text):
        p.quantity = 2

    food = re.sub(r"\b(no|without|avoid|skip|bina) " + _ALLERGY_WORD + r"|" + _ALLERGY_WORD + r"[- ]free|allerg\w+ (?:to )?" + _ALLERGY_WORD, " ", text)
    p.dishes, p.dish_phrase = match_dishes(food)
    for word, cuisine in CUISINES.items():
        if re.search(rf"\b{word}\b", food) and not (word in ("biryani", "seafood") and p.dish_phrase not in ("", "biryani")):
            p.cuisine = cuisine
    if p.cuisine == "Biryani" and p.dish_phrase == "biryani":
        p.dishes, p.dish_phrase = [], ""
    for word in CATEGORIES:
        if re.search(rf"\b{word}s?\b", text):
            p.category = word
            break
    p.meal = any(re.search(rf"\b{w}\b", text) for w in MAIN_MEALS)
    return p


_YES = {"yes", "yes please", "yeah", "yep", "yup", "y", "confirm", "confirmed", "yes confirm", "confirm order", "confirm it", "place it",
        "place order", "place the order", "yes place it", "yes place the order", "yes place order", "go ahead", "yes go ahead", "do it",
        "order it", "yes order it", "sure", "ok", "okay", "ok place it", "sounds good", "haan", "haan ji", "ha", "han", "haan kar do",
        "kar do", "order kar do", "haan order kar do", "theek hai"}
_NO = {"no", "nope", "no thanks", "not now", "don't", "dont", "don't order", "stop", "wait", "cancel", "cancel it", "nahi", "mat karo", "no don't"}


def _bare(message: str) -> str:
    """Only punctuation is ignored: a digit, another script or an emoji such as a thumbs-down changes the meaning."""
    text = message.lower().replace("’", "'")
    return re.sub(r"[\s.,!?;:\"…\-👍✅]+", " ", text).strip(" '")


def is_yes(message: str) -> bool:
    """Only a message that is nothing but consent. "yes but make it two" and "place order?" are not."""
    return not re.search(r"[?？؟]", message) and _bare(message) in _YES


def is_no(message: str) -> bool:
    return _bare(message) in _NO


_CANCEL = re.compile(
    r"(?:(?:yes|ok|okay|please|pls|no) )*(?:i want to |can you |go ahead and )?cancel(?: (?:it|that|this|(?:(?:my|the|this|that) )?(?:last )?order(?: ord_[a-z0-9]+)?))?"
    r"(?: (?:please|pls|now))*(?: (?:because|as|since) .*)?"
    r"|(?:(?:mera|yeh|ye) )?order cancel (?:kar do|karo|kardo|kar dijiye)")


def wants_cancel(message: str) -> bool:
    """True only for an instruction to cancel: not "don't cancel", not a question about cancelling."""
    if re.search(r"[?？؟]", message) and not re.match(r"\s*can you cancel", message, re.I):
        return False
    text = re.sub(r"[\s.,!?;:]+", " ", message.lower().replace("’", "'")).strip()
    return bool(_CANCEL.fullmatch(text))
