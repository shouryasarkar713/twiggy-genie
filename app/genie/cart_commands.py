"""Plain cart instructions ("make it two", "kam spicy wala kar do", "कार्ट खाली कर दो") carried out by code.

A message is only taken as a command when the whole of it is one: anything more goes to the planner as before.
Setting a quantity, adding to it, taking from it, removing a line, emptying the cart and replacing a dish are
different operations and stay different here. Nothing in this module can order."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import pricing, rules
from . import nlu

_NUMBERS = {**nlu.NUMBER_WORDS, "do": 2, "a": 1, "another": 1}
_N = (r"(?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
      r"nineteen|twenty|ek|teen|char|chaar|paanch|chhe|saat|aath|nau|das|bees|single)")
_N_HI = _N.replace("|ek|", "|ek|do|")  # "do" is two only beside Hindi words: "just do" is not a number
# the line meant: a pronoun, "the quantity", or words from a dish name
_IT = r"(?:it|that|this|them|those|these|that one|this one|this dish|that dish|this item|that item|isko|ise|isse|yeh|ye)"
_T = rf"(?:{_IT}|(?:the )?(?:quantity|matra)(?: of (?:the )?(?P<of>[a-z ]+?))?|(?:the |my )?(?P<item>(?!(?:it|that|this|them) )[a-z]+(?: [a-z]+){{0,3}}?))"
_MILD = r"(?:less spicy|milder|mild|not so spicy|not as spicy|less hot|kam (?:spicy|teekha|tikha|mirch|mirchi))"
_ATTR = rf"(?P<attr>{_MILD}|cheaper|sasta)"
_WALA = r"(?: (?:wala|wali|one|dish|option|version|alternative))?"
_DO_IT = r"(?:kar do|kardo|kar dijiye|karo|de do|dedo|do|chahiye|dijiye)"
_PLATE = r"(?: (?:plates?|portions?|pieces?))?"
_KEEP = r"(?:rehne do|rehne dena|rakhna|rakho|rahe|rahne do|chahiye|kar do|kardo|karo|kar dijiye|kar dena)"
_NAMED = r"(?P<item>(?!(?:it|that|this|them|just|only|sirf|bas|make|keep|add|one|ek|quantity|wapas) )[a-z]+(?: (?!(?:sirf|bas|only|just|ko|hi)\b)[a-z]+){0,3}?)"

_PATTERNS = [(kind, re.compile(p)) for kind, p in (
    ("clear", r"(?:please )?(?:empty|clear)(?: out)?(?: (?:my|the|this))?(?: whole| entire)? (?:cart|basket)"),
    ("clear", r"(?:remove|delete) (?:everything|all(?: (?:the )?(?:items|dishes))?)(?: (?:from|in) (?:my |the )?(?:cart|basket))?"),
    ("clear", r"(?:meri |mera )?cart (?:ko )?(?:khali|saaf|clear|empty) (?:kar do|kardo|karo|kar dijiye)|cart (?:se )?sab(?: kuch)? (?:hata do|hatao|nikaal do)|sab(?: kuch)? (?:hata do|hatao|nikaal do)"),
    ("inc", rf"add {_N} more(?: (?:of )?{_T})?"),
    ("inc", rf"{_N} more(?: (?:of {_T}|please))?"),
    ("inc", rf"(?:{_N} )?aur (?:add )?(?:kar do|karo|daal do|de do|chahiye|add karo)"),
    ("inc", rf"(?:increase|raise) (?:it|that|the quantity)? ?by {_N}"),
    ("dec", rf"(?:remove|take out|take off) {_N}(?: (?:of )?{_T})?"),
    ("dec", rf"(?P<drop>drop|scrap) {_N}(?: (?:of )?{_T})?"),  # "drop one noodles" leaves the other one
    ("dec", rf"(?:reduce|decrease|lower) (?:{_T} )?by {_N}"),
    ("dec", rf"(?P<one>one){_PLATE} (?:less|fewer)(?: (?:of )?{_T})?|(?P<one2>ek){_PLATE} kam (?:kar do|karo|kardo|kar dijiye|kar dena|karna)"),
    ("dec", rf"{_N}{_PLATE} (?:less|fewer|kam (?:kar do|karo|kardo|kar dijiye))"),
    ("dec", rf"(?:{_NAMED} )(?:ka |ki )?(?:ek|one){_PLATE} (?:less|kam(?: (?:kar do|karo|kardo))?)"),
    # the dish first: "jeera rice sirf ek", "chole bhature do hi rakho"
    ("set", rf"{_NAMED} (?:ko )?(?:(?:sirf|bas|only|just) ){_N_HI}(?: hi)?{_PLATE}(?: {_KEEP})?"),
    ("set", rf"{_NAMED} (?:ko )?{_N_HI}{_PLATE} hi(?: {_KEEP})?"),
    ("set", rf"{_NAMED} (?:ko )?{_N_HI}{_PLATE} {_KEEP}"),
    ("set", rf"(?:(?:sirf|bas) )?{_N_HI}{_PLATE} hi {_KEEP}"),
    ("set", rf"{_N_HI}{_PLATE} hi"),
    ("set", rf"(?:(?:only|just) )?{_N}{_PLATE} (?:only|is fine|will do)"),
    ("set", rf"(?:make|keep) (?:it|that|this|them)(?: at| to)? (?:(?:just|only) )?(?:a )?{_N}{_PLATE}(?: only)?"),
    ("set", rf"(?:(?:only|just) )?(?:a )?{_N} (?:plate|portion|piece)s?"),
    ("dec_unknown", r"(?:quantity|matra) kam (?:kar do|karo|kardo)|(?:reduce|decrease|lower) (?:the )?quantity"),
    ("set", rf"(?:make|set|change|keep|bump|push) {_T} (?:up )?(?:to )?{_N}(?: (?:plates?|portions?|of them))?"),
    ("set", rf"make (?:it|that|them) {_N} (?P<item>[a-z]+(?: [a-z]+){{0,2}})"),
    ("set", rf"(?:(?:lets|let's) )?(?:stay with|stick to|stick with|drop it back to|go back to|back to) {_N}{_PLATE}"),
    ("set", rf"{_N_HI}{_PLATE} hi (?:kaafi|bahut) (?:hai|hain|rahega|rahenge)"),
    ("set", rf"{_NAMED} (?:\d|do|teen|char|chaar|paanch) (?:nahi|nahin)(?: (?:yaar|bhai))? (?:, )?{_N_HI}{_PLATE} hi (?:kaafi|bahut) (?:hai|hain)"),
    ("set", rf"{_N_HI} (?:plates?|portions?) (?:kar do|kardo|kar dijiye)"),
    ("set", rf"(?:wapas )?{_N_HI} hi{_PLATE} (?:rakho|rakhna|rakh do|chahiye)"),
    ("remove", rf"(?:and )?(?:the )?{_NAMED} can go(?: too)?"),
    ("set", rf"(?:scrap|drop|remove) the extra {_NAMED} (?:, )?(?:just|only|keep) (?:the )?(?P<n>one)"),
    ("dec", rf"(?:scrap|drop|remove) the extra {_NAMED}"),
    ("change", r"(?:swap|replace|change|switch|trade) (?:the |my )?(?P<item>[a-z]+(?: [a-z]+){0,3}?) (?:for|with) (?:a |an |some |the )?(?P<new>[a-z]+(?: [a-z]+){0,3})"),
    ("change", r"(?P<item>[a-z]+(?: [a-z]+){0,3}?) (?:ki jagah|ke badle) (?P<new>[a-z]+(?: [a-z]+){0,3}?) (?:kar do|de do|daal do|laga do|chahiye)"),
    ("set", rf"(?:change|set|update) (?:the )?quantity(?: of (?:the )?(?P<of2>[a-z ]+?))? to {_N}"),
    ("set", rf"(?:bring|take) (?:{_T} )?(?:back )?(?:down|up) to {_N}"),
    ("set", rf"(?:reduce|decrease|increase|lower|raise) (?:{_T} )?to {_N}"),
    ("set", rf"(?:i )?(?:only|just) (?:need|want) {_N}(?: (?:plate|portion|of them))?"),
    ("set", rf"(?:just|only) {_N}"),
    ("set", rf"{_N} (?:is|are) (?:enough|plenty)"),
    ("set", rf"(?:(?:bas|sirf) )+{_N_HI}(?: hi)?(?: (?:plate|portion))?(?: (?:rehne do|rakhna|rakho|chahiye|kar do|kardo|karo|kar dijiye))?"),
    ("set", rf"{_N_HI} hi (?:rehne do|rakhna|rakho|chahiye|kar do|kardo|karo)"),
    ("set", rf"(?:quantity |matra )?{_N_HI} (?:kar do|kardo|karo|kar dijiye|rehne do)"),
    ("remove", r"(?:remove|delete|drop) (?:it|that|this|that one|this one|the (?P<last>last)(?: (?:item|one|dish))?|(?:this|that) (?:item|dish))"),
    ("remove", r"(?:remove|delete|drop|scrap) (?:the |my )?(?P<item>[a-z]+(?: [a-z]+){0,3}?)(?: from (?:my |the )?cart)?"),
    ("remove", r"take (?:the )?(?P<item>[a-z]+(?: [a-z]+){0,3}?) (?:out|off)"),
    ("remove", r"(?:isko|ise|yeh|ye|(?P<item>[a-z]+(?: [a-z]+){0,2}?)) (?:ko )?(?:hata do|hatao|nikaal do|nikal do)"),
    ("replace", rf"(?:replace|swap|change|switch) {_T} (?:with|for|to) (?:a |an |the |something )?{_ATTR}{_WALA}"),
    ("replace", rf"(?:make|keep) (?:it|that|this) (?:a bit |a little )?{_ATTR}{_WALA}"),
    ("replace", rf"(?:give|get) me (?:a |an |the )?{_ATTR} (?:one|option|version|alternative)(?: of (?:it|that|this))?"),
    ("replace", rf"(?:i )?(?:don'?t|do not) want (?:this|that)(?: one| dish)? (?:, )?(?:get|give) me (?:a |an )?{_ATTR} (?:one|option|version|alternative)"),
    ("replace", rf"(?:(?:itna|zyada|jyada) (?:teekha|tikha|spicy) (?:nahi|nahin) (?:chalega|chahiye) (?:, )?)?(?:(?:iske|is ke|iski|is ki) (?:badle|jagah)(?: (?:par|mein|me))? )?(?:(?:ye|yeh) (?:nahi|nahin) (?:, )?)?{_ATTR}{_WALA}(?: {_DO_IT}){{1,2}}"),
    ("replace", r"(?:zyada|jyada|itna) (?:teekha|tikha|spicy) (?:nahi|nahin) (?:chalega|chahiye) (?:, )?(?:koi )?dusra(?: wala)? (?:de do|dedo|do|chahiye)(?P<implied>)"),
    ("replace", r"(?:(?:isko|ise|isse|yeh|ye) )?(?:replace|badal) (?:kar )?(?:do|dijiye)|(?:replace|swap) (?:this|that|it)(?: (?:one|dish|item))?"),
)]

# "no, make it two" corrects; "no one more" refuses, so a bare no is only skipped before a comma
_LEAD = re.compile(r"^(?:(?:(?:no|nah|nahi|fine|maaf (?:kijiye|karein|karo)|माफ (?:कीजिए|करें|करिए|कीजिये)|wapas|rehne do|rehne de|chhodo)(?: yaar| bhai)? , )|(?:(?:one|two|three|four|five|ek|do|teen|chaar|paanch|\d) (?:nahi|nahin)(?: yaar| bhai)? , )|(?:not (?:one|two|three|four|five|\d) , )|(?:(?:thoda|thora|actually|ok|okay|hey|please|pls|so|oh|nah(?= (?:scrap|remove|drop|delete)\b)|wait|sorry|yaar|bhai|haan|accha|achha|hmm|and|then|can you|could you|arre|arey) (?:, )?))+")
_TAIL = re.compile(r"(?: (?:, )?(?:please|pls|now|instead|then|thanks|thank you|yaar|bhai|na|for me|altogether|completely|entirely|again|if (?:that|it) fits|"
                   r"(?:and |aur )?(?:show (?:me )?(?:the )?(?:bill|total)|(?:the )?bill (?:dikhao|dikha do|dikhaiye))|"
                   r"(?:(?:phir(?: se)?|and|aur) )?(?:total|bill) (?:dikhao|dikha do|dikhaiye|batao|bataiye)|\d{2,6} ke andar(?: hi)?))+$")
_LEFT_ALONE = re.compile(r" , (?:and |but )?(?:the )?(?P<other>[a-z]+(?: [a-z]+){0,2}?)(?:'s| is) fine(?: as it is)?$")
_EXTRA = re.compile(r"(?:scrap|drop|remove) the extra (?P<what>[a-z]+(?: (?!(?:just|only|keep)\b)[a-z]+){0,3})")
# "the extra dosa" is one dosa too many; "the extra sambar" or "cheese" is a side, not a portion of the dish
_PORTIONS = frozenset("dosa rice biryani naan paratha roll vada noodles manchurian pav idli bhature thali brownie jamun".split())
# a remark that explains the instruction which follows it
_REASON = re.compile(r"^(?:(?:just )?(?:one|1|ek) [a-z ]{1,30}?(?:is|are) not enough (?:, )?|(?:no )*(?:(?:that'?s|[a-z0-9]+ (?:is|are)) )?(?:way )?too (?:many|much|spicy|hot) (?:, )?|"
                     r"(?:that|it|this)(?:'ll| will) burn (?:my|the) (?:mouth|tongue) (?:, )?|"
                     r"(?:[a-z0-9]+ )?(?:bahut )?(?:zyada|jyada) (?:ho (?:jayenge|jaenge|jayega|jaega|rahe hain)|hai|hain|hote hain) (?:, )?)")
_FILLER_WORDS = frozenset("the a of dish one".split())
_GENERIC = _FILLER_WORDS | frozenset("veg special regular combo large".split())


@dataclass
class Command:
    kind: str                      # set | inc | dec | dec_unknown | remove | clear | replace
    n: int | None = None
    target: str | None = None      # words naming a line; None means "it"
    attr: str | None = None        # milder | cheaper, for replace
    last: bool = False
    new: str | None = None         # the dish asked for instead, for change
    was: int | None = None         # the number being corrected ("teen nahi"), which says which line is meant
    counts: tuple = (None, None)   # for change: plates out and plates in, when said
    dropped: bool = False          # "drop one": taking the last one out is what was said


def _is_dish(words: str | None) -> bool:
    """Every word belongs to some dish name, and at least one dish has them all."""
    wanted = _words(words or "")
    return bool(wanted) and any(wanted <= _words(n) | {"veg"} for n in nlu.dish_vocabulary())


def _clean(message: str) -> str:
    text = nlu.normalise(message)
    text = re.sub(r"[.!;:…\"\-]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,")
    text = _LEAD.sub("", text)
    text = _TAIL.sub("", text).strip(" ,")
    return _REASON.sub("", text)


def _after_a_remark(text: str) -> str:
    """"priya just bailed , so one plate less": a short remark with no number, dish or refusal in it."""
    match = re.fullmatch(r"([^,]{1,60}?) , (?:so )?(.+)", text)
    if not match:
        return text
    remark = match.group(1)
    dishes = {w for n in nlu.dish_vocabulary() for w in n.lower().split()}
    # only a remark that says someone or something has dropped out; anything else may be changing the instruction
    if not re.search(r"\b(?:bailed|left|cancelled|canceled|dropped out|backed out|already ate|ate already|is full|changed (?:his|her|their) mind|went home)\b", remark) \
            or len(remark.split()) > 6 or _NEGATION.search(remark) or re.search(r"\d", remark) \
            or re.search(r"\b(?:add|more|want\w*|need\w*|how|had|get|give|bring|also|another|aur|extra|cost|price|much|for)\b", remark) \
            or set(remark.split()) & (dishes | set(nlu.NUMBER_WORDS) | {"if", "agar", "said", "says", "cart", "order"}):
        return text
    return match.group(2)


def parts_of(message: str) -> list[Command]:
    """"chole bhature do kar do aur jeera rice sirf ek": two instructions, each naming its dish. All of them must be
    understood, or none is taken."""
    if re.search(r"[?？؟]", message) or parse(message):
        return []
    pieces = [x for x in re.split(r" (?:aur|and) | , ", _clean(message)) if x]
    commands = [parse(piece) for piece in pieces]
    if len(commands) < 2 or any(c is None or c.kind not in ("set", "remove") or not c.target for c in commands):
        return []
    return commands


_CORRECTED = re.compile(r"\bnot (?P<a>\d{1,2}|one|two|three|four|five)\b|\b(?P<b>\d{1,2}|one|two|three|four|five|ek|do|teen|chaar|paanch) (?:nahi|nahin)\b")


def parse(message: str) -> Command | None:
    if re.search(r"[?？؟]", message):
        return None
    text = _after_a_remark(_clean(message))
    if (aside := _LEFT_ALONE.search(text)) and not re.search(r"\b(?:no|not|wait|actually|says?|said)\b", aside["other"]) \
            and not _words(aside["other"]) & _words(text[:aside.start()]):
        text = text[:aside.start()]
    if (extra := _EXTRA.match(text)) and extra["what"].rstrip("s") not in _PORTIONS | {w.rstrip("s") for w in _PORTIONS} \
            and extra["what"].rstrip("s") not in {n.lower() for n in nlu.dish_vocabulary()}:
        return None
    text = re.sub(r"^((?:make|keep) (?:it|that)) (?:to|too)$", r"\1 two", text)  # speech-to-text for "two"
    for kind, pattern in _PATTERNS:
        if not (match := pattern.fullmatch(text)):
            continue
        groups = match.groupdict()
        number = groups.get("n")
        n = int(number) if number and number.isdigit() else _NUMBERS.get(number) if number else None
        if kind in ("inc", "dec") and n is None:
            n = 1
        attr = groups.get("attr")
        if attr:
            attr = "cheaper" if attr in ("cheaper", "sasta") else "milder"
        elif "implied" in groups and groups["implied"] is not None:
            attr = "milder"
        target = groups.get("item") or groups.get("of") or groups.get("of2")
        if target in ("quantity", "it", "that", "this", "last"):
            target = None
        new = groups.get("new")
        if kind == "change" and (new in ("something", "something else") or not _is_dish(new)):
            continue  # "swap it for something milder", or words that name no dish
        old = _CORRECTED.search(nlu.normalise(message))
        was = old and (old["a"] or old["b"])
        was = None if not was else int(was) if was.isdigit() else _NUMBERS.get(was)
        counts = swap_counts(message) if kind == "change" else (None, None)
        return Command(kind, n, target, attr, bool(groups.get("last")), new, was, counts, bool(groups.get("drop")))
    return None


_NOT_SWAPPING = re.compile(r"\b(?:don'?t|do not|never|without|not|no|nahi|nahin|mat|rather than)\b[^.;!?,]{0,30}\b(?:replac\w*|swap\w*|badal\w*)|"
                           r"\b(?:replace|swap|badal\w*)\b[^.;!?,]{0,10}\b(?:mat|na|nahi|nahin)\b")
# A looser reading, used only to stop a model keeping the old dish beside the new one. It can remove a line, so it
# takes a word that says to swap; describing something as mild or too spicy is not one.
# "badle" and "jagah" mean a swap only when it is this dish, or one in the cart, that gives way ("is jagah" is a place)
_SWAPPING = re.compile(r"\b(?:replace|swap|badal\w*|(?:iske|is ke|iski|is ki|uske|uski) (?:badle|jagah))\b")
_IN_PLACE_OF = re.compile(r"\b(?P<what>[a-z]+) (?:ke badle|ki jagah)\b")
_INSTEAD = re.compile(r"\binstead\b(?: of (?:the |a |an |that |this |my )?(?P<what>[a-z ]+))?")
_BESIDE = re.compile(r"\b(?:with (?:it|that|this)|on the side|a side|to go with|saath mein)\b")
_KEEPING = re.compile(r"\b(?:also|as well|and add|bhi|aur ek|keep|both|dono|extra|one more|add more)\b|\btoo(?=\s*(?:[.!,]|$))")


def sounds_like_replacement(message: str, held: list[str]) -> bool:
    """`held` are the names now in the cart: "instead of a coke" swaps nothing when there is no coke."""
    text = nlu.normalise(message)
    # code removes a line on its own only for a plain instruction: no question, and nothing negated anywhere
    if re.search(r"[?？]|\b(?:why|did you|have you|no|not|don'?t|do not|never|without|nahi|nahin|mat|rather than)\b", text):
        return False
    if _KEEPING.search(text) or _NOT_SWAPPING.search(text) or _BESIDE.search(text):
        return False
    if _SWAPPING.search(text):
        return True
    if (place := _IN_PLACE_OF.search(text)) and any(_words(place["what"]) & _words(name) for name in held):
        return True
    if not (match := _INSTEAD.search(text)):
        return False
    what = _words(match["what"] or "") - {"it", "that", "this", "one", "please"}
    return not what or any(what & _words(name) for name in held)


_SWAP_SIDES = (re.compile(r"\b(?:swap|replace|change|switch|trade)\b(?P<old>.*?)\b(?:for|with)\b(?P<new>.*)"),
               re.compile(r"(?P<new>.*?)\b(?:instead of|in place of)\b(?P<old>[^.,;]*)"),
               re.compile(r"(?P<old>[^.,;]*?)\b(?:ki jagah|ke badle)\b(?P<new>.*)"))
_HOW_MANY = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch"
# "that one" and "the first one" hold no number
_NOT_A_COUNT = re.compile(r"\b(?:that|this|the|which|first|second|third|last|another|cheaper|milder) one\b")


def incoming(message: str) -> str:
    """The part of a swap that says what comes in; empty when the words are not a swap of one thing for another."""
    text = nlu.normalise(message)
    return next((m["new"] for shape in _SWAP_SIDES if (m := shape.search(text))), "")


def _two_only_before_food(text: str) -> str:
    """"do" is two only in front of plates or a dish; in "bhej do", "daal do", "do it" it is the verb."""
    food = {w for n in nlu.dish_vocabulary() for w in re.findall(r"[a-z]+", n.lower())} | {"plate", "plates", "portion", "portions"}
    return re.sub(r"\bdo\b(?! (?:%s)\b)" % "|".join(sorted(food, key=len, reverse=True)), " ", text)


def swap_counts(message: str) -> tuple[int | None, int | None]:
    """(plates to take off the old line, plates of the new dish) as the user says them; None: not said, which for the
    old line means all of it and for the new dish the same number. "a chicken biryani" is one of those held; "a mutton
    biryani" coming in only names the dish."""
    text = _two_only_before_food(_NOT_A_COUNT.sub(" ", nlu.normalise(message)))
    for shape in _SWAP_SIDES:
        if not (match := shape.search(text)):
            continue
        counts = []
        for side, words in (("old", _HOW_MANY + "|a|an"), ("new", _HOW_MANY)):
            segment = match[side]
            if side == "old" and re.search(r"\b(?:both|dono)\b", segment):
                counts.append(2)
                continue
            said = re.search(rf"\b(?:{words})\b", segment)
            word = said and said[0]
            counts.append(None if not word else int(word) if word.isdigit() else _NUMBERS[word] if word != "an" else 1)
        return counts[0], counts[1]
    return None, None


def swap_operations(line: dict, new_id: str, old_count: int | None, new_count: int | None) -> list[dict] | None:
    """The batch that moves `old_count` plates of this line to the new dish. None: more than the line holds."""
    moved = line["quantity"] if old_count is None else old_count
    coming = moved if new_count is None else new_count
    if not 0 < moved <= line["quantity"]:
        return None
    if moved == line["quantity"] == coming:
        return [{"action": "replace", "dish_id": line["dish_id"], "new_dish_id": new_id}]
    left = line["quantity"] - moved
    first = {"action": "set_total", "dish_id": line["dish_id"], "total_quantity": left} if left else \
        {"action": "remove", "dish_id": line["dish_id"]}
    return [first, {"action": "add", "dish_id": new_id, "quantity_to_add": coming}]


def is_swap_instruction(message: str) -> bool:
    """The whole message is one of a few ways of saying "this instead of that". Only then does code take a line out."""
    # not _clean: it drops a trailing "instead", which here is the instruction
    text = re.sub(r"\s+", " ", re.sub(r"[.!;:…\"\-]+", " ", nlu.normalise(message))).strip(" ,")
    text = re.sub(r"(?: (?:, )?(?:please|pls|now|thanks|yaar|na))+$", "", _LEAD.sub("", text))
    names = sorted((n.lower() for n in nlu.dish_vocabulary()), key=len, reverse=True)
    for name in names:
        text = re.sub(rf"\b{re.escape(name)}s?\b", "DISH", text)
    word = "|".join(sorted({w for n in names for w in n.split()}, key=len, reverse=True))
    one = rf"(?:(?:a|an|the|one|ek) )?(?:DISH|(?:{word})s?)(?: (?:DISH|(?:{word})s?))*"
    some = rf"(?:{_HOW_MANY}) (?:plates? )?of (?:those|these|them|the (?:DISH|(?:{word})s?)s?)"
    old = rf"(?:{some}|it|this|that|this one|that one|{one})"
    mild = rf"something (?:{_MILD}|cheaper|else)"
    lead = r"(?:(?:get me|add|send me|i want|i'?ll have|make it|give me) )?"
    do = r"(?: (?:do|de do|dedo|lagao|add karo|kar do|chahiye|rakho|rakhiye|rakh do|daalo|daalo do|bhejo|bhej do|mangwa do|mangwa lo))?"
    shapes = (rf"(?:replace|swap|change) {old} (?:with|for) (?:{one}|{mild})",
              rf"{lead}(?:{one}|{mild}) instead(?: of {old})?",
              rf"instead of {old} {lead}{one}",
              rf"(?:iske|is ke|iski|is ki|uske|uski) (?:badle|jagah)(?: mein| me| par)? {one}{do}",
              rf"{one} (?:ke badle|ki jagah)(?: mein| me| par)? {one}{do}",
              rf"(?:remove|delete|take out) {old} (?:(?:and|then|,) )+add {one}",
              rf"{old} (?:ko )?(?:hata|nikal|nikaal) (?:kar|ke) {one}{do}",
              rf"(?:that|this|it)(?: one)? is too (?:spicy|hot|fiery)(?: for [a-z]+(?: [a-z]+)?)? (?:, )?(?:{mild}|{one}) instead")
    return any(re.fullmatch(shape, text) for shape in shapes)


def wants_milder(message: str) -> bool:
    return bool(re.search(rf"\b{_MILD}\b", nlu.normalise(message)))


def _words(name: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", name.lower())} - _GENERIC


def lines_named(items: list[dict], target: str) -> list[dict]:
    words = lambda name: {w.rstrip("s") for w in re.findall(r"[a-z]+", name.lower())} - _FILLER_WORDS
    wanted = words(target)  # "veg biryani" is not the chicken biryani
    return [i for i in items if wanted and wanted <= words(i["name"])]


_ORDINALS = {"first": 0, "1st": 0, "pehla": 0, "pehle": 0, "1": 0, "second": 1, "2nd": 1, "dusra": 1, "2": 1, "third": 2, "3rd": 2,
             "teesra": 2, "3": 2}


_NEGATION = re.compile(r"\b(?:no|not|don'?t|do not|never|nothing|none|neither|without|nahi|nahin|nhi|mat)\b")
_PICK = re.compile(r"(?:(?:i'?ll (?:take|have)|add|take|give me|get me) )?(?:(?:the|number|option) )*(?P<which>first|1st|pehla|pehle|second|2nd|dusra|third|3rd|teesra|1|2|3)"
                   r"(?: (?:one|option|wala|wali))?(?: (?:please|pls|add karo|de do|do))*")
_DELEGATES = re.compile(r"(?:(?:any|either)(?: one)?(?: (?:is )?(?:fine|ok))?|(?:you|aap) (?:choose|pick|decide)(?: (?:karo|one))?|koi bhi(?: ek)?(?: (?:chalega|de do))?)"
                        r"(?: (?:, )?(?:aap (?:choose|decide) karo|you (?:choose|pick)))?(?: (?:please|pls))?")


def _answering(message: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"[.!;:…\"]+", " ", nlu.normalise(message))).strip(" ,")
    return re.sub(r"^(?:(?:ok|okay|haan|yes|hmm) (?:, )?)+", "", text)


def choose(message: str, names: list[str]) -> int | None:
    """Which of the listed options an answer means, or None. The whole message has to be the choice."""
    text = _answering(message)
    if re.search(r"[?？]", message) or _NEGATION.search(text):
        return None
    if match := _PICK.fullmatch(text):
        index = _ORDINALS[match["which"]]
        return index if index < len(names) else None
    allowed = {"the", "one", "please", "wala", "wali", "add", "take", "a", "i'll", "de", "do", "karo"}
    words = set(re.findall(r"[a-z']+", text))
    # the message is a dish name (or the part of it that tells the listed ones apart) and nothing else
    named = [i for i, name in enumerate(names) if (rest := {w.rstrip("s") for w in words - allowed}) and rest <= {
        w.rstrip("s") for w in re.findall(r"[a-z]+", name.lower())} and _words(name) <= rest | _GENERIC]
    return named[0] if len(named) == 1 else None


def _numbered(names: list[str]) -> str:
    return "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))


def _total(cart: dict, lines: list[tuple[int, int]]) -> int:
    """The all-inclusive total if the cart held these (price, quantity) lines at the same restaurant."""
    return pricing.quote([(price, quantity, 0) for price, quantity in lines], cart["restaurant"]["distance_km"])["total"]


async def execute(command: Command, tools, state: dict, user: dict, preview_text) -> str | None:
    """Carry out the command and say what really happened. None: not something to decide here."""
    if command.kind == "clear":
        state.pop("wanted", None)
    cart = await tools.peek_cart()
    items = cart["items"]
    if not items:
        return "Your cart is already empty." if command.kind == "clear" else None
    if command.kind == "clear":
        result = await tools.call("clear_cart")
        return "Your cart is now empty. Nothing is ordered." if result["ok"] else result["error"]["message"]

    if command.target:
        target = re.sub(rf"^(?:{_HOW_MANY})(?: (?:plates?|portions?))?(?: of)?(?: the)? ", "", command.target)
        matches = lines_named(items, target)
        if not matches:
            return None
    else:
        matches = [items[-1]] if command.last else items
        if len(matches) > 1 and command.was and len(corrected := [i for i in items if i["quantity"] == command.was]) == 1:
            matches = corrected
    if len(matches) > 1:
        state["cart_question"] = {"command": vars(command), "options": [i["name"] for i in matches]}
        return f"Which one do you mean?\n{_numbered([i['name'] for i in matches])}\nYour cart is unchanged."
    line = matches[0]

    if command.kind == "replace":
        return await _replace(command, tools, state, user, cart, line, preview_text)
    if command.kind == "change":
        return await _change(command, tools, state, user, cart, line, preview_text, tuple(command.counts))
    if command.kind == "dec_unknown":
        return f"How many {line['name']} should there be? You have {line['quantity']} now. Your cart is unchanged."
    quantity = {"set": command.n, "remove": 0, "inc": line["quantity"] + (command.n or 1),
                "dec": line["quantity"] - (command.n or 1)}[command.kind]
    if command.kind == "dec" and quantity <= 0 and not (command.dropped and quantity == 0):
        return (f"You have {line['quantity']} × {line['name']}. Say \"remove it\" to take it out, or tell me how many "
                "to keep. Your cart is unchanged.")
    ceiling = tools.limit("max_total")
    after = [(i["unit_price"], quantity if i is line else i["quantity"]) for i in items]
    if ceiling and quantity > line["quantity"] and (total := _total(cart, after)) > ceiling:
        return (f"{quantity} × {line['name']} would make the total ₹{total}, above your limit of ₹{ceiling}. "
                "Your cart is unchanged.")
    if quantity == line["quantity"]:
        return f"Your cart already has {quantity} × {line['name']}.\n{await _show(tools, state, preview_text)}".rstrip()
    result = await tools.call("update_cart_item", dish_id=line["dish_id"], quantity=quantity)
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']}"
    if quantity == 0:
        state["instead_next"] = True  # a following "in its place" means this line, which is gone
        said = f"Removed {line['name']} from your cart."
        if not result["cart"]["items"]:
            return f"{said} Your cart is now empty."
    else:
        said = f"{line['name']}: quantity is now {quantity} (it was {line['quantity']})."
    return f"{said}\n{await _show(tools, state, preview_text)}".rstrip()


async def execute_all(commands: list[Command], tools, state: dict, preview_text) -> str | None:
    """Several named lines at once, as one transaction: every change is made, or none."""
    items = (await tools.peek_cart())["items"]
    matched = [lines_named(items, c.target) for c in commands]
    if not items or any(len(m) > 1 for m in matched) or not any(matched):
        return None
    if missing := [c.target for c, m in zip(commands, matched) if not m]:  # doing the rest would be half of what was asked
        return f"I did not find {' or '.join(missing)} in your cart, so I changed nothing. Your cart is unchanged."
    if len({m[0]["dish_id"] for m in matched}) != len(matched):
        return None
    wanted = [(line, 0 if c.kind == "remove" else c.n) for c, (line,) in zip(commands, matched)]
    changes = [{"action": "set_total", "dish_id": line["dish_id"], "total_quantity": n} if n else
               {"action": "remove", "dish_id": line["dish_id"]} for line, n in wanted if n != line["quantity"]]
    if changes:
        result = await tools.apply(changes)
        if not result["ok"]:
            return f"I did not change your cart. {result['error']['message']} Your cart is unchanged."
    said = [f"{line['name']}: now {n} (it was {line['quantity']})." for line, n in wanted]
    if not (await tools.peek_cart())["items"]:
        return "\n".join([*said, "Your cart is now empty."])
    return "\n".join([*said, await _show(tools, state, preview_text)])


async def _show(tools, state: dict, preview_text) -> str:
    """A fresh preview of the cart as it now is, or the reason there is none."""
    result = await tools.call("preview_order")
    if result["ok"]:
        return preview_text(result["preview"])
    return result["error"]["message"].split(" Tell the user")[0] + " Nothing is ordered."


async def _replace(command: Command, tools, state: dict, user: dict, cart: dict, line: dict, preview_text) -> str:
    if command.attr is None:
        return f"What should replace {line['name']}? Name a dish, or say \"a milder one\". Your cart is unchanged."
    menu = await tools.call("get_menu", restaurant_id=cart["restaurant"]["id"], only_safe=True)
    if not menu["ok"]:
        return f"I did not change your cart. {menu['error']['message']}"
    others = [(i["unit_price"], i["quantity"]) for i in cart["items"] if i["dish_id"] != line["dish_id"]]
    ceiling = tools.limit("max_total") or max(user["default_budget"], cart["total"])
    in_cart = {i["dish_id"] for i in cart["items"]}

    def better(d: dict) -> bool:
        return d["spice_level"] < line["spice_level"] if command.attr == "milder" else d["price"] < line["unit_price"]

    options = [d for d in menu["dishes"] if d["id"] not in in_cart and d["safe_for_you"] and better(d)
               and _total(cart, [*others, (d["price"], line["quantity"])]) <= ceiling]
    what = "milder" if command.attr == "milder" else "cheaper"
    if not options:
        return (f"I could not find a {what} dish at {cart['restaurant']['name']} that is safe for you and within "
                f"₹{ceiling}. Your cart is unchanged.")
    head = nlu.base_name(line["name"])
    # the same dish in another size first, then one built on the same main word ("paneer"), closest in price
    ranked = sorted(options, key=lambda d: (nlu.base_name(d["name"]) != head, not (_words(d["name"]) & _words(head)),
                                            abs(d["price"] - line["unit_price"]), d["spice_level"]))
    related = [d for d in ranked if nlu.base_name(d["name"]) == head or _words(d["name"]) & _words(head)]
    tied = len(related) > 1 and (related[0]["price"], related[0]["spice_level"]) == (related[1]["price"], related[1]["spice_level"]) \
        and nlu.base_name(related[0]["name"]) != nlu.base_name(related[1]["name"])
    if not related or tied:  # a different kind of dish, or nothing to choose between: the user picks
        offered = (related or ranked)[:3]
        state["cart_question"] = {"command": vars(command), "options": [d["name"] for d in offered],
                                  "ids": [d["id"] for d in offered], "old": line["dish_id"]}
        listing = _numbered([f"{d['name']} (₹{d['price']}, spice {d['spice_level']}/5)" for d in offered])
        return f"Which should replace {line['name']}?\n{listing}\nYour cart is unchanged."
    return await swap(tools, state, line, related[0]["id"], preview_text)


async def _change(command: Command, tools, state: dict, user: dict, cart: dict, line: dict, preview_text,
                  counts: tuple[int | None, int | None] = (None, None)) -> str:
    """"swap the noodles for veg manchurian": the named dish, from the same restaurant, in the same number."""
    menu = await tools.call("get_menu", restaurant_id=cart["restaurant"]["id"], only_safe=True)
    if not menu["ok"]:
        return f"I did not change your cart. {menu['error']['message']}"
    wanted = _words(command.new)
    found = [d for d in menu["dishes"] if d["safe_for_you"] and wanted <= _words(d["name"]) | {"veg"} and d["id"] != line["dish_id"]]
    if not found:
        return (f"{cart['restaurant']['name']} has no {command.new} that is safe for you. Your cart is unchanged. "
                "Say which dish to take instead.")
    best = min(found, key=lambda d: (len(_words(d["name"]) - wanted), d["price"]))
    changes = swap_operations(line, best["id"], *counts)
    if changes is None:
        return f"You have {line['quantity']} × {line['name']}, not {counts[0]}. Your cart is unchanged."
    if changes[0]["action"] == "replace":
        return await swap(tools, state, line, best["id"], preview_text)
    result = await tools.apply(changes)
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']} Your cart is unchanged."
    held = {i["dish_id"]: i for i in result["cart"]["items"]}
    stays = held.get(line["dish_id"])
    said = (f"Swapped: {best['name']} × {held[best['id']]['quantity']} is in, and "
            + (f"{line['name']} is now {stays['quantity']} (it was {line['quantity']})." if stays else f"{line['name']} is out."))
    return f"{said}\n{await _show(tools, state, preview_text)}"


async def swap(tools, state: dict, line: dict, new_id: str, preview_text) -> str:
    result = await tools.call("replace_cart_item", old_dish_id=line["dish_id"], new_dish_id=new_id)
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']}"
    new = next(i for i in result["cart"]["items"] if i["dish_id"] == new_id)
    said = (f"Replaced {line['name']} (spice {line['spice_level']}/5, ₹{line['unit_price']}) with {new['name']} "
            f"(spice {new['spice_level']}/5, ₹{new['unit_price']}), quantity {new['quantity']}.")
    return f"{said}\n{await _show(tools, state, preview_text)}"


# The whole reply has to be one of these. "keep it", "rehne do", "just show the total" are not answers.
_KAR = r"(?: (?:kar do|kardo|kar dijiye|chahiye|please|pls))*"


def _count(name: str) -> str:
    return rf"(?P<{name}>\d{{1,2}}|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch)(?: (?:plates?|portions?))?"


_IN_TOTAL = re.compile(rf"(?:(?:make it|just) )?{_count('a')} (?:hi )?(?:in total|total|altogether|in all){_KAR}|"
                       rf"total (?:mein |me )?{_count('b')}(?: hi)?{_KAR}|make it {_count('c')}{_KAR}")
_THAT_MANY_MORE = re.compile(rf"(?:add )?{_count('a')} more{_KAR}|{_count('b')} aur(?: (?:daal do|de do|add karo))?{_KAR}|"
                             rf"aur {_count('c')}(?: (?:daal do|de do))?{_KAR}")


async def answer_count(question: dict, message: str, tools, state: dict, user: dict, preview_text) -> str | None:
    """The reply to "two in total, or two more?". None: it did not say which, so nothing is done with it here."""
    text = re.sub(r"\s*,\s*", " ", _answering(message)).strip()
    if re.search(r"[?？]", message):
        return None
    total, more = _IN_TOTAL.fullmatch(text), _THAT_MANY_MORE.fullmatch(text)
    match = total or more
    if not match:
        return None
    said = next(v for v in match.groupdict().values() if v)
    if (int(said) if said.isdigit() else _NUMBERS[said]) != question["count"]:
        return None
    line = next((i for i in (await tools.peek_cart())["items"] if i["dish_id"] == question["dish_id"]), None)
    if line is None:
        return None
    quantity = question["count"] + (line["quantity"] if more else 0)
    return await execute(Command("set", quantity, line["name"].lower()), tools, state, user, preview_text)


_INSTEAD_OF_IT = re.compile(r"(?:(?:yes|ok|okay|haan) )*(?:(?:the new one )?instead(?: of it)?|replace(?: it)?|swap(?: it)?|badal do|uski jagah)"
                            r"(?: please)?")
_BOTH_OF_THEM = re.compile(r"(?:(?:yes|ok|okay|haan) )*(?:(?:keep |i want )?both|(?:add (?:it )?)?as well|also(?: add it)?|dono)(?: please)?")


async def answer_which(question: dict, message: str, tools, state: dict, preview_text) -> str | None:
    """The reply to "should this take its place, or do you want both?". None: it said neither."""
    text = re.sub(r"\s*,\s*", " ", _answering(message)).strip() or nlu.normalise(message).strip(" .!")
    if re.search(r"[?？]", message):
        return None
    instead, both = _INSTEAD_OF_IT.fullmatch(text), _BOTH_OF_THEM.fullmatch(text)
    if not (instead or both):
        return None
    line = next((i for i in (await tools.peek_cart())["items"] if i["dish_id"] == question["old"]), None)
    if line is None:
        return None
    if instead:
        changes = swap_operations(line, question["new"], None, question["quantity"])
        if changes[0]["action"] == "replace":
            return await swap(tools, state, line, question["new"], preview_text)
        result = await tools.apply(changes)
        if not result["ok"]:
            return f"I did not change your cart. {result['error']['message']}"
        return f"Swapped it in, in place of {line['name']}.\n{await _show(tools, state, preview_text)}"
    result = await tools.call("add_to_cart", dish_id=question["new"], quantity=question["quantity"])
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']}"
    return f"Added it as well.\n{await _show(tools, state, preview_text)}"


async def answer(question: dict, message: str, tools, state: dict, user: dict, preview_text) -> str | None:
    """The reply to "which one?". None: the message was about something else."""
    command = Command(**question["command"])
    index = choose(message, question["options"])
    delegated = bool(_DELEGATES.fullmatch(_answering(message))) and not re.search(r"[?？]", message)
    if index is None and delegated and "ids" in question:
        index = 0
    if index is None:
        return None
    cart = await tools.peek_cart()
    if "ids" in question:  # the replacement was being chosen
        line = next((i for i in cart["items"] if i["dish_id"] == question["old"]), None)
        return await swap(tools, state, line, question["ids"][index], preview_text) if line else None
    command.target, command.last = question["options"][index], False
    return await execute(command, tools, state, user, preview_text)
