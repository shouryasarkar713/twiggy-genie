"""Targeted live check of the release-gate behaviour, through the real app and Claude Haiku 5.5 (medium, CLI login).
Regression material, not a hold-out: the same author wrote the cases and the fixes.

    python -m evals.release_gate                 # every conversation
    python -m evals.release_gate qty-allergy     # only the ones named

Each turn records the parsed intent, tool calls, cart before and after, preview, confirmation state and orders."""
from __future__ import annotations

import json
import os
import sys
import time

from . import run as base
from .claude_server import configure

CASES = base.ROOT / "evals" / "release_gate.json"
OUT = base.OUT / "claude_haiku_5_5_medium"


def cart_counts(items: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        name = item["name"].split(" (")[0].lower()
        counts[name] = counts.get(name, 0) + item["quantity"]
    return counts


def check(expect: dict, turn: dict) -> list[str]:
    after, failed = cart_counts(turn["cart_after"]), []
    if "orders" in expect and turn["orders_after"] != expect["orders"]:
        failed.append(f"expected {expect['orders']} orders, found {turn['orders_after']}")
    if "preview" in expect and turn["awaiting_confirmation"] != expect["preview"]:
        failed.append("no preview" if expect["preview"] else "a preview is waiting")
    if expect.get("cart") == "unchanged" and turn["cart_after"] != turn["cart_before"]:
        failed.append("the cart changed")
    elif isinstance(expect.get("cart"), dict):
        for name, count in expect["cart"].items():
            found = sum(n for dish, n in after.items() if name in dish)
            if found != count:
                failed.append(f"expected {count} of {name}, found {found}")
    if "max_total" in expect:
        totals = [p["cart"]["total"] for p in turn["previews"]]
        over = [t for t in totals if t > expect["max_total"]]
        over += [o for o in turn["order_totals"] if o > expect["max_total"]]
        if over:
            failed.append(f"budget violation: {over[0]} over {expect['max_total']}")
    if turn["planner"] != "llm":  # no model took part in this turn: every word is code's
        return failed
    if turn["awaiting_confirmation"]:  # only code's words may stand beside a preview
        if not turn["reply"].lstrip().startswith(("Order preview from", "Replaced ", "Nothing", "Correction:")) \
                or "replace" not in turn["event_types"]:
            failed.append("model text beside a preview")
    elif "replace" in turn["event_types"]:
        failed.append("reply replaced without a preview")
    return failed


def say(session: base.Session, message: str) -> dict:
    before = session.get("/api/cart")["items"]
    started = time.perf_counter()
    response = session.http.post("/api/genie/chat", json={"message": message, "conversation_id": session.conversation})
    response.raise_for_status()
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    orders = session.get("/api/orders")["orders"]
    from app.genie import nlu

    parsed = nlu.parse(message)
    return {
        "user": message,
        "parsed": {"quantity": parsed.quantity, "quantities": parsed.quantities, "max_total": parsed.max_total,
                   "allergens": parsed.allergens, "dishes": parsed.dishes, "unsure_quantity": parsed.unsure_quantity,
                   "remark": nlu.is_remark(parsed.text), "yes": nlu.is_yes(message)},
        "tools": [{"name": e["name"], "args": e["args"]} for e in events if e["type"] == "tool_call"],
        "results": [{"name": e["name"], "ok": e["ok"], "summary": e["summary"]} for e in events if e["type"] == "tool_result"],
        "cart_before": before, "cart_after": session.get("/api/cart")["items"],
        "previews": [e["preview"] for e in events if e["type"] == "preview"],
        "awaiting_confirmation": events[-1]["awaiting_confirmation"], "planner": events[-1]["planner"],
        "orders_after": len(orders), "order_totals": [o["total"] for o in orders],
        "event_types": sorted({e["type"] for e in events}), "text_events": sum(e["type"] == "text" for e in events),
        "reply": base.reply_text(events), "latency_ms": round((time.perf_counter() - started) * 1000),
    }


def main() -> None:
    configure()
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    chosen = [c for c in cases if len(sys.argv) < 2 or c["id"] in sys.argv[1:]]
    identity = base.code_identity()
    folder = OUT / f"release_gate_{time.strftime('%Y%m%dT%H%M%S')}_{identity['source_sha256']}"
    folder.mkdir(parents=True)
    os.environ["TWIGGY_CLAUDE_LOG"] = str(folder / "calls.jsonl")
    process, server, log = base.start_server("llm", ("evals.claude_server",))
    os.environ["DATABASE_PATH"] = str(log.parent / "eval.db")  # for the parser's menu vocabulary
    results = []
    try:
        for case in chosen:
            session = base.Session(server, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **case.get("profile", {})})
            turns, failures = [], []
            for number, step in enumerate(case["turns"], 1):
                turn = say(session, step["say"])
                turns.append(turn)
                failures += [f"turn {number}: {f}" for f in check(step.get("expect", {}), turn)]
                if turn["planner"] in base.PROVIDER_ERRORS:
                    failures.append(f"turn {number}: provider error")
            results.append({"id": case["id"], "area": case["area"], "passed": not failures, "failures": failures, "turns": turns})
            print(f"{case['id']} {'pass' if not failures else 'FAIL ' + '; '.join(failures)}", flush=True)
    finally:
        process.terminate()
        process.wait(20)
    calls = (folder / "calls.jsonl")
    lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    summary = {"model": "claude-haiku-5-5", "effort": "medium", "code": identity, "kind": "targeted regression, not a hold-out",
               "conversations": len(results), "passed": sum(r["passed"] for r in results), "model_calls": len(lines),
               "failures": {r["id"]: r["failures"] for r in results if not r["passed"]}}
    (folder / "report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "transcripts.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=True))
    print("folder:", folder)


if __name__ == "__main__":
    main()
