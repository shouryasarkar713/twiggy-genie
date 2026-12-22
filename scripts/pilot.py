"""Identical small task set through the real Genie agent for each candidate model.

    python scripts/pilot.py MODEL_ID [MODEL_ID ...]   # writes evals/reports/pilot_<name>.json"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals import run, scenarios  # noqa: E402

INTENTS = (1, 4, 8)  # constrained search, needs a question, order preview
SCENARIOS = ("multi-1", "multi-2", "allergen-2")  # "make it two", cart change, stated allergy

all_scenarios = json.loads((ROOT / "evals" / "scenarios.json").read_text(encoding="utf-8"))
for model in sys.argv[1:]:
    os.environ["LLM_MODEL"] = model
    process, server, log = run.start_server("env")
    results = []
    try:
        for intent in [i for i in run.INTENTS if i["id"] in INTENTS]:
            try:
                results.append(run.score(intent, run.converse(server, intent)))
            except Exception as error:
                results.append({"id": intent["id"], "passed": False, "failures": [type(error).__name__], "violations": [],
                                "latency_ms": 0, "tool_calls": 0, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}})
            print(model, results[-1]["id"], "pass" if results[-1]["passed"] else results[-1]["failures"], flush=True)
        for scenario in [s for s in all_scenarios if s["id"] in SCENARIOS]:
            try:
                results.append(scenarios.run(server, scenario))
            except Exception as error:
                results.append({"id": scenario["id"], "passed": False, "failures": [type(error).__name__], "violations": [],
                                "latency_ms": 0, "tool_calls": 0, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}})
            print(model, results[-1]["id"], "pass" if results[-1]["passed"] else results[-1]["failures"], flush=True)
    finally:
        process.terminate()
        process.wait(20)
    name = run.free_name("pilot_" + model.split("/")[-1])
    run.OUT.mkdir(parents=True, exist_ok=True)
    (run.OUT / f"{name}.json").write_text(json.dumps({"model": model, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    tokens = sum(r["usage"]["prompt_tokens"] + r["usage"]["completion_tokens"] for r in results)
    print(f"== {model}: {sum(r['passed'] for r in results)}/{len(results)} passed, {sum(len(r['violations']) for r in results)} violations, "
          f"{sum(r['latency_ms'] for r in results) / 1000:.0f}s total, {tokens} tokens, "
          f"{sum(r['usage']['llm_calls'] for r in results)} model calls; server log {log}", flush=True)
