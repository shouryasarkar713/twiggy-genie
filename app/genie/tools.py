"""Genie's only door to Twiggy: the real MCP endpoint, over Streamable HTTP, with the user's token.

Planners (rules or LLM) use this wrapper. Restrictions stated in chat are added to every relevant
call here, in code, and `place_order` is not available to planners at all.

Every cart change of more than one line, and every change a model proposes, goes through the registered MCP tool
`apply_cart_changes`: the same tool and handler an external client calls. Nothing here writes the cart itself."""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .. import db, rules
from ..config import settings
from ..services import idempotency
from ..services.users import issue_token
from . import nlu

log = logging.getLogger("twiggy.genie")

SEARCHING = {"search_restaurants", "get_menu", "get_suggestions"}
BATCH = "apply_cart_changes"
RESTRICTED = SEARCHING | {"add_to_cart", "update_cart_item", "replace_cart_item", BATCH, "preview_order"}
CART_TOOLS = {"add_to_cart", "update_cart_item", "replace_cart_item", BATCH, "clear_cart", "view_cart"}
WRITES = (CART_TOOLS - {"view_cart"}) | {"place_order", "cancel_order"}
UNKNOWN = "UNKNOWN_OUTCOME"  # the one answer that means neither "it happened" nor "it did not"
# Explicit allow-list of turn-level context metadata keys that the planner may pass on tools whose
# registered MCP schema does not define them. All other unknown keys remain strictly rejected.
TURN_CONTEXT_KEYS = frozenset({"max_total", "max_eta_minutes"})
# Genie's code calls these itself after reading the user's instruction; a planner's model is not offered them.
CODE_ONLY = {"place_order", "replace_cart_item", "clear_cart", BATCH}
# The model changes the cart through one operation only, so that everything one message asks for is one transaction.
PRIMITIVES = {"add_to_cart", "update_cart_item"}
CHANGE_CART = {
    "name": "change_cart",
    "description": "Change the cart. Put EVERY change the user's message asks for into ONE call: all of them happen, or none. "
                   "action add: put `quantity_to_add` MORE of `dish_id` (only when the user asks for more, extra, another, or "
                   "a dish not in the cart). set_total: make a dish already in the cart end with `total_quantity` (make it two, "
                   "do kar do, two is enough, one less than now). remove: take a dish out. replace: put `new_dish_id` in place "
                   "of `dish_id`. To swap only some plates, set_total the old line to what stays and add the new dish. A dish may "
                   "appear once. Restrictions and limits are checked for the whole call; if any part "
                   "is refused, nothing changes.",
    "schema": {
        "type": "object",
        "properties": {
            "operations": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["add", "set_total", "remove", "replace"]},
                               "dish_id": {"type": "string"},
                               "quantity_to_add": {"type": "integer", "minimum": 1, "maximum": 20, "description": "add only"},
                               "total_quantity": {"type": "integer", "minimum": 1, "maximum": 20, "description": "set_total only"},
                               "new_dish_id": {"type": "string"}},
                "required": ["action", "dish_id"]}},
            "replace_other_restaurant": {"type": "boolean", "description": "Only when the user agreed to drop another restaurant's cart"},
            "require_diet": {"type": "string", "enum": ["veg", "jain", "eggetarian", "nonveg"]},
            "exclude_allergens": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["operations"],
    },
}


def writes(name: str, args: dict) -> bool:
    return name in WRITES and not (name == BATCH and args.get("dry_run"))


def _without_key(schema: dict) -> dict:
    """Retry keys belong to code. A model is not shown the argument, and one it sends anyway is refused as unknown."""
    return {**schema, "properties": {k: v for k, v in schema.get("properties", {}).items() if k != "idempotency_key"}}


def _failed(code: str, message: str, details: dict | None = None) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, "details": details or {}}}


def coalesce(ops: list[dict], held: set[str]) -> list[dict]:
    """One operation per dish: a later round that changes a line again is folded into the first. `held` are the dishes
    in the cart before the turn. A dish caught in a swap is left as it is, and the server refuses the conflict."""
    out: list[dict | None] = []
    at: dict[str, int] = {}
    for op in ops:
        dish = op["dish_id"]
        first = out[at[dish]] if dish in at else None
        if first is None or "replace" in (op["op"], first["op"]):
            if op["op"] != "replace" and dish not in at:
                at[dish] = len(out)
            out.append(dict(op))
            continue
        merged = {**first, **{k: v for k, v in op.items() if k in ("require_diet", "replace_other_restaurant") and v}}
        if allergens := sorted(set(first.get("exclude_allergens") or []) | set(op.get("exclude_allergens") or [])):
            merged["exclude_allergens"] = allergens
        quantity = op["quantity"]
        if op["op"] == "add":
            quantity += first["quantity"]
            merged["op"] = first["op"] if first["op"] == "add" or dish in held else "add"
        else:
            merged["op"] = "set" if dish in held else "add"
        merged["quantity"] = quantity
        if merged["op"] == "add" and not quantity:  # added and taken out again within the turn
            out[at.pop(dish)] = None
            continue
        out[at[dish]] = merged
    return [op for op in out if op is not None]


def operation(op: dict) -> dict:
    """A staged change in the words of apply_cart_changes."""
    extra = {k: op[k] for k in ("require_diet", "exclude_allergens") if op.get(k)}
    if op["op"] == "replace":
        return {"action": "replace", "dish_id": op["dish_id"], "new_dish_id": op["new_dish_id"], **extra}
    if op["op"] == "add":
        flag = {"replace_other_restaurant": True} if op.get("replace_other_restaurant") else {}
        return {"action": "add", "dish_id": op["dish_id"], "quantity_to_add": op["quantity"], **flag, **extra}
    if op["quantity"] == 0:
        return {"action": "remove", "dish_id": op["dish_id"], **extra}
    return {"action": "set_total", "dish_id": op["dish_id"], "total_quantity": op["quantity"], **extra}


def summarise(name: str, result: dict) -> str:
    if not result.get("ok"):
        return f"{result['error']['code']}: {result['error']['message']}"
    if name == "search_restaurants":
        return f"{len(result['restaurants'])} restaurants"
    if name == "get_suggestions":
        weather = result["weather"]
        return f"{len(result['suggestions'])} suggestions for {result['period'].replace('_', ' ')}" + (f", {weather['condition']}" if weather else "")
    if name == "get_menu":
        return f"{len(result['dishes'])} dishes at {result['restaurant']['name']}"
    if result.get("cart") is not None:
        cart = result["cart"]
        return f"cart: {sum(i['quantity'] for i in cart['items'])} items, ₹{cart['total']}"
    if name == "preview_order":
        return f"preview ready, ₹{result['preview']['cart']['total']}"
    if result.get("order"):
        return f"order {result['order']['id']} {result['order']['status']}"
    if name == "get_order_history":
        return f"{len(result['orders'])} past orders"
    return "ok"


class Tools:
    def __init__(self, session: ClientSession, state: dict, emit, message: str = ""):
        self.session, self.state, self.emit = session, state, emit
        self.message = message.lower()
        # What the planner read into this request. It applies to this turn only and is never saved: lasting
        # restrictions come from the account and from the user's own words, parsed in code.
        self.turn: dict = {}
        self.calls = 0
        self.names: set[str] = set()
        self.preview: dict | None = None  # the preview issued during this turn
        self.events: list[dict] = []      # transactions that actually happened this turn
        self.amounts: set[int] = set()    # every rupee figure a tool result contained
        self.cancelled_seen: set[str] = set()  # orders a tool result reported as cancelled
        self.totals: set[int] = set()     # cart totals seen this turn
        self.live_seen: set[str] = set()  # orders a tool result reported as still under way
        # every call attempted this turn, as it was executed or refused: what a reply may truthfully say was done
        self.ledger: list[dict] = []
        # The model's cart changes of this turn, checked but not yet written. commit() writes them in one transaction.
        self.staged: list[dict] = []
        self._staged_view: dict | None = None
        self._staged_entries: list[dict] = []
        self._base_version: int | None = None
        self._base_held: set[str] = set()
        self._tool_schemas: dict[str, set[str]] = {}
        self.user_id: str | None = None
        self.next_key: str | None = None  # set by the orchestrator: its effect's own key, for the next write only
        self.conversation_id: str | None = None

    def _record_tool_schemas(self, listed_tools) -> None:
        self._tool_schemas = {
            t.name: set(_without_key(t.inputSchema or {})["properties"])
            for t in listed_tools
        }

    async def _ensure_tool_schemas(self) -> dict[str, set[str]]:
        if not self._tool_schemas and self.session is not None:
            listed = await self.session.list_tools()
            self._record_tool_schemas(listed.tools)
        return self._tool_schemas

    @staticmethod
    def _is_nullish(value) -> bool:
        return value in (None, "", []) or (isinstance(value, str) and value.strip().lower() in ("none", "null"))

    def _normalize_args(self, name: str, raw_args: dict) -> tuple[dict, dict, dict | None]:
        """Separate registered tool arguments from allow-listed turn-level context metadata.

        - Recognized turn-context keys not present in the tool's schema are validated and moved
          into `context_args` (never forwarded to the strict MCP server).
        - All other unknown arguments are rejected with INVALID_ARGUMENTS before mutating turn state.
        """
        allowed = self._tool_schemas.get(name)
        if allowed is None:
            return dict(raw_args), {}, None

        unexpected = sorted(k for k in raw_args if k not in allowed and k not in TURN_CONTEXT_KEYS)
        if unexpected:
            return {}, {}, _failed(
                "INVALID_ARGUMENTS",
                f"Unexpected argument(s) for {name}: {', '.join(unexpected)}.",
                {"tool": name, "unexpected_arguments": unexpected},
            )

        tool_args: dict = {}
        context_args: dict = {}
        for key, value in raw_args.items():
            if key in allowed:
                tool_args[key] = value
                continue
            # key is in TURN_CONTEXT_KEYS and not in this tool's registered schema
            if self._is_nullish(value):
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                return {}, {}, _failed(
                    "INVALID_ARGUMENTS",
                    f"Invalid {key}: must be a positive integer.",
                    {"tool": name, "argument": key},
                )
            context_args[key] = value
        return tool_args, context_args, None

    async def definitions(self) -> list[dict]:
        """The server's own tool list and schemas, without place_order, and with change_cart for the cart writes."""
        listed = await self.session.list_tools()
        self._record_tool_schemas(listed.tools)
        tools = [{"name": t.name, "description": t.description or "", "schema": _without_key(t.inputSchema)}
                 for t in listed.tools if t.name not in CODE_ONLY | PRIMITIVES]
        # A model that calls a primitive anyway is staged through the same transaction, so it gains nothing by it.
        self.names = {t["name"] for t in tools} | PRIMITIVES | {"change_cart"}
        return [*tools, CHANGE_CART]

    async def peek_cart(self) -> dict:
        """The cart as this turn has it (staged changes included); not one of the model's tool calls."""
        if self._staged_view is not None:
            return self._staged_view
        return (await self.session.call_tool("view_cart", {})).structuredContent["cart"]

    async def _send(self, name: str, args: dict) -> dict:
        """One MCP call. A write carries a key saved beforehand; if its reply is lost it is asked again under the same key,
        and if that fails too the ledger settles whether it happened."""
        if not self.user_id or not writes(name, args):
            return await self._request(name, args)
        key, self.next_key = self.next_key, None
        if key:
            pass
        elif name == "place_order":  # one confirmation is one order, however often the yes is delivered
            key = "place:" + ":".join(args[k] for k in ("confirmation_id", "reconfirmation_id") if args.get(k))
        else:
            key = f"genie:{uuid.uuid4().hex}"
        try:
            idempotency.reserve(self.user_id, name, key, self.conversation_id)
        except Exception:
            log.exception("could not save the key of %s; it was not sent", name)
            return _failed("NOT_APPLIED", "That could not be started, so nothing was changed. Please try again.")
        for _ in range(2):
            try:
                result = await self._request(name, {**args, "idempotency_key": key})
                if result.get("ok") or result["error"]["code"] != "INTERNAL_ERROR":
                    return result
            except Exception:
                log.exception("no reply to %s", name)
        return self.settle(name, key)

    def settle(self, name: str, key: str) -> dict:
        """What became of a write whose reply was lost, from the record committed with it."""
        try:
            stored = idempotency.settle(self.user_id, name, key)
        except Exception:
            log.exception("could not settle %s", name)
            self.state["uncertain"] = {"operation": name, "key": key}  # looked up again at the start of the next turn
            what = "order was placed" if name == "place_order" else "order was cancelled" if name == "cancel_order" else "cart was changed"
            return _failed(UNKNOWN, f"I could not confirm whether your {what}. Please check your cart and your orders before trying again.")
        if stored is None:
            return _failed("NOT_APPLIED", "That did not go through, so nothing was changed. Please try again.")
        return {"ok": "error" not in stored, "error": None, **stored}

    async def _request(self, name: str, args: dict) -> dict:
        """One MCP call, with a result of one shape whatever went wrong."""
        response = await self.session.call_tool(name, args)
        if response.structuredContent is not None:
            return response.structuredContent
        text = " ".join(getattr(c, "text", "") for c in response.content)  # argument validation fails as plain text
        if "quantity" in text:
            text = "That quantity is not possible: up to 20 of one dish."
        return _failed("INVALID_ARGUMENTS", text[:300])

    async def _try(self, ops: list[dict], commit: bool) -> dict:
        """The turn's changes through apply_cart_changes; `commit=False` checks them and writes nothing."""
        planned = coalesce(ops, self._base_held)
        if not planned:  # everything added was taken out again
            return {"ok": True, "cart": (await self._send("view_cart", {}))["cart"]}
        args = {"operations": [operation(op) for op in planned], "expected_version": self._base_version, "dry_run": not commit}
        if (limit := self.limit("max_total")) is not None:
            args["max_total"] = limit
        try:
            return await self._send(BATCH, args)
        except Exception:
            log.exception("cart change failed")
            return _failed("INTERNAL_ERROR", "I could not confirm whether the cart was changed; please check it."
                           if commit else "That change could not be checked, so it was not made.")

    async def stage(self, name: str, /, **args) -> dict:
        """One of the model's cart changes, checked now together with the earlier ones and written only by commit()."""
        await self._ensure_tool_schemas()
        raw_args = dict(args)
        args, context_args, invalid = self._normalize_args(name, raw_args)
        if invalid:
            self.record(name, raw_args, invalid)
            return invalid
        if blocked := await self._avoided(name, args):
            self.record(name, args, blocked)
            return blocked
        if nlu.is_ingredient_question(self.message):
            args.pop("require_diet", None)
        self._note_turn(name, args, context_args)
        args = self._restrict(name, args)
        self.calls += 1
        await self.emit({"type": "tool_call", "name": name, "args": args})
        if name == "replace_cart_item":
            op = {"op": "replace", "dish_id": args.get("old_dish_id"), "new_dish_id": args.get("new_dish_id")}
        else:
            op = {"op": "add" if name == "add_to_cart" else "set", "dish_id": args.get("dish_id"),
                  "quantity": args.get("quantity", 1), "replace_other_restaurant": args.get("replace_other_restaurant")}
        op |= {k: args[k] for k in ("require_diet", "exclude_allergens") if k in args}
        if self._base_version is None:
            cart = await self.peek_cart()
            self._base_version, self._base_held = cart["version"], {i["dish_id"] for i in cart["items"]}
        result = self._without_avoided(await self._try([*self.staged, op], commit=False))
        if result["ok"] and coalesce([*self.staged, op], self._base_held):
            result["cart"] = {**result["cart"], "version": self._base_version + 1}  # as it will be once saved
        await self.emit({"type": "tool_result", "name": name, "ok": result["ok"], "summary": summarise(name, result)})
        self.record(name, args, result)
        if result["ok"]:
            self.staged.append(op)
            self._staged_view = result["cart"]
            self._staged_entries.append(self.ledger[-1])
            self._ground(name, result)
            self.totals.add(result["cart"]["total"])
        return result

    def discard(self) -> None:
        """Drop every staged change. The record says they did not happen."""
        for entry in self._staged_entries:
            entry["ok"], entry["code"] = False, "ROLLED_BACK"
        self.staged, self._staged_view, self._staged_entries, self._base_version = [], None, [], None

    async def commit(self) -> dict:
        """Write the staged changes: one batch, one transaction, checked again against the cart as it now is."""
        planned = coalesce(self.staged, self._base_held)
        base_version = self._base_version
        result = await self._try(self.staged, commit=True)
        if not result["ok"]:
            self.discard()
            if planned:
                commit_args = {"operations": [operation(op) for op in planned], "expected_version": base_version, "dry_run": False}
                if (limit := self.limit("max_total")) is not None:
                    commit_args["max_total"] = limit
                self.record(BATCH, commit_args, result)
            return result
        self.staged, self._staged_view, self._staged_entries, self._base_version = [], None, [], None
        self.state["pending"] = None  # the cart changed; any earlier preview is stale
        await self.emit({"type": "cart", "cart": result["cart"]})
        return result

    def _believable(self, allergen: str) -> bool:
        """A tracked allergen is honoured for the turn unless the user is only asking about ingredients.
        Any unknown word must appear in the user's message and never be a generic symptom/stopword."""
        words = allergen.replace("_", " ")
        # "dal makes me ill" was read as a complaint, not an allergy: the model may not turn it into one
        if words == self.state.get("unrecorded_reaction") or words in nlu.ALLERGY_SYMPTOMS:
            return False
        if allergen in self.state["constraints"].get("allergens", []):
            return True
        if nlu.is_ingredient_question(self.message):
            return False
        if allergen in rules.TRACKED or allergen in ("fish", "sesame", "mustard"):
            return True
        return words not in nlu.NOT_ALLERGENS and bool(re.search(rf"(?<!\w){re.escape(words)}", self.message))

    async def _avoided(self, name: str, args: dict) -> dict | None:
        """A food the user said upsets them is neither added nor offered for confirmation."""
        foods = self.state.get("avoid_foods") or []
        if not foods:
            return None
        if name == BATCH:
            names = {"add": "add_to_cart", "set_total": "update_cart_item", "replace": "replace_cart_item"}
            for item in args["operations"]:
                if item["action"] in names and (blocked := await self._avoided(names[item["action"]], item | {
                        "quantity": item.get("total_quantity"), "old_dish_id": item.get("dish_id")})):
                    return blocked
            return None
        names = []
        if name == "add_to_cart" or (name == "update_cart_item" and args.get("quantity") != 0) or name == "replace_cart_item":
            wanted = args.get("new_dish_id") if name == "replace_cart_item" else args.get("dish_id")
            with db.read() as conn:
                row = conn.execute("SELECT id, name FROM dishes WHERE id = ?", (str(wanted),)).fetchone()
            names = [(row["id"], row["name"])] if row else []
        elif name == "preview_order":
            names = [(i["dish_id"], i["name"]) for i in (await self.peek_cart())["items"]]
        for food in foods:
            for dish_id, dish in names:
                if nlu.covers_food(food, dish) or self._contains(dish_id, food):
                    return {"ok": False, "error": {"code": "AVOIDED_FOOD", "details": {}, "message":
                            f"{dish} is left out because you said {food} upsets you. Remove it, or say \"{food} is fine\"."}}
        return None

    def _contains(self, dish_id: str, food: str) -> bool:
        allergen = nlu.allergen_of(food)
        if not allergen:
            return False
        with db.read() as conn:
            return bool(conn.execute("SELECT 1 FROM dish_allergens WHERE dish_id = ? AND allergen = ?", (dish_id, allergen)).fetchone())

    def _without_avoided(self, value):
        """Searches and suggestions do not offer it either."""
        foods = self.state.get("avoid_foods") or []
        if not foods:
            return value
        if isinstance(value, list):
            return [self._without_avoided(v) for v in value
                    if not (isinstance(v, dict) and str(v.get("dish_id") or v.get("id") or "").startswith("D")
                            and any(nlu.covers_food(f, str(v.get("name", ""))) or self._contains(str(v.get("dish_id") or v.get("id")), f)
                                    for f in foods))]
        if isinstance(value, dict):
            return {k: (v if k in ("cart", "preview", "order", "orders") else self._without_avoided(v)) for k, v in value.items()}
        return value

    def _note_turn(self, name: str, args: dict, context_args: dict | None = None) -> None:
        """Keep what the planner passed for the rest of this turn, so a later call cannot forget it."""
        ctx = context_args or {}
        if name not in RESTRICTED and not ctx:
            return
        if name in RESTRICTED:
            if "exclude_allergens" in args:
                args["exclude_allergens"] = [a for a in rules.normalize_allergens(args["exclude_allergens"]) if self._believable(a)]
                self.turn["allergens"] = sorted(set(self.turn.get("allergens", [])) | set(args["exclude_allergens"]))
            # Only latch model-supplied require_diet from search/suggestion calls; per-dish add_to_cart calls must not
            # leak a dish's diet (e.g. Bhel Puri = veg) onto another dish in the same turn (e.g. Chicken Kathi Roll).
            if name in SEARCHING and args.get("require_diet") in rules.DIETS:
                self.turn["diet"] = rules.stricter_diet(self.turn.get("diet", "nonveg"), args["require_diet"])
        # A model often passes the account's default budget as max_total. That budget has its own, softer rule (ask,
        # then allow), so preview_order does not receive it as a hard limit.
        raw_total = args.get("max_total") if "max_total" in args else ctx.get("max_total")
        default = (raw_total is not None and raw_total == self.state.get("default_budget")
                   and "max_total" not in self.state["constraints"])
        if default and name == "preview_order" and "max_total" in args:
            del args["max_total"]
        for key, argument in (("max_total", "max_total"), ("max_eta", "max_eta_minutes")):
            from_ctx = argument in ctx
            # Keep a search/suggestion per-portion max_total filter scoped to that call unless user-stated
            # in state["constraints"]. Turn-context metadata (e.g. get_menu/view_cart max_total) is captured
            # so it is never silently discarded.
            if (
                key == "max_total"
                and not from_ctx
                and name in ("search_restaurants", "get_suggestions")
                and "max_total" not in self.state["constraints"]
            ):
                continue
            value = ctx.get(argument) if from_ctx else args.get(argument)
            if default and key == "max_total":
                value = None
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                self.turn[key] = min(value, self.turn.get(key, value))

    async def reshow_preview(self) -> bool:
        """Emit the waiting preview again, without a new confirmation, if the cart is still the one it priced."""
        pending = self.state.get("pending") or {}
        preview = pending.get("preview")
        if not preview or time.time() >= pending.get("expires_at", 0):
            return False
        cart = await self.peek_cart()
        if cart["version"] != pending["cart_version"] or cart["total"] != pending["total"] or any(not i["safe_for_you"] for i in cart["items"]):
            return False
        preview = {**preview, "expires_in_seconds": int(pending["expires_at"] - time.time())}
        self._collect_amounts(preview)
        self.totals.add(cart["total"])
        await self.emit({"type": "cart", "cart": preview["cart"]})
        await self.emit({"type": "preview", "preview": preview})
        self.preview = preview
        return True

    async def apply(self, operations: list[dict], **extra) -> dict:
        """Code's own compound change (a swap, "my usual", several named lines): one batch against the cart as it is
        now."""
        cart = await self.peek_cart()
        if (limit := self.limit("max_total")) is not None:
            extra.setdefault("max_total", limit)
        return await self.call(BATCH, operations=operations, expected_version=cart["version"], **extra)

    def limit(self, key: str) -> int | None:
        values = [v for v in (self.state["constraints"].get(key), self.turn.get(key)) if v is not None]
        return min(values) if values else None

    def _restrict(self, name: str, args: dict) -> dict:
        # some models write the word "None" or "null" for an argument they mean to leave out
        args = {k: v for k, v in args.items() if v not in (None, "", []) and not (isinstance(v, str) and v.strip().lower() in ("none", "null"))}
        constraints = self.state["constraints"]
        if name in RESTRICTED:
            allergens = set(constraints.get("allergens", [])) | set(self.turn.get("allergens", []))
            if allergens:
                args["exclude_allergens"] = sorted(allergens)
            diets = [d for d in (constraints.get("diet"), self.turn.get("diet")) if d]
            if diets:
                args["require_diet"] = rules.stricter_diet(diets[0], diets[-1])
        if name == "get_suggestions" and self.limit("max_total") is not None:
            args["max_total"] = self.limit("max_total")
        if name == "preview_order" and self.limit("max_total") is not None:
            args["max_total"] = self.limit("max_total")
            args.pop("accept_over_budget", None)
            # A limit the user stated above their default budget is their okay to see the preview (ordering still
            # asks twice). Without this, such a preview can never be made: the flag is dropped just above.
            stated, default = constraints.get("max_total"), self.state.get("default_budget")
            if stated and default and stated > default:
                args["accept_over_budget"] = True
        return args

    def _remember(self, result: dict) -> None:
        """Dishes offered in this chat, so "the second one" can be resolved on a later turn."""
        offered = [(r["name"], d) for r in result.get("restaurants", []) for d in r["matching_dishes"][:2]]
        offered += [(result["restaurant"]["name"], d) for d in result.get("dishes", [])[:12]] if result.get("restaurant") else []
        offered += [(d["restaurant_name"], d) for d in result.get("suggestions", [])]
        seen = [{"dish_id": d["id"], "name": d["name"], "restaurant": where, "price": d["price"]} for where, d in offered[:16]]
        if seen:
            keep = [x for x in self.state.get("seen", []) if x["dish_id"] not in {y["dish_id"] for y in seen}]
            self.state["seen"] = (keep + seen)[-24:]

    def _ground(self, name: str, result: dict) -> None:
        """Dishes a tool result has verified in this chat, with what is needed to re-check their safety."""
        entries = []
        for restaurant in result.get("restaurants", []):
            entries += [(restaurant["name"], d) for d in restaurant["matching_dishes"]]
        if name == "get_menu":
            entries += [(result["restaurant"]["name"], d) for d in result["dishes"] if d["safe_for_you"]]
        entries += [(d["restaurant_name"], d) for d in result.get("suggestions", [])]
        cart = result.get("cart") or (result.get("preview") or {}).get("cart")
        if cart and cart["items"]:
            entries += [(cart["restaurant"]["name"], {**d, "id": d["dish_id"], "price": d["unit_price"]}) for d in cart["items"]]
        known = {(g["restaurant"], g["name"]): g for g in self.state.get("grounded", [])}
        for restaurant, d in entries:
            known[(restaurant, d["name"])] = {"restaurant": restaurant, "name": d["name"], "price": d["price"], "allergens": d["allergens"],
                                               "total": d.get("total_for_one") or known.get((restaurant, d["name"]), {}).get("total"),
                                               "veg_type": d["veg_type"], "jain": d["jain_friendly"]}
        self.state["grounded"] = list(known.values())[-300:]
        self._collect_amounts(result)

    def _collect_amounts(self, value) -> None:
        if isinstance(value, dict):
            for item in value.values():
                self._collect_amounts(item)
        elif isinstance(value, list):
            for item in value:
                self._collect_amounts(item)
        elif isinstance(value, int) and not isinstance(value, bool):
            self.amounts.add(value)

    def record(self, name: str, args: dict, result: dict) -> None:
        self.ledger.append({"seq": len(self.ledger) + 1, "name": name, "args": args, "ok": bool(result.get("ok")),
                            "code": None if result.get("ok") else result["error"]["code"]})

    async def call(self, name: str, /, **args) -> dict:
        if name == "place_order" and not args.pop("_confirmed_by_user", False):
            return {"ok": False, "error": {"code": "CONFIRMATION_REQUIRED", "message": "Only the user's explicit yes can place an order.", "details": {}}}
        await self._ensure_tool_schemas()
        raw_args = dict(args)
        args, context_args, invalid = self._normalize_args(name, raw_args)
        if invalid:
            self.record(name, raw_args, invalid)
            return invalid
        if name == "view_cart" and self._staged_view is not None:
            self._note_turn(name, args, context_args)
            result = {"ok": True, "cart": self._staged_view, "note": "Includes the changes of this turn; they are saved when you finish."}
            self.record(name, {}, result)
            return result
        if blocked := await self._avoided(name, args):
            self.record(name, args, blocked)
            return blocked
        if name not in SEARCHING and nlu.is_ingredient_question(self.message):
            args.pop("require_diet", None)  # "is it jain?" asks about a dish; it does not restrict the order
        self._note_turn(name, args, context_args)
        args = self._restrict(name, args)
        self.calls += 1
        await self.emit({"type": "tool_call", "name": name, "args": args})
        try:
            sent = await self._send(name, args)
        except Exception:
            self.record(name, args, _failed("INTERNAL_ERROR", "No response was received."))
            raise
        result = self._without_avoided(sent)
        await self.emit({"type": "tool_result", "name": name, "ok": bool(result.get("ok")), "summary": summarise(name, result)})
        self.record(name, args, result)
        if result.get("ok"):
            self._ground(name, result)
            orders = [result["order"]] if result.get("order") else result.get("orders", [])
            self.cancelled_seen |= {o["id"] for o in orders if o["status"] == "CANCELLED"}
            self.live_seen |= {o["id"] for o in orders if o["status"] not in ("CANCELLED", "DELIVERED")}
            # Only these two calls change an order. Tracking and history are never evidence of either.
            if name == "place_order":
                self.events.append({"type": "order_placed", "order_id": result["order"]["id"]})
            elif name == "cancel_order":
                self.events.append({"type": "order_cancelled", "order_id": result["order"]["id"]})
            if name in SEARCHING:
                self._remember(result)
            cart = result.get("cart") or (result.get("preview") or {}).get("cart")
            if cart and cart.get("total"):
                self.totals.add(cart["total"])
            if name in CART_TOOLS:
                if name != "view_cart":
                    self.state["pending"] = None  # the cart changed; any earlier preview is stale
                await self.emit({"type": "cart", "cart": result["cart"]})
            elif name == "preview_order":
                preview = result["preview"]
                self.state["pending"] = {
                    "confirmation_id": preview["confirmation_id"],
                    "total": preview["cart"]["total"],
                    "cart_version": preview["cart"]["version"],
                    "restaurant_id": preview["cart"]["restaurant"]["id"],
                    "restaurant_name": preview["cart"]["restaurant"]["name"],
                    "items": [(i["name"], i["quantity"]) for i in preview["cart"]["items"]],
                    "expires_at": time.time() + preview["expires_in_seconds"],
                    "preview": preview,  # printed again from here when the user asks for the bill
                }
                await self.emit({"type": "cart", "cart": preview["cart"]})
                await self.emit({"type": "preview", "preview": preview})
                self.preview = preview
                limit, eta = self.limit("max_eta"), preview["cart"]["eta_minutes"]
                if limit and eta > limit:  # not a safety rule, but the user must know before saying yes
                    await self.emit({"type": "notice", "message": f"Heads up: this would take about {eta} minutes, more than the {limit} you asked for."})
            elif result.get("order"):
                self.state["last_order_id"] = result["order"]["id"]
                await self.emit({"type": "order", "order": result["order"]})
        return result


@asynccontextmanager
async def connect(user_id: str, state: dict, emit, message: str = "", conversation_id: str | None = None):
    headers = {"Authorization": f"Bearer {issue_token(user_id)}"}
    # No connection reuse: the server drops an idle one while the model is thinking, and the next call would fail.
    async with httpx.AsyncClient(headers=headers, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)) as http:
        async with streamable_http_client(settings.internal_mcp_url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = Tools(session, state, emit, message)
                tools.user_id, tools.conversation_id = user_id, conversation_id
                yield tools
