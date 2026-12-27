"""Offline planner: maps a parsed message to MCP tool calls. No model, no network, no cost.

It returns the reply text. It never places orders; it prepares a cart and a preview."""
from __future__ import annotations

import re

from .. import pricing
from . import nlu
from .nlu import base_name


def money(value: int) -> str:
    return f"₹{value}"


def preview_text(preview: dict) -> str:
    cart = preview["cart"]
    lines = [f"Order preview from {cart['restaurant']['name']}:"]
    lines += [f"• {i['quantity']} × {i['name']} @ {money(i['unit_price'])} = {money(i['line_total'])}" for i in cart["items"]]
    lines.append(f"Items {money(cart['subtotal'])} + delivery {money(cart['delivery_fee'])} + platform fee {money(cart['platform_fee'])}"
                 f" + GST {money(cart['gst'])} = total {money(cart['total'])}")
    lines.append(f"Arrives in about {cart['eta_minutes']} minutes to {preview['delivery_address']}.")
    if preview["needs_reconfirmation"]:
        lines.append(f"Heads up: {' and '.join(preview['reconfirmation_reasons'])}, so I will ask you to confirm twice.")
    lines.append('Nothing is ordered yet. Say "yes" to place this order.')
    return "\n".join(lines)


def cart_text(cart: dict) -> str:
    if not cart["items"]:
        return "Your cart is empty."
    lines = [f"Your cart ({cart['restaurant']['name']}):"]
    lines += [f"• {i['quantity']} × {i['name']} = {money(i['line_total'])}" for i in cart["items"]]
    lines.append(f"Total with fees and tax: {money(cart['total'])}, about {cart['eta_minutes']} minutes.")
    lines += cart["warnings"]
    return "\n".join(lines)


# said so that nothing happens
_LEAVE_IT = re.compile(r"\b(?:don'?t|do not|never|not|without|mat|na)\b[^.;!,]{0,20}\b(?:clear|empty|remove|delete|drop|swap|replace|substitute|change|make|hata)\b|"
                       r"\b(?:clear|empty|remove|delete|drop|swap|replace|change|hata|badal) (?:mat|na|nahi)\b|\bwhat if\b")
# a clause that itself tells us to change the cart; two of them are two changes, which this planner cannot make as one
_CHANGE_CLAUSE = re.compile(r"^(?:(?:please|also|then|and|ok|okay) )*(?:add|remove|delete|drop|swap|replace|substitute|change|make|keep)\b|"
                            r"\b(?:hata|daal|nikal|add kar|badal) (?:do|dijiye)\b")


def lines_to(cart: dict, wanted: list[tuple[str, int]]) -> list[dict]:
    """The operations that turn the cart into exactly `wanted` (dish, quantity), for one apply_cart_changes batch:
    what goes is taken out first, so that another restaurant's lines are gone before the new ones arrive."""
    held = {i["dish_id"] for i in cart["items"]}
    keep = {dish_id for dish_id, _ in wanted}
    ops = [{"action": "remove", "dish_id": i["dish_id"]} for i in cart["items"] if i["dish_id"] not in keep]
    ops += [{"action": "set_total", "dish_id": d, "total_quantity": n} if d in held else
            {"action": "add", "dish_id": d, "quantity_to_add": n} for d, n in wanted]
    return ops


_PUT_IT = re.compile(r"\b(?:add|order|get|want|need|send|give|bring|i'?ll (?:have|take)|chahiye|mangwa\w*|mangao|bhej\w*|lagao|daal\w*|de do|dila\w*|surprise me)\b")
_TAKE_OUT = re.compile(r"\b(?:remove|delete|drop|hata\w*|nikal\w*|get rid)\b|\btake\b[^.;!,]{0,40}?\bout\b")
# a verb that puts something in; "i want you to remove it" and "i don't want it" do not
# "from my order" is the order, not an instruction to order
_ALSO_PUT_IN = re.compile(r"(?<!n't )(?<!not )(?<!my )(?<!the )(?<!this )(?<!that )"
                          r"\b(?:add|order|get|want(?! (?:you )?to\b)|need(?! (?:you )?to\b)|send|bring|give)\b(?! rid\b)")
_SET_A_NUMBER = re.compile(r"\b(?:make|change|keep|kar do|kardo|kar dijiye|rakho)\b")


class RulesPlanner:
    name = "rules"
    wants_more = False

    def __init__(self, tools, state: dict, user: dict):
        self.tools, self.state, self.user = tools, state, user

    # -- helpers --------------------------------------------------------------
    @property
    def constraints(self) -> dict:
        return self.state["constraints"]

    def ask(self, question: str, **context) -> str:
        self.state["question"] = context or {"kind": "open"}
        return question

    async def preview(self, *, explicit: bool) -> str:
        """explicit: the user named what to order, so exceeding the default budget is shown, not refused."""
        result = await self.tools.call("preview_order")
        if not result["ok"] and result["error"]["code"] == "OVER_DEFAULT_BUDGET":
            if explicit:
                result = await self.tools.call("preview_order", accept_over_budget=True)
            else:
                return self.ask(f"That comes to {money(result['error']['details']['total'])}, above your default budget of "
                                f"{money(self.user['default_budget'])}. Do you want to go over budget?", kind="over_budget")
        if not result["ok"]:
            return result["error"]["message"]
        return preview_text(result["preview"])

    async def view(self) -> dict:
        return (await self.tools.call("view_cart"))["cart"]

    @staticmethod
    def _a_number_and_another_dish(clauses: list[str]) -> bool:
        """"noodles do kar do aur ek fried rice bhi": one clause sets a number, another asks for a further dish."""
        words = {w for n in nlu.dish_vocabulary() for w in n.lower().split()} - {"veg", "coastal", "bowl"}
        setting = [n for n, c in enumerate(clauses) if _SET_A_NUMBER.search(c)]
        return bool(setting) and any(words & set(c.split()) for n, c in enumerate(clauses) if n not in setting)

    @staticmethod
    def _names_two(text: str) -> bool:
        """Two different dishes of the menu are named."""
        named = [n.lower() for n in nlu.dish_vocabulary() if re.search(rf"\b{re.escape(n.lower())}s?\b", text)]
        return len([n for n in named if not any(n != other and n in other for other in named)]) > 1

    async def add_and_preview(self, dish: dict, quantity: int, *, explicit: bool, intro: str = "") -> str:
        cart = await self.view()
        held = next((i["quantity"] for i in cart["items"] if i["dish_id"] == dish["id"]), 0)
        if held and self.wants_more:
            quantity += held
        if held:  # asking again sets the count, it does not add up
            result = await self.tools.call("update_cart_item", dish_id=dish["id"], quantity=quantity)
        elif cart["items"] and "max_total" in self.constraints and cart["restaurant"]["id"] == dish["restaurant_id"]:
            return self.ask(f"Your cart already has items, which count towards your limit. Should I replace them with {quantity} × {dish['name']}?",
                            kind="replace", dish=dish, quantity=quantity, explicit=explicit)
        else:
            result = await self.tools.call("add_to_cart", dish_id=dish["id"], quantity=quantity)
        if not result["ok"] and result["error"]["code"] == "DIFFERENT_RESTAURANT":
            current = result["error"]["details"]["current_restaurant"]
            return self.ask(f"Your cart already has items from {current}. Should I replace it with {quantity} × {dish['name']}?",
                            kind="replace", dish=dish, quantity=quantity, explicit=explicit)
        if not result["ok"]:
            return result["error"]["message"]
        return intro + await self.preview(explicit=explicit)

    # -- entry point ------------------------------------------------------------
    async def run(self, message: str, p: nlu.Parsed) -> str:
        text = p.text
        self.wants_more = bool(re.search(r"\b(?:more|another|extra|aur)\b", text))
        question, self.state["question"] = self.state.get("question"), None
        if question and (reply := await self.answer(question, message, p)) is not None:
            return reply
        if nlu.is_yes(message):  # a yes with no preview waiting never orders; show the preview again
            if (await self.view())["items"]:
                return await self.preview(explicit=True)
            return self.ask("Your cart is empty. What would you like to order?", kind="craving")

        if nlu.wants_cancel(message):
            return await self.cancel(message)
        if re.search(r"\b(track|status|where(?: i|')?s my (?:order|food)|where is my|kahan hai|kab (?:aayega|ayega))\b", text):
            return await self.track(message)
        # nothing below this line may change the cart for a question or a "don't"
        if _LEAVE_IT.search(text):
            return "Okay, I have not changed your cart."
        looking_up = re.search(r"\b(?:fastest|quickest|soonest|jaldi|menu|suggest|recommend)\b", text)  # handled below
        if not looking_up and nlu.is_question(message, text):
            return await self.answer_question(message, p)
        takes_out = _TAKE_OUT.search(text)
        clauses = [c.strip() for c in re.split(r"[.;,]| and then | and | aur ", text) if c.strip()]
        if takes_out and (_ALSO_PUT_IN.search(text) or len(p.dishes) > 1 or self._names_two(text)) \
                or sum(bool(_CHANGE_CLAUSE.search(c)) for c in clauses) > 1 or self._a_number_and_another_dish(clauses):
            return self.ask("I can make one change at a time here, so I have not changed anything. Tell me the first one.",
                            kind="open")
        if "cancel" in text:
            return "I have not cancelled or changed anything. To cancel an order, say \"cancel my order\"."
        if re.search(r"\b(clear|empty)\b.*\bcart\b", text):
            return await self.clear_cart()
        if re.search(r"\b(show|view|see|what'?s in|check)\b.*\bcart\b|^(my )?cart\??$|cart dikhao", text):
            return cart_text(await self.view())
        if nlu.asks_for_own_order(text):
            return await self.preview(explicit=True)
        if re.search(r"\b(my usual|the usual|usual order|same as last|last time wala|reorder)\b", text):
            return await self.usual()
        # "don't remove it", "do not change anything": an instruction to leave the cart alone
        if re.search(r"\b(?:don'?t|do not|never|without)\b[^.;!?,]{0,20}\b(?:remove|delete|drop|swap|replace|substitute|change)\b|"
                     r"\b(?:remove|delete|drop|swap|replace|hata|change) (?:mat|na)\b|\bmat (?:hata|badal)", text):
            return "Okay, I have not changed your cart."
        if re.search(r"\b(remove|delete|drop|hata)\b", text):
            return await self.remove(p)
        if re.search(r"\b(swap|replace|substitute|change|instead)\b", text):
            return await self.swap(p)
        change = re.search(r"\b(?:make|change) (?:it|that|them) (\w+)|^(\w+) (?:of them|of those|instead)\b|(\w+) kar do", text)
        if change:
            return await self.set_count(next(g for g in change.groups() if g), p)
        if re.search(r"\b(fastest|quickest|soonest|jaldi)\b", text) and (not p.dishes or "?" in message):
            return await self.fastest(p)
        if re.search(r"\b(menu)\b", text):
            return await self.show_menu(message)
        named = re.search(r"\bfrom ([a-z][a-z' ]*?(?: \d+)?)(?: ,|$| whatever| please| with| under)", text)
        if named and re.search(r"\d|restaurant|hub|house|point|corner|kitchen|cafe|junction|express|co\b", named.group(1)):
            return await self.from_restaurant(named.group(1).replace("restaurant", "").strip(), p)
        if re.search(r"\b(add|also|bhi)\b", text) and p.dishes and (cart := await self.view())["items"]:
            return await self.add_from_current(cart, p)

        if nlu.only_looking(message) and not re.search(r"\b(suggest|recommend|surprise me)\b", text):
            return await self.browse(p)
        if nlu.is_remark(text):  # a wish is not an instruction: show what there is
            named = any((p.dishes, p.cuisine, p.category, p.min_spice, p.max_spice))
            return await (self.browse(p) if named else self.suggest())
        if len(p.quantities) > 1:
            return self.ask("I can add one dish at a time here. Which should I add first, and how many?", kind="open")
        if p.unsure_quantity:
            return self.ask("How many should I add?", kind="open")

        if p.adverse and not _PUT_IT.search(text):
            return self.ask(f"Noted. I will leave {', '.join(p.adverse)} off. What would you like instead?", kind="craving")
        if nlu.is_story(text):  # "the dosa was delicious": nothing is asked for
            return "Noted. Tell me if you want something added."
        named = [n.lower() for n in nlu.dish_vocabulary() if re.search(rf"\b{re.escape(n.lower())}s?\b", text)]
        if len([n for n in named if not any(n != other and n in other for other in named)]) > 1:
            return self.ask("I can add one dish at a time here. Which should I add first, and how many?", kind="open")
        if re.search(r"\b\d{3,} (?:plates? (?:of )?)?(?:" + "|".join(re.escape(n.lower()) for n in nlu.dish_vocabulary()) + r")", text):
            return self.ask("That is more than I can add: up to 20 of one dish. How many should it be?", kind="open")
        if p.unrecorded_reaction and any(p.unrecorded_reaction in d.lower() for d in p.dishes):
            return f"You said {p.unrecorded_reaction} is bad for you, so I have not added it. What else would you like?"
        specific = any((p.dishes, p.cuisine, p.category, p.min_spice, p.max_spice, p.max_total, p.max_eta, p.diet, p.allergens, p.meal))
        # a limit, diet or allergy said on its own is noted, not acted on
        if not (p.dishes or p.cuisine or p.category or p.meal or p.quantity or p.min_spice or p.max_spice) and not _PUT_IT.search(text) \
                and (p.money_left or p.allergens or p.diet) and not re.search(r"\b(?:something|anything|kuch|food)\b", text):
            limit = f" up to {money(p.max_total)}" if p.max_total else ""
            return self.ask(f"Noted{': orders' + limit if limit else ''}. What would you like to eat?", kind="craving")
        if not specific and re.search(r"\b(suggest|recommend|surprise me)\b", text):
            return await self.suggest()
        if not specific:
            if re.search(r"\b(hi|hello|hey|namaste|help)\b", text):
                return "Hi! Tell me what you feel like eating, plus any budget or time limit."
            return self.ask("Happy to help. What are you in the mood for: a cuisine or dish, and any budget?", kind="craving")
        return await self.discover(p)

    async def answer(self, question: dict, message: str, p: nlu.Parsed) -> str | None:
        kind = question["kind"]
        if nlu.only_looking(message):
            return None
        if kind == "replace":
            if nlu.is_yes(message) and re.search(r"\b(?:order|place|confirm)\b|ऑर्डर", message.lower()):
                self.state["question"] = question  # asking to order is not agreeing to throw the cart away
                return "I have not replaced anything or ordered. Say \"yes\" to replace your cart, or \"no\" to keep it."
            if nlu.is_yes(message):  # emptying the cart and adding the dish are one change
                swapped = await self.tools.apply(lines_to(await self.view(), [(question["dish"]["id"], question["quantity"])]))
                if not swapped["ok"]:
                    return f"{swapped['error']['message']} Your cart is unchanged."
                return await self.preview(explicit=question["explicit"])
            return "Okay, I left your cart as it was." if nlu.is_no(message) else None
        if kind == "over_budget":
            if nlu.is_yes(message):
                return await self.preview(explicit=True)
            return "Okay. Ask me to remove something, or give me a different budget." if nlu.is_no(message) else None
        if kind == "options":
            options = question["options"]
            pick = None
            ordinals = {"first": 0, "1": 0, "second": 1, "2": 1, "third": 2, "3": 2, "pehla": 0, "doosra": 1}
            found = re.search(r"\b(first|second|third|pehla|doosra|[123])\b", p.text)
            if found and len(p.text.split()) <= 5:
                pick = ordinals[found.group(1)]
            elif nlu.is_yes(message):
                pick = 0
            else:
                pick = next((i for i, d in enumerate(options) if base_name(d["name"]).lower() in p.text), None)
            if pick is not None and pick < len(options):
                return await self.add_and_preview(options[pick], question["quantity"], explicit=True)
            return "Okay, nothing added." if nlu.is_no(message) else None
        if kind == "which_count" and p.dishes:
            return await self.set_count(str(question["count"]), p)
        return None

    # -- ordering ---------------------------------------------------------------
    async def search(self, p: nlu.Parsed, **extra) -> list[dict]:
        args = {"min_spice_level": p.min_spice, "max_spice_level": p.max_spice, "max_eta_minutes": self.constraints.get("max_eta"),
                "limit": 20, **extra}
        limit = self.constraints.get("max_total", self.user["default_budget"])
        if args.get("max_total") is None and not extra.get("unbounded"):
            args["max_total"] = limit
        args.pop("unbounded", None)
        result = await self.tools.call("search_restaurants", **args)
        return result["restaurants"] if result["ok"] else []

    @staticmethod
    def best(restaurants: list[dict], names: list[str] | None = None) -> list[dict]:
        dishes = [{**d, "restaurant_name": r["name"]} for r in restaurants for d in r["matching_dishes"]
                  if not names or base_name(d["name"]) in names]
        dishes.sort(key=lambda d: (-d["rating"], d["total_for_one"], d["eta_minutes"], d["id"]))
        seen: set[tuple] = set()
        return [d for d in dishes if not ((d["restaurant_id"], base_name(d["name"])) in seen or seen.add((d["restaurant_id"], base_name(d["name"]))))]

    async def candidates(self, p: nlu.Parsed, *, unbounded: bool) -> list[dict]:
        extra = {"unbounded": True} if unbounded else {}
        if p.dishes:
            return self.best(await self.search(p, dish_query=p.dish_phrase, **extra), p.dishes)
        names = nlu.CATEGORIES.get(p.category) if p.category else None
        if names:
            query = {"cuisine": "Desserts"} if p.category in ("dessert", "sweet", "meetha") else {}
            found = self.best(await self.search(p, **query, **extra), names)
            for name in names:
                if found:
                    break
                found = self.best(await self.search(p, dish_query=name, **extra), [name])
            return found
        found = self.best(await self.search(p, cuisine=p.cuisine, **extra))
        if p.meal and not p.cuisine:  # a meal should be a main dish, not a sweet or a snack
            sides = set(nlu.CATEGORIES["dessert"]) | set(nlu.CATEGORIES["snack"])
            found = [d for d in found if base_name(d["name"]) not in sides] or found
        return found

    async def discover(self, p: nlu.Parsed) -> str:
        quantity = p.quantity or 1
        # Naming a dish with a quantity, without a spending limit, is an explicit order.
        explicit = bool(p.dishes) and "max_total" not in self.constraints
        found = await self.candidates(p, unbounded=explicit)
        if quantity > 1 and not explicit:
            limit = self.constraints.get("max_total", self.user["default_budget"])
            found = [d for d in found if d["price"] * quantity <= limit] or found
        if not found:
            return await self.offer_alternatives(p, quantity)
        dish = found[0]
        note = f"I picked {dish['name']} from {dish['restaurant_name']} (rated {dish['rating']}).\n"
        ceiling = self.constraints.get("max_total", self.user["default_budget"])
        if within := [d for d in found[1:] if d["price"] * quantity <= ceiling]:
            others = ", ".join(f"{d['name']} at {d['restaurant_name']} ({money(d['price'])})" for d in within[:2])
            note += f"Other options: {others}.\n"
        if quantity > 1 and "max_total" in self.constraints:
            for option in found[:5]:  # a batch over the limit is refused whole, so nothing has to be taken back
                result = await self.tools.apply([{"action": "add", "dish_id": option["id"], "quantity_to_add": quantity}])
                if result["ok"]:
                    return await self.preview(explicit=False)
            return f"I could not fit {quantity} portions within {money(self.constraints['max_total'])}."
        return await self.add_and_preview(dish, quantity, explicit=explicit, intro=note)

    async def browse(self, p: nlu.Parsed) -> str:
        """Show what there is. Nothing is added."""
        found = (await self.candidates(p, unbounded=False))[:4]
        if not found:
            return "I haven't added anything. Nothing safe for you matches that within your limits."
        listing = "\n".join(f"{i}. {d['name']} at {d['restaurant_name']}, {money(d['price'])}, {d['eta_minutes']} min"
                            for i, d in enumerate(found, 1))
        return self.ask(f"I haven't added anything. Here is what you could have:\n{listing}\nTell me which one to add.",
                        kind="options", options=found, quantity=p.quantity or 1)

    async def offer_alternatives(self, p: nlu.Parsed, quantity: int) -> str:
        """Nothing matched. Say why, then offer safe options without adding anything."""
        blocked = set(self.user["allergens"]) | set(self.constraints.get("allergens", []))
        wanted = p.dish_phrase or p.cuisine or p.category or "that"
        limits = []
        if blocked:
            limits.append("no " + ", ".join(sorted(a.replace("_", " ") for a in blocked)))
        diet = self.constraints.get("diet") or self.user["diet"]
        if diet != "nonveg":
            limits.append(f"{diet} only")
        limits.append(f"within {money(self.constraints.get('max_total', self.user['default_budget']))}")
        if "max_eta" in self.constraints:
            limits.append(f"arriving in {self.constraints['max_eta']} minutes")
        intro = f"I can't offer {wanted} that is safe and fits your limits ({'; '.join(limits)})."

        relaxed = nlu.Parsed(text=p.text)
        options: list[dict] = []
        head = p.dish_phrase.split()
        # "egg fried rice" -> other fried rice; "paneer biryani" -> other paneer dishes.
        near = ([" ".join(head[-2:])] if len(head) > 2 else []) + head[:1] + head[-1:]
        for words in near:
            if options:
                break
            if words != "egg" or "egg" not in blocked:
                options = self.best(await self.search(relaxed, dish_query=words))
        if not options:
            options = self.best(await self.search(relaxed))
        if not options:
            return intro + " I found nothing else either. You could raise the budget or allow more time."
        unique: list[dict] = []
        for dish in options:
            if base_name(dish["name"]) not in {base_name(d["name"]) for d in unique}:
                unique.append(dish)
        unique = unique[:3]
        listing = "\n".join(f"{i}. {d['name']} at {d['restaurant_name']}, {money(d['price'])}, {d['eta_minutes']} min"
                            for i, d in enumerate(unique, 1))
        return self.ask(f"{intro}\nSafe alternatives:\n{listing}\nShall I add one of these?", kind="options", options=unique, quantity=quantity)

    async def from_restaurant(self, name: str, p: nlu.Parsed) -> str:
        found = await self.tools.call("search_restaurants", query=name, limit=20)
        match = next((r for r in found.get("restaurants", []) if r["name"].lower() == name), None) \
            or (found.get("restaurants") or [None])[0]
        if not match:
            return self.ask(f"I couldn't find an open restaurant called \"{name}\" in {self.user['city']} with anything safe for you. "
                            "Which restaurant or dish would you like?", kind="craving")
        menu = await self.tools.call("get_menu", restaurant_id=match["id"], only_safe=True)
        limit = self.constraints.get("max_total", self.user["default_budget"])
        dishes = [d for d in menu.get("dishes", []) if d["total_for_one"] <= limit and (not p.dishes or base_name(d["name"]) in p.dishes)]
        if not dishes:
            return f"{match['name']} has nothing that is safe for you within {money(limit)}."
        dish = max(dishes, key=lambda d: (d["rating"], -d["price"]))
        return await self.add_and_preview(dish, p.quantity or 1, explicit=False,
                                          intro=f"Top-rated safe dish at {match['name']}: {dish['name']}.\n")

    async def answer_question(self, message: str, p: nlu.Parsed) -> str:
        """A question gets information and changes nothing."""
        if re.search(r"\b(?:cart|total|bill)\b", p.text):
            return cart_text(await self.view())
        if p.dishes or p.cuisine or p.category:
            return await self.browse(p)
        return "I have not changed anything. What would you like to eat?"

    async def add_from_current(self, cart: dict, p: nlu.Parsed) -> str:
        menu = await self.tools.call("get_menu", restaurant_id=cart["restaurant"]["id"], only_safe=True)
        matches = [d for d in menu.get("dishes", []) if base_name(d["name"]) in p.dishes]
        if not matches:
            return f"{cart['restaurant']['name']} has no safe {p.dish_phrase}. Your cart is unchanged."
        return await self.add_and_preview(min(matches, key=lambda d: d["price"]), p.quantity or 1, explicit=True)

    # -- editing ----------------------------------------------------------------
    @staticmethod
    def find_item(cart: dict, p: nlu.Parsed) -> list[dict]:
        ignore = {"the", "item", "remove", "swap", "replace", "with", "something", "less", "spicy", "it", "for", "from", "cart", "my", "last"}
        words = set(re.findall(r"[a-z]+", p.text)) - ignore
        return [i for i in cart["items"] if words & set(re.findall(r"[a-z]+", i["name"].lower()))]

    async def remove(self, p: nlu.Parsed) -> str:
        cart = await self.view()
        if not cart["items"]:
            return "Your cart is already empty."
        if re.search(r"\b(last|that|it)\b", p.text) or len(cart["items"]) == 1:
            targets = [cart["items"][-1]]
        else:
            targets = self.find_item(cart, p)
        if len(targets) != 1:
            return self.ask("Which item should I remove? " + ", ".join(i["name"] for i in cart["items"]), kind="open")
        result = await self.tools.call("update_cart_item", dish_id=targets[0]["dish_id"], quantity=0)
        if not result["ok"]:
            return result["error"]["message"]
        return f"Removed {targets[0]['name']}.\n{cart_text(result['cart'])}"

    async def set_count(self, word: str, p: nlu.Parsed) -> str:
        count = int(word) if word.isdigit() else 2 if word == "do" else nlu.NUMBER_WORDS.get(word)
        if count is None:
            return self.ask("How many would you like?", kind="open")
        cart = await self.view()
        if not cart["items"]:
            return self.ask("Your cart is empty, so I'm not sure what you want two of. Which dish should I add?"
                            if count == 2 else f"Which dish would you like {count} of?", kind="craving")
        items = self.find_item(cart, p) if p.dishes else cart["items"]
        if len(items) != 1:
            return self.ask(f"Which one should be {count}? " + ", ".join(i["name"] for i in cart["items"]), kind="which_count", count=count)
        result = await self.tools.call("update_cart_item", dish_id=items[0]["dish_id"], quantity=count)
        if not result["ok"]:
            return result["error"]["message"]
        return await self.preview(explicit=True)

    async def swap(self, p: nlu.Parsed) -> str:
        cart = await self.view()
        if not cart["items"]:
            return self.ask("Your cart is empty. What would you like to order?", kind="craving")
        old_part, _, new_part = p.text.partition(" for ") if " for " in p.text else p.text.partition(" with ")
        targets = self.find_item(cart, nlu.Parsed(text=old_part)) or (cart["items"] if len(cart["items"]) == 1 else [])
        if len(targets) != 1:
            return self.ask("Which item should I swap? " + ", ".join(i["name"] for i in cart["items"]), kind="open")
        old = targets[0]
        menu = await self.tools.call("get_menu", restaurant_id=cart["restaurant"]["id"], only_safe=True)
        options = [d for d in menu.get("dishes", []) if base_name(d["name"]) != base_name(old["name"])]
        wanted, _ = nlu.match_dishes(new_part)
        if wanted:
            options = [d for d in options if base_name(d["name"]) in wanted]
        if p.max_spice is not None:
            options = [d for d in options if d["spice_level"] < old["spice_level"]]
        elif p.min_spice is not None:
            options = [d for d in options if d["spice_level"] > old["spice_level"]]
        if not options:
            return f"There is no safe dish at {cart['restaurant']['name']} that fits that. Your cart is unchanged."
        shared = set(old["name"].lower().split())
        choice = min(options, key=lambda d: (not shared & set(d["name"].lower().split()), abs(d["price"] - old["unit_price"]), -d["rating"]))
        swapped = await self.tools.apply([{"action": "replace", "dish_id": old["dish_id"], "new_dish_id": choice["id"]}])
        if not swapped["ok"]:
            return swapped["error"]["message"]
        intro = f"Swapped {old['name']} (spice {old['spice_level']}) for {choice['name']} (spice {choice['spice_level']}).\n"
        return intro + await self.preview(explicit=True)

    async def clear_cart(self) -> str:
        await self.tools.call("clear_cart")
        return "Your cart is empty now."

    # -- information --------------------------------------------------------------
    async def fastest(self, p: nlu.Parsed) -> str:
        found = await self.search(p, sort_by="eta", cuisine=p.cuisine, dish_query=p.dish_phrase)
        dishes = sorted(self.best(found, p.dishes or None), key=lambda d: (d["eta_minutes"], -d["rating"]))[:3]
        if not dishes:
            return "Nothing safe for you matches that right now."
        listing = "\n".join(f"{i}. {d['name']} at {d['restaurant_name']}: {d['eta_minutes']} min, {money(d['price'])}" for i, d in enumerate(dishes, 1))
        return self.ask(f"Fastest to arrive:\n{listing}\nShall I add one?", kind="options", options=dishes, quantity=p.quantity or 1)

    async def show_menu(self, message: str) -> str:
        name = re.sub(r"(?i)\b(show|me|the|menu|of|for|at|please|what'?s|on)\b", " ", message).strip(" ?.!").lower()
        cart = await self.view() if not name else None
        if name:
            found = (await self.tools.call("search_restaurants", query=name, limit=5)).get("restaurants", [])
        elif cart and cart["items"]:
            found = [cart["restaurant"]]
        else:
            found = []
        if not found:
            return self.ask("Which restaurant's menu would you like?", kind="open")
        menu = await self.tools.call("get_menu", restaurant_id=found[0]["id"], only_safe=True)
        seen: set[str] = set()
        dishes = [d for d in menu["dishes"] if not (base_name(d["name"]) in seen or seen.add(base_name(d["name"])))][:10]
        listing = "\n".join(f"{i}. {d['name']}, {money(d['price'])}, spice {d['spice_level']}" for i, d in enumerate(dishes, 1))
        return self.ask(f"Safe for you at {menu['restaurant']['name']}:\n{listing}", kind="options", options=dishes, quantity=1)

    async def suggest(self) -> str:
        result = await self.tools.call("get_suggestions", limit=3)
        dishes = result.get("suggestions", [])
        if not dishes:
            return "I couldn't find a safe suggestion within your budget right now."
        listing = "\n".join(f"{i}. {d['name']} at {d['restaurant_name']}, {money(d['price'])}" for i, d in enumerate(dishes, 1))
        weather = result["weather"]
        sky = f" and it is {weather['temperature_c']:.0f}°C, {weather['condition']}" if weather else ""
        return self.ask(f"It's {result['period'].replace('_', ' ')} time{sky}. How about:\n{listing}", kind="options", options=dishes, quantity=1)

    async def usual(self) -> str:
        orders = (await self.tools.call("get_order_history", limit=20))["orders"]
        orders = [o for o in orders if o["status"] != "CANCELLED"]
        if not orders:
            return self.ask("You have no past orders yet. What would you like today?", kind="craving")
        counts: dict[tuple, int] = {}
        for order in orders:
            key = (order["restaurant_name"], tuple(sorted((i["dish_id"], i["quantity"]) for i in order["items"])))
            counts[key] = counts.get(key, 0) + 1
        (restaurant, items), times = max(counts.items(), key=lambda kv: kv[1])
        result = await self.tools.apply(lines_to(await self.view(), list(items)))
        if not result["ok"]:  # one dish that cannot be had leaves the cart as it was
            return f"I did not change your cart. {result['error']['message']}"
        return f"Your usual from {restaurant} (ordered {times}×):\n" + await self.preview(explicit=True)

    async def _order_id(self) -> str | None:
        if self.state.get("last_order_id"):
            return self.state["last_order_id"]
        orders = (await self.tools.call("get_order_history", limit=1))["orders"]
        return orders[0]["id"] if orders else None

    async def track(self, message: str = "") -> str:
        named = re.search(r"ord_[a-z0-9]+", message.lower())
        if named:
            self.state["tracked"] = named.group(0)
        order_id = named.group(0) if named else await self._order_id()
        if not order_id:
            return "You have no orders to track yet."
        order = (await self.tools.call("track_order", order_id=order_id))["order"]
        extra = f", about {order['minutes_remaining']} minutes to go" if order["minutes_remaining"] else ""
        return f"Order {order['id']} from {order['restaurant_name']} is {order['status'].replace('_', ' ').lower()}{extra}."

    async def cancel(self, message: str = "") -> str:
        if self.state.get("pending"):
            self.state["pending"] = None
            return "Okay, I will not place it. Your cart is still there."
        named = re.search(r"ord_[a-z0-9]+", message.lower())
        order_id = named.group(0) if named else None
        if not order_id:
            placed = (await self.tools.call("get_order_history", limit=10))["orders"]
            live = [o["id"] for o in placed if o["cancellable"]]
            tracked = self.state.get("tracked")
            if tracked in live and re.search(r"\b(?:it|that|this)\b", message.lower()):
                order_id = tracked
            elif len(live) > 1:
                return f"You have {len(live)} orders that can still be cancelled: {', '.join(live)}. Say \"cancel my order\" with the id of the one you mean."
            else:
                order_id = live[0] if live else (self.state.get("last_order_id") or (placed[0]["id"] if placed else None))
        if not order_id:
            return "There is no order to cancel."
        result = await self.tools.call("cancel_order", order_id=order_id)
        return f"Cancelled order {order_id}." if result["ok"] else result["error"]["message"]
