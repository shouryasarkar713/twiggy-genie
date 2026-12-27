"""One chat turn through the state machine (GENIE_FSM_ENABLED=1; off by default).

    message -> validated IntentFrame -> event -> transition -> claim saved -> one MCP write -> its result -> state saved

The model only fills in the IntentFrame. Whether the words allow a change is decided by the rules the live path uses, and
the write goes through the same registered MCP tool and the same backend checks. The claim is saved with a version check
before anything is sent, so of two workers one sends and the other does nothing. The write carries a key derived from the
claim, so after a crash the ledger says whether it was applied; it is never sent again on a guess.

This path changes carts, orders and limits. It does not hold a free conversation about food, so it is not the default."""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass, field

from .. import db, rules
from ..errors import TwiggyError
from ..services import ai_connections, idempotency
from . import agent, cart_adapter, fsm, fsm_store, nlu, replies, shadow
from . import tools as mcp_tools
from .intent_frame import CartOperation, IntentFrame

log = logging.getLogger("twiggy.genie.orchestrator")

WRITES = ("apply_cart_changes", "place_order", "cancel_order")
_SHOWING = ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")


@dataclass
class Turn:
    reply: str
    event: str | None = None
    accepted: bool = False
    code: str | None = None  # why nothing was done, or how the write ended
    results: list[dict] = field(default_factory=list)
    notice: str | None = None  # what became of an earlier write
    awaiting: bool = False


def frame_from_words(message: str, state: fsm.ConversationState, items: list) -> IntentFrame | None:
    """Plain orders the code can read by itself need no model."""
    own = nlu.own_words(message)
    if not own.strip():
        return None
    said = dict(confidence=1.0)
    if state.phase in _SHOWING and nlu.confirms_order(message, items):
        return IntentFrame(intent="confirm_order", **said)
    if state.phase in _SHOWING and nlu.is_postponement(message):
        return IntentFrame(intent="postpone_order", **said)
    if state.phase in _SHOWING and nlu.is_no(message):
        return IntentFrame(intent="decline_order", **said)
    if nlu.wants_cancel(own):
        return IntentFrame(intent="cancel_order", **said)
    if fsm.instructs_clear(message, own):
        return IntentFrame(intent="cart_edit", cart_operations=[CartOperation(action="clear")], **said)
    if own.strip().lower().rstrip("?.! ") in ("checkout", "show my order", "show the order", "preview my order", "bill please"):
        return IntentFrame(intent="preview_order", **said)
    return None


def _result_event(effect: fsm.PendingEffect, result: dict) -> fsm.Event:
    """The event an authoritative result stands for."""
    event_id = f"{effect.event_id}:result:{uuid.uuid4().hex[:8]}"
    if result.get("ok") is True:
        if effect.effect_type == "place_order":
            return fsm.make_event(event_id, "ORDER_PLACED", order_id=result["order"]["id"])
        return fsm.make_event(event_id, "ORDER_CANCELLED" if effect.effect_type == "cancel_order" else "CART_EDIT_COMPLETED")
    error = result.get("error") if isinstance(result.get("error"), dict) else {}
    code = str(error.get("code") or "MISSING_OK_FIELD")
    if code == "RECONFIRMATION_REQUIRED":
        return fsm.make_event(event_id, "RECONFIRMATION_REQUIRED", reconfirmation_id=error["details"]["reconfirmation_id"])
    return fsm.make_event(event_id, "SIDE_EFFECT_FAILED", error_code=code, unknown_outcome=code in fsm_store._UNKNOWN_ERROR_CODES)


def _save_result(user_id: str, conversation_id: str, event_id: str, event: fsm.Event, has_items: bool, worker: str) -> fsm.ConversationState:
    """Record a write's result on whatever the state is by now. Somebody else's message may have been saved meanwhile."""
    for _ in range(5):
        state, version = fsm_store.load_fsm_state(user_id, conversation_id, auto_recover=False)
        if state.pending_effect is None or state.pending_effect.event_id != event_id or not state.pending_effect.is_nonterminal:
            return state  # already settled, by whoever took the claim over
        moved = fsm.transition(state, event, fsm.TransitionContext(now=time.time(), has_cart_items=has_items))
        if not moved.accepted:
            raise RuntimeError(f"{event.kind} was not accepted: {moved.rejection_code}")
        try:
            fsm_store.save_fsm_state(user_id, conversation_id, moved.state, expected_version=version, owner=worker)
            return moved.state
        except fsm_store.OptimisticConcurrencyError:
            continue
    raise fsm_store.OptimisticConcurrencyError(conversation_id, version)


def _what_became_of_it(user: dict, conversation_id: str, effect: fsm.PendingEffect) -> dict | None:
    """The result of a write whose worker died, from the records. None: they cannot tell."""
    row = fsm_store.get_effect_record(conversation_id, effect.event_id)
    not_applied = {"ok": False, "error": {"code": "NOT_APPLIED", "message": "It did not go through, so nothing was changed.", "details": {}}}
    if row and time.time() - row["created_at"] < idempotency.settings.idempotency_retention_hours * 3600:
        stored = idempotency.settle(user["id"], effect.effect_type, row["idempotency_key"])  # and a late copy is refused from here on
        return not_applied if stored is None else {"ok": "error" not in stored, "error": None, **stored}
    # the retry record has been pruned: only what the shop's own tables prove
    if effect.effect_type == "place_order":
        found = fsm_store.reconcile_place_order(user, effect.confirmation_id)
        if found["order_id"]:
            return {"ok": True, "order": {"id": found["order_id"], "status": found["order_status"]}}
        return not_applied if found["status"] in ("failed", "not_committed") else None
    if effect.effect_type == "cancel_order":
        with db.read() as conn:
            order = conn.execute("SELECT id, status FROM orders WHERE id = ? AND user_id = ?",
                                 (effect.args_dict().get("order_id"), user["id"])).fetchone()
        return {"ok": True, "order": dict(order)} if order and order["status"] == "CANCELLED" else not_applied
    found = fsm_store.reconcile_cart_effect(user, effect.expected_cart_version)
    return not_applied if found["status"] == "unchanged" else None


def recover(user: dict, conversation_id: str, state: fsm.ConversationState, worker: str) -> tuple[fsm.ConversationState, str]:
    """Settle an effect this worker has taken over. Finds out; never sends."""
    effect = state.pending_effect
    result = _what_became_of_it(user, conversation_id, effect)
    if result is None:  # it stays "unknown" in the ledger, and the chat may go on
        for _ in range(5):
            state, version = fsm_store.load_fsm_state(user["id"], conversation_id)
            if state.pending_effect is None or state.pending_effect.event_id != effect.event_id:
                break
            try:
                version = fsm_store.save_fsm_state(user["id"], conversation_id, state, expected_version=version, owner=worker)
                moved = fsm.transition(state, fsm.make_event(f"{effect.event_id}:released", "RECOVER", reconciled=True),
                                       fsm.TransitionContext(now=time.time()))
                state = moved.state
                fsm_store.save_fsm_state(user["id"], conversation_id, state, expected_version=version, owner=worker)
                break
            except fsm_store.OptimisticConcurrencyError:
                continue
        return state, ("About your earlier message: I could not find out whether that change was made. Please check your cart and "
                       "your orders before asking for it again.")
    state = _save_result(user["id"], conversation_id, effect.event_id, _result_event(effect, result), True, worker)
    if result["ok"]:
        done = {"place_order": lambda: f"your order {result['order']['id']} did go through.",
                "cancel_order": lambda: f"your order {result['order']['id']} was cancelled."}
        return state, "About your earlier message: " + done.get(effect.effect_type, lambda: "the cart change was saved.")()
    if result["error"]["code"] == "RECONFIRMATION_REQUIRED":
        return state, "About your earlier message: that order is not placed yet; it needs a second yes."
    return state, "About your earlier message: it did not go through, and nothing was changed by it."


async def _dishes(tools, state: dict, machine: fsm.ConversationState, cart: dict) -> list[dict]:
    """What a dish name may stand for: the menu in hand, and what this chat has been shown."""
    where = (cart.get("restaurant") or {}).get("id") if cart["items"] else machine.active_restaurant_id
    pool = []
    if where:
        menu = await tools.call("get_menu", restaurant_id=where)
        pool = [{"dish_id": d["id"], "name": d["name"]} for d in menu["dishes"]] if menu.get("ok") else []
    have = {d["dish_id"] for d in pool}
    return pool + [{"dish_id": d["dish_id"], "name": d["name"]} for d in state.get("seen", []) if d["dish_id"] not in have]


async def _look_for(tools, names: list[str], message: str) -> tuple[list[dict], str | None]:
    """Dishes to put into an empty cart, by name: those of the one restaurant that has them all, or a question."""
    places: dict[str, list[dict]] = {}
    for name in dict.fromkeys(names):
        found = await tools.call("search_restaurants", dish_query=name, limit=20)
        for r in found.get("restaurants") or []:
            places.setdefault(r["name"], []).append((name, r["matching_dishes"]))
    whole = {place: [d for _, dishes in hits for d in dishes] for place, hits in places.items() if len(hits) == len(set(names))}
    said = nlu.normalise(message)
    named = [place for place in whole if nlu.normalise(place) in said]
    if len(named) == 1 or len(whole) == 1:
        place = named[0] if len(named) == 1 else next(iter(whole))
        return [{"dish_id": d["id"], "name": d["name"]} for d in whole[place]], None
    if not whole:
        return [], None
    rows = "\n".join(f"• {place}: " + ", ".join(f"{d['name']} (₹{d['price']})" for d in dishes[:3]) for place, dishes in list(whole.items())[:5])
    return [], f"More than one restaurant has that:\n{rows}\nWhich one? Please repeat the request with the restaurant's name."


async def _as_operations(tools, state: dict, machine: fsm.ConversationState, cart: dict, event: fsm.Event,
                         message: str) -> tuple[fsm.Event, str | None]:
    """The requested edit as one apply_cart_changes call, or why it cannot be made. Settled before anything is claimed."""
    operations = event.get("operations")
    translate = lambda dishes: cart_adapter.translate_cart_operations(operations, cart_view=cart, menu_dishes=dishes)  # noqa: E731
    done = translate(await _dishes(tools, state, machine, cart))
    wanted = [dict(op) for op in operations]
    if done.error_code in ("ITEM_NOT_FOUND", "AMBIGUOUS_ITEM") and not cart["items"] and all(op["action"] == "add" and op.get("item_name") for op in wanted):
        dishes, question = await _look_for(tools, [op["item_name"] for op in wanted], message)
        if question:
            kind = "CONFIRMATION_INVALIDATED" if machine.phase in _SHOWING else "CLARIFICATION_NEEDED"
            return fsm.make_event(event.event_id, kind, reason="which_restaurant"), question
        if dishes:
            done = translate(dishes)
    if done.ok:
        return fsm.make_event(event.event_id, "CART_EDIT_REQUESTED", operations=done.arguments["operations"],
                              expected_version=done.arguments["expected_version"]), None
    kind = "CONFIRMATION_INVALIDATED" if machine.phase in _SHOWING else "CLARIFICATION_NEEDED"
    return fsm.make_event(event.event_id, kind, reason=done.error_code), done.error_message


async def _search(tools, args: dict, parsed: nlu.Parsed) -> dict:
    """The model's words name a dish or a place; the menu says which. Taste comes from the user's own words."""
    taste = {"min_spice_level": parsed.min_spice, "max_spice_level": parsed.max_spice}
    args |= {k: v for k, v in taste.items() if v is not None}
    words = args.pop("query", "")
    result = {}
    for how in (({"dish_query": words}, {"query": words}) if words else ({},)):
        result = await tools.call("search_restaurants", **args, **how)
        if not result.get("ok") or result["restaurants"]:
            return result
    if words and any(v for v in taste.values()):  # "something spicy" is a taste, not a name
        result = await tools.call("search_restaurants", **args)
    return result


def _absorb(state: dict, message: str) -> None:
    """Restrictions are heard before anything else, from the user's own words, as on the live path."""
    parsed = nlu.parse(message)
    agent.absorb_constraints(state, parsed, message)
    foods = [f for f in state.get("avoid_foods", []) if not nlu.food_cleared(parsed.text, f)]
    state["avoid_foods"] = list(dict.fromkeys([*foods, *(f for f in parsed.adverse if not nlu.food_cleared(parsed.text, f))]))


def _limits(state: dict, machine: fsm.ConversationState) -> None:
    """The state machine holds the money limits; the tools read them here."""
    for where, key, value in ((state["constraints"], "max_total", machine.active_max_total), (state, "ceiling", machine.standing_max_total)):
        if value is None:
            where.pop(key, None)
        else:
            where[key] = value


_SAID = {
    "unresolved_allergy": "I could not tell which food you are allergic to, so I have not changed or ordered anything. Please name it, "
                          "or say \"no allergy\".",
    "missing_quantity": "How many would you like?",
    "missing_order_id": "Which order do you mean? I have no order from this chat.",
    "empty_cart": "Your cart is empty.",
}


def _reply_for(effect: fsm.Effect, state: dict, machine: fsm.ConversationState, cart: dict) -> str:
    kind, reason = effect.reply_kind, effect.reason
    unchanged = replies.cart_summary({"ok": True, "cart": cart}).text
    if kind == "clarification_request":
        return _SAID.get(reason) or ("I have not changed anything, because I was not sure that is what you asked for. "
                                     f"Please say it plainly, such as \"remove the naan\".\n{unchanged}")
    if kind == "confirmation_request":
        return replies.confirmation_request({"total": machine.pending_total, "reconfirmation_id": machine.pending_reconfirmation_id}).text
    if kind == "constraint_noted":
        limit = f" Your limit is ₹{machine.active_max_total}." if machine.active_max_total is not None else ""
        avoid = state["constraints"].get("allergens") or []
        foods = f" Avoiding {', '.join(a.replace('_', ' ') for a in avoid)}." if avoid else ""
        blocked = " " + _SAID["unresolved_allergy"] if machine.has_unresolved_allergy else ""
        return f"Noted.{limit}{foods} Nothing was added, removed or ordered by this message.{blocked}"
    return {
        "order_declined": "Okay, I will not place it. Your cart is still there.",
        "order_postponed": "Okay, I will not order yet. Your order preview is still waiting.",
        "confirmation_invalidated": "The earlier order preview is withdrawn and nothing is ordered." + (
            " I have not made the change you asked for. Please ask for it by itself, with the dish and the number."
            if reason == "change_requested" else "") + f"\n{unchanged}",
        "confirmation_expired": "That order preview has expired, so nothing is ordered. Ask me to show the order again.",
        "cart_changed": "Your cart changed after that preview, so nothing is ordered. Ask me to show the order again.",
        "confirmation_reused": "That confirmation was already used. Please check your orders; I did not place another.",
        "preview_invalidated_constraint": "Your new limit or restriction withdrew the earlier preview. Nothing is ordered.",
        "no_pending_preview": "There is no order preview waiting, so nothing is ordered. Ask me to show the order first.",
        "unknown_outcome": replies.unknown_outcome("order").text,
        "answer_question": "I can search, change your cart, order, track and cancel here. I have changed nothing.",
    }.get(kind, "")


def _listing(name: str, result: dict) -> str | None:
    if not result.get("ok"):
        return None
    if name == "search_restaurants":
        rows = [f"• {r['name']}: " + ", ".join(f"{d['name']} (₹{d['price']})" for d in r["matching_dishes"][:3]) for r in result["restaurants"][:5]]
        return "\n".join(rows) or "I found nothing that fits."
    if name == "get_menu":
        rows = [f"• {d['name']} (₹{d['price']})" for d in result["dishes"] if d["safe_for_you"]][:15]
        return f"{result['restaurant']['name']}:\n" + "\n".join(rows) if rows else "Nothing on that menu fits."
    if name == "get_suggestions":
        return "\n".join(f"• {d['name']} from {d['restaurant_name']} (₹{d['price']})" for d in result["suggestions"][:5]) or "I found nothing that fits."
    if name == "get_order_history":
        return "\n".join(f"• {o['id']} from {o['restaurant_name']}: {o['status']}, ₹{o['total']}" for o in result["orders"]) or "You have no orders yet."
    return None


async def handle(tools, user: dict, conversation_id: str, event_id: str, message: str, frame: IntentFrame, version: int,
                 state: dict | None = None) -> Turn:
    """Carry out one interpreted message. `event_id` names the message: delivered twice, it acts once."""
    state = tools.state if state is None else state
    worker, notice = uuid.uuid4().hex, None
    machine = fsm_store.deserialize_state(state.get("fsm"))
    awaiting = lambda m: m.phase in _SHOWING and bool(m.pending_confirmation_id)  # noqa: E731

    if machine.pending_effect and machine.pending_effect.is_nonterminal:
        if not fsm_store.take_over(user["id"], conversation_id, machine.pending_effect.event_id, worker):
            return Turn("I am still carrying out your last message. Nothing was done by this one; please try again in a moment.",
                        code="EFFECT_IN_FLIGHT")
        machine, notice = recover(user, conversation_id, machine, worker)
        latest, version = agent.load_state_with_version(user["id"], conversation_id)
        state["fsm"] = latest.get("fsm")

    seen = fsm_store.get_effect_record(conversation_id, event_id)
    if event_id in machine.processed_event_ids or (seen and seen["user_id"] == user["id"]):
        ended = f" It ended as: {seen['status']}." if seen else ""
        return Turn(f"I already handled that message, so I did nothing now.{ended}", code="DUPLICATE_EVENT", notice=notice, awaiting=awaiting(machine))

    _absorb(state, message)
    cart = await tools.peek_cart()
    items = [tuple(i) for i in state.get("preview_items") or []]
    event, flags = fsm.event_from_intent_frame(
        frame, event_id=event_id, raw_message=message, current_phase=machine.phase, pending_items=items,
        pending_confirmation_id=machine.pending_confirmation_id, shown_confirmation_id=state.get("shown_preview"),
        asked_elsewhere=bool(state.get("asked_elsewhere")))
    problem = None
    if event.kind == "CART_EDIT_REQUESTED" and not machine.has_unresolved_allergy:
        event, problem = await _as_operations(tools, state, machine, cart, event, message)
    context = fsm.TransitionContext(now=time.time(), has_cart_items=bool(cart["items"]), cart_version=cart["version"], **flags)
    moved = fsm.transition(machine, event, context)
    now = moved.state
    _limits(state, now)
    if not now.pending_confirmation_id:
        state["shown_preview"], state["preview_items"] = None, None

    async def finish(reply: str, **kw) -> Turn:
        return Turn(reply, event=event.kind, accepted=moved.accepted, notice=notice, awaiting=awaiting(now), **kw)

    kept = {k: v for k, v in state.items() if k != "fsm"} | {"pending": None}
    try:  # the claim: from here on this worker, and no other, carries the effect out
        version = fsm_store.save_fsm_state(user["id"], conversation_id, now, expected_version=version, owner=worker, keep=kept)
    except (fsm_store.OptimisticConcurrencyError, fsm_store.DuplicateEffectEventError, fsm_store.EffectClaimedError) as lost:
        return Turn("Another message of this chat was handled at the same moment. Nothing was done by this one; please send it again.",
                    event=event.kind, code=lost.code, notice=notice)

    async def carry_out(effect: fsm.Effect) -> dict:
        if effect.kind != "CALL_TOOL":
            return {"ok": True}
        args = effect.args_dict()
        if effect.tool_name in WRITES:
            tools.next_key = fsm_store.effect_key(user["id"], conversation_id, now.pending_effect.effect_id)
        if effect.tool_name == "apply_cart_changes":
            args |= {"dry_run": False} | ({"max_total": tools.limit("max_total")} if tools.limit("max_total") is not None else {})
        if effect.tool_name == "place_order":
            args["_confirmed_by_user"] = True
        if effect.tool_name == "search_restaurants":
            return await _search(tools, {k: v for k, v in args.items() if v}, nlu.parse(message))
        return await tools.call(effect.tool_name, **args)

    summary = await fsm_store.execute_effects(moved.effects, carry_out)
    tools.next_key = None
    state.pop("uncertain", None)  # the claim records it, and is settled at the start of the next turn
    called = next((e for e in moved.effects if e.kind == "CALL_TOOL"), None)
    if called is None:
        said = next((e for e in moved.effects if e.kind == "EMIT_REPLY"), None)
        if any(e.kind == "RESHOW_PREVIEW" for e in moved.effects):
            said = fsm.Effect(kind="EMIT_REPLY", reply_kind="confirmation_request")
        text = f"{problem} Nothing was changed.\n{replies.cart_summary({'ok': True, 'cart': cart}).text}" if problem else \
            _reply_for(said, state, now, cart) if said else moved.rejection_reason or ""
        return await finish(text, code=moved.rejection_code)

    result = summary.results[-1] if summary.results and isinstance(summary.results[-1], dict) else \
        {"ok": False, "error": {"code": summary.error_code or "UNKNOWN_OUTCOME", "message": "No answer was received.", "details": {}}}
    if called.tool_name in WRITES:
        try:
            now = await asyncio.to_thread(_save_result, user["id"], conversation_id, event_id, _result_event(now.pending_effect, result),
                                          bool((result.get("cart") or cart)["items"]), worker)
        except TwiggyError:
            log.exception("the result of %s was not saved; the next turn settles it", called.tool_name)
    elif called.tool_name == "preview_order" and result.get("ok"):
        preview = result["preview"]
        ready = fsm.transition(now, fsm.make_event(
            f"{event_id}:preview", "PREVIEW_READY", confirmation_id=preview["confirmation_id"], total=preview["cart"]["total"],
            cart_version=preview["cart"]["version"], expires_in_seconds=preview["expires_in_seconds"],
            restaurant_id=preview["cart"]["restaurant"]["id"]), context)
        now = ready.state
        state |= {"shown_preview": preview["confirmation_id"], "asked_elsewhere": False,
                  "preview_items": [[i["name"], i["quantity"]] for i in preview["cart"]["items"]]}
        try:
            fsm_store.save_fsm_state(user["id"], conversation_id, now, expected_version=version,
                                     keep={k: v for k, v in state.items() if k != "fsm"} | {"pending": None})
        except fsm_store.OptimisticConcurrencyError as lost:
            return Turn("This chat changed at the same moment, so that preview is not in force. Nothing is ordered; ask me to show it again.",
                        event=event.kind, code=lost.code, notice=notice)
    text = _listing(called.tool_name, result) or replies.from_tool_result(called.tool_name, result).text
    return await finish(text, code=None if result.get("ok") else (result.get("error") or {}).get("code"), results=list(summary.results))


def withdraw_unseen_preview(user_id: str, conversation_id: str) -> None:
    """The reply was never delivered: a preview nobody saw cannot be confirmed."""
    machine, version = fsm_store.load_fsm_state(user_id, conversation_id, auto_recover=False)
    try:
        if machine.phase in _SHOWING:
            fsm_store.save_fsm_state(user_id, conversation_id, machine, expected_version=version, keep={"shown_preview": None})
    except TwiggyError:
        log.warning("could not withdraw an unseen preview on %s", conversation_id)


async def run_turn(user: dict, conversation_id: str | None, message: str, address: str = "?", local: bool = False, event_id: str | None = None):
    """The same events as agent.run_turn, for the same page."""
    conversation_id, started = conversation_id or uuid.uuid4().hex, time.perf_counter()
    event_id = event_id or uuid.uuid4().hex
    queue: asyncio.Queue = asyncio.Queue()
    done, abandoned = object(), False

    async def work():
        turn, planner, tools, config, usage = Turn(""), "fsm", None, None, {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}
        try:
            async with agent._locks[f"{user['id']}:{conversation_id}"]:
                state, version = agent.load_state_with_version(user["id"], conversation_id)
                machine = fsm_store.deserialize_state(state.get("fsm"))
                frame = frame_from_words(message, machine, [tuple(i) for i in state.get("preview_items") or []])
                if frame is None:
                    refusal = None
                    try:
                        config = await asyncio.to_thread(ai_connections.config_for, user["id"])
                        if config.provider == "claude_cli" and not local:
                            refusal = "the Claude CLI runtime answers only the computer it runs on"
                        elif agent.planner_name(config) != "llm":
                            refusal = config.problem() or "no model is configured"
                    except TwiggyError as error:
                        refusal = error.message
                    if refusal is None and not agent._within_model_budget(user["id"], address):
                        refusal = "its hourly limit is used up"
                    if refusal is None:
                        read = await shadow.extract_intent(config, message, history=state.get("history"))
                        usage |= {"llm_calls": 1, "model": read.model, "prompt_tokens": read.prompt_tokens, "completion_tokens": read.completion_tokens}
                        frame = read.frame
                        if not read.ok:
                            refusal = "it did not give a usable answer"
                    if refusal is not None:  # restrictions in the message still count; the frame allows nothing
                        planner, frame = "unavailable", IntentFrame.fail_closed("PROVIDER_UNAVAILABLE", refusal)
                async with mcp_tools.connect(user["id"], state, queue.put, message, conversation_id) as tools:
                    turn = await handle(tools, user, conversation_id, event_id, message, frame, version)
                if planner == "unavailable" and turn.event == "CLARIFICATION_NEEDED":
                    turn.reply = agent.unavailable(refusal)
                if turn.notice:
                    await queue.put({"type": "notice", "message": turn.notice})
                await queue.put({"type": "text", "delta": turn.reply})
        except Exception:
            log.exception("state machine turn failed")
            await queue.put({"type": "error", "message": "Something went wrong. Please check your cart and your orders before trying again."})
        await queue.put({"type": "done", "conversation_id": conversation_id, "planner": planner, "tool_calls": tools.calls if tools else 0,
                         "awaiting_confirmation": turn.awaiting, "usage": usage, "actions": tools.events if tools else [],
                         "ledger": tools.ledger if tools else [], "outcome": None, "filtered": [], "fsm": {"event": turn.event, "code": turn.code},
                         "latency_ms": round((time.perf_counter() - started) * 1000),
                         "provider": config.provider if config and usage["llm_calls"] else None, "model": usage.get("model")})
        await queue.put(done)

    task, delivered = asyncio.create_task(work()), False
    try:
        while (event := await queue.get()) is not done:
            yield event
        delivered = True
    finally:
        await asyncio.shield(task)
        if not delivered:
            await asyncio.to_thread(withdraw_unseen_preview, user["id"], conversation_id)
