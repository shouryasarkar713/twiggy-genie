"""One chat turn. Consent and ordering are decided here, in code; planners only prepare."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict

from .. import db, rules
from ..config import settings
from ..errors import TwiggyError
from ..limits import limit_attempts
from . import nlu, tools as mcp_tools
from .llm import LLMError
from .planner_llm import LLMPlanner
from .planner_rules import RulesPlanner

log = logging.getLogger("twiggy.genie")
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


def planner_name() -> str:
    """Which planner answers chat messages: "llm", "rules" (only when explicitly chosen) or "unavailable"."""
    if settings.genie_planner == "rules":
        return "rules"
    return "unavailable" if settings.llm_problem else "llm"


def unavailable(reason: str) -> str:
    return (f"The AI assistant is unavailable: {reason}. Nothing was ordered. You can still browse and order from the "
            "Restaurants tab.")


def _new_state() -> dict:
    return {"constraints": {}, "pending": None, "question": None, "last_order_id": None, "history": []}


def load_state(user_id: str, conversation_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute("SELECT state FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
    return {**_new_state(), **json.loads(row["state"])} if row else _new_state()


def save_state(user_id: str, conversation_id: str, state: dict) -> None:
    with db.write() as conn:
        conn.execute("INSERT INTO conversations VALUES (?,?,?,?) ON CONFLICT (id) DO UPDATE SET state = excluded.state, "
                     "updated_at = excluded.updated_at WHERE conversations.user_id = excluded.user_id",
                     (conversation_id, user_id, json.dumps(state), time.time()))


def absorb_constraints(state: dict, p: nlu.Parsed, message: str) -> None:
    """Remember what the user said. Allergies and diet stick for the whole chat; money and time
    limits belong to the current request."""
    constraints = state["constraints"]
    if p.allergens:
        constraints["allergens"] = sorted(set(constraints.get("allergens", [])) | set(p.allergens))
    if p.diet:
        constraints["diet"] = rules.stricter_diet(constraints.get("diet", "nonveg"), p.diet)
    new_request = bool(p.dishes or p.cuisine or p.category or p.meal) and not nlu.is_yes(message)
    for key, value in (("max_total", p.max_total), ("max_eta", p.max_eta)):
        if value is not None:
            constraints[key] = value
        elif new_request and not state.get("question"):
            constraints.pop(key, None)


async def _confirm(tools, state: dict) -> str:
    """The user's yes. This is the only path in Genie that reaches place_order."""
    pending = state["pending"]
    args = {"confirmation_id": pending["confirmation_id"]}
    if pending.get("reconfirmation_id"):
        args["reconfirmation_id"] = pending["reconfirmation_id"]
    result = await tools.call("place_order", _confirmed_by_user=True, **args)
    if result["ok"]:
        order = result["order"]
        state["pending"], state["question"] = None, None
        state["constraints"].pop("max_total", None)
        state["constraints"].pop("max_eta", None)
        return (f"Order placed! {order['id']} from {order['restaurant_name']}, total ₹{order['total']}, arriving in about "
                f"{order['eta_minutes']} minutes. I'll post status updates here.")
    error = result["error"]
    if error["code"] == "RECONFIRMATION_REQUIRED":
        pending["reconfirmation_id"] = error["details"]["reconfirmation_id"]
        reasons = " and ".join(error["details"]["reasons"])
        return f"Please confirm once more: {reasons}. Should I really place this ₹{error['details']['total']} order? Say \"yes\" to go ahead."
    state["pending"] = None
    return f"I did not place the order. {error['message']}"


def _within_model_budget(user_id: str, address: str) -> bool:
    """Accounts are free and model calls are not. Only model turns count, so a yes or no is never
    blocked; the per-account and per-address caps stop one caller using up everyone's share."""
    try:
        limit_attempts(f"llm-user:{user_id}", settings.llm_turns_per_user_per_hour, window=3600)
        limit_attempts(f"llm-address:{address}", settings.llm_turns_per_address_per_hour, window=3600)
        limit_attempts("llm-all", settings.llm_turns_per_hour, window=3600)
    except TwiggyError:
        return False
    return True


async def run_turn(user: dict, conversation_id: str | None, message: str, address: str = "?"):
    """Async generator of chat events."""
    conversation_id = conversation_id or uuid.uuid4().hex
    queue: asyncio.Queue = asyncio.Queue()
    started = time.perf_counter()
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}
    done = object()
    abandoned = False  # the client went away before the turn was delivered

    async def work():
        async with _locks[f"{user['id']}:{conversation_id}"]:
            state = load_state(user["id"], conversation_id)
            streamed = False

            async def emit(event: dict):
                nonlocal streamed
                streamed = streamed or event["type"] == "text"
                await queue.put(event)

            planner, calls, reply = "rules", 0, ""
            try:
                parsed = nlu.parse(message)
                async with mcp_tools.connect(user["id"], state, emit, message) as tools:
                    if state["pending"] and nlu.is_yes(message):
                        planner, reply = "code", await _confirm(tools, state)
                    elif state["pending"] and nlu.is_no(message):
                        state["pending"] = None
                        planner, reply = "code", "Okay, I will not place it. Your cart is still there."
                    else:
                        # Anything other than a clear yes withdraws the previous preview.
                        state["pending"] = None
                        known = set(user["allergens"]) | set(state["constraints"].get("allergens", []))
                        absorb_constraints(state, parsed, message)
                        heard = [x.replace("_", " ") for x in parsed.allergens if x not in known]
                        if heard:  # say what was inferred, so a misreading is visible and can be corrected
                            note = f"Avoiding {', '.join(heard)} for this chat, as you mentioned it."
                            unverifiable = [x.replace("_", " ") for x in parsed.allergens
                                            if x not in known and x not in rules.TRACKED and x != "fish"]
                            if unverifiable:  # otherwise "nothing found" looks like "nothing is open"
                                note += (f" The menu data does not record {', '.join(unverifiable)}, so no dish can be "
                                         "verified as safe while you avoid it.")
                            await queue.put({"type": "restriction", "message": note})
                        mode = planner_name()
                        if mode == "rules":
                            reply = await RulesPlanner(tools, state, user).run(message, parsed)
                        elif mode == "unavailable":
                            planner, reply = "unavailable", unavailable(settings.llm_problem)
                        elif not _within_model_budget(user["id"], address):
                            planner, reply = "unavailable", unavailable("its hourly limit is used up")
                        else:
                            planner = "llm"
                            try:
                                reply = await LLMPlanner(tools, state, user, usage, emit).run(message)
                            except LLMError as error:
                                # No silent switch to another planner: say what happened.
                                log.warning("LLM planner failed: %s", error)
                                state["pending"] = None
                                planner, streamed, reply = "llm-error", False, unavailable(str(error))
                    calls = tools.calls
                if planner == "code":  # the model must know what happened while it was not asked
                    state["history"] = [*state.get("history", []), {"role": "user", "content": message},
                                        {"role": "assistant", "content": reply}][-16:]
                if not streamed and reply:
                    await emit({"type": "text", "delta": reply})
            except Exception:
                log.exception("chat turn failed")
                state["pending"] = None  # the user may not have seen the preview, so a yes must not count
                await queue.put({"type": "error", "message": "Something went wrong. No order was placed by this message unless shown above."})
            if abandoned:
                state["pending"] = None
            save_state(user["id"], conversation_id, state)
            await queue.put({"type": "done", "conversation_id": conversation_id, "planner": planner, "tool_calls": calls,
                             "awaiting_confirmation": bool(state["pending"]), "usage": usage,
                             "latency_ms": round((time.perf_counter() - started) * 1000),
                             "model": settings.llm_model if planner == "llm" else None})
            await queue.put(done)

    task = asyncio.create_task(work())
    delivered = False
    try:
        while (event := await queue.get()) is not done:
            yield event
        delivered = True
    finally:
        if not delivered:
            abandoned = True
            if task.done():  # already saved: withdraw the preview there
                state = load_state(user["id"], conversation_id)
                save_state(user["id"], conversation_id, {**state, "pending": None})
    await task
