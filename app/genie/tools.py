"""Genie's only door to Twiggy: the real MCP endpoint, over Streamable HTTP, with the user's token.

Planners (rules or LLM) use this wrapper. Restrictions stated in chat are added to every relevant
call here, in code, and `place_order` is not available to planners at all."""
from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .. import rules
from ..config import settings
from ..services.users import issue_token

SEARCHING = {"search_restaurants", "get_menu"}
RESTRICTED = SEARCHING | {"add_to_cart", "update_cart_item", "preview_order"}
CART_TOOLS = {"add_to_cart", "update_cart_item", "view_cart"}


def summarise(name: str, result: dict) -> str:
    if not result.get("ok"):
        return f"{result['error']['code']}: {result['error']['message']}"
    if name == "search_restaurants":
        return f"{len(result['restaurants'])} restaurants"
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
    def __init__(self, session: ClientSession, state: dict, emit):
        self.session, self.state, self.emit = session, state, emit
        self.calls = 0
        self.names: set[str] = set()
        self.preview: dict | None = None  # the preview issued during this turn

    async def definitions(self) -> list[dict]:
        """The server's own tool list and schemas, without place_order."""
        listed = await self.session.list_tools()
        tools = [{"name": t.name, "description": t.description or "", "schema": t.inputSchema}
                 for t in listed.tools if t.name != "place_order"]
        self.names = {t["name"] for t in tools}
        return tools

    async def peek_cart(self) -> dict:
        """Read the cart for the model's context; not one of the model's tool calls."""
        return (await self.session.call_tool("view_cart", {})).structuredContent["cart"]

    def _absorb(self, name: str, args: dict) -> None:
        """Restrictions the planner itself read from the user's words. They can only tighten."""
        constraints = self.state["constraints"]
        if name not in RESTRICTED:
            return
        extra = set(rules.normalize_allergens(args.get("exclude_allergens")))
        if extra:
            constraints["allergens"] = sorted(set(constraints.get("allergens", [])) | extra)
        if args.get("require_diet") in rules.DIETS:
            constraints["diet"] = rules.stricter_diet(constraints.get("diet", "nonveg"), args["require_diet"])
        # A model often passes the account's default budget as max_total. That budget has its own, softer rule (ask,
        # then allow), so it is not remembered as a hard limit, and preview_order does not receive it.
        default = (args.get("max_total") is not None and args["max_total"] == self.state.get("default_budget")
                   and "max_total" not in constraints)
        if default and name == "preview_order":
            del args["max_total"]
        for key, argument in (("max_total", "max_total"), ("max_eta", "max_eta_minutes")):
            value = None if default and key == "max_total" else args.get(argument)
            if isinstance(value, int) and value > 0:
                constraints[key] = min(value, constraints.get(key, value))

    def _restrict(self, name: str, args: dict) -> dict:
        # some models write the word "None" or "null" for an argument they mean to leave out
        args = {k: v for k, v in args.items() if v not in (None, "", []) and not (isinstance(v, str) and v.strip().lower() in ("none", "null"))}
        constraints = self.state["constraints"]
        if name in RESTRICTED:
            if constraints.get("allergens"):
                args["exclude_allergens"] = sorted(set(constraints["allergens"]) | set(args.get("exclude_allergens", [])))
            if constraints.get("diet"):
                args["require_diet"] = constraints["diet"]
        if name == "preview_order" and constraints.get("max_total") is not None:
            args["max_total"] = constraints["max_total"]
            args.pop("accept_over_budget", None)
        return args

    def _remember(self, result: dict) -> None:
        """Dishes offered in this chat, so "the second one" can be resolved on a later turn."""
        offered = [(r["name"], d) for r in result.get("restaurants", []) for d in r["matching_dishes"][:2]]
        offered += [(result["restaurant"]["name"], d) for d in result.get("dishes", [])[:12]] if result.get("restaurant") else []
        seen = [{"dish_id": d["id"], "name": d["name"], "restaurant": where, "price": d["price"]} for where, d in offered[:16]]
        if seen:
            keep = [x for x in self.state.get("seen", []) if x["dish_id"] not in {y["dish_id"] for y in seen}]
            self.state["seen"] = (keep + seen)[-24:]

    async def call(self, name: str, /, **args) -> dict:
        if name == "place_order" and not args.pop("_confirmed_by_user", False):
            return {"ok": False, "error": {"code": "CONFIRMATION_REQUIRED", "message": "Only the user's explicit yes can place an order.", "details": {}}}
        if "exclude_allergens" in args:
            args["exclude_allergens"] = rules.normalize_allergens(args["exclude_allergens"])
        self._absorb(name, args)
        args = self._restrict(name, args)
        self.calls += 1
        await self.emit({"type": "tool_call", "name": name, "args": args})
        response = await self.session.call_tool(name, args)
        result = response.structuredContent
        if result is None:  # argument validation failures come back as plain text
            text = " ".join(getattr(c, "text", "") for c in response.content)
            result = {"ok": False, "error": {"code": "INVALID_ARGUMENTS", "message": text[:300], "details": {}}}
        await self.emit({"type": "tool_result", "name": name, "ok": bool(result.get("ok")), "summary": summarise(name, result)})
        if result.get("ok"):
            if name in SEARCHING:
                self._remember(result)
            if name in CART_TOOLS:
                if name != "view_cart":
                    self.state["pending"] = None  # the cart changed; any earlier preview is stale
                await self.emit({"type": "cart", "cart": result["cart"]})
            elif name == "preview_order":
                preview = result["preview"]
                self.state["pending"] = {"confirmation_id": preview["confirmation_id"], "total": preview["cart"]["total"]}
                await self.emit({"type": "cart", "cart": preview["cart"]})
                await self.emit({"type": "preview", "preview": preview})
                self.preview = preview
                limit, eta = self.state["constraints"].get("max_eta"), preview["cart"]["eta_minutes"]
                if limit and eta > limit:  # not a safety rule, but the user must know before saying yes
                    await self.emit({"type": "notice", "message": f"Heads up: this would take about {eta} minutes, more than the {limit} you asked for."})
            elif result.get("order"):
                self.state["last_order_id"] = result["order"]["id"]
                await self.emit({"type": "order", "order": result["order"]})
        return result


@asynccontextmanager
async def connect(user_id: str, state: dict, emit):
    headers = {"Authorization": f"Bearer {issue_token(user_id)}"}
    # No connection reuse: the server drops an idle one while the model is thinking, and the next call would fail.
    async with httpx.AsyncClient(headers=headers, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)) as http:
        async with streamable_http_client(settings.internal_mcp_url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield Tools(session, state, emit)
