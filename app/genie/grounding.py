"""Checks the model's words before the user sees them.

Model text is released one sentence at a time, so it still streams. A sentence is held back and
replaced when it:
- says an order was placed or cancelled without a matching transaction event,
- says everything is closed while restaurants are open,
- presents a dish, restaurant or price that no tool result in this chat supports, or
- describes ingredients, which the menu data does not record.

What counts as verified comes only from tool results (and only dishes safe for this user now).
This is a filter on wording, so it is a second line: carts, previews, prices and orders are built
by code from the database whatever the model says."""
from __future__ import annotations

import re

from .. import db, rules
from .nlu import base_name, dish_vocabulary, romanise

PLACED_CORRECTION = ('Correction: nothing was placed or cancelled by this message. An order is placed only when you answer "yes" '
                     "to a preview shown by the app.")
CLOSED_CORRECTION = "Correction: restaurants are open right now. Nothing matched your restrictions or filters."
NO_ALTERNATIVE = "I couldn't find a verified alternative in the current menus."

# A new order: only this turn's successful placement can support these.
_PLACED = re.compile(
    r"\border(?: has| is|'s| was)?(?: been| now| successfully| already)* (?:placed|submitted)\b|"
    r"\bi(?:'ve| have)? (?:just |now |already )?submitted (?:your|the) order\b|\border (?:submit|place) ho chuka\b|"
    r"\bi(?:'ve| have)? (?:just |now |already )?(?:placed|ordered|booked)\b|\bi went ahead and (?:ordered|placed)\b|"
    r"\bi(?:'ve| have) (?:just |now |already )?confirmed (?:your|the) order\b|\border (?:went through|is successful|successful)\b|"
    r"\b(?:it'?s|that'?s|you'?re all) (?:now )?ordered\b|\bbooked it\b|\border (?:book )?ho (?:chuka|chuki)\b|\border book ho ga(?:ya|yi)\b|"
    r"ऑर्डर (?:बुक )?हो (?:ग|चुक)|ऑर्डर बुक|"
    r"\b(?:successfully )?placed (?:your|the) order\b|\byour (?:new )?order is in\b|\border placed\b|"
    r"\border (?:(?:place|confirm) )?(?:ho|kar) (?:gaya|gya|diya)\b|\border (?:laga|de) diya\b|\border (?:place|confirm) (?:ho|kar) rah[ai]\b|"
    r"\border is (?:now )?being (?:placed|processed|confirmed|submitted)\b|\bi(?:'m| am) (?:now )?placing (?:your|the|that|this) order\b|"
    r"\bplacing (?:your|the) order (?:right )?now\b|"
    r"\border (?:is|has been)(?: now| successfully)? (?:booked|complete|completed|created)\b|\border has been successfully (?:created|booked)\b|"
    r"\border (?:has been|was|is) sent to the (?:restaurant|kitchen)\b|\b(?:is|are) (?:now )?ordered\b|\bconsider it (?:ordered|done)\b|"
    r"\border confirm(?:ed)? (?:hai|he)\b|\border lag ga(?:ya|yi)\b|ऑर्डर लग ग|"
    r"ऑर्डर (?:प्लेस |कन्फर्म )?(?:हो ग|कर दि)", re.I)
_PAST_ORDER = re.compile(r"\b(?:last|previous|earlier|old|yesterday|past)\b", re.I)
# The state of an order: also true of an earlier order that tracking or history showed to be live.
_STATUS = re.compile(
    r"\border(?: has| is|'s| was)?(?: been| now| successfully| already)* (?:confirmed|received|accepted)\b|"
    r"\border(?: is|'s)(?: now| already)? (?:on (?:its|the) way|out for delivery|being (?:prepared|cooked|made|delivered))\b|"
    r"\bfood(?: is|'s)(?: now)? (?:on (?:its|the) way|out for delivery|being (?:prepared|cooked|delivered))\b|"
    r"\b(?:restaurant|kitchen) (?:has )?(?:received|got|accepted|confirmed) (?:your|the) order\b|"
    r"\brestaurant ko (?:aapka )?order mil gaya\b|\border (?:raaste|raste) (?:mein|me) hai\b", re.I)
_CANCELLED_BY_ME = re.compile(r"\brefund (?:has been|is being|was) (?:initiated|processed|issued)\b|\bi(?:'ve| have)? (?:just |now )?cancell?ed\b|\bsuccessfully cancell?ed\b|\bcancel(?:led)? kar diya\b|"
                              r"(?:रद्द|कैंसल) कर दि", re.I)
_CANCELLED_STATE = re.compile(r"\border\b[^.?!]{0,40}?\b(?:has been|is|was|'s)(?: now)? cancell?ed\b|\b(?:cancelled|canceled) (?:your |the )?order\b|"
                              r"\border cancel(?:led)? (?:ho|kar) (?:gaya|diya)\b|ऑर्डर (?:रद्द|कैंसल) हो", re.I)
# A claim is excused only by what comes before it ("once you say yes, your order is placed") or a condition right after it.
_HEDGE_BEFORE = re.compile(r"\b(?:not|never|once|after|when|if|before|until|unless|to be|to get|nahi|would|should|whether|want)\b|n't|\bno\b(?!\s*,| (?:problem|worries|need))|\bnothing(?: has| had)?(?: been)?\s*$", re.I)
_CONDITION = re.compile(r"\b(?:yes|confirm\w*|say|reply|tap)\b", re.I)
_HEDGE_AFTER = re.compile(r"^\W*(?:\w+\W+){0,2}?(?:once|after|when|if|as soon as|only)\b", re.I)
CLOSED_CLAIM = re.compile(
    r"\bno (?:restaurants?|places?|kitchens?)\b[^.?!]{0,60}\bopen\b|\bnothing (?:is|seems to be) open\b|"
    r"\b(?:all|every) (?:the )?(?:restaurants?|places?|kitchens?)\b[^.?!]{0,40}\bclosed\b|"
    r"\b(?:restaurants are|everything is) (?:currently |all )?closed\b", re.I)

# Dishes people expect but this menu may not have. Real menu names are read from the database.
_OTHER_FOODS = ("korma", "jalebi", "halwa", "ladoo", "laddu", "barfi", "burfi", "kheer", "rasgulla", "kulfi", "ice cream", "falooda",
                "pizza", "burger", "pasta", "momo", "momos", "sushi", "uttapam", "poha", "naan", "roti", "kulcha", "lassi", "chai",
                "coffee", "soup", "sandwich", "milkshake", "juice", "kebab", "shawarma", "taco", "ramen", "samosa", "pakora",
                "dhokla", "kachori", "chaas", "buttermilk", "cake", "pastry", "waffle", "pancake", "lobster", "thermidor", "steak", "lasagna",
                "risotto", "nachos", "fries", "donut", "croissant", "hot dog", "quesadilla", "burrito", "dumpling", "spring roll")
# A word before one of these usually makes a specific dish name ("sesame chikki", "mango lassi").
_HEADS = ("chikki", "curry", "masala", "roll", "salad", "soup", "thali", "biryani", "rice", "noodles", "dosa", "tikka", "paneer",
          "bowl", "custard", "puri", "bhaji", "bhature", "chaat", "upma", "khichdi", "paratha", "vada", "manchurian", "korma",
          "halwa", "lassi", "kheer", "brownie", "jamun", "sambar", "makhani", "josh", "fry")
# Only these, in front of a common dish word, make it a specific dish name. Ordinary words ("have", "other",
# "safe") never do: a filter that guesses from any neighbouring word removes true sentences.
_FOOD_WORDS = frozenset("""aloo apple badam baingan banana beetroot bhindi butter capsicum carrot chana chettinad chicken chilli
    chocolate cheese coconut coffee corn curd dal date dry egg fish fruit garlic ginger gobi gongura hakka hyderabadi jaggery
    kadai kaju kashmiri kesar kung lemon mango malai masala methi millet mint mushroom mutton mysore onion palak paneer pao
    peanut peri pista prawn pudina quinoa rajma rava rose saffron schezwan sesame soya spinach sprouts strawberry sweet tamarind
    tandoori tikka til tofu tomato vanilla veg vegetable walnut""".split())
# generic words that are not a dish on their own even with a food word in front
_GENERIC = frozenset({"veg rice", "sweet rice", "veg curry", "veg roll", "veg biryani", "veg thali"})
_INGREDIENTS = re.compile(r"\b(?:made (?:with|from|of)|ingredients?|cooked (?:in|with)|served with|topped with|filled with|stuffed with|"
                          r"no onion|onion[- ]free|garlic|root veg)\b", re.I)
_DATA_TALK = re.compile(r"\b(?:menu data|not record|does ?n'?t (?:record|list|track)|can(?:'t|not) verify)\b", re.I)
_DENIES = re.compile(r"\b(?:no|not|none|never|without|unavailable|unable|sorry|avoid|contains?|nahi)\b|n't\b", re.I)
# phrases with "no" or "can't" in them that recommend rather than refuse
_CASUAL = re.compile(r"can(?:'t|not) go wrong|no problem|not a problem|no worries|why not|can't miss|no need to worry", re.I)
_LEAD_IN = frozenset("around about only under over in at for just within get try add order the your this that here there from and or delivery time".split())
# "Would you like me to check for those?" means nothing once "those" has been removed
_FOLLOW_UP = re.compile(r"^\W*(?:would you like|should i|shall i|want me to|do you want)\b[^.!]*\b(?:those|these|them|that one)\b", re.I)
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|approx|incl|excl|inc|vs|etc|rs|no)\.)$", re.I)


def _plain_text(text: str) -> str:
    text = text.replace("\u2019", "'").replace("\u2011", "-").replace("\u2010", "-").replace("\u202f", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z]+", " ", text.lower()) + " "


# What the model says it did, checked against the calls this turn really made or had refused.
_REFUSED_CLAIM = re.compile(r"\b(?:system|app|tool|it) (?:has )?(?:rejected|refused|blocked|declined|did ?n'?t let|would ?n'?t let|would not let|did not let)\b|"
                            r"\b(?:was|were|got) (?:rejected|refused|blocked)\b|\bsystem ne\b[^.?!]{0,60}?\b(?:mana|nahi hone|reject|refuse)")
_TWICE = re.compile(r"\btwice\b|\btwo times\b|\bdo baar\b|दो बार")
_TRIED_CLAIM = re.compile(r"\bi (?:have )?tried (?:to )?(?:add|remov|updat|chang|replac|clear|empty|set)|\b(?:karne|hatane) ki (?:do baar )?koshish ki\b|koshish ki\b")
_DONE_CLAIM = re.compile(r"\bi(?:'ve| have)? (?:just |now |also )?(?:removed|cleared|emptied|replaced|swapped|updated|changed)\b|"
                         r"\b(?:maine )?[^.?!]{0,40}?\b(?:hata di(?:ya|ye)?|badal di(?:ya)?|khali kar di(?:ya)?|update kar di(?:ya)?)\b")
_SEARCH_CLAIM = re.compile(r"\bi (?:also |have |just )?(?:searched|checked the menus?|looked)\b|\bsearch(?:ed|ing)? (?:for )?(?:it )?(?:both )?(?:with and )?without\b|"
                           r"\b(?:maine )[^.?!]{0,60}\bsearch ki(?:ya)?\b")
_UNFILTERED_CLAIM = re.compile(r"\bwithout (?:the |your |any |a )?(?:[a-z-]+ ){0,3}(?:filter|restriction)\b|"
                               r"\b(?:filter|restriction) (?:was )?(?:removed|turned off|lifted)\b|\beven with (?:your |the )?[a-z -]{0,30}filter removed\b|"
                               r"\bfilter hata ?(?:ke|kar)\b")
_WAIT_CLAIM = re.compile(r"\b(?:app|system)\b[^.?!]{0,40}\b(?:needs?|take|taking) (?:a )?(?:moment|minute|while|some time)\b|"
                         r"\b(?:app|system)\b[^.?!]{0,60}\btry again (?:in a (?:moment|bit|while)|shortly|later)\b")
# the model writing its own working-out into the reply
_WORKING = re.compile(r"^(?:the user (?:said|says|wants|asked|is)\b|i (?:won't|will not|don't need to) call\b)|\bplace_order\b")
_CHANGES = ("add_to_cart", "update_cart_item", "replace_cart_item", "apply_cart_changes", "clear_cart", "cancel_order")


class Guard:
    def __init__(self, *, message: str, restrictions: rules.Restrictions, grounded: list, amounts: set, events: list,
                 cancelled_order_seen: callable, open_now: bool, totals: set | None = None,
                 live_order_seen: callable = lambda: False, ledger: list | None = None):
        self.ledger = ledger  # None: no record to check claims against
        self.message = _words(message)
        self.restrictions, self.grounded, self.amounts, self.events = restrictions, grounded, amounts, events
        self.totals = set() if totals is None else totals  # cart totals seen this turn
        self.cancelled_order_seen, self.open_now, self.live_order_seen = cancelled_order_seen, open_now, live_order_seen
        with db.read() as conn:
            self.restaurants = [r[0] for r in conn.execute("SELECT name FROM restaurants")]
            self.cuisines = [r[0].lower() for r in conn.execute("SELECT DISTINCT cuisine FROM restaurants")]
        self.menu_names = [n.lower() for n in dish_vocabulary()]
        self.foods = sorted(set(self.menu_names) | set(_OTHER_FOODS), key=len, reverse=True)
        self.restricted_names = set()
        if restrictions.allergens:
            with db.read() as conn:
                marks = ",".join("?" * len(restrictions.allergens))
                self.restricted_names = {_words(base_name(r[0])).strip() for r in conn.execute(
                    f"SELECT DISTINCT d.name FROM dishes d JOIN dish_allergens a ON a.dish_id = d.id WHERE a.allergen IN ({marks})",
                    restrictions.allergens)}
        self.removed: list[str] = []      # reasons, for the closing note
        self.filtered: list[dict] = []   # what was removed, reported with the turn so it can be audited

    # -- what is verified right now ---------------------------------------------------
    def safe_entries(self) -> list:
        return [g for g in self.grounded
                if not rules.violations({"allergens": g["allergens"], "veg_type": g["veg_type"], "jain_friendly": g["jain"]},
                                        self.restrictions)]

    # -- the checks ---------------------------------------------------------------
    def check(self, sentence: str) -> str | None:
        """None when the sentence may be shown, otherwise the reason."""
        text = _plain_text(sentence)
        if not text:
            return None
        claim = self._order_claim(text)
        if claim:
            return claim
        if _WORKING.search(text.lower()):
            return "working"
        if self._false_action(text):
            return "action"
        if CLOSED_CLAIM.search(text) and self.open_now:
            return "closed"
        if _INGREDIENTS.search(text) and not _DATA_TALK.search(text):
            return "ingredients"
        if self._wrong_price(text):
            return "price"
        if self._false_safety(text):
            return "safety"
        return self._unverified_name(text)

    def _false_action(self, text: str) -> bool:
        """A statement about something done in this turn that the record of calls does not bear out."""
        if self.ledger is None:
            return False
        low = text.lower()
        failed = [e for e in self.ledger if not e["ok"]]
        changes = [e for e in self.ledger if e["name"] in _CHANGES]
        searches = [e for e in self.ledger if e["name"] in ("search_restaurants", "get_menu", "get_suggestions")]
        if _REFUSED_CLAIM.search(low) and len(failed) < (2 if _TWICE.search(low) else 1):
            return True
        if _TRIED_CLAIM.search(low) and len(changes) < (2 if _TWICE.search(low) else 1):
            return True
        if _DONE_CLAIM.search(low) and not any(e["ok"] for e in changes):
            return True
        if _UNFILTERED_CLAIM.search(low) and not any(not e["args"].get("exclude_allergens") and e["ok"] for e in searches):
            return True
        # "the app needs a moment": no tool ever asked for a wait, so it is said only of a real failure
        if _WAIT_CLAIM.search(low) and not any(e.get("code") == "INTERNAL_ERROR" for e in failed):
            return True
        return bool(_SEARCH_CLAIM.search(low)) and not searches

    def _order_claim(self, text: str) -> str | None:
        text = re.sub(r"[*_`~]+", "", text)

        def claimed(pattern) -> bool:
            for match in pattern.finditer(text):
                # a hedge counts next to the claim, or earlier in the sentence when it is about the user's yes
                sentence = re.split(r"[;:.!?]| but | - | — ", text[:match.start()])[-1]
                earlier, _, near = sentence.rpartition(",")
                rest = text[match.end():]
                end = re.search(r"[,.!?;]| - | — | and ", rest)
                if end and end.group() == "?":
                    continue
                if _HEDGE_BEFORE.search(near) or (_HEDGE_BEFORE.search(earlier) and _CONDITION.search(earlier)):
                    continue
                if not _HEDGE_AFTER.match(rest):
                    return True
            return False

        if _PAST_ORDER.search(text) and self.live_order_seen():
            return None  # about an earlier order that history or tracking returned
        kinds = {e["type"] for e in self.events}
        if "order_placed" not in kinds:
            if claimed(_PLACED) or (claimed(_STATUS) and not self.live_order_seen()):
                return "claim"
        if "order_cancelled" not in kinds:
            if claimed(_CANCELLED_BY_ME) or (claimed(_CANCELLED_STATE) and not self.cancelled_order_seen()):
                return "claim"
        return None

    def _wrong_price(self, text: str) -> bool:
        found = [int(x.replace(",", "") or 0) for x in re.findall(r"(?:₹|\brs\.? ?|\binr ?)\s?(\d[\d,]*)", text, re.I)]
        found += [int(x) for x in re.findall(r"\b(\d{2,5}) ?(?:rupees|rs\b|inr\b|rupaye|bucks\b|/-)", text, re.I)]
        if not found:
            return False
        comparing = re.search(r"\b(?:over|under|below|above|more|less|cheaper|saves?|extra|left|short|difference|leaves?|remaining)\b", text, re.I)
        words = _words(text)
        named = [g for g in self.safe_entries() if f" {_words(base_name(g['name'])).strip()} " in words]
        allowed = set(self.amounts)
        if len({base_name(g["name"]) for g in named}) == 1 and len(found) == 1 and not comparing:
            # one dish, one figure: it must be that dish's price, its total, or a whole number of them
            allowed = {n * g["price"] for g in named for n in range(1, 21)} | {g["total"] for g in named if g.get("total")} | self.totals
        if re.search(r"\bthan usual\b", text, re.I):
            comparing = None
        gaps: set = set()
        if comparing:  # what is left of a limit after a cart total, or the difference between two dishes named
            gaps = {abs(a - t) for a in self.amounts for t in self.totals}
            prices = {x for g in named for x in (g["price"], g.get("total")) if x}
            gaps |= {abs(a - b) for a in prices for b in prices}
        return any(v not in allowed and v not in gaps for v in found)

    def _false_safety(self, text: str) -> bool:
        lowered = text.lower()
        if re.search(r"safe for (?:any|all|every)(?:one with)? (?:an )?allerg|(?:completely|totally|100%|guaranteed)(?: \w+)?[- ](?:safe|free)|"
                     r"no (?:risk|chance) of (?:cross|contaminat|traces)|safe (?:to eat )?(?:with|for) (?:any|all|every)", lowered):
            return True
        words = _words(text)
        # reassurance about a menu dish that contains something this user must avoid
        warning = re.search(r"\bnot (?:safe|suitable)|is ?n'?t (?:safe|suitable)|are ?n'?t (?:safe|suitable)|\bcontains\b|left (?:it |them )?out|excluded|removed|skipped", lowered)
        if not warning and re.search(r"(?:won'?t|will not) hurt|no need to avoid|does ?n'?t contain|does not contain|safe (?:for you|to eat)|you can (?:eat|have|enjoy)", lowered) \
                and any(f" {name} " in words for name in self.restricted_names):
            return True
        for g in self.grounded:
            if f" {_words(base_name(g['name'])).strip()} " in words:
                for allergen in g["allergens"]:
                    spoken = allergen.replace("_", "[ -]?")
                    if re.search(rf"\b{spoken}s?[- ]free\b|\b(?:no|without|contains no) {spoken}", lowered):
                        return True
        return False

    def _unverified_name(self, text: str) -> str | None:
        if re.search(r"[\u0900-\u097F]", text):
            text = re.sub(r"\bmoongphali\b", "peanut", romanise(text))
        rest, named = text, []
        for name in self.restaurants:
            if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", rest, re.I):
                named.append(name)
                rest = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " , ", rest, flags=re.I)
        # a restaurant-like name with a number that does not exist and that the user did not say
        for invented in re.findall(r"\b((?:[A-Z][a-z]+ ){2,4})\d{1,3}\b", rest):
            words = [w for w in invented.split() if w.lower() not in _LEAD_IN]
            if len(words) >= 2 and _words(" ".join(words)) not in self.message:
                return "restaurant"
        entries = self.safe_entries()
        lowered = _words(rest)
        names = {base_name(g["name"]).lower(): set() for g in entries}
        for g in entries:
            names[base_name(g["name"]).lower()].add(g["restaurant"])
        denies = bool(_DENIES.search(text)) and not _CASUAL.search(text)

        def allowed(food: str) -> bool:
            words = _words(food).strip()
            holders = [n for n in names if f" {words} " in _words(n)]
            if holders:
                return not named or any(r in names[n] for n in holders for r in named)
            # the user may hear about what they asked for, as long as it is not presented as available
            return denies and any(f" {words}{plural} " in self.message for plural in ("", "s", "es"))

        offered = re.findall(r"(?:\b(?:[Tt]ry|[Gg]et|[Hh]ave|[Oo]rder|[Rr]ecommend|[Gg]o with|[Hh]ow about|[Ss]uggest|[Gg]o for)\b(?: (?:the|our|a|an|their|some))?) "
                             r"((?:[A-Z][a-z]+)(?: [A-Z][a-z]+)+)", rest)
        for name in offered:
            words = _words(name).strip()
            if words not in self.cuisines and not any(f" {words} " in _words(n) or f" {n} " in f" {words} " for n in names):
                return "dish"
        for name in re.findall(r"((?:[A-Z][a-z]+ )+[A-Z][a-z]+) is (?:a )?(?:great|good|nice|excellent|solid) (?:pick|choice|option)", rest):
            words = " " + _words(name).strip() + " "
            if words.strip() not in self.cuisines and not any(words in _words(n) or f" {n} " in words for n in names):
                return "dish"
        for food in self.foods:
            pattern = rf" {_words(food).strip()}s? "
            if re.search(pattern, lowered):
                if not allowed(food):
                    return "dish"
                lowered = re.sub(pattern, " , ", lowered)
        # cuisine names go only now: "Biryani" must not be cut out of "paneer biryani" before it is matched
        for cuisine in self.cuisines:
            lowered = lowered.replace(f" {cuisine} ", " , ")
        # specific names built around a common dish word: "vegetable korma", "coconut chikki"
        tokens = lowered.split()
        for i, token in enumerate(tokens):
            head = token[:-1] if token.endswith("s") and token[:-1] in _HEADS else token
            if head not in _HEADS:
                continue
            modifiers = []
            for previous in reversed(tokens[max(0, i - 2):i]):
                if previous not in _FOOD_WORDS:
                    break
                modifiers.insert(0, previous)
            phrase = " ".join([*modifiers, head])
            if modifiers and phrase not in _GENERIC and not allowed(phrase):
                return "dish"
        return None

    def mentions_verified(self, text: str) -> bool:
        words = _words(text.replace("**", ""))
        return any(f" {_words(base_name(g['name'])).strip()} " in words for g in self.safe_entries())

    def note(self, reply: str, fresh: list, ceiling: int | None = None) -> str | None:
        """What to say in place of removed recommendations. Nothing if the reply already names a verified dish;
        otherwise dishes this turn's searches actually returned, or that none could be verified."""
        if not {"dish", "restaurant", "price"} & set(self.removed) or self.mentions_verified(reply):
            return None
        safe = {(g["restaurant"], g["name"]) for g in self.safe_entries()}
        seen, listed = set(), []
        for g in fresh:
            key = base_name(g["name"])
            within = ceiling is None or (g.get("total") or g["price"]) <= ceiling
            if within and (g["restaurant"], g["name"]) in safe and key not in seen and len(listed) < 3:
                seen.add(key)
                listed.append(f"{g['name']} at {g['restaurant']} (₹{g['price']})")
        return "Verified on the menu: " + "; ".join(listed) + "." if listed else NO_ALTERNATIVE


class GroundedStream:
    """Buffers model text into sentences, releases the ones the guard accepts."""

    def __init__(self, guard: Guard, emit, correct=None):
        self.correct = correct  # where this class's own corrections go: they are code's words, not the model's
        self.guard, self.emit, self.buffer, self.said = guard, emit, "", set()
        self.dropped = False
        self.halted = False  # set by a false claim; cleared at the next model step

    async def feed(self, delta: str) -> None:
        self.buffer += delta
        while True:
            cut = None
            for match in re.finditer(r"(?<=[.!?।])[\"'*)]*\s+|(?<=[.!?:।])\n+|\n\s*\n|\n(?=\s*(?:[-•*#|]|\d+[.)]|[A-Z\u0900-\u097F]))", self.buffer):
                if not _ABBREVIATION.search(self.buffer[:match.start()]):
                    cut = match.end()
                    break
            if cut is None:
                return
            sentence, self.buffer = self.buffer[:cut], self.buffer[cut:]
            await self._release(sentence)

    async def flush(self) -> None:
        sentence, self.buffer = self.buffer, ""
        if sentence:
            await self._release(sentence)

    async def _release(self, sentence: str) -> None:
        if self.halted:
            self.guard.filtered.append({"reason": "after-claim", "sentence": _plain_text(sentence)[:300]})
            return
        reason = self.guard.check(sentence)
        if reason is None:
            if self.dropped and _FOLLOW_UP.match(_plain_text(sentence)):
                return
            self.dropped = self.dropped and not sentence.strip()
            await self.emit(sentence)
            return
        self.dropped = True
        self.guard.removed.append(reason)
        self.guard.filtered.append({"reason": reason, "sentence": _plain_text(sentence)[:300]})
        self.halted = reason == "claim"
        replacement = {"claim": PLACED_CORRECTION, "closed": CLOSED_CORRECTION}.get(reason)
        if replacement and replacement not in self.said:
            self.said.add(replacement)
            await (self.correct(replacement) if self.correct else self.emit(replacement + " "))
