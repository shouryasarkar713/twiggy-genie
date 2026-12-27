"""Explicit provider capability metadata for Twiggy's configured LLM adapters.

Does NOT assume that JSON Schema, JSON-object mode, and prompt-only JSON are interchangeable.
`verified_live_structured` records honestly whether structured extraction has been verified
against the live API (currently False for every provider until live contract tests run).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from ..config import settings

TransportKind = Literal["anthropic", "openai_compatible", "claude_cli"]
StructuredOutputMode = Literal["json_schema_strict", "json_object", "prompt_json", "cli_json_schema"]


@dataclass(frozen=True)
class ProviderCapability:
    provider: str
    transport: TransportKind
    structured_mode: StructuredOutputMode
    supports_strict_json_schema: bool
    supports_json_object: bool
    supports_streaming: bool
    supports_tool_calling: bool
    verified_live_structured: bool
    verified_live_chat: bool
    notes: str


PROVIDER_CAPABILITIES: dict[str, ProviderCapability] = {
    "openai": ProviderCapability(
        provider="openai",
        transport="openai_compatible",
        structured_mode="json_schema_strict",
        supports_strict_json_schema=True,
        supports_json_object=True,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=False,
        notes="Chat Completions supports response_format type=json_schema strict=true on supported models. Mocked tests only in this repo.",
    ),
    "anthropic": ProviderCapability(
        provider="anthropic",
        transport="anthropic",
        structured_mode="json_schema_strict",
        supports_strict_json_schema=True,
        supports_json_object=False,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=False,
        notes="Messages API uses output_config.format.type=json_schema (as in confirm_classifier.py). Mocked tests only in this repo.",
    ),
    "gemini": ProviderCapability(
        provider="gemini",
        transport="openai_compatible",
        structured_mode="json_object",
        supports_strict_json_schema=False,
        supports_json_object=True,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=False,
        notes="Uses OpenAI-compat endpoint with response_format type=json_object; strict json_schema support varies by Gemini model version. Local Pydantic validation always required.",
    ),
    "groq": ProviderCapability(
        provider="groq",
        transport="openai_compatible",
        structured_mode="json_object",
        supports_strict_json_schema=False,
        supports_json_object=True,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=False,
        notes="Default model llama-3.3-70b-versatile supports json_object mode, not strict json_schema on all Groq tiers. Local Pydantic validation always required.",
    ),
    "openrouter": ProviderCapability(
        provider="openrouter",
        transport="openai_compatible",
        structured_mode="json_object",
        supports_strict_json_schema=False,
        supports_json_object=True,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=False,
        notes="OpenRouter routes to heterogeneous upstream models; strict json_schema cannot be assumed universally. Uses json_object + local Pydantic validation.",
    ),
    "nvidia": ProviderCapability(
        provider="nvidia",
        transport="openai_compatible",
        structured_mode="json_schema_strict",
        supports_strict_json_schema=True,
        supports_json_object=True,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=False,
        verified_live_chat=True,
        notes="Live chat verified per docs/AI_CONNECTIONS.md; confirm_classifier.py uses response_format json_schema strict=true. NIM grammar support may vary by hosted model.",
    ),
    "claude_cli": ProviderCapability(
        provider="claude_cli",
        transport="claude_cli",
        structured_mode="cli_json_schema",
        supports_strict_json_schema=True,
        supports_json_object=False,
        supports_streaming=True,
        supports_tool_calling=True,
        verified_live_structured=True,
        verified_live_chat=True,
        notes="Uses local `claude -p --json-schema` (zero tools, clean env, apiKeySource=='none'). Live chat verified per docs/AI_CONNECTIONS.md; IntentFrame extraction run live with claude-haiku-5-5 (evals/shadow_run.py, 48 messages, 2026-12-27).",
    ),
}


def capability_for(provider: str) -> ProviderCapability | None:
    """Return capability metadata for a configured provider, or None if unsupported.

    Never substitutes another provider.
    """
    return PROVIDER_CAPABILITIES.get((provider or "").strip().lower())


def output_limit(config) -> int:
    """Output tokens allowed for one structured answer. A model that thinks first spends them before it writes."""
    return settings.nvidia_max_tokens if config.provider == "nvidia" else settings.structured_max_tokens


def chat_options(config, max_tokens: int | None = None, temperature: float | None = None) -> dict:
    """The limit in the words of this provider. OpenAI's reasoning models refuse `max_tokens` and any set temperature."""
    limit = max_tokens or output_limit(config)
    if config.provider == "openai":
        return {"max_completion_tokens": limit}
    return {"max_tokens": limit} | ({} if temperature is None else {"temperature": temperature})


def response_format(config, name: str, schema: dict) -> tuple[dict, str]:
    """(request field, text to add to the system prompt) for a JSON answer, in the mode this provider supports."""
    capability = capability_for(config.provider)
    if capability and capability.structured_mode == "json_schema_strict":
        return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}, ""
    return {"type": "json_object"}, f"\n\nReturn only one JSON object that follows this JSON Schema:\n{json.dumps(schema)}"
