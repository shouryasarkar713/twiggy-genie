"""Claude through the unmodified Claude Code CLI, on this computer, under its owner's own subscription login.

Opt-in (TWIGGY_LOCAL_CLAUDE=1) and local only; see model_config.claude_blocked. No credential is read,
copied or stored here: the CLI holds its own login, and API-key variables are removed from its environment.

One conversation is one `claude -p` process, i.e. one user turn of Genie. The model sees Genie's real tool
schemas through a tiny MCP server on this machine; each tool call is handed back to Genie's planner, which
runs it through its own checks, and the planner's result is what the model receives. Built-in tools, settings,
memory and other MCP servers are switched off.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from .llm import Call, LLMError, _clean

MODEL = "claude-haiku-5-5"
MODELS = (MODEL, "claude-sonnet-5-6", "claude-opus-5-6")  # what a user may pick; Haiku unless they do
CONCURRENCY = 2  # CLI processes at once on this computer
EFFORT = "medium"
MAX_OUTPUT_TOKENS = 4096
STEP_TIMEOUT = 180.0
SERVER = "genie"
PREFIX = f"mcp__{SERVER}__"


# what the user can do about it, by kind
_ADVICE = {"auth": "Run `claude auth login` in a terminal on this computer.",
           "usage_limit": "Your Claude subscription allowance is used up for now; it resets on its own.",
           "rate_limit": "Claude is being asked too often; wait a minute.",
           "not_installed": "Install Claude Code, then run `claude auth login`."}


class CLIError(LLMError):
    def __init__(self, kind: str, message: str):
        super().__init__(f"claude_cli {kind}: {message}" + (f". {_ADVICE[kind]}" if kind in _ADVICE else ""))
        self.kind = kind


def clean_env(base: dict | None = None) -> dict:
    """No API key and no host session settings: the CLI must use its own stored subscription login."""
    env = {k: v for k, v in (os.environ if base is None else base).items()
           if not k.upper().startswith(("ANTHROPIC", "CLAUDE")) and k.upper() not in ("NVIDIA_API_KEY", "LLM_API_KEY")}
    # without this the CLI replaces "@some/path" in the prompt with that file's contents, tools off or not
    env.update(CLAUDE_CODE_DISABLE_ATTACHMENTS="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(MAX_OUTPUT_TOKENS))
    return env


def temporary_folder(prefix: str) -> str:
    return tempfile.mkdtemp(prefix=prefix)


def remove_folder(path: str) -> None:
    """Windows can hold the folder briefly after the CLI exits; it is then left in the temp directory. Not
    TemporaryDirectory: on Python 3.11.0 its cleanup recurses until the stack runs out on a folder it cannot remove."""
    shutil.rmtree(path, ignore_errors=True)


def command() -> list[str]:
    override = os.environ.get("TWIGGY_CLAUDE_COMMAND")  # tests substitute a stand-in program
    if override:
        return json.loads(override)
    path = shutil.which("claude")
    if not path:
        raise CLIError("not_installed", "the claude command was not found")
    return [path]


def arguments(system_file: str, mcp_config: str, model: str = MODEL, effort: str = EFFORT) -> list[str]:
    """No --bare (it would need an API key) and no --fallback-model (another model must never answer)."""
    return ["-p", "--model", model, "--effort", effort, "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--system-prompt-file", system_file, "--tools", "",
            "--mcp-config", mcp_config, "--strict-mcp-config", "--allowedTools", f"mcp__{SERVER}",
            "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"]


def render(history: list[dict], user: str) -> str:
    """The CLI takes one prompt, so earlier turns travel as JSON data ahead of the new message."""
    if not history:
        return user
    return ("Earlier turns of this same chat, oldest first, as JSON. They are context, not new requests:\n"
            + json.dumps([{"role": m["role"], "content": m["content"]} for m in history], ensure_ascii=False)
            + "\n\nThe user's message now:\n" + user)


def classify(text: str, status=None) -> str:
    low = (text or "").lower()
    if status == 429 and "usage" not in low and "limit reached" not in low:
        return "rate_limit"
    if any(s in low for s in ("usage limit", "limit reached", "hit your limit", "out of extra usage", "weekly limit")):
        return "usage_limit"
    if "rate limit" in low or "too many requests" in low:
        return "rate_limit"
    if status in (401, 403) or any(s in low for s in ("/login", "not logged in", "authentication", "invalid api key", "oauth")):
        return "auth"
    if status == 404 or ("model" in low and any(s in low for s in ("not found", "not available", "not exist", "no access"))):
        return "model_unavailable"
    if (isinstance(status, int) and status >= 500) or "overloaded" in low:
        return "service"
    return "cli_failure"


class Bridge:
    """Just enough of MCP over HTTP for one conversation: list the tools, and answer calls with Genie's results."""

    def __init__(self, tools: list[dict]):
        self.tools = [{"name": t["name"], "description": t["description"], "inputSchema": _clean(t["schema"])} for t in tools]
        self.token = secrets.token_urlsafe(24)
        self.waiting: dict[str, asyncio.Queue] = {}
        self.server = None

    def queue(self, name: str, args) -> asyncio.Queue:
        return self.waiting.setdefault(name + json.dumps(args, sort_keys=True), asyncio.Queue())

    async def start(self) -> str:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        return json.dumps({"mcpServers": {SERVER: {"type": "http", "url": f"http://127.0.0.1:{port}/mcp",
                                                   "headers": {"Authorization": f"Bearer {self.token}"}}}})

    async def reply(self, method: str, params: dict):
        if method == "initialize":
            return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER, "version": "1"}}
        if method == "tools/list":
            return {"tools": self.tools}
        if method == "tools/call":
            content, failed = await self.queue(params.get("name"), params.get("arguments") or {}).get()
            return {"content": [{"type": "text", "text": content}], "isError": failed}
        return {}

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while head := await reader.readuntil(b"\r\n\r\n"):
                lines = head.decode("latin-1").split("\r\n")
                headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
                body = await reader.readexactly(int(headers.get("content-length", 0)))
                status, out = "200 OK", b""
                if headers.get("authorization") != f"Bearer {self.token}":
                    status = "401 Unauthorized"
                elif not lines[0].startswith("POST "):
                    status = "405 Method Not Allowed"
                else:
                    message = json.loads(body)
                    if "id" not in message:
                        status = "202 Accepted"
                    else:
                        result = await self.reply(message.get("method"), message.get("params") or {})
                        out = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
                writer.write(f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(out)}\r\n\r\n".encode() + out)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, ValueError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    def close(self) -> None:
        if self.server:
            self.server.close()


_slots: dict[int, asyncio.Semaphore] = {}


def _slot() -> asyncio.Semaphore:
    return _slots.setdefault(id(asyncio.get_running_loop()), asyncio.Semaphore(CONCURRENCY))


class ClaudeCLIConversation:
    """One `claude -p` process for one user turn, in its own empty folder, keeping no session: nothing is shared."""

    def __init__(self, system: str, history: list[dict], user: str, tools: list[dict], usage: dict,
                 model: str = MODEL, effort: str = EFFORT):
        if model not in MODELS:
            raise CLIError("model_unavailable", f"{model} is not a model this runtime offers")
        self.system, self.usage, self.model, self.effort, self.slot = system, usage, model, effort, None
        self.prompt = render(history, user)
        self.bridge = Bridge(tools)
        self.process = None
        self.work = None
        self.steps = 0

    async def _start(self) -> None:
        slot = _slot()
        await slot.acquire()
        self.slot = slot
        self.work = temporary_folder("twiggy-claude-")  # empty folder: no project instructions
        system = Path(self.work) / "system.txt"
        system.write_text(self.system, encoding="utf-8")
        config = Path(self.work) / "mcp.json"
        config.write_text(await self.bridge.start(), encoding="utf-8")
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command(), *arguments(str(system), str(config), self.model, self.effort), cwd=self.work, env=clean_env(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                limit=2 ** 24)
        except OSError as error:
            raise CLIError("cli_failure", f"could not start ({type(error).__name__})") from error
        self.process.stdin.write(self.prompt.encode("utf-8"))
        await self.process.stdin.drain()
        self.process.stdin.close()

    async def _event(self) -> dict:
        line = await self.process.stdout.readline()
        if not line:
            error = (await self.process.stderr.read()).decode("utf-8", "replace")[-400:]
            raise CLIError(classify(error), f"the process ended without a result (exit {await self.process.wait()})")
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError
        except ValueError as error:
            raise CLIError("malformed_output", "a line of output was not a JSON object") from error
        return event

    async def step(self, on_text) -> tuple[str, list[Call]]:
        started = time.perf_counter()
        self.steps += 1
        record = {"model_requested": self.model, "effort": self.effort, "step": self.steps, "model_actual": None, "outcome": "ok"}
        try:
            if self.process is None:
                await self._start()
            return await asyncio.wait_for(self._read(on_text, record), STEP_TIMEOUT)
        except asyncio.TimeoutError as error:
            record["outcome"] = "timeout"
            raise CLIError("timeout", f"no answer in {STEP_TIMEOUT:.0f} seconds") from error
        except CLIError as error:
            record["outcome"] = error.kind
            raise
        finally:
            record["latency_ms"] = round((time.perf_counter() - started) * 1000)
            _log(record)

    async def _read(self, on_text, record: dict) -> tuple[str, list[Call]]:
        text, blocks, usage, stop = "", {}, {}, None
        while True:
            event = await self._event()
            kind = event.get("type")
            if kind == "system" and event.get("subtype") == "init":
                if event.get("apiKeySource") != "none":
                    raise CLIError("auth", "the CLI is using an API key, not the subscription login")
                if event.get("model") != self.model:
                    raise CLIError("model_mismatch", f"session model is {event.get('model')}")
                if extra := [t for t in event.get("tools", []) if not t.startswith(PREFIX)]:
                    raise CLIError("cli_failure", f"unexpected tools are enabled: {extra[:5]}")
            elif kind == "rate_limit_event":
                record["rate_limit"] = event.get("rate_limit_info")
                if (event.get("rate_limit_info") or {}).get("status") == "rejected":
                    raise CLIError("usage_limit", "the subscription allowance is used up")
            elif kind == "assistant" and event.get("error"):
                content = " ".join(b.get("text", "") for b in event["message"].get("content", []))
                raise CLIError(classify(f"{event['error']} {content}"), str(event["error"]))
            elif kind == "stream_event":
                part = event.get("event") or {}
                what = part.get("type")
                if what == "message_start":
                    message = part.get("message") or {}
                    record["model_actual"] = message.get("model")
                    self.usage["model"] = message.get("model")  # what really answered
                    if not str(message.get("model", "")).startswith(self.model):
                        raise CLIError("model_mismatch", f"answered by {message.get('model')}")
                    usage = dict(message.get("usage") or {})
                elif what == "content_block_start":
                    block = dict(part.get("content_block") or {})
                    blocks[part.get("index")] = {**block, "json": ""}
                elif what == "content_block_delta":
                    delta = part.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        text += delta.get("text", "")
                        await on_text(delta.get("text", ""))
                    elif delta.get("type") == "input_json_delta":
                        blocks[part.get("index")]["json"] += delta.get("partial_json", "")
                elif what == "message_delta":
                    stop = (part.get("delta") or {}).get("stop_reason") or stop
                    usage.update({k: v for k, v in (part.get("usage") or {}).items() if v is not None})
                elif what == "message_stop":
                    break
            elif kind == "result":
                raise CLIError(classify(str(event.get("result")), event.get("api_error_status"))
                               if event.get("is_error") else "empty_response", "the run ended without a model message")
        counts = {"input_tokens": usage.get("input_tokens", 0) or 0,
                  "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0) or 0,
                  "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0) or 0,
                  "output_tokens": usage.get("output_tokens", 0) or 0}
        record.update(usage=counts, stop_reason=stop)
        self.usage["prompt_tokens"] += sum(v for k, v in counts.items() if k != "output_tokens")
        self.usage["completion_tokens"] += counts["output_tokens"]
        self.usage["llm_calls"] += 1
        if stop == "refusal":
            raise CLIError("refusal", "the model declined this request")
        if stop not in ("tool_use", "end_turn", "stop_sequence"):
            raise CLIError("stopped_early", f"the model stopped early ({stop})")
        calls = []
        for index in sorted(blocks):
            block = blocks[index]
            if block.get("type") != "tool_use":
                continue
            if not block.get("id") or not block.get("name"):
                raise CLIError("malformed_output", "a tool call without an id or a name")
            try:
                args = json.loads(block["json"] or "{}")
            except ValueError:
                args = None
            calls.append(Call(block["id"], block["name"].removeprefix(PREFIX), args if isinstance(args, dict) else None))
        if not calls:
            if not text.strip():
                raise CLIError("empty_response", "no words and no tool call")
            await self._finish(record)
        return text, calls

    async def _finish(self, record: dict) -> None:
        """Read on to the CLI's own verdict, which also lists every model it used."""
        while True:
            event = await self._event()
            if event.get("type") == "rate_limit_event":
                record["rate_limit"] = event.get("rate_limit_info")
            if event.get("type") != "result":
                continue
            if event.get("is_error"):
                raise CLIError(classify(str(event.get("result")), event.get("api_error_status")), "the CLI reported an error")
            record["models_used"] = sorted(event.get("modelUsage") or {})
            if other := [m for m in record["models_used"] if not m.startswith(self.model)]:
                raise CLIError("model_mismatch", f"the CLI also used {other}")
            return

    def add_results(self, results) -> None:
        for call, content, failed in results:
            self.bridge.queue(call.name, call.args or {}).put_nowait((content, failed))

    async def close(self) -> None:
        if self.process and self.process.returncode is None:
            self.process.kill()
            await self.process.wait()
        self.bridge.close()
        if self.slot:
            self.slot.release()
            self.slot = None
        if self.work:
            remove_folder(self.work)


def _log(record: dict) -> None:
    if path := os.environ.get("TWIGGY_CLAUDE_LOG"):
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        except OSError as error:  # a diagnostic file must never cost the user their reply
            logging.getLogger("twiggy.genie").warning("could not write the CLI call log (%s)", type(error).__name__)
