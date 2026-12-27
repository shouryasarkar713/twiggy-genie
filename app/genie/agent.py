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
from ..services import ai_connections, idempotency
from . import cart_commands, cart_intent, confirm_classifier, confirm_gate, conflicts, nlu, outcomes, tools as mcp_tools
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


def load_state_with_version(user_id: str, conversation_id: str) -> tuple[dict, int]:
    with db.read() as conn:
        row = conn.execute(
            "SELECT c.state, COALESCE(v.version, 0) AS version "
            "FROM conversations c "
            "LEFT JOIN conversation_versions v ON v.conversation_id = c.id "
            "WHERE c.id = ? AND c.user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
    if not row:
        return _new_state(), 0
    return {**_new_state(), **json.loads(row["state"])}, int(row["version"])


def load_state(user_id: str, conversation_id: str) -> dict:
    state, _ = load_state_with_version(user_id, conversation_id)
    return state


def save_state(user_id: str, conversation_id: str, state: dict, *, expected_version: int | None = None) -> int:
    """Persist conversation state safely across both legacy and FSM writers.

    - Raises OptimisticConcurrencyError on user ownership mismatch or expected_version conflict.
    - Preserves an existing `fsm` state key when a legacy caller omits `fsm`.
    """
    from .fsm_store import OptimisticConcurrencyError

    now = time.time()
    with db.write() as conn:
        existing = conn.execute(
            "SELECT c.user_id, c.state, COALESCE(v.version, 0) AS version "
            "FROM conversations c "
            "LEFT JOIN conversation_versions v ON v.conversation_id = c.id "
            "WHERE c.id = ?",
            (conversation_id,),
        ).fetchone()
        if existing is None:
            if expected_version is not None and expected_version != 0:
                raise OptimisticConcurrencyError(conversation_id, expected_version)
            conn.execute(
                "INSERT INTO conversations (id, user_id, state, updated_at) VALUES (?,?,?,?)",
                (conversation_id, user_id, json.dumps(state), now),
            )
            row = conn.execute(
                "SELECT version FROM conversation_versions WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            return int(row["version"]) if row else 1
        if existing["user_id"] != user_id:
            raise OptimisticConcurrencyError(conversation_id, expected_version if expected_version is not None else int(existing["version"]))
        current_version = int(existing["version"])
        if expected_version is not None and current_version != expected_version:
            raise OptimisticConcurrencyError(conversation_id, expected_version)
        merged = dict(state)
        if expected_version is None or "fsm" not in merged:
            old_blob = json.loads(existing["state"])
            if isinstance(old_blob, dict) and "fsm" in old_blob:
                merged["fsm"] = old_blob["fsm"]
        cur = conn.execute(
            "UPDATE conversations SET state = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (json.dumps(merged), now, conversation_id, user_id),
        )
        if cur.rowcount != 1:
            raise OptimisticConcurrencyError(conversation_id, expected_version if expected_version is not None else current_version)
        row = conn.execute(
            "SELECT version FROM conversation_versions WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return int(row["version"]) if row else current_version + 1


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
        if not nlu.lifts_once(message):
            state.pop("ceiling", None)
        constraints.pop("max_total", None)
    stated = p.max_total
    if stated is not None and p.negated_limit and constraints.get("max_total"):
        stated = min(stated, constraints["max_total"])  # "not over 900" never raises a limit already held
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
    if error["code"] == mcp_tools.UNKNOWN:
        return error["message"]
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


def _confirm_prompt(pending: dict) -> str:
    pending.pop("asked_elsewhere", None)  # this is now the question a yes answers
    if pending.get("reconfirmation_id"):
        return f"This is a large order (₹{pending['total']}), so I need a clear answer: say \"yes, place it\" to order, or \"no\" to keep your cart."
    return f"Your ₹{pending['total']} order preview is still waiting. To place it, please say \"yes, place it\", or \"no\" if you don't want to order."


def _held(pending: dict) -> str:
    pending.pop("asked_elsewhere", None)
    return (f"Okay, I will not order yet. Your ₹{pending['total']} order preview is still waiting; say \"yes, place it\" when you "
            "want it.")


_DECLINED = "Okay, I will not place it. Your cart is still there."


def _preview_reminder(pending: dict, reply: str) -> str:
    """What to add under an answer that left the preview waiting without printing it."""
    if "Order preview from" in reply or "still waiting" in reply.lower():
        return ""
    return f"\n\n(Your ₹{pending['total']} order preview is still waiting. Say \"yes, place it\" to order, or \"no\" to cancel the preview.)"


def _bare_yes_to_something_else(pending: dict, message: str) -> bool:
    """A question was asked after the preview, so a yes that does not name the order may be answering that."""
    return confirm_gate.bare_yes_to_something_else(pending, message)


def _cancels_and_says_why(message: str, parsed: nlu.Parsed) -> bool:
    """"cancel it, i am allergic to peanuts": the checkout is cancelled; no dish is to be taken out for them."""
    if not (parsed.allergens or parsed.diet or parsed.adverse) or re.search(r"ord_|last order", message, re.I) \
            or nlu._ADD_REQUEST.search(parsed.text):
        return False
    return any(nlu.wants_cancel(c) for c in re.split(r"[.,;!\u0964]+", message) if c.strip())


# said outright, even beside "never mind": the cart is emptied, not only the order declined
_CLEAR_THE_CART = re.compile(r"(?<!don't )(?<!do not )(?<!not )(?<!never )\b(?:clear|empty) (?:out )?(?:the |my |this )?(?:whole |entire )?"
                             r"(?:cart|basket)\b")
_ORDERING_WORDS = re.compile(r"\b(?:place|confirm|send|book|go ahead|kar do|mangwa\w*|cancel)\b")
_BILL_WORDS = re.compile(r"\b(?:bill|total|how much|kitn[aei])\b")  # "show me my cart" is answered with the cart
_CHANGE_WORDS = re.compile(r"\b(?:change|swap|replace|remove|add|instead|quantity|but|first|before|if|unless|after|once|lekin|pehle)\b")


_AGREES_OR_ORDERS = re.compile(r"\b(?:yes|yeah|ok|okay|sure|haan|order|place|confirm|send|go ahead)\b")


def _asks_for_change(pending: dict, message: str) -> bool:
    return confirm_gate.asks_for_change(pending.get("items") or [], message)


def _note_what_left(state: dict, before: set[str], after: set[str], events: list[dict]) -> None:
    """state["removed"]: dishes the user has had taken out; a model may not quietly bring one back. An order or an empty
    cart starts afresh."""
    if not after or any(e["type"] == "order_placed" for e in events):
        state.pop("removed", None)
    else:
        state["removed"] = sorted((set(state.get("removed") or []) | (before - after)) - after)


def _left_out(state: dict) -> str:
    """Under a preview that follows a change the user asked for and did not get: it is their old cart, and they are told."""
    words = re.sub(r"[?？]", "", state["unfulfilled"]).strip()  # quoted, so it is not read as a question to answer
    return f"\n\nPlease check before you say yes: what you asked for with \"{words}\" was not done, so this order does not include it."


def _forget_undone(state: dict) -> None:
    state.pop("unfulfilled", None)
    state.pop("unfulfilled_open", None)
    state.pop("unfulfilled_meta", None)


def _settled(state: dict, before: dict[str, int], after: dict[str, int], names: dict[str, str]) -> bool:
    """Does this turn's change answer the one that was not made? It does if it touches a dish those words name, or if the
    user has already had the warning under a preview and has moved on."""
    words = nlu.normalise(state["unfulfilled"])
    changed = {d for d in {*before, *after} if before.get(d) != after.get(d)}
    return bool((state.get("unfulfilled_meta") or {}).get("shown") or state.get("unfulfilled_open")) \
        or any(cart_intent.names_it(names[d], words) for d in changed)


async def _settle_earlier(tools, state: dict, conversation_id: str) -> str | None:
    """Before anything new: what became of a write an earlier turn could not confirm, and nothing of it may land late."""
    idempotency.abandon_reserved(tools.user_id, conversation_id)
    if not (uncertain := state.get("uncertain")):
        return None
    result = tools.settle(uncertain["operation"], uncertain["key"])
    if not result["ok"] and result["error"]["code"] == mcp_tools.UNKNOWN:
        return result["error"]["message"]
    state.pop("uncertain")
    order = result.get("order")
    if result["ok"] and order:
        state["last_order_id"] = order["id"]
        return f"About your earlier message: your order {order['id']} {'was cancelled' if order['status'] == 'CANCELLED' else 'did go through'}."
    if result["ok"]:
        return "About your earlier message: the cart change was saved."
    return "About your earlier message: it did not go through, and nothing was changed by it."


async def _show_pending(tools, state: dict, user: dict) -> str:
    """The waiting preview again, from the server's own figures. A new one is made only if it no longer holds."""
    if await tools.reshow_preview():
        state["pending"].pop("asked_elsewhere", None)
        return preview_text(tools.preview)
    state["pending"] = None
    result = await tools.call("preview_order", accept_over_budget=True)
    if result["ok"]:
        return preview_text(result["preview"])
    return result["error"]["message"].split(" Tell the user")[0] + " Nothing is ordered."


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
            state, state_version = load_state_with_version(user["id"], conversation_id)
            streamed = False

            async def emit(event: dict):
                nonlocal streamed
                streamed = streamed or event["type"] == "text"
                await queue.put(event)

            planner, calls, reply, actions, filtered, ledger = "rules", 0, "", [], [], []
            outcome = None
            current_tools = None
            config, answered_by = None, None
            charged = False

            def within_budget() -> bool:  # one turn is charged once, however many model calls it takes
                nonlocal charged
                charged = charged or _within_model_budget(user["id"], address)
                return charged

            try:
                parsed = nlu.parse(message)
                async with mcp_tools.connect(user["id"], state, emit, message, conversation_id) as tools:
                    current_tools = tools
                    if earlier := await _settle_earlier(tools, state, conversation_id):
                        await emit({"type": "notice", "message": earlier})
                    pending_before = dict(state["pending"]) if state["pending"] else None
                    cart_then = (await tools.peek_cart())["items"]
                    held_before = {i["dish_id"]: i["quantity"] for i in cart_then}
                    dish_names = {i["dish_id"]: i["name"] for i in cart_then}
                    told = state.get("unfulfilled_meta")
                    if told and told["cart"] != held_before:  # changed by hand or elsewhere since: the warning is stale
                        _forget_undone(state)
                    undone_before = state.get("unfulfilled")
                    conditional_pending = False
                    handled_pending = False
                    refusal = None
                    own = nlu.own_words(message)
                    try:  # the user's own connection when they chose one; never another one in its place
                        config = await asyncio.to_thread(ai_connections.config_for, user["id"])
                        if config.provider == "claude_cli" and not local:
                            refusal = "the Claude CLI runtime answers only the computer it runs on"
                    except TwiggyError as error:
                        refusal = error.message
                    # every message is heard first: no confirmation path may return before a new restriction is stored
                    known = set(user["allergens"]) | set(state["constraints"].get("allergens", []))
                    # set by the last turn when what "instead" would stand in for was refused or already taken out
                    state["instead_of_gone"] = state.pop("instead_next", False)
                    counting = state.pop("count_question", None)  # "in total, or more?" is good for one reply
                    choosing = state.pop("which_question", None)  # "instead of it, or both?" likewise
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
                    if parsed.preference and parsed.preference != user["diet"]:
                        await queue.put({"type": "restriction", "message":
                                         f"Noted that you prefer {parsed.preference} food. I have not made it a limit; say \"{parsed.preference} only\" to make it one."})
                    if parsed.diet == "eggetarian" and user["diet"] in ("veg", "jain"):
                        await queue.put({"type": "restriction", "message":
                                         f"Your account is set to {user['diet']}, so egg dishes stay hidden. Change it under Account to include them."})
                    # only naming the allergy (or saying there is none) clears the block: "no egg please" does not
                    if parsed.unresolved_allergy:
                        state["unresolved_allergy"] = True
                    elif nlu.clears_unread_allergy(parsed):
                        state["unresolved_allergy"] = False
                    waiting = state["pending"]
                    if waiting and _cancels_and_says_why(message, parsed):
                        state["pending"] = None
                        unsafe = [i["name"] for i in (await tools.peek_cart())["items"]
                                  if set(i["allergens"]) & set(state["constraints"].get("allergens", []))]
                        planner, reply, handled_pending = "code", _DECLINED + (
                            f" {', '.join(unsafe)} does not fit what you just told me; say \"remove it\" if you want it taken out."
                            if unsafe else ""), True
                    elif (waiting and _CLEAR_THE_CART.search(own.lower()) and "?" not in message
                          and not re.search(r"\b(?:if|should|before|unless|later)\b", own.lower())):
                        state["pending"] = None
                        result = await tools.call("clear_cart")
                        planner, reply, handled_pending = "code", ("Your cart is now empty. Nothing is ordered." if result["ok"]
                                                                   else result["error"]["message"]), True
                    elif waiting and _tightens_pending(waiting, parsed):
                        # A new or tighter allergy, diet or budget invalidates the old preview deterministically,
                        # regardless of classifier availability or outcome.
                        state["pending"] = None
                        conditional_pending = True
                    elif waiting and nlu.is_acknowledgement(message):
                        planner, reply, handled_pending = "code", _confirm_prompt(waiting), True
                    elif waiting and nlu.confirms_order(message, waiting.get("items") or []):
                        if _bare_yes_to_something_else(waiting, message):
                            planner, reply, handled_pending = "code", _confirm_prompt(waiting), True
                        else:
                            planner, reply, handled_pending = "code", await _confirm(tools, state), True
                    elif waiting and nlu.is_postponement(message):
                        planner, reply, handled_pending = "code", _held(waiting), True
                    elif waiting and nlu.is_no(message):
                        state["pending"] = None
                        planner, reply, handled_pending = "code", _DECLINED, True
                    elif (waiting and nlu.wants_cancel(message)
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
                    elif (waiting and nlu.only_asks_to_see_order(parsed.text) and _BILL_WORDS.search(parsed.text)
                          and not _ORDERING_WORDS.search(parsed.text) and not _asks_for_change(waiting, message)):
                        planner, reply, handled_pending = "code", await _show_pending(tools, state, user), True
                    elif waiting and own and (cart_commands.parse(own) or cart_commands.parts_of(own)):
                        # A direct cart modification invalidates approval of the unmodified preview (even if refused by ceiling).
                        state["pending"], conditional_pending = None, True
                    elif waiting and planner_name(config) == "llm" and not refusal and within_budget():
                        verdict = await confirm_classifier.classify(config, message, waiting, state.get("history", []))
                        usage["prompt_tokens"] += verdict.prompt_tokens
                        usage["completion_tokens"] += verdict.completion_tokens
                        if verdict.model_actual:
                            usage["confirm_classifier_model"] = verdict.model_actual
                            usage["llm_calls"] += 1
                        label = verdict.classification
                        if label == "EXPLICIT_CONFIRM" and (nlu.never_confirms(message) or _bare_yes_to_something_else(waiting, message)):
                            label = "AMBIGUOUS"  # the same rule binds the classifier as binds the code
                        if label == "CONDITIONAL_OR_MODIFICATION" and nlu.only_others_ask(message):
                            label = "QUESTION_OR_UNRELATED"  # quoted words change nothing and condition nothing
                        elif label != "EXPLICIT_DECLINE" and _asks_for_change(waiting, message):
                            label = "CONDITIONAL_OR_MODIFICATION"  # a change asked for is never answered with the old preview
                        usage["confirm_classification"] = label
                        if label == "EXPLICIT_CONFIRM":
                            planner, reply, handled_pending = "code", await _confirm(tools, state), True
                        elif label == "EXPLICIT_DECLINE":
                            state["pending"] = None
                            planner, reply, handled_pending = "code", _DECLINED, True
                        elif label == "POSTPONE":
                            planner, reply, handled_pending = "code", _held(waiting), True
                        elif label == "SHOW_PREVIEW":
                            planner, reply, handled_pending = "code", await _show_pending(tools, state, user), True
                        elif label == "AMBIGUOUS":
                            planner, reply, handled_pending = "code", _confirm_prompt(waiting), True
                        elif label == "CONDITIONAL_OR_MODIFICATION":
                            state["pending"], conditional_pending = None, True
                        # QUESTION_OR_UNRELATED: keep state["pending"] intact while answering the question.
                    elif waiting and (_asks_for_change(waiting, message) or (
                            _CHANGE_WORDS.search(parsed.text) and _AGREES_OR_ORDERS.search(nlu.own_words(message).lower()))):
                        state["pending"], conditional_pending = None, True  # no classifier to ask: a change or a condition withdraws it
                    if not handled_pending:
                        # Do NOT silently clear state["pending"] on read-only/unrelated turns:
                        # tools.py invalidates it when a real cart mutation succeeds or a new preview is issued.
                        offer = state.pop("offer", None)  # alternatives we offered to show; good for one reply
                        mode = "unresolved" if state.get("unresolved_allergy") else "unavailable" if refusal else planner_name(config)
                        question = state.pop("cart_question", None)  # "which one?" is good for one reply
                        # quoted and reported words are never carried out as a command
                        command = None if mode == "unresolved" or not own else cart_commands.parse(own)
                        done_by_code = None
                        if question and mode != "unresolved":
                            done_by_code = await cart_commands.answer(question, message, tools, state, user, preview_text)
                        if done_by_code is None and choosing and own and mode != "unresolved":
                            done_by_code = await cart_commands.answer_which(choosing, own, tools, state, preview_text)
                        if done_by_code is None and counting and own and mode != "unresolved":
                            done_by_code = await cart_commands.answer_count(counting, own, tools, state, user, preview_text)
                        several = [] if mode == "unresolved" or command or not own else cart_commands.parts_of(own)
                        if done_by_code is None and several:
                            done_by_code = await cart_commands.execute_all(several, tools, state, preview_text)
                        if done_by_code is None and command:
                            done_by_code = await cart_commands.execute(command, tools, state, user, preview_text)
                        conflict = None if mode == "unresolved" or done_by_code else conflicts.find(user, state["constraints"], parsed)
                        if done_by_code:
                            state["question"] = None
                            planner, reply = "code", done_by_code
                            if "unchanged" in done_by_code.lower() or done_by_code.startswith("I did not"):
                                state["unfulfilled"] = message.strip()[:100]
                        elif offer and conflicts.agrees(message):
                            planner, reply = "code", await conflicts.alternatives(tools, state, user, offer)
                        elif offer and conflicts.declines(message):
                            planner, reply = "code", "Okay, I haven't added anything."
                        elif conflict and (doubt := conflicts.unsure(user, state["constraints"], state.get("provisional", []), parsed)):
                            planner, reply = "code", conflicts.question(conflict, doubt)
                        elif conflict:  # never substitute: say why, and ask before showing anything else
                            state["instead_next"] = True
                            state["unfulfilled"] = message.strip()[:100]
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
                        elif not within_budget():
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
                                # a preview the user already saw stays; one made in this failed turn was never shown
                                if not (pending_before and state["pending"]
                                        and state["pending"].get("confirmation_id") == pending_before.get("confirmation_id")):
                                    state["pending"] = None
                                planner, streamed, reply = "llm-error", False, unavailable(str(error))
                        # A conditional/modification message must never leave the unmodified preview placeable by a bare "yes".
                        if conditional_pending and tools.preview is None:
                            state["pending"] = None
                            if pending_before and not tools.events:  # say what became of it, from the record
                                note = "\n\nThe earlier order preview is withdrawn; nothing is ordered until you confirm a new one."
                                if streamed:
                                    await emit({"type": "text", "delta": note})
                                reply = (reply or "").rstrip() + note
                        elif pending_before and state["pending"] and state["pending"].get("confirmation_id") == pending_before.get("confirmation_id"):
                            # A read-only turn kept the preview: say so, and note whether something else was asked.
                            if tools.preview is None and "?" in (reply or ""):
                                state["pending"]["asked_elsewhere"] = True
                            else:
                                state["pending"].pop("asked_elsewhere", None)
                            if reminder := _preview_reminder(state["pending"], reply or ""):
                                if streamed:
                                    await emit({"type": "text", "delta": reminder})
                                reply = (reply or "").rstrip() + reminder
                    cart_end = await tools.peek_cart()
                    cart_now, cart_total = cart_end["items"], cart_end["total"]
                    held_now = {i["dish_id"]: i["quantity"] for i in cart_now}
                    dish_names |= {i["dish_id"]: i["name"] for i in cart_now}
                    _note_what_left(state, set(held_before), set(held_now), tools.events)
                    if nlu.is_acknowledgement(message):  # "perfect": what is in the cart is accepted
                        state.pop("picked", None)
                    if not held_now or tools.events or (undone_before and state.get("unfulfilled") == undone_before
                                                        and held_now != held_before
                                                        and _settled(state, held_before, held_now, dish_names)):
                        _forget_undone(state)
                    elif state.get("unfulfilled"):
                        meta = state.get("unfulfilled_meta") if state["unfulfilled"] == undone_before else None
                        meta = {"shown": bool(meta and meta["shown"]), "cart": held_now}
                        if tools.preview is not None and state["pending"]:
                            note, meta["shown"] = _left_out(state), True
                            if streamed:
                                await emit({"type": "text", "delta": note})
                            reply = (reply or "").rstrip() + note
                        state["unfulfilled_meta"] = meta
                    calls, actions, ledger = tools.calls, tools.events, tools.ledger
                    outcome = outcomes.collect(ledger, held_before, held_now, actions, unfulfilled=state.get("unfulfilled"),
                                               requested=message.strip()[:200] if nlu.asks_to_edit(message) else None)
                    if outcome.any("unknown"):  # no planner's wording may settle what the record could not
                        state["pending"] = None
                        reply = outcomes.unknown_text(outcome, {"items": cart_now, "total": cart_total})
                        if streamed:
                            await emit({"type": "replace", "text": reply})
                        if planner == "llm" and state.get("history"):
                            state["history"][-1] = {"role": "assistant", "content": reply}
                if planner == "code":  # the model must know what happened while it was not asked
                    state["history"] = [*state.get("history", []), {"role": "user", "content": message},
                                        {"role": "assistant", "content": reply}][-16:]
                if not streamed and reply:
                    await emit({"type": "text", "delta": reply})
            except Exception:
                if current_tools is not None:
                    calls, actions, ledger = current_tools.calls, current_tools.events, current_tools.ledger
                log.exception("chat turn failed")
                state["pending"] = None  # the user may not have seen the preview, so a yes must not count
                outcome = outcomes.collect(ledger, {}, {}, actions)
                if outcome.any("unknown") or outcome.any("committed"):
                    failed = "Something went wrong after a change was sent. Please check your cart and your orders before trying again."
                else:
                    failed = "Something went wrong. No order was placed by this message unless shown above."
                await queue.put({"type": "error", "message": failed})
            if abandoned:
                state["pending"] = None
            save_ok = True
            try:
                save_state(user["id"], conversation_id, state, expected_version=state_version)
            except TwiggyError:
                save_ok = False
                log.warning("conversation save conflicted for %s", conversation_id)
                mutating_tools = (mcp_tools.CART_TOOLS - {"view_cart"}) | {"place_order", "cancel_order"}
                uncertain_codes = {"INTERNAL_ERROR", "CART_CHANGED", "TIMEOUT", "CONNECTION_ERROR", "TRANSPORT_ERROR", "UNKNOWN_OUTCOME"}
                committed_commerce = bool(actions)
                uncertain_commerce = False
                for entry in ledger:
                    name = entry.get("name")
                    if name not in mutating_tools:
                        continue
                    args = entry.get("args")
                    if name == mcp_tools.BATCH and isinstance(args, dict) and args.get("dry_run") is True:
                        continue
                    if entry.get("ok"):
                        committed_commerce = True
                    elif entry.get("code") in uncertain_codes:
                        uncertain_commerce = True
                if committed_commerce:
                    conflict_msg = (
                        "This conversation changed concurrently after your cart or order was updated. "
                        "Please refresh and check your cart or orders before trying again."
                    )
                elif uncertain_commerce:
                    conflict_msg = (
                        "This conversation changed concurrently and a cart or order update may have been applied. "
                        "Please refresh and check your cart or orders before trying again."
                    )
                else:
                    conflict_msg = "This conversation changed concurrently; please refresh and retry."
                await queue.put({"type": "error", "message": conflict_msg})
            await queue.put({"type": "done", "conversation_id": conversation_id, "planner": planner, "tool_calls": calls,
                             "awaiting_confirmation": bool(state["pending"]) and save_ok, "usage": usage,
                             "actions": actions,  # orders actually placed or cancelled by this message
                             "ledger": ledger,    # every tool call attempted, with what became of it
                             "outcome": outcome.to_dict() if outcome else None,  # what the record says was done, and what was not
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
                latest, latest_ver = load_state_with_version(user["id"], conversation_id)
                try:
                    save_state(user["id"], conversation_id, {**latest, "pending": None}, expected_version=latest_ver)
                except TwiggyError:
                    log.warning("could not clear abandoned preview due to concurrent update on %s", conversation_id)
    await task
