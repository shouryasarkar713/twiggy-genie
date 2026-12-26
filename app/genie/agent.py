"""One chat turn. Consent and ordering are decided here, in code; planners only prepare."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections import defaultdict

from .. import db, rules
from ..config import settings
from ..errors import TwiggyError
from ..limits import limit_attempts
from ..services import ai_connections
from . import cart_commands, confirm_classifier, conflicts, nlu, tools as mcp_tools
from .model_config import ModelConfig, server_default
from .llm import LLMError
from .planner_llm import LLMPlanner
from .planner_rules import RulesPlanner, preview_text

log = logging.getLogger("twiggy.genie")
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


def planner_name(config: ModelConfig | None = None) -> str:
    """Which planner answers chat messages: "llm", "rules" (only when explicitly chosen) or "unavailable"."""
    if settings.genie_planner == "rules":
        return "rules"
    return "unavailable" if (config or server_default()).problem() else "llm"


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
    # A restriction inferred from an unclear mention is provisional: the user's own "eggs are fine" lifts it.
    # Allergies, refusals and the account profile are never lifted by chat.
    provisional = set(state.get("provisional", []))
    lifted = provisional & nlu.plainly_accepted(message)
    if lifted:
        constraints["allergens"] = sorted(set(constraints.get("allergens", [])) - lifted)
        provisional -= lifted
    provisional |= set(p.unclear) - set(constraints.get("allergens", []))
    provisional -= set(p.allergens) - set(p.unclear)
    state["provisional"] = sorted(provisional)
    if p.allergens:
        constraints["allergens"] = sorted(set(constraints.get("allergens", [])) | set(p.allergens))
    if p.diet:
        constraints["diet"] = rules.stricter_diet(constraints.get("diet", "nonveg"), p.diet)
    new_request = bool(p.dishes or p.cuisine or p.category or p.meal) and not nlu.is_yes(message)
    if p.quantity and p.quantity > 1:
        state["asked_quantity"] = p.quantity
    elif new_request:
        state.pop("asked_quantity", None)
    if p.lift_limit:
        state.pop("ceiling", None)
        constraints.pop("max_total", None)
    stated = p.max_total
    if stated is not None:
        standing = state.get("ceiling")
        if standing and p.this_order_only:
            pass  # this order only: the rule comes back once it is placed
        elif standing and p.changes_limit:
            state["ceiling"] = stated
        elif p.ceiling and (not standing or stated <= standing):
            state["ceiling"] = stated
        elif standing:
            stated = min(stated, standing)  # a lower figure narrows it; a higher one does not lift it
    for key, value in (("max_total", stated), ("max_eta", p.max_eta)):
        if value is not None:
            constraints[key] = value
        elif new_request and not state.get("question") and key != "max_total":  # money stays until spent or restated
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
        state.pop("asked_quantity", None)
        state.pop("wanted", None)
        state["constraints"].pop("max_total", None)
        state["constraints"].pop("max_eta", None)
        if state.get("ceiling"):
            state["constraints"]["max_total"] = state["ceiling"]  # "every order": still in force
        return (f"Order placed! {order['id']} from {order['restaurant_name']}, total ₹{order['total']}, arriving in about "
                f"{order['eta_minutes']} minutes. I'll post status updates here.")
    error = result["error"]
    if error["code"] == "RECONFIRMATION_REQUIRED":
        pending["reconfirmation_id"] = error["details"]["reconfirmation_id"]
        reasons = " and ".join(error["details"]["reasons"])
        return f"Please confirm once more: {reasons}. Should I really place this ₹{error['details']['total']} order? Say \"yes, place it\" to go ahead."
    state["pending"] = None
    if error["code"] == "CONFIRMATION_ALREADY_USED" and (error.get("details") or {}).get("order_id"):
        return f"Your order {error['details']['order_id']} was already placed. I did not place a duplicate."
    said = re.sub(r"\s*Call preview_order[^.]*\.", " Ask me to show the order again.", error["message"])  # not tool talk
    return f"I did not place the order. {said}"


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


# Ambiguous acknowledgements are never sufficient to authorize placing an order (first or second step).
_TOO_LIGHT = {"ok", "okay", "k", "sure", "ha", "han", "hmm", "theek hai", "sounds good", "fine", "maybe"}


def _confirm_prompt(pending: dict) -> str:
    if pending.get("reconfirmation_id"):
        return f"This is a large order (₹{pending['total']}), so I need a clear answer: say \"yes, place it\" to order, or \"no\" to keep your cart."
    return f"Your ₹{pending['total']} order preview is still waiting. To place it, please say \"yes, place it\", or \"no\" if you don't want to order."


def _preview_reminder(pending: dict, reply: str) -> str:
    if not pending or "Order preview from" in reply or "still waiting" in reply.lower():
        return reply
    return f"{reply.rstrip()}\n\n(Your ₹{pending['total']} order preview is still waiting. Say \"yes, place it\" to order, or \"no\" to cancel the preview.)"


def _tightens_pending(pending: dict, parsed: nlu.Parsed) -> bool:
    """True when the user introduces/tightens a safety or budget constraint that invalidates the pending preview."""
    if parsed.allergens or parsed.diet or parsed.adverse or parsed.unresolved_allergy:
        return True
    if parsed.max_total is not None and pending.get("total") is not None and parsed.max_total < pending["total"]:
        return True
    return False


async def run_turn(user: dict, conversation_id: str | None, message: str, address: str = "?", local: bool = False):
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

            planner, calls, reply, actions, filtered, ledger = "rules", 0, "", [], [], []
            config, answered_by = None, None
            try:
                parsed = nlu.parse(message)
                async with mcp_tools.connect(user["id"], state, emit, message) as tools:
                    pending_before = dict(state["pending"]) if state["pending"] else None
                    conditional_pending = False
                    handled_pending = False
                    refusal = None
                    try:  # the user's own connection when they chose one; never another one in its place
                        config = await asyncio.to_thread(ai_connections.config_for, user["id"])
                        if config.provider == "claude_cli" and not local:
                            refusal = "the Claude CLI runtime answers only the computer it runs on"
                    except TwiggyError as error:
                        refusal = error.message
                    if state["pending"] and nlu._bare(message) in _TOO_LIGHT:
                        planner, reply, handled_pending = "code", _confirm_prompt(state["pending"]), True
                    elif state["pending"] and (nlu.is_yes(message) or nlu.confirms_shown(message, state["pending"].get("items") or [])):
                        planner, reply, handled_pending = "code", await _confirm(tools, state), True
                    elif state["pending"] and nlu.is_no(message):
                        state["pending"] = None
                        planner, reply, handled_pending = "code", "Okay, I will not place it. Your cart is still there.", True
                    elif (state["pending"] and nlu.wants_cancel(message)
                          and not re.search(r"ord_|last order", message, re.I)):
                        state["pending"] = None
                        planner, reply, handled_pending = "code", (
                            "Okay, I will not place it. Your cart is still there. If you meant an order "
                            "you placed earlier, say \"cancel my order\" again."), True
                    elif message.strip().lower() == "checkout":  # the cart's "Review order" button
                        planner, state["pending"], handled_pending = "code", None, True
                        # the user asked to see this cart: the default budget is noted, a stated limit still applies
                        result = await tools.call("preview_order", accept_over_budget=True)
                        if result["ok"]:
                            reply = preview_text(result["preview"])
                            if result["preview"]["cart"]["total"] > user["default_budget"]:
                                reply += f"\nThis is above your default budget of ₹{user['default_budget']}."
                        else:
                            reply = result["error"]["message"].split(" Tell the user")[0] + " Nothing is ordered."
                    elif state["pending"] and _tightens_pending(state["pending"], parsed):
                        # A new/tighter allergy, diet, or lower budget invalidates the old preview deterministically,
                        # regardless of classifier availability or outcome.
                        state["pending"] = None
                        conditional_pending = True
                    elif state["pending"] and (cart_commands.parse(message) or cart_commands.parts_of(message)):
                        # A direct cart modification invalidates approval of the unmodified preview (even if refused by ceiling).
                        conditional_pending = True
                    elif state["pending"] and planner_name(config) == "llm" and not refusal and _within_model_budget(user["id"], address):
                        verdict = await confirm_classifier.classify(config, message, state["pending"], state.get("history", []))
                        if verdict.model_actual:
                            usage["confirm_classifier_model"] = verdict.model_actual
                            usage["llm_calls"] += 1
                        usage["confirm_classification"] = verdict.classification
                        if verdict.classification == "EXPLICIT_CONFIRM":
                            planner, reply, handled_pending = "code", await _confirm(tools, state), True
                        elif verdict.classification == "EXPLICIT_DECLINE":
                            state["pending"] = None
                            planner, reply, handled_pending = "code", "Okay, I will not place it. Your cart is still there.", True
                        elif verdict.classification == "AMBIGUOUS":
                            planner, reply, handled_pending = "code", _confirm_prompt(state["pending"]), True
                        elif verdict.classification == "CONDITIONAL_OR_MODIFICATION":
                            conditional_pending = True
                        # QUESTION_OR_UNRELATED: keep state["pending"] intact while answering the question.
                    if not handled_pending:
                        # Do NOT silently clear state["pending"] on read-only/unrelated turns:
                        # tools.py invalidates it when a real cart mutation succeeds or a new preview is issued.
                        offer = state.pop("offer", None)  # alternatives we offered to show; good for one reply
                        known = set(user["allergens"]) | set(state["constraints"].get("allergens", []))
                        absorb_constraints(state, parsed, message)
                        state["unrecorded_reaction"] = (
                            parsed.unrecorded_reaction if parsed.unrecorded_reaction
                            and nlu.is_plain_complaint(parsed.text, parsed.unrecorded_reaction) else None)
                        heard = [x.replace("_", " ") for x in parsed.allergens if x not in known and x not in parsed.unclear]
                        if heard:  # say what was inferred, so a misreading is visible and can be corrected
                            note = f"Avoiding {', '.join(heard)} for this chat, as you mentioned it."
                            unverifiable = [x.replace("_", " ") for x in parsed.allergens
                                            if x not in known and x not in rules.TRACKED and x != "fish"]
                            if unverifiable:  # otherwise "nothing found" looks like "nothing is open"
                                note += (f" The menu data does not record {', '.join(unverifiable)}, so no dish can be "
                                         "verified as safe while you avoid it.")
                            await queue.put({"type": "restriction", "message": note})
                        asked = [x.replace("_", " ") for x in parsed.unclear if x not in known]
                        if asked:
                            names = ", ".join(asked)
                            await queue.put({"type": "restriction", "message":
                                             f"Should I avoid {names}? I am leaving it out for now because you mentioned it. "
                                             f"Say \"{asked[0]} is fine\" if you eat it."})
                        avoid = [f for f in state.get("avoid_foods", []) if not nlu.food_cleared(parsed.text, f)]
                        for food in parsed.adverse:
                            if food not in avoid and not nlu.food_cleared(parsed.text, food):
                                avoid.append(food)
                                await queue.put({"type": "restriction", "message":
                                                 f"I will leave {food} off for this chat, since you said it upsets you. It is not "
                                                 f"saved as an allergy. Say \"{food} is fine\" to undo this."})
                        state["avoid_foods"] = avoid
                        if parsed.unrecorded_reaction and not parsed.adverse:  # said, not guessed at: no allergy is invented from it
                            word = parsed.unrecorded_reaction
                            await queue.put({"type": "restriction", "message":
                                             f"You said {word} makes you unwell. I have not recorded any allergy from that. If {word} is an "
                                             f"allergy, say \"I am allergic to {word}\"; the menu data may not list it."})
                        if parsed.diet == "eggetarian" and user["diet"] in ("veg", "jain"):
                            await queue.put({"type": "restriction", "message":
                                             f"Your account is set to {user['diet']}, so egg dishes stay hidden. Change it under Account to include them."})
                        # only naming the allergy (or saying there is none) clears the block: "no egg please" does not
                        if parsed.unresolved_allergy:
                            state["unresolved_allergy"] = True
                        elif nlu.clears_unread_allergy(parsed):
                            state["unresolved_allergy"] = False
                        mode = "unresolved" if state.get("unresolved_allergy") else "unavailable" if refusal else planner_name(config)
                        question = state.pop("cart_question", None)  # "which one?" is good for one reply
                        command = None if mode == "unresolved" else cart_commands.parse(message)
                        done_by_code = None
                        if question and mode != "unresolved":
                            done_by_code = await cart_commands.answer(question, message, tools, state, user, preview_text)
                        several = [] if mode == "unresolved" or command else cart_commands.parts_of(message)
                        if done_by_code is None and several:
                            done_by_code = await cart_commands.execute_all(several, tools, state, preview_text)
                        if done_by_code is None and command:
                            done_by_code = await cart_commands.execute(command, tools, state, user, preview_text)
                        conflict = None if mode == "unresolved" or done_by_code else conflicts.find(user, state["constraints"], parsed)
                        if done_by_code:
                            state["question"] = None
                            planner, reply = "code", done_by_code
                        elif offer and conflicts.agrees(message):
                            planner, reply = "code", await conflicts.alternatives(tools, state, user, offer)
                        elif offer and conflicts.declines(message):
                            planner, reply = "code", "Okay, I haven't added anything."
                        elif conflict and (doubt := conflicts.unsure(user, state["constraints"], state.get("provisional", []), parsed)):
                            planner, reply = "code", conflicts.question(conflict, doubt)
                        elif conflict:  # never substitute: say why, and ask before showing anything else
                            conflict |= {"asked": parsed.text, "quantity": parsed.quantity}
                            state["question"] = None
                            if conflicts.asks_for_alternatives(parsed):
                                shown = await conflicts.alternatives(tools, state, user, conflict)
                                planner, reply = "code", f"I can't order {conflict['food']} for you: it conflicts with {conflict['why']}.\n{shown}"
                            else:
                                state["offer"] = conflict
                                planner, reply = "code", conflicts.refusal(conflict)
                        elif mode == "unresolved":  # do nothing with food until the allergy is understood
                            planner, reply = "code", ("I could not tell which food you are allergic to, so I have not searched or added "
                                                      "anything. Please name all your allergies in English or Hinglish and end with 'that is all', set them "
                                                      "under Account, or say \"no allergy\".")
                        elif mode == "rules":
                            reply = await RulesPlanner(tools, state, user).run(message, parsed)
                        elif mode == "unavailable":
                            planner, reply = "unavailable", unavailable(refusal or config.problem())
                        elif not _within_model_budget(user["id"], address):
                            planner, reply = "unavailable", unavailable("its hourly limit is used up")
                        else:
                            planner = "llm"
                            model_planner = LLMPlanner(tools, state, user, usage, emit, config)
                            try:
                                reply = await model_planner.run(message)
                                filtered.extend(model_planner.filtered)
                            except LLMError as error:
                                # No silent switch to another planner: say what happened.
                                log.warning("LLM planner failed: %s", error)
                                state["pending"] = None
                                planner, streamed, reply = "llm-error", False, unavailable(str(error))
                        # A conditional/modification message must never leave the unmodified preview placeable by a bare "yes".
                        if conditional_pending and tools.preview is None:
                            state["pending"] = None
                        elif pending_before and state["pending"] and state["pending"].get("confirmation_id") == pending_before.get("confirmation_id"):
                            # Pure read-only follow-up preserved the preview: remind the user without wiping it.
                            reminder = f"\n\n(Your ₹{state['pending']['total']} order preview is still waiting. Say \"yes, place it\" to order, or \"no\" to cancel the preview.)"
                            if "still waiting" not in reply.lower() and "Order preview from" not in reply:
                                if streamed:
                                    await emit({"type": "text", "delta": reminder})
                                reply = (reply or "").rstrip() + reminder
                    calls, actions, ledger = tools.calls, tools.events, tools.ledger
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
                             "actions": actions,  # orders actually placed or cancelled by this message
                             "ledger": ledger,    # every tool call attempted, with what became of it
                             "filtered": filtered,  # model sentences removed as unverified
                             "latency_ms": round((time.perf_counter() - started) * 1000),
                             "provider": config.provider if planner == "llm" else None,
                             "model": (usage.get("model") or config.model) if planner == "llm" else None})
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
