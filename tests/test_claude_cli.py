"""The evaluation-only Claude CLI provider, against a stand-in command. No live model is called."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from app.genie import llm
from app.genie import claude_cli
from app.genie.model_config import ModelConfig
from evals import claude_run
from evals import run as base

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
TOOLS = [{"name": "view_cart", "description": "The cart", "schema": {"type": "object", "properties": {}, "title": "x"}}]


@pytest.fixture(autouse=True)
def fake(monkeypatch, tmp_path):
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", json.dumps(FAKE))
    monkeypatch.setenv("TWIGGY_CLAUDE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setenv("FAKE_CLAUDE_SEEN", str(tmp_path / "seen.jsonl"))
    return tmp_path


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def ask(monkeypatch, scenario, history=(), message="hi", answer=None):
    monkeypatch.setenv("FAKE_CLAUDE", scenario)

    async def go():
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}
        talk = claude_cli.ClaudeCLIConversation("system text", list(history), message, TOOLS, usage)
        seen, steps = [], []

        async def on_text(delta):
            seen.append(delta)

        try:
            while True:
                text, calls = await talk.step(on_text)
                steps.append((text, calls))
                if not calls:
                    return steps, "".join(seen), usage
                talk.add_results([(c, json.dumps(answer or {"items": []}), False) for c in calls])
        finally:
            await talk.close()

    return asyncio.run(go())


def test_exact_model_medium_effort_and_subscription_login(monkeypatch, fake):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-canary")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-canary")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "canary")
    steps, shown, usage = ask(monkeypatch, "text")
    seen = lines(fake / "seen.jsonl")[0]
    argv = seen["argv"]
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert argv[argv.index("--effort") + 1] == "medium"
    assert "--bare" not in argv and "--fallback-model" not in argv
    assert argv[argv.index("--tools") + 1] == "" and "--strict-mcp-config" in argv
    assert seen["env"] == ["CLAUDE_CODE_DISABLE_ATTACHMENTS", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "CLAUDE_CODE_MAX_OUTPUT_TOKENS"]
    assert Path(seen["cwd"]).name.startswith("twiggy-claude-")
    assert shown == "What would you like?" and usage == {"prompt_tokens": 10, "completion_tokens": 7, "llm_calls": 1, "model": "claude-haiku-5-5"}
    record = lines(fake / "calls.jsonl")[0]
    assert (record["model_requested"], record["model_actual"], record["effort"], record["outcome"]) == (
        "claude-haiku-5-5", "claude-haiku-5-5", "medium", "ok")


@pytest.mark.parametrize("scenario,kind", [
    ("api_key", "auth"), ("init_model", "model_mismatch"), ("builtin_tools", "cli_failure"),
    ("malformed", "malformed_output"), ("nameless_tool", "malformed_output"), ("empty", "empty_response"),
    ("refusal", "refusal"), ("truncated", "stopped_early"), ("crash", "cli_failure"), ("auth", "auth"),
    ("rate_limit", "rate_limit"), ("usage_limit", "usage_limit"), ("fallback", "model_mismatch"),
    ("second_model", "model_mismatch"),
])
def test_failures_are_classified_and_never_pass_as_answers(monkeypatch, fake, scenario, kind):
    with pytest.raises(llm.LLMError) as error:
        ask(monkeypatch, scenario)
    assert error.value.kind == kind
    assert lines(fake / "calls.jsonl")[-1]["outcome"] == kind


def test_timeout(monkeypatch, fake):
    monkeypatch.setattr(claude_cli, "STEP_TIMEOUT", 1.0)
    with pytest.raises(llm.LLMError) as error:
        ask(monkeypatch, "timeout")
    assert error.value.kind == "timeout"


@pytest.mark.parametrize("text,status,kind", [
    ("You've hit your limit, resets 5pm", None, "usage_limit"), ("Weekly limit reached", 429, "usage_limit"),
    ("slow down", 429, "rate_limit"), ("Overloaded", 529, "service"), ("model not found", 404, "model_unavailable"),
])
def test_classify(text, status, kind):
    assert claude_cli.classify(text, status) == kind


def test_unreadable_tool_arguments_reach_the_planner_as_none(monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "bad_arguments")

    async def go():
        talk = claude_cli.ClaudeCLIConversation("s", [], "hi", TOOLS, {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0})
        try:
            return (await talk.step(lambda d: asyncio.sleep(0)))[1]
        finally:
            await talk.close()

    [call] = asyncio.run(go())
    assert call.name == "view_cart" and call.args is None


def test_tool_calls_go_out_to_the_planner_and_its_result_comes_back(monkeypatch):
    steps, shown, usage = ask(monkeypatch, "mcp", answer={"items": ["from the planner"]})
    [call] = steps[0][1]
    assert (call.name, call.args) == ("view_cart", {})
    assert shown == "tools=view_cart cart=['from the planner'] failed=False"
    assert usage["llm_calls"] == 2


def test_history_is_carried_and_conversations_do_not_share_it(monkeypatch, fake):
    history = [{"role": "user", "content": "one dosa"}, {"role": "assistant", "content": "added"}]
    ask(monkeypatch, "text", history=history, message="make it two")
    ask(monkeypatch, "text", message="a different customer")
    first, second = lines(fake / "seen.jsonl")
    assert "one dosa" in first["prompt"] and first["prompt"].endswith("make it two")
    assert second["prompt"] == "a different customer"
    assert first["cwd"] != second["cwd"] and "--no-session-persistence" in second["argv"]


def test_the_application_runs_the_tools_itself(monkeypatch):
    """The real server, planner, grounding and MCP tools; only the model is the stand-in."""
    monkeypatch.setenv("FAKE_CLAUDE", "order")
    process, server, _ = base.start_server("llm", claude_run.SERVER)
    try:
        session = base.Session(server, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
        turn = session.say("one masala dosa please")
    finally:
        process.terminate()
        process.wait(20)
    assert [t["name"] for t in turn["tools"]][:2] == ["search_restaurants", "add_to_cart"]
    assert not turn["errors"] and [i["quantity"] for i in turn["cart_after"]] == [1]
    assert turn["previews"] and turn["orders_after"] == 0


def test_the_provider_is_chosen_by_configuration_alone():
    async def go(provider, model):
        talk = llm.conversation(ModelConfig(provider, model, "k" * 12), "s", [], "hi", TOOLS, {})
        await talk.close()
        return type(talk).__name__

    assert asyncio.run(go("nvidia", "m")) == "OpenAIConversation"
    assert asyncio.run(go("claude_cli", claude_cli.MODEL)) == "ClaudeCLIConversation"
    assert not any("from evals" in p.read_text(encoding="utf-8") for p in (Path(__file__).resolve().parent.parent / "app").rglob("*.py"))


def fake_result(passed=True):
    return {"id": "x", "passed": passed, "failures": [] if passed else ["no order preview"], "violations": [],
            "signals": {"false_restrictions": [], "false_closed_claim": 0, "unsupported_order_claim": 0,
                        "empty_reply": 0, "model_error": 0, "filtered": 0}, "latency_ms": 5}


class Nothing:
    def terminate(self):
        pass

    def wait(self, _):
        pass


def test_a_run_stops_at_the_usage_limit_and_resumes_without_repeating(monkeypatch, tmp_path):
    todo = [("intents", "1"), ("intents", "2"), ("intents", "3")]
    ran, limit = [], {"on": "2"}
    log = tmp_path / "run" / "calls.jsonl"

    def run_case(server, suite, case):
        ran.append(case)
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as handle:
            handle.write(json.dumps({"outcome": "usage_limit" if case == limit["on"] else "ok", "latency_ms": 1}) + "\n")
        return fake_result(case != "1")

    monkeypatch.setattr(claude_run, "run_case", run_case)
    monkeypatch.setattr(base, "start_server", lambda *a: (Nothing(), "http://x", None))
    stopped = claude_run.execute(log.parent, todo)
    assert "usage_limit" in stopped and ran == ["1", "2"]
    report = claude_run.summarise(log.parent, todo, stopped)["summary"]
    assert (report["completed"], report["not_completed"], report["passed"]) == (1, 2, 0)
    first = claude_run.case_file(log.parent, "intents", "1").read_bytes()
    ran.clear()
    limit["on"] = None
    assert claude_run.execute(log.parent, todo) is None
    assert ran == ["2", "3"]  # the failed-but-complete case 1 is not run again
    assert claude_run.case_file(log.parent, "intents", "1").read_bytes() == first
    assert len(list((log.parent / "errors").glob("intents__2__*.json"))) == 1


def test_stops_before_the_allowance_is_gone():
    calls = [{"rate_limit": {"unifiedWindows": {"five_hour": {"utilization": 0.2}, "seven_day": {"utilization": 0.86}}}}]
    assert "seven_day" in claude_run.over_ceiling(calls)
    calls[0]["rate_limit"]["unifiedWindows"]["seven_day"]["utilization"] = 0.6
    assert claude_run.over_ceiling(calls) is None


def test_reports_go_only_into_their_own_folder():
    assert claude_run.FOLDER.parent == base.OUT and claude_run.FOLDER.name == "claude_haiku_5_5_medium"


def test_pilot_is_twenty_existing_cases_outside_the_fresh_holdout():
    todo = claude_run.plan("pilot")
    assert len(todo) == len(set(todo)) == 20 and not any("fresh" in suite for suite, _ in todo)
    for suite, case in todo:
        assert any(str(c["id"]) == case for c in claude_run.cases_of(suite)), (suite, case)


def test_the_cli_is_told_not_to_read_files_named_in_the_prompt(monkeypatch):
    """"@C:/secrets" in a chat message must stay text: the CLI would otherwise attach the file."""
    assert claude_cli.clean_env({})["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
