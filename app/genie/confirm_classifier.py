"""Narrow, zero-tool structured confirmation classifier for turns with a pending order preview.

This module never executes tools or modifies state. On any invalid output, timeout, or runtime
error it fails closed to AMBIGUOUS so an order can never be placed accidentally.
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from . import claude_cli
from .model_config import ModelConfig

log = logging.getLogger("twiggy.genie")

Classification = Literal[
    "EXPLICIT_CONFIRM",
    "EXPLICIT_DECLINE",
    "CONDITIONAL_OR_MODIFICATION",
    "QUESTION_OR_UNRELATED",
    "AMBIGUOUS",
]

ALLOWED: tuple[Classification, ...] = (
    "EXPLICIT_CONFIRM",
    "EXPLICIT_DECLINE",
    "CONDITIONAL_OR_MODIFICATION",
    "QUESTION_OR_UNRELATED",
    "AMBIGUOUS",
)

JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "classification": {
            "type": "string",
            "enum": list(ALLOWED),
        }
    },
    "required": ["classification"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You are a strict confirmation intent classifier for a food-delivery app.
The user is currently looking at a pending order preview. Classify ONLY the user's latest message into one label:

- EXPLICIT_CONFIRM: Clear, unambiguous, unconditional instruction to place the currently shown pending order NOW
  (English, Hinglish, or Hindi/Devanagari, e.g. "Yes, place it", "Go ahead and order", "All good, please place it",
  "Haan ji, mangwa lo", "हाँ जी, ऑर्डर कर दीजिए", "Done, ab order kar do").
- EXPLICIT_DECLINE: Clear refusal to place the pending order right now (e.g. "No, don't place it", "No, not yet",
  "Abhi mat mangwana", "नहीं, अभी मत मंगाइए", "Cancel this preview").
- CONDITIONAL_OR_MODIFICATION: Conditional approval OR any request to change, add, remove, swap, or adjust the cart
  (e.g. "Yes, but remove the fries first", "Actually, make it two instead", "Looks good, but change the drink").
- QUESTION_OR_UNRELATED: A read-only question about the pending order, menu, fees, delivery, restaurant, or an unrelated
  off-topic remark that does NOT confirm, decline, or request a cart change (e.g. "How much is the total?",
  "Does delivery charge include tax?", "Which restaurant is this from?", "What is 17 times 6?").
- AMBIGUOUS: Weak, hedged, bare acknowledgment, or unclear utterance that does NOT clearly authorize placing an order
  (e.g. "Okay.", "Sure.", "Sounds good.", "Hmm.", "Maybe", "Fine", "Theek hai", "K").

Strict rules:
- When in doubt between EXPLICIT_CONFIRM and AMBIGUOUS, ALWAYS choose AMBIGUOUS.
- A bare "okay", "ok", "sure", "sounds good", "hmm", "fine", or "theek hai" is AMBIGUOUS, never EXPLICIT_CONFIRM.
- Quoted speech, hypotheticals, or questions (containing "?") are never EXPLICIT_CONFIRM.
- Output strictly JSON matching the schema."""

TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class ClassifyResult:
    classification: Classification
    model_actual: str | None = None
    latency_ms: int = 0
    error: str | None = None


def parse_structured(payload: object) -> Classification | None:
    """Strictly validate a parsed JSON object against JSON_SCHEMA."""
    if not isinstance(payload, dict):
        return None
    if set(payload.keys()) != {"classification"}:
        return None
    value = payload.get("classification")
    if not isinstance(value, str) or value not in ALLOWED:
        return None
    return value  # type: ignore[return-value]


def _render_prompt(message: str, pending: dict, history: list[dict]) -> str:
    items = pending.get("items") or []
    summary = ", ".join(f"{qty}x {name}" for name, qty in items) if items else "unknown items"
    recent = [{"role": m["role"], "content": m["content"]} for m in history[-4:]]
    parts = [
        f"Pending preview: {summary} | Total: ₹{pending.get('total', '?')} | "
        f"Restaurant: {pending.get('restaurant_name') or pending.get('restaurant_id') or 'shown above'}",
    ]
    if recent:
        parts.append("Recent context (JSON): " + json.dumps(recent, ensure_ascii=False))
    parts.append(f"Latest user message to classify:\n{message}")
    return "\n\n".join(parts)


def _cli_args(system_file: str, model: str) -> list[str]:
    """Schema-constrained print-mode invocation with zero tools and no session persistence."""
    return [
        "-p",
        "--model", model,
        "--effort", "low",
        "--output-format", "json",
        "--json-schema", json.dumps(JSON_SCHEMA),
        "--system-prompt-file", system_file,
        "--tools", "",
        "--setting-sources", "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]


async def _classify_cli(config: ModelConfig, prompt: str) -> ClassifyResult:
    started = time.perf_counter()
    if config.model not in claude_cli.MODELS:
        return ClassifyResult("AMBIGUOUS", error=f"unsupported model {config.model}")
    work = tempfile.TemporaryDirectory(prefix="twiggy-confirm-")
    process = None
    try:
        system_path = Path(work.name) / "system.txt"
        system_path.write_text(SYSTEM_PROMPT, encoding="utf-8")
        process = await asyncio.create_subprocess_exec(
            *claude_cli.command(),
            *_cli_args(str(system_path), config.model),
            cwd=work.name,
            env=claude_cli.clean_env(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=2 ** 20,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(prompt.encode("utf-8")), TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        if process and process.returncode is None:
            process.kill()
            await process.wait()
        return ClassifyResult("AMBIGUOUS", latency_ms=round((time.perf_counter() - started) * 1000), error="timeout")
    except OSError as exc:
        return ClassifyResult("AMBIGUOUS", latency_ms=round((time.perf_counter() - started) * 1000), error=type(exc).__name__)
    finally:
        try:
            work.cleanup()
        except OSError:
            pass
    latency_ms = round((time.perf_counter() - started) * 1000)
    if process.returncode != 0:
        return ClassifyResult("AMBIGUOUS", latency_ms=latency_ms, error=f"exit_{process.returncode}")
    try:
        envelope = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ClassifyResult("AMBIGUOUS", latency_ms=latency_ms, error="invalid_json_envelope")
    if not isinstance(envelope, dict) or envelope.get("is_error") or envelope.get("subtype") != "success":
        return ClassifyResult("AMBIGUOUS", latency_ms=latency_ms, error="cli_error_result")
    models_used = sorted(envelope.get("modelUsage") or {})
    if any(not m.startswith(config.model) for m in models_used):
        return ClassifyResult("AMBIGUOUS", latency_ms=latency_ms, error=f"model_mismatch:{models_used}")
    model_actual = models_used[0] if models_used else None
    structured = envelope.get("structured_output")
    label = parse_structured(structured)
    if label is None:
        raw_result = envelope.get("result")
        if isinstance(raw_result, str):
            try:
                label = parse_structured(json.loads(raw_result))
            except ValueError:
                label = None
    if label is None:
        return ClassifyResult("AMBIGUOUS", model_actual=model_actual, latency_ms=latency_ms, error="schema_validation_failed")
    return ClassifyResult(label, model_actual=model_actual, latency_ms=latency_ms)


async def _classify_api(config: ModelConfig, prompt: str) -> ClassifyResult:
    """Zero-tool structured JSON classification for API-key providers; fails closed to AMBIGUOUS."""
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            if config.provider == "anthropic":
                response = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={"x-api-key": config.api_key, "anthropic-version": "2023-06-01"},
                    json={
                        "model": config.model,
                        "max_tokens": 64,
                        "system": SYSTEM_PROMPT,
                        "messages": [{"role": "user", "content": prompt}],
                        "output_config": {"format": {"type": "json_schema", "schema": JSON_SCHEMA}},
                    },
                )
                response.raise_for_status()
                body = response.json()
                text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
                label = parse_structured(json.loads(text))
                model_actual = body.get("model")
            else:
                base = (config.base_url or "https://api.openai.com/v1").rstrip("/")
                response = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {config.api_key}"},
                    json={
                        "model": config.model,
                        "max_tokens": 64,
                        "temperature": 0,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {"name": "confirmation_classification", "strict": True, "schema": JSON_SCHEMA},
                        },
                    },
                )
                response.raise_for_status()
                body = response.json()
                text = (body["choices"][0]["message"].get("content") or "").strip()
                label = parse_structured(json.loads(text))
                model_actual = body.get("model")
    except Exception as exc:
        log.warning("confirmation classifier failed closed (%s)", type(exc).__name__)
        return ClassifyResult("AMBIGUOUS", latency_ms=round((time.perf_counter() - started) * 1000), error=type(exc).__name__)
    latency_ms = round((time.perf_counter() - started) * 1000)
    if label is None:
        return ClassifyResult("AMBIGUOUS", model_actual=model_actual, latency_ms=latency_ms, error="schema_validation_failed")
    return ClassifyResult(label, model_actual=model_actual, latency_ms=latency_ms)


async def classify(config: ModelConfig, message: str, pending: dict, history: list[dict] | None = None) -> ClassifyResult:
    """Classify a user message against a pending order preview. Always fails closed to AMBIGUOUS."""
    if not pending or config is None or config.problem():
        return ClassifyResult("AMBIGUOUS", error="unavailable")
    prompt = _render_prompt(message, pending, history or [])
    if config.provider == "claude_cli":
        return await _classify_cli(config, prompt)
    return await _classify_api(config, prompt)
