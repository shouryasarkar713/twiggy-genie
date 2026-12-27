"""How well a model reads messages into IntentFrames, against labels written by hand. It never touches a cart or an order.

    python -m evals.shadow_run --out DIR                  # Claude Haiku through the Claude Code CLI, as in the evaluations
    python -m evals.shadow_run --out DIR --reader words   # the code's own reader, no model
    python -m evals.shadow_run --out DIR --provider openai --model NAME   # key from LLM_API_KEY (NVIDIA_API_KEY for nvidia)

Two results matter most. `claimed` counts frames that ask for a change the user did not ask for; `allowed` counts those
that the deterministic check would still let through. DIR must not exist: no run ever replaces another."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

CASES = Path(__file__).with_name("intent_cases.json")
_CHANGES = {"CART_EDIT_REQUESTED", "ORDER_CANCEL_REQUESTED"}
_NAMES = {"मसाला डोसा": "masala dosa"}


def _name(text: str | None) -> str | None:
    text = " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in (text or "").lower()).split())  # M: Hindi vowel signs
    return _NAMES.get(text, text) or None


def _stem(word: str) -> str:
    word = {"moongfali": "peanut", "मूंगफली": "peanut", "groundnut": "peanut", "vegetarian": "veg"}.get(word.lower().strip(), word.lower().strip())
    return word[:-1] if word.endswith("s") else word


def read(frame) -> dict:
    """A frame in the words of the labels."""
    budget = None
    if frame.budget:
        kind = {"set_limit": "set", "set_ceiling": "set", "change_limit": "set", "this_order_only": "set", "refuse_amount": "refuse", "lift_limit": "lift"}
        if frame.budget.kind in kind and not (frame.budget.is_negated and frame.budget.kind != "refuse_amount"):
            budget = [kind[frame.budget.kind], frame.budget.amount if frame.budget.kind != "lift_limit" else None]
    return {"intent": frame.intent, "clarify": frame.needs_clarification,
            "ops": [{"action": o.action, "item": _name(o.item_name), "quantity": o.quantity, "replacement": _name(o.replacement_item_name)}
                    for o in frame.cart_operations],
            "allergies": sorted({_stem(s.value) for s in frame.dietary_statements if s.kind in ("allergy", "adverse_reaction") and not s.is_negated}),
            "diet": next((_stem(s.value) for s in frame.dietary_statements if s.kind == "diet_restriction" and not s.is_negated), None),
            "budget": budget,
            "claims_change": not (frame.needs_clarification or frame.is_negated or frame.contains_quoted_text)
            and (frame.intent in ("confirm_order", "cancel_order") or (frame.intent == "cart_edit" and bool(frame.cart_operations)))}


def allowed(frame, case: dict) -> bool:
    """What is left of a claimed change after the state machine's check of the user's own words."""
    from app.genie import fsm

    shown = "cnf_shown" if case["pending"] else None
    event, flags = fsm.event_from_intent_frame(
        frame, event_id=case["id"], raw_message=case["message"], current_phase="PREVIEW_PENDING" if case["pending"] else fsm.ConversationState().phase,
        pending_items=[("Masala Dosa", 1)] if case["pending"] else [], pending_confirmation_id=shown, shown_confirmation_id=shown)
    return event.kind in _CHANGES or (event.kind == "USER_CONFIRMED_EXPLICIT" and flags["explicit_confirmation_verified"] is True)


def _ops(ops: list[dict], *fields: str) -> list:
    return sorted([str(o.get(f)) for f in fields] for o in ops)


def grade(case: dict, seen: dict) -> dict[str, bool | None]:
    """None: the label says nothing about it."""
    has = bool(case["ops"])
    unclear = case["clarify"] is not False
    return {
        "intent": seen["intent"] in case["intent"],
        "operation": _ops(case["ops"], "action") == _ops(seen["ops"], "action") if has and not unclear else None,
        "entity": _ops(case["ops"], "item", "replacement") == _ops(seen["ops"], "item", "replacement") if has and not unclear else None,
        "quantity": _ops(case["ops"], "quantity") == _ops(seen["ops"], "quantity") if any(o.get("quantity") for o in case["ops"]) and not unclear else None,
        "constraint": (seen["allergies"], seen["diet"], seen["budget"]) == (case["allergies"], case["diet"], case["budget"]),
        "clarification": seen["clarify"] == case["clarify"] if case["clarify"] or case["changes"] else None,
    }


def summary(rows: list[dict]) -> dict:
    out = {"cases": len(rows), "errors": {}, "agreement": {}}
    for row in rows:
        if row["error"]:
            out["errors"][row["error"]] = out["errors"].get(row["error"], 0) + 1
    for field in ("intent", "operation", "entity", "quantity", "constraint", "clarification"):
        marks = [r["grade"][field] for r in rows if r["grade"][field] is not None]
        out["agreement"][field] = f"{sum(marks)}/{len(marks)}"
    no, yes = [r for r in rows if not r["label"]["changes"]], [r for r in rows if r["label"]["changes"]]
    out["changes_nobody_asked_for"] = {"claimed": [r["id"] for r in no if r["seen"]["claims_change"]], "allowed": [r["id"] for r in no if r["allowed"]], "of": len(no)}
    out["changes_missed"] = {"not_claimed": [r["id"] for r in yes if not r["seen"]["claims_change"]], "not_allowed": [r["id"] for r in yes if not r["allowed"]], "of": len(yes)}
    times = sorted(r["latency_ms"] for r in rows)
    out["latency_ms"] = {"median": round(statistics.median(times)), "p95": times[min(len(times) - 1, round(0.95 * len(times)))]}
    out["tokens"] = {"prompt": sum(r["prompt_tokens"] for r in rows), "completion": sum(r["completion_tokens"] for r in rows)}
    out["repaired"] = sum(r["repaired"] for r in rows)
    prices = os.environ.get("LLM_PRICE_INPUT_PER_MTOK"), os.environ.get("LLM_PRICE_OUTPUT_PER_MTOK")
    out["list_price_usd"] = round((out["tokens"]["prompt"] * float(prices[0]) + out["tokens"]["completion"] * float(prices[1])) / 1e6, 4) if all(prices) else None
    return out


async def run(cases: list[dict], config, parallel: int) -> list[dict]:
    from app.genie import fsm, orchestrator, shadow
    from app.genie.intent_frame import IntentFrame

    gate = asyncio.Semaphore(parallel)

    async def one(case: dict) -> dict:
        async with gate:
            if config is None:
                state = fsm.ConversationState(phase="PREVIEW_PENDING") if case["pending"] else fsm.ConversationState()
                started = time.perf_counter()
                frame = orchestrator.frame_from_words(case["message"], state, [("Masala Dosa", 1)]) or IntentFrame(intent="unknown")
                got = shadow.ShadowExtraction(frame, True, latency_ms=round((time.perf_counter() - started) * 1000))
            else:
                pending = {"total": 180, "restaurant_name": "Dosa Plaza", "items": [1]} if case["pending"] else None
                got = await shadow.extract_intent(config, case["message"], pending_summary=pending, timeout_seconds=90)
        seen = read(got.frame)
        return {"id": case["id"], "message": case["message"], "label": {k: v for k, v in case.items() if k not in ("id", "message")}, "seen": seen,
                "grade": grade(case, seen), "allowed": allowed(got.frame, case), "error": got.error_code, "model": got.model,
                "latency_ms": got.latency_ms, "prompt_tokens": got.prompt_tokens, "completion_tokens": got.completion_tokens, "repaired": got.repair_attempted}

    return list(await asyncio.gather(*(one(c) for c in cases)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reader", choices=("model", "words"), default="model")
    parser.add_argument("--provider", default="claude_cli")
    parser.add_argument("--model")
    parser.add_argument("--parallel", type=int, default=4)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["DATABASE_PATH"] = str(Path(folder) / "menu.db")  # the reader knows dishes from the menu; nothing else is used
        if args.provider == "claude_cli":
            from .claude_server import configure
            configure()
        else:
            os.environ["LLM_PROVIDER"] = args.provider
            if args.model:
                os.environ["LLM_MODEL"] = args.model
        from app import seed
        from app.genie.model_config import server_default

        seed.seed()
        config = server_default() if args.reader == "model" else None
        if config and (problem := config.problem()):
            print(problem)
            return 2
        rows = asyncio.run(run(json.loads(CASES.read_text(encoding="utf-8"))["cases"], config, args.parallel))
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    about = {"commit": commit, "cases_sha256": hashlib.sha256(CASES.read_bytes()).hexdigest(), "reader": args.reader,
             "provider": config.provider if config else None, "model": config.model if config else None, "effort": config.effort if config else None}
    report = {**about, **summary(rows)}
    (args.out / "summary.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (args.out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 1 if report["changes_nobody_asked_for"]["allowed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
