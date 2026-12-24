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
_N = r"(?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|ek|teen|char|paanch)"
_N_HI = _N.replace("|ek|", "|ek|do|")  # "do" is two only beside Hindi words: "just do" is not a number
# the line meant: a pronoun, "the quantity", or words from a dish name
_IT = r"(?:it|that|this|them|those|these|that one|this one|this dish|that dish|this item|that item|isko|ise|isse|yeh|ye)"
_T = rf"(?:{_IT}|(?:the )?(?:quantity|matra)(?: of (?:the )?(?P<of>[a-z ]+?))?|(?:the |my )?(?P<item>(?!(?:it|that|this|them) )[a-z]+(?: [a-z]+){{0,3}}?))"
_MILD = r"(?:less spicy|milder|mild|not so spicy|not as spicy|less hot|kam (?:spicy|teekha|tikha|mirch|mirchi))"
_ATTR = rf"(?P<attr>{_MILD}|cheaper|sasta)"
_WALA = r"(?: (?:wala|wali|one|dish|option|version|alternative))?"
_DO_IT = r"(?:kar do|kardo|kar dijiye|karo|de do|dedo|do|chahiye|dijiye)"

_PATTERNS = [(kind, re.compile(p)) for kind, p in (
    ("clear", r"(?:please )?(?:empty|clear)(?: out)?(?: (?:my|the|this))?(?: whole| entire)? (?:cart|basket)"),
    ("clear", r"(?:remove|delete) (?:everything|all(?: (?:the )?(?:items|dishes))?)(?: (?:from|in) (?:my |the )?(?:cart|basket))?"),
    ("clear", r"(?:meri |mera )?cart (?:ko )?(?:khali|saaf|clear|empty) (?:kar do|kardo|karo|kar dijiye)|cart (?:se )?sab(?: kuch)? (?:hata do|hatao|nikaal do)|sab(?: kuch)? (?:hata do|hatao|nikaal do)"),
    ("inc", rf"add {_N} more(?: (?:of )?{_T})?"),
    ("inc", rf"{_N} more(?: (?:of {_T}|please))?"),
    ("inc", rf"(?:{_N} )?aur (?:add )?(?:kar do|karo|daal do|de do|chahiye|add karo)"),
    ("inc", rf"(?:increase|raise) (?:it|that|the quantity)? ?by {_N}"),
    ("dec", rf"(?:remove|take out|take off) {_N}(?: (?:of )?{_T})?"),
    ("dec", rf"(?:reduce|decrease|lower) (?:{_T} )?by {_N}"),
    ("dec", rf"(?P<one>one) less(?: (?:of )?{_T})?|(?P<one2>ek) kam (?:kar do|karo|kardo)"),
    ("dec_unknown", r"(?:quantity|matra) kam (?:kar do|karo|kardo)|(?:reduce|decrease|lower) (?:the )?quantity"),
    ("set", rf"(?:make|set|change|keep) {_T} (?:to )?{_N}(?: (?:plates?|portions?|of them))?"),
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
    ("remove", r"(?:remove|delete|drop) (?:the |my )?(?P<item>[a-z]+(?: [a-z]+){0,3}?)(?: from (?:my |the )?cart)?"),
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
_LEAD = re.compile(r"^(?:(?:(?:no|nahi) , )|(?:(?:thoda|thora|actually|ok|okay|hey|please|pls|so|wait|sorry|yaar|bhai|haan|accha|achha|hmm|and|then|can you|could you) (?:, )?))+")
_TAIL = re.compile(r"(?: (?:, )?(?:please|pls|now|instead|thanks|thank you|yaar|bhai|na|for me))+$")
# a remark that explains the instruction which follows it
_REASON = re.compile(r"^(?:(?:no )*(?:(?:that'?s|[a-z0-9]+ (?:is|are)) )?(?:way )?too (?:many|much|spicy|hot) (?:, )?|"
                     r"(?:that|it|this)(?:'ll| will) burn (?:my|the) (?:mouth|tongue) (?:, )?)")
_FILLER_WORDS = frozenset("the a of dish one".split())
_GENERIC = _FILLER_WORDS | frozenset("veg special regular combo large".split())


@dataclass
class Command:
    kind: str                      # set | inc | dec | dec_unknown | remove | clear | replace
    n: int | None = None
    target: str | None = None      # words naming a line; None means "it"
    attr: str | None = None        # milder | cheaper, for replace
    last: bool = False


def _clean(message: str) -> str:
    text = nlu.normalise(message)
    text = re.sub(r"[.!;:…\"\-]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,")
    text = _LEAD.sub("", text)
    text = _TAIL.sub("", text).strip(" ,")
    return _REASON.sub("", text)


def parse(message: str) -> Command | None:
    if re.search(r"[?？؟]", message):
        return None
    text = _clean(message)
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
        return Command(kind, n, target, attr, bool(groups.get("last")))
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
    old = rf"(?:it|this|that|this one|that one|{one})"
    mild = rf"something (?:{_MILD}|cheaper|else)"
    lead = r"(?:(?:get me|add|send me|i want|i'?ll have|make it|give me) )?"
    do = r"(?: (?:do|de do|dedo|lagao|add karo|kar do|chahiye))?"
    shapes = (rf"(?:replace|swap|change) {old} (?:with|for) (?:{one}|{mild})",
              rf"{lead}(?:{one}|{mild}) instead(?: of {old})?",
              rf"instead of {old} {lead}{one}",
              rf"(?:iske|is ke|iski|is ki|uske|uski) (?:badle|jagah)(?: mein| me| par)? {one}{do}",
              rf"{one} (?:ke badle|ki jagah)(?: mein| me| par)? {one}{do}",
              rf"(?:remove|delete|take out) {old} (?:(?:and|then|,) )+add {one}",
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
        matches = lines_named(items, command.target)
        if not matches:
            return None
    else:
        matches = [items[-1]] if command.last else items
    if len(matches) > 1:
        state["cart_question"] = {"command": vars(command), "options": [i["name"] for i in matches]}
        return f"Which one do you mean?\n{_numbered([i['name'] for i in matches])}\nYour cart is unchanged."
    line = matches[0]

    if command.kind == "replace":
        return await _replace(command, tools, state, user, cart, line, preview_text)
    if command.kind == "dec_unknown":
        return f"How many {line['name']} should there be? You have {line['quantity']} now. Your cart is unchanged."
    quantity = {"set": command.n, "remove": 0, "inc": line["quantity"] + (command.n or 1),
                "dec": line["quantity"] - (command.n or 1)}[command.kind]
    if command.kind == "dec" and quantity <= 0:
        return (f"You have {line['quantity']} × {line['name']}. Say \"remove it\" to take it out, or tell me how many "
                "to keep. Your cart is unchanged.")
    if quantity == line["quantity"]:
        return f"Your cart already has {quantity} × {line['name']}.\n{await _show(tools, state, preview_text)}".rstrip()
    result = await tools.call("update_cart_item", dish_id=line["dish_id"], quantity=quantity)
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']}"
    if quantity == 0:
        said = f"Removed {line['name']} from your cart."
        if not result["cart"]["items"]:
            return f"{said} Your cart is now empty."
    else:
        said = f"{line['name']}: quantity is now {quantity} (it was {line['quantity']})."
    return f"{said}\n{await _show(tools, state, preview_text)}".rstrip()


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


async def swap(tools, state: dict, line: dict, new_id: str, preview_text) -> str:
    result = await tools.call("replace_cart_item", old_dish_id=line["dish_id"], new_dish_id=new_id)
    if not result["ok"]:
        return f"I did not change your cart. {result['error']['message']}"
    new = next(i for i in result["cart"]["items"] if i["dish_id"] == new_id)
    said = (f"Replaced {line['name']} (spice {line['spice_level']}/5, ₹{line['unit_price']}) with {new['name']} "
            f"(spice {new['spice_level']}/5, ₹{new['unit_price']}), quantity {new['quantity']}.")
    return f"{said}\n{await _show(tools, state, preview_text)}"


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
