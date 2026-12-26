"""Model providers behind one small interface, each using its own native tool calling.

A Conversation holds one turn's messages in the provider's own format. `step()` streams one model
response and returns the tool calls it asked for; `add_results()` hands their results back."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass

import anthropic
import httpx

from ..config import OPENAI_COMPATIBLE, settings
from .model_config import ModelConfig

log = logging.getLogger("twiggy.genie")
MAX_OUTPUT_TOKENS = 4096
ATTEMPTS = 6
TRANSPORT_RETRIES = 2  # a stalled request already waits out its timeout, so keep this small
# Models for which a declined request can be re-run server side on a fallback model.
_FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5",
                    "claude-sonnet-5-6", "claude-sonnet-5-5")


class LLMError(Exception):
    """The model could not be used. The message is safe to show to the user."""


@dataclass
class Call:
    id: str
    name: str
    args: dict | None  # None: the model produced arguments that are not a JSON object


def _clean(schema):
    """Drop JSON-schema decoration that costs tokens and that some providers reject."""
    if isinstance(schema, dict):
        return {k: _clean(v) for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
    return [_clean(v) for v in schema] if isinstance(schema, list) else schema


ANTHROPIC_URL = "https://api.anthropic.com"


def base_url(config: ModelConfig) -> str:
    """Where this connection's requests, and therefore its key, go. The planner and the confirmation classifier both
    ask here, so a key can never reach another provider's address. A user's own connection carries no URL and gets
    its provider's; only the operator's own key follows the operator's proxy setting."""
    if config.base_url:
        return config.base_url.rstrip("/")
    if config.provider == "anthropic":
        return (os.environ.get("ANTHROPIC_BASE_URL", "").strip() if config.source == "server" else "").rstrip("/") or ANTHROPIC_URL
    if config.provider not in OPENAI_COMPATIBLE:
        raise LLMError(f"no address is known for provider '{config.provider}'")
    return OPENAI_COMPATIBLE[config.provider]


class AnthropicConversation:
    def __init__(self, config: ModelConfig, system: str, history: list[dict], user: str, tools: list[dict], usage: dict):
        self.config, self.system, self.usage = config, system, usage
        self.messages = [*history, {"role": "user", "content": user}]
        self.tools = [{"name": t["name"], "description": t["description"], "input_schema": _clean(t["schema"])} for t in tools]
        self.client = anthropic.AsyncAnthropic(api_key=config.api_key, base_url=base_url(config), timeout=60)

    async def step(self, on_text) -> tuple[str, list[Call]]:
        model = self.config.model
        request = {"model": model, "max_tokens": MAX_OUTPUT_TOKENS, "system": self.system, "messages": self.messages,
                   "tools": self.tools}
        if self.config.effort:
            request["output_config"] = {"effort": self.config.effort}
        if model in _FALLBACK_MODELS:
            request.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        try:
            async with self.client.beta.messages.stream(**request) as stream:
                async for event in stream:
                    if event.type == "text":
                        await on_text(event.text)
                message = await stream.get_final_message()
        except anthropic.APIStatusError as error:
            raise LLMError(f"the model API returned HTTP {error.status_code}") from error
        except (anthropic.APIError, ValueError) as error:
            raise LLMError(f"the model API call failed ({type(error).__name__})") from error
        usage = message.usage
        self.usage["prompt_tokens"] += usage.input_tokens + (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
        self.usage["completion_tokens"] += usage.output_tokens
        self.usage["llm_calls"] += 1
        if message.stop_reason == "refusal":
            raise LLMError("the model declined this request")
        if message.stop_reason not in ("tool_use", "end_turn", "stop_sequence"):
            raise LLMError(f"the model stopped early ({message.stop_reason})")  # never run a truncated tool call
        self.messages.append({"role": "assistant", "content": message.content})
        text = "".join(block.text for block in message.content if block.type == "text")
        calls = [Call(b.id, b.name, b.input if isinstance(b.input, dict) else None)
                 for b in message.content if b.type == "tool_use"]
        return text, calls

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": failed}
            for call, content, failed in results]})

    async def close(self) -> None:
        await self.client.close()


class OpenAIConversation:
    """Chat Completions with tool calls: NVIDIA NIM, OpenAI, Gemini, Groq and OpenRouter."""

    def __init__(self, config: ModelConfig, system: str, history: list[dict], user: str, tools: list[dict], usage: dict):
        self.config, self.usage = config, usage
        self.messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user}]
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": _clean(t["schema"])}} for t in tools]
        self.client = httpx.AsyncClient(timeout=60)

    async def step(self, on_text) -> tuple[str, list[Call]]:
        config, ours = self.config, self.config.source == "server"  # extra request fields are the operator's, for their model
        payload = {"model": config.model, "messages": self.messages,
                   "stream": True, "stream_options": {"include_usage": True}}
        if self.tools:
            payload["tools"] = self.tools
        if config.provider == "nvidia":
            payload.update(max_tokens=settings.nvidia_max_tokens, temperature=0.1)  # NIM's own default can cut a tool call short
        if ours and settings.llm_temperature:
            payload["temperature"] = float(settings.llm_temperature)
        if config.effort:
            payload["reasoning_effort"] = config.effort
        if ours:
            payload.update(settings.llm_extra_body)
        url = f"{base_url(config)}/chat/completions"
        headers = {"Authorization": f"Bearer {config.api_key}"}
        shown = False  # once the user has seen words, a retry would repeat them

        async def relay(delta: str) -> None:
            nonlocal shown
            shown = True
            await on_text(delta)

        try:
            for attempt in range(ATTEMPTS):
                try:
                    async with self.client.stream("POST", url, json=payload, headers=headers) as response:
                        if response.status_code in (429, 500, 502, 503, 504, 529) and attempt < ATTEMPTS - 1:  # free tiers throttle often
                            await asyncio.sleep(_retry_delay(response, attempt))
                            continue
                        if response.status_code != 200:
                            raise LLMError(f"the model API returned HTTP {response.status_code}")
                        text, calls = await self._read(response, relay)
                        break
                except httpx.TransportError as error:  # dropped or refused connections, timeouts
                    if shown or attempt >= TRANSPORT_RETRIES:
                        raise
                    log.warning("model connection failed (%s), retrying", type(error).__name__)
                    await asyncio.sleep(2.0 ** attempt)
        except (httpx.HTTPError, json.JSONDecodeError, KeyError, TypeError) as error:
            raise LLMError(f"the model API call failed ({type(error).__name__})") from error
        self.usage["llm_calls"] += 1
        message = {"role": "assistant", "content": text or None}
        if calls:
            message["tool_calls"] = calls
        self.messages.append(message)
        return text, [Call(c["id"], c["function"]["name"], _arguments(c["function"]["arguments"])) for c in calls]

    async def _read(self, response, on_text) -> tuple[str, list]:
        text, calls, usage, finish = "", {}, None, None
        async for line in response.aiter_lines():
            if not line.startswith("data:") or line.strip() == "data: [DONE]":
                continue
            chunk = json.loads(line[5:])
            if chunk.get("error"):
                raise LLMError("the model API reported an error while answering")
            usage = chunk.get("usage") or usage  # some servers repeat a running total: the last one counts
            for choice in chunk.get("choices") or []:
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    text += delta["content"]
                    await on_text(delta["content"])
                for position, part in enumerate(delta.get("tool_calls") or []):
                    index = part.get("index", len(calls) + position)
                    call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    call["id"] = part.get("id") or call["id"] or f"call_{index}"
                    function = part.get("function") or {}
                    name = function.get("name") or ""
                    if name != call["function"]["name"]:  # a few servers resend the whole name with every piece
                        call["function"]["name"] += name
                    call["function"]["arguments"] += function.get("arguments") or ""
                    if part.get("extra_content"):
                        call["extra_content"] = part["extra_content"]  # Gemini thought signatures must be sent back
        if usage:
            self.usage["prompt_tokens"] += usage.get("prompt_tokens") or 0
            self.usage["completion_tokens"] += usage.get("completion_tokens") or 0
        if finish in ("length", "content_filter"):
            raise LLMError(f"the model stopped early ({finish})")  # never run a truncated tool call
        return text, [calls[k] for k in sorted(calls)]

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        self.messages += [{"role": "tool", "tool_call_id": call.id, "content": content} for call, content, _ in results]

    async def close(self) -> None:
        await self.client.aclose()


def _retry_delay(response, attempt: int) -> float:
    try:
        return min(float(response.headers["retry-after"]), 30.0)
    except (KeyError, ValueError):
        return 2.0 ** (attempt + 1)


def _arguments(raw: str) -> dict | None:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def conversation(config: ModelConfig, system: str, history: list[dict], user: str, tools: list[dict], usage: dict):
    if config.provider == "claude_cli":
        from .claude_cli import ClaudeCLIConversation

        return ClaudeCLIConversation(system, history, user, tools, usage, model=config.model, effort=config.effort or "medium")
    cls = AnthropicConversation if config.provider == "anthropic" else OpenAIConversation
    return cls(config, system, history, user, tools, usage)
