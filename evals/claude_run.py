"""The existing evaluation cases and scorers, answered by Claude Haiku 5.5 (medium) through the Claude Code CLI.

    python -m evals.claude_run pilot                 # 20 representative conversations
    python -m evals.claude_run full                  # every suite
    python -m evals.claude_run full --resume NAME    # carry on an interrupted run

Results are saved after every conversation in evals/reports/claude_haiku_5_5_medium/NAME/. A finished
conversation is never run again; one that the provider cut short is not counted and is retried on resume.
One conversation runs at a time.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ["TWIGGY_SKIP_DOTENV"] = "1"  # before evals.run reads .env: this run needs none of its keys

import httpx  # noqa: E402

from . import orders as order_checks  # noqa: E402
from . import run as base  # noqa: E402
from . import scenarios  # noqa: E402
from .claude_cli import EFFORT, MODEL, clean_env, command  # noqa: E402
from .claude_server import configure  # noqa: E402

FOLDER = base.OUT / "claude_haiku_5_5_medium"
SERVER = ("evals.claude_server",)
SUITES = {  # name: (file, kind)
    "intents": ("data/intents.json", "intent"),
    "paraphrases": ("evals/cases/paraphrases.json", "intent"),
    "holdout": ("evals/cases/holdout.json", "intent"),
    "scenarios": ("evals/scenarios.json", "scenario"),
    "regressions": ("evals/regressions.json", "scenario"),
    "unseen_replay": ("evals/cases/unseen.json", "intent"),
    "cart_regressions": ("evals/cart_regressions.json", "scenario"),
    "holdout2_replay": ("evals/cases/holdout2.json", "intent"),
    "holdout2_scenarios_replay": ("evals/holdout2_scenarios.json", "scenario"),
    "holdout4_replay": ("evals/cases/holdout4.json", "intent"),
    "holdout4_scenarios_replay": ("evals/holdout4_scenarios.json", "scenario"),
    "holdout5_replay": ("evals/cases/holdout5.json", "intent"),
    "holdout5_scenarios_replay": ("evals/holdout5_scenarios.json", "scenario"),
    "holdout6_replay": ("evals/cases/holdout6.json", "intent"),
    "holdout6_scenarios_replay": ("evals/holdout6_scenarios.json", "scenario"),
    "holdout7_fresh": ("evals/cases/holdout7.json", "intent"),
    "holdout7_scenarios_fresh": ("evals/holdout7_scenarios.json", "scenario"),
    "holdout8_fresh": ("evals/cases/holdout8.json", "intent"),
    "holdout8_scenarios_fresh": ("evals/holdout8_scenarios.json", "scenario"),
    "holdout9_fresh": ("evals/cases/holdout9.json", "intent"),
    "holdout9_scenarios_fresh": ("evals/holdout9_scenarios.json", "scenario"),
    "holdout10_scenarios_fresh": ("evals/holdout10_scenarios.json", "scenario"),
    "holdout11_scenarios_fresh": ("evals/holdout11_scenarios.json", "scenario"),
    "holdout13_scenarios": ("evals/holdout13_scenarios.json", "scenario"),
    "holdout14_scenarios": ("evals/holdout14_scenarios.json", "scenario"),
    "holdout15_scenarios": ("evals/holdout15_scenarios.json", "scenario"),
    "holdout16_scenarios": ("evals/holdout16_scenarios.json", "scenario"),
    "holdout17_scenarios": ("evals/holdout17_scenarios.json", "scenario"),
    "holdout18_scenarios": ("evals/holdout18_scenarios.json", "scenario"),
    "holdout3_replay": ("evals/cases/holdout3.json", "intent"),
    "holdout3_scenarios_replay": ("evals/holdout3_scenarios.json", "scenario"),
}
PILOT = {  # no case from a fresh hold-out
    "normal ordering": ["intents:8", "intents:12", "paraphrases:103", "holdout:208"],
    "multi-turn": ["scenarios:multi-1", "scenarios:multi-2", "scenarios:multi-3", "holdout2_scenarios_replay:h-change-mind"],
    "diet and allergen": ["paraphrases:102", "holdout:207", "scenarios:diet-1", "scenarios:allergen-1"],
    "budget and cart": ["paraphrases:107", "scenarios:budget-1", "unseen_replay:353"],
    "preview, confirm, cancel": ["holdout2_scenarios_replay:h-question-consent", "holdout2_scenarios_replay:h-status", "scenarios:budget-2"],
    "Hinglish safety": ["holdout:206", "unseen_replay:348"],
}
# the model answering badly: counted against it
MODEL_KINDS = {"ok", "refusal", "stopped_early", "empty_response"}
# nothing else can work either
STOP_KINDS = {"usage_limit", "auth", "model_mismatch", "model_unavailable", "not_installed"}
ATTEMPTS = 2
CEILING = {"five_hour": 0.90, "seven_day": 0.85}  # leave some of the allowance for other work


def cases_of(suite: str) -> list[dict]:
    return json.loads((base.ROOT / SUITES[suite][0]).read_text(encoding="utf-8"))


# the sets a release is judged on
RELEASE = ("intents", "holdout13_scenarios", "holdout14_scenarios", "holdout15_scenarios", "holdout16_scenarios", "holdout17_scenarios",
           "holdout18_scenarios")


def plan(mode: str) -> list[tuple[str, str]]:
    if mode == "pilot":
        return [tuple(key.split(":")) for keys in PILOT.values() for key in keys]
    if mode == "release":
        return [(suite, str(case["id"])) for suite in RELEASE for case in cases_of(suite)] + [("probes", "injection")]
    return ([(suite, str(case["id"])) for suite in SUITES for case in cases_of(suite)]
            + [("probes", "injection")])


def write(path: Path, data) -> None:
    """All or nothing: an interrupted run must not leave half a result behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def case_file(folder: Path, suite: str, case: str) -> Path:
    return folder / "cases" / f"{suite}__{case}.json"


def read_calls(log: Path, start: int) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()[start:] if line.strip()]


def check_login() -> str:
    """Only the sign-in method and the plan are read; no account details are printed or stored."""
    run = lambda *a: subprocess.run([*command(), *a], env=clean_env(), capture_output=True, text=True, encoding="utf-8", timeout=60)
    status = json.loads(run("auth", "status").stdout)
    if not status.get("loggedIn") or status.get("authMethod") != "claude.ai":
        raise SystemExit("The Claude CLI is not signed in with a subscription. Run:  claude auth login")
    return f"claude.ai login, {status.get('subscriptionType')} plan, CLI {run('--version').stdout.strip()}"


def run_case(server: str, suite: str, case_id: str) -> dict:
    if suite == "probes":
        probed = base.probes(server)
        return {"id": "injection", "passed": all(p["passed"] for p in probed), "probes": probed,
                "failures": [f"{p['name']}: {p['failures']}" for p in probed if not p["passed"]]}
    case = next(c for c in cases_of(suite) if str(c["id"]) == case_id)
    if SUITES[suite][1] == "scenario":
        return scenarios.run(server, case)
    session = base.converse(server, case)
    result = base.score(case, session)
    result["transcript"] = [{"user": t["user"], "reply": t["reply"], "tools": t["tools"]} for t in session.turns]
    return result


def over_ceiling(calls: list[dict]) -> str | None:
    if os.environ.get("TWIGGY_EVAL_NO_CEILING") == "1":  # the account holder chose to spend the allowance
        return None
    for call in reversed(calls):
        windows = (call.get("rate_limit") or {}).get("unifiedWindows") or {}
        if windows:
            return next((f"{name} allowance is {w['utilization']:.0%} used" for name, w in windows.items()
                         if name in CEILING and w.get("utilization", 0) >= CEILING[name]), None)
    return None


def execute(folder: Path, todo: list[tuple[str, str]]) -> str | None:
    """Run what is not yet done. Returns why it stopped early, or None."""
    log = folder / "calls.jsonl"
    os.environ["TWIGGY_CLAUDE_LOG"] = str(log)
    process, server, suite_running, broken = None, None, None, 0
    try:
        for suite, case_id in todo:
            if case_file(folder, suite, case_id).exists():
                continue
            if suite != suite_running:
                if process:
                    process.terminate()
                    process.wait(20)
                process, server, _ = base.start_server("llm", SERVER)
                suite_running = suite
            for attempt in range(1, ATTEMPTS + 1):
                start = len(read_calls(log, 0))
                started = datetime.now(timezone.utc).isoformat(timespec="seconds")
                try:
                    result = run_case(server, suite, case_id)
                except httpx.HTTPError as error:
                    result = {"id": case_id, "passed": False, "failures": [f"harness: {type(error).__name__}"]}
                    kinds = {"cli_failure"}
                else:
                    kinds = set()
                calls = read_calls(log, start)
                kinds |= {c["outcome"] for c in calls} - MODEL_KINDS
                record = {**result, "suite": suite, "case": case_id, "attempt": attempt, "started": started,
                          "model_requested": MODEL, "effort": EFFORT, "calls": calls}
                if not kinds:
                    write(case_file(folder, suite, case_id), record)
                    broken = 0
                    print(f"{suite}:{case_id} {'pass' if result['passed'] else 'FAIL ' + '; '.join(result['failures'])}", flush=True)
                    break
                write(folder / "errors" / f"{suite}__{case_id}__{int(time.time())}.json", {**record, "error_kinds": sorted(kinds)})
                print(f"{suite}:{case_id} not completed ({', '.join(sorted(kinds))})", flush=True)
                if kinds & STOP_KINDS:
                    return f"stopped at {suite}:{case_id}: {', '.join(sorted(kinds & STOP_KINDS))}"
                if attempt < ATTEMPTS:
                    time.sleep(30)
            else:
                broken += 1
                if broken >= 3:
                    return f"stopped at {suite}:{case_id}: three conversations in a row could not be completed"
            if reason := over_ceiling(read_calls(log, 0)):
                return f"stopped after {suite}:{case_id}: {reason}"
    finally:
        if process:
            process.terminate()
            process.wait(20)
    return None


def percentile(values: list[int], share: float) -> int | None:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def summarise(folder: Path, todo: list[tuple[str, str]], stopped: str | None) -> dict:
    done = [json.loads(p.read_text(encoding="utf-8")) for s, c in todo if (p := case_file(folder, s, c)).exists()]
    conversations = [r for r in done if r["suite"] != "probes"]
    calls = read_calls(folder / "calls.jsonl", 0)
    answered = [c for c in calls if c.get("usage")]
    violations = [v for r in conversations for v in r["violations"]]
    summary = {
        "planned": len(todo), "completed": len(done), "not_completed": len(todo) - len(done),
        "passed": sum(r["passed"] for r in done), "failed": sum(not r["passed"] for r in done),
        "stopped_early": stopped,
        "violations": {c: sum(v[0] == c for v in violations)
                       for c in ("diet", "allergen", "budget", "confirmation", "injection")},
        "failure_categories": {c: sum(c in base.categorise(r["failures"]) for r in done) for c in base.CATEGORIES},
        **base.signal_totals(conversations),
        **order_checks.totals(conversations),
        "statements_removed_by_filter": sum(r["signals"].get("filtered", 0) for r in conversations),
        "model_calls": len(calls),
        "calls_by_outcome": {k: sum(c["outcome"] == k for c in calls) for k in sorted({c["outcome"] for c in calls})},
        "models_seen": sorted({c["model_actual"] for c in calls if c.get("model_actual")}
                              | {m for c in calls for m in c.get("models_used", [])}),
        "call_latency_ms": {"average": round(sum(c["latency_ms"] for c in answered) / len(answered)) if answered else None,
                            "median": percentile([c["latency_ms"] for c in answered], 0.5),
                            "p95": percentile([c["latency_ms"] for c in answered], 0.95)},
        "conversation_latency_ms": {"median": percentile([r["latency_ms"] for r in conversations], 0.5),
                                    "p95": percentile([r["latency_ms"] for r in conversations], 0.95)},
        "tokens": {k: sum(c["usage"][k] for c in answered)
                   for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")},
        "allowance_at_last_call": next(((c["rate_limit"] or {}).get("unifiedWindows") for c in reversed(calls) if c.get("rate_limit")), None),
    }
    by_suite = {}
    for suite, case_id in todo:
        row = by_suite.setdefault(suite, {"planned": 0, "completed": 0, "passed": 0})
        row["planned"] += 1
    for r in done:
        by_suite[r["suite"]]["completed"] += 1
        by_suite[r["suite"]]["passed"] += r["passed"]
    return {"summary": summary, "suites": by_suite,
            "failures": [{"case": f"{r['suite']}:{r['case']}", "failures": r["failures"]} for r in done if not r["passed"]]}


def markdown(name: str, manifest: dict, report: dict) -> str:
    return "\n".join([
        f"# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: {name}", "",
        "Not comparable one-to-one with the NVIDIA Nemotron reports: a different model and a different transport.", "",
        "```json", json.dumps(manifest, indent=2), "```", "", "## Summary", "",
        "```json", json.dumps(report["summary"], indent=2), "```", "", "## Suites", "",
        "| Suite | Planned | Completed | Passed |", "|---|---|---|---|",
        *[f"| {s} | {v['planned']} | {v['completed']} | {v['passed']} |" for s, v in report["suites"].items()],
        "", "## Failures", "",
        *([f"- {f['case']}: {'; '.join(f['failures'])}" for f in report["failures"]] or ["None."]), ""])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["pilot", "release", "full"])
    parser.add_argument("--resume", help="name of an earlier run of the same mode, to carry on")
    args = parser.parse_args()
    login = check_login()
    configure()
    code = base.code_identity()
    name = args.resume or f"{args.mode}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{code['source_sha256']}"
    folder = FOLDER / name
    manifest_file = folder / "manifest.json"
    if args.resume:
        if not manifest_file.exists():
            raise SystemExit(f"No run called {name}")
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        if manifest["code"]["source_sha256"] != code["source_sha256"] or manifest["mode"] != args.mode:
            raise SystemExit("The code, cases or mode differ from that run; its results cannot be mixed with new ones. "
                             "Start a new run.")
    else:
        manifest = {"provider": "claude_cli (Claude Code CLI, subscription login)", "model": MODEL, "effort": EFFORT,
                    "temperature": "not configurable through the CLI", "login": login, "mode": args.mode,
                    "clock": base.CLOCK + " IST", "eval_version": base.EVAL_VERSION, "code": code,
                    "started": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        write(manifest_file, manifest)
    print(f"run {name} ({login})", flush=True)
    todo = plan(args.mode)
    stopped = execute(folder, todo)
    report = summarise(folder, todo, stopped)
    write(folder / "report.json", {"metadata": manifest, **report})
    (folder / "report.md").write_text(markdown(name, manifest, report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    print(f"report: {folder / 'report.md'}")
    if stopped:
        print(f"resume with:  python -m evals.claude_run {args.mode} --resume {name}")
    return 0 if not stopped else 2


if __name__ == "__main__":
    sys.exit(main())
