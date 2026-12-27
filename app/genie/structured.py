"""Reusable structured JSON extraction over Twiggy's existing provider configuration.

Routes requests exclusively through `llm.base_url(config)` and `claude_cli` helpers, validates
every output locally with Pydantic, allows at most one bounded validation-repair attempt,
never silently switches providers or models, and redacts credentials from errors and logs.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import settings
from . import claude_cli, llm
from .intent_frame import IntentFrame, IntentFrameWire
from .model_config import ModelConfig
from .providers import StructuredOutputMode, capability_for

log = logging.getLogger("twiggy.genie.structured")

T = TypeVar("T", bound=BaseModel)

DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_MAX_TOKENS = 1024
MAX_ALLOWED_REPAIRS = 1
_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_SECRET_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-+/=]+|"
    r"(?<![A-Za-z0-9])(?:sk[-_][A-Za-z0-9._\-]{8,}|"
    r"nvapi[-_][A-Za-z0-9._\-]{8,}|"
    r"AIza[A-Za-z0-9._\-]{8,}|"
    r"gsk_[A-Za-z0-9._\-]{8,}|"
    r"xai[-_][A-Za-z0-9._\-]{8,}|"
    r"eyJ[A-Za-z0-9._\-]{10,}))"
)


def redact_secrets(text: str, config: ModelConfig | None = None) -> str:
    """Remove credentials, bearer tokens, and key-like substrings from error or log text."""
    cleaned = str(text or "")
    if config and config.api_key:
        cleaned = cleaned.replace(config.api_key, "[REDACTED]")
    return _SECRET_RE.sub("[REDACTED]", cleaned)


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    ok: bool
    value: T | None = None
    error_code: str | None = None
    error_message: str | None = None
    provider: str | None = None
    model_requested: str | None = None
    model_actual: str | None = None
    structured_mode: StructuredOutputMode | None = None
    repair_attempted: bool = False
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


_ANTHROPIC_UNSUPPORTED_KEYWORDS = frozenset({
    "default",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "maxItems",
})


def _prepare_openai_strict_schema(schema: object) -> object:
    """Adapt a JSON Schema for OpenAI-style `strict: true` structured outputs.

    Every object with `properties` must declare `additionalProperties: false` and list
    every property key in `required`. Default values are stripped for strict compatibility.
    Full validation (defaults, bounds, lengths) still runs locally via Pydantic.
    """
    if isinstance(schema, list):
        return [_prepare_openai_strict_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict = {}
    for k, v in schema.items():
        if k == "default":
            continue
        if k == "$defs" and isinstance(v, dict):
            out[k] = {dn: _prepare_openai_strict_schema(dv) for dn, dv in v.items()}
        else:
            out[k] = _prepare_openai_strict_schema(v)
    if isinstance(out.get("properties"), dict):
        out["additionalProperties"] = False
        out["required"] = sorted(out["properties"].keys())
    return out


def _prepare_anthropic_schema(schema: object) -> object:
    """Strip JSON Schema keywords rejected by Anthropic's native structured-output parser.

    Value bounds and length/item limits remain strictly enforced locally via Pydantic.
    """
    if isinstance(schema, list):
        return [_prepare_anthropic_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict = {}
    for k, v in schema.items():
        if k in _ANTHROPIC_UNSUPPORTED_KEYWORDS:
            continue
        if k == "minItems" and v not in (0, 1):
            continue
        out[k] = _prepare_anthropic_schema(v)
    return out


def prepare_wire_schema(schema: dict, *, transport: str, mode: StructuredOutputMode) -> dict:
    """Return a provider-compatible wire JSON Schema without weakening local Pydantic validation."""
    cleaned = _strip_titles(schema)
    assert isinstance(cleaned, dict)
    if transport == "openai_compatible" and mode == "json_schema_strict":
        prepared = _prepare_openai_strict_schema(cleaned)
    elif transport in ("anthropic", "claude_cli") and mode in ("json_schema_strict", "cli_json_schema"):
        prepared = _prepare_anthropic_schema(cleaned)
    else:
        prepared = cleaned
    assert isinstance(prepared, dict)
    return prepared


def _extract_json_object(raw_text: str) -> tuple[object | None, str | None]:
    text = (raw_text or "").strip()
    if not text:
        return None, "empty response text"
    try:
        parsed = json.loads(text)
    except ValueError:
        match = _FENCE_RE.search(text)
        if not match:
            return None, "response is not valid JSON"
        try:
            parsed = json.loads(match.group(1))
        except ValueError:
            return None, "fenced JSON block is invalid"
    if not isinstance(parsed, dict):
        return None, "expected a JSON object"
    return parsed, None


def _is_retryable_validation_error(code: str) -> bool:
    return code in ("INVALID_JSON", "VALIDATION_ERROR")


def _cli_args(system_file: str, model: str, schema: dict, *, effort: str = "low") -> list[str]:
    return [
        "-p",
        "--model", model,
        "--effort", effort,
        "--output-format", "stream-json",
        "--verbose",
        "--json-schema", json.dumps(schema),
        "--system-prompt-file", system_file,
        "--tools", "",
        "--strict-mcp-config",
        "--setting-sources", "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]


def _parse_cli_events(output: str) -> list[dict]:
    try:
        whole = json.loads(output)
    except ValueError:
        whole = [json.loads(line) for line in output.splitlines() if line.strip()]
    return [e for e in (whole if isinstance(whole, list) else [whole]) if isinstance(e, dict)]


def _strip_titles(schema: object) -> object:
    if isinstance(schema, dict):
        return {k: _strip_titles(v) for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]
    return schema


async def _call_anthropic(
    client: httpx.AsyncClient,
    config: ModelConfig,
    system_prompt: str,
    user_prompt: str,
    schema: dict,
    mode: StructuredOutputMode,
    max_tokens: int,
) -> tuple[str | None, str | None, str | None, int, int, str | None]:
    """Return (text, model_actual, error_code, in_tokens, out_tokens, error_msg)."""
    body_req: dict = {
        "model": config.model,
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    output_config: dict = {}
    if mode == "json_schema_strict":
        output_config["format"] = {"type": "json_schema", "schema": schema}
    if config.effort:
        output_config["effort"] = config.effort
    if output_config:
        body_req["output_config"] = output_config
    response = await client.post(
        f"{llm.base_url(config)}/v1/messages",
        headers={"x-api-key": config.api_key, "anthropic-version": "2023-06-01"},
        json=body_req,
    )
    if response.status_code != 200:
        code = "AUTH_ERROR" if response.status_code in (401, 403) else f"HTTP_{response.status_code}"
        return None, None, code, 0, 0, f"provider returned HTTP {response.status_code}"
    body = response.json()
    if not isinstance(body, dict):
        return None, None, "INVALID_PROVIDER_RESPONSE", 0, 0, "provider response JSON was not an object"
    used = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    in_tok = int(used.get("input_tokens") or 0)
    out_tok = int(used.get("output_tokens") or 0)
    stop_reason = body.get("stop_reason")
    model_actual = body.get("model") if isinstance(body.get("model"), str) else None
    if stop_reason == "refusal":
        return None, model_actual, "PROVIDER_REFUSAL", in_tok, out_tok, "provider refused request"
    if stop_reason not in (None, "end_turn"):
        return None, model_actual, "TRUNCATED_RESPONSE", in_tok, out_tok, f"stopped early ({stop_reason})"
    content = body.get("content")
    if content is not None and not isinstance(content, list):
        return None, model_actual, "INVALID_PROVIDER_RESPONSE", in_tok, out_tok, "provider content was not a list"
    text = "".join(b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text")
    return text, model_actual, None, in_tok, out_tok, None


async def _call_openai_compat(
    client: httpx.AsyncClient,
    config: ModelConfig,
    system_prompt: str,
    user_prompt: str,
    schema: dict,
    schema_name: str,
    mode: StructuredOutputMode,
    max_tokens: int,
) -> tuple[str | None, str | None, str | None, int, int, str | None]:
    payload: dict = {
        "model": config.model,
        "max_tokens": settings.nvidia_max_tokens if config.provider == "nvidia" and max_tokens == DEFAULT_MAX_TOKENS else max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if config.source == "server" and settings.llm_temperature:
        payload["temperature"] = float(settings.llm_temperature)
    if config.effort:
        payload["reasoning_effort"] = config.effort
    if config.source == "server" and settings.llm_extra_body:
        payload.update(settings.llm_extra_body)
    if mode == "json_schema_strict":
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        }
    elif mode == "json_object":
        payload["response_format"] = {"type": "json_object"}
    response = await client.post(
        f"{llm.base_url(config)}/chat/completions",
        headers={"Authorization": f"Bearer {config.api_key}"},
        json=payload,
    )
    if response.status_code != 200:
        code = "AUTH_ERROR" if response.status_code in (401, 403) else f"HTTP_{response.status_code}"
        return None, None, code, 0, 0, f"provider returned HTTP {response.status_code}"
    body = response.json()
    if not isinstance(body, dict):
        return None, None, "INVALID_PROVIDER_RESPONSE", 0, 0, "provider response JSON was not an object"
    model_actual = body.get("model") if isinstance(body.get("model"), str) else None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None, model_actual, "EMPTY_RESPONSE", 0, 0, "provider returned no choices"
    choice = choices[0]
    if not isinstance(choice, dict):
        return None, model_actual, "INVALID_PROVIDER_RESPONSE", 0, 0, "provider choice was not an object"
    used = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    in_tok = int(used.get("prompt_tokens") or 0)
    out_tok = int(used.get("completion_tokens") or 0)
    finish_reason = choice.get("finish_reason")
    if finish_reason == "content_filter":
        return None, model_actual, "PROVIDER_REFUSAL", in_tok, out_tok, "response blocked by content filter"
    if finish_reason not in (None, "stop"):
        return None, model_actual, "TRUNCATED_RESPONSE", in_tok, out_tok, f"stopped early ({finish_reason})"
    message = choice.get("message")
    if message is not None and not isinstance(message, dict):
        return None, model_actual, "INVALID_PROVIDER_RESPONSE", in_tok, out_tok, "provider message was not an object"
    if isinstance(message, dict):
        refusal = message.get("refusal")
        if isinstance(refusal, str) and refusal.strip():
            return None, model_actual, "PROVIDER_REFUSAL", in_tok, out_tok, "provider refused request"
    text = str((message or {}).get("content") or "")
    return text, model_actual, None, in_tok, out_tok, None


async def _call_cli(
    config: ModelConfig,
    system_prompt: str,
    user_prompt: str,
    schema: dict,
    timeout_seconds: float,
) -> tuple[str | None, str | None, str | None, int, int, str | None]:
    if config.model not in claude_cli.MODELS:
        return None, None, "UNSUPPORTED_MODEL", 0, 0, f"unsupported model {config.model}"
    work = tempfile.TemporaryDirectory(prefix="twiggy-struct-")
    process = None
    try:
        system_path = Path(work.name) / "system.txt"
        system_path.write_text(system_prompt, encoding="utf-8")
        async with claude_cli._slot():
            process = await asyncio.create_subprocess_exec(
                *claude_cli.command(),
                *_cli_args(str(system_path), config.model, schema, effort=config.effort or "low"),
                cwd=work.name,
                env=claude_cli.clean_env(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=2 ** 20,
            )
            stdout, _ = await asyncio.wait_for(process.communicate(user_prompt.encode("utf-8")), timeout_seconds)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        if process and process.returncode is None:
            try:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass
        if isinstance(exc, asyncio.CancelledError):
            raise
        return None, None, "TIMEOUT", 0, 0, "provider call timed out"
    except (OSError, claude_cli.CLIError) as exc:
        return None, None, "CLI_ERROR", 0, 0, redact_secrets(type(exc).__name__, config)
    finally:
        try:
            work.cleanup()
        except OSError:
            pass
    if process.returncode != 0:
        return None, None, "CLI_ERROR", 0, 0, f"cli exited with status {process.returncode}"
    try:
        events = _parse_cli_events(stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, None, "INVALID_JSON", 0, 0, "invalid CLI JSON envelope"
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    if init and init.get("apiKeySource") != "none":
        return None, None, "AUTH_ERROR", 0, 0, "CLI is using an API key instead of subscription login"
    envelope = next((e for e in reversed(events) if e.get("type") in (None, "result")), None)
    if envelope is None or envelope.get("is_error") or envelope.get("subtype") != "success":
        return None, None, "CLI_ERROR", 0, 0, "CLI reported an error result"
    # P2-2: Detect refusal and truncation stop reasons before accepting CLI output.
    stop_reason = envelope.get("stop_reason")
    if stop_reason is None:
        for ev in reversed(events):
            part = ev.get("event") if isinstance(ev.get("event"), dict) else {}
            if part.get("type") == "message_delta":
                sr = (part.get("delta") or {}).get("stop_reason")
                if sr is not None:
                    stop_reason = sr
                    break
    if stop_reason == "refusal":
        return None, None, "PROVIDER_REFUSAL", 0, 0, "CLI model refused request"
    if stop_reason not in (None, "end_turn", "stop_sequence", "tool_use"):
        return None, None, "TRUNCATED_RESPONSE", 0, 0, f"CLI stopped early ({stop_reason})"
    models_used = sorted(envelope.get("modelUsage") or {})
    if any(not m.startswith(config.model) for m in models_used):
        return None, None, "MODEL_MISMATCH", 0, 0, "CLI responded with an unexpected model"
    model_actual = models_used[0] if models_used else None
    used = envelope.get("usage") or {}
    in_tok = sum(int(used.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    out_tok = int(used.get("output_tokens") or 0)
    if isinstance(envelope.get("structured_output"), dict):
        return json.dumps(envelope["structured_output"], ensure_ascii=False), model_actual, None, in_tok, out_tok, None
    return str(envelope.get("result") or ""), model_actual, None, in_tok, out_tok, None


async def structured_call(
    config: ModelConfig | None,
    *,
    system_prompt: str,
    user_prompt: str,
    model_cls: type[T],
    schema_name: str = "structured_output",
    mode_override: StructuredOutputMode | None = None,
    max_repairs: int = 1,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> StructuredResult[T]:
    """Execute one schema-validated structured LLM call with at most one bounded repair attempt.

    Fails closed with `ok=False` on any provider, transport, timeout, JSON, or schema error.
    """
    started = time.perf_counter()
    if config is None:
        return StructuredResult(ok=False, error_code="PROVIDER_UNAVAILABLE", error_message="no model configuration supplied")
    problem = config.problem()
    if problem:
        return StructuredResult(
            ok=False,
            error_code="PROVIDER_UNAVAILABLE",
            error_message=redact_secrets(problem, config),
            provider=config.provider,
            model_requested=config.model,
        )
    capability = capability_for(config.provider)
    if capability is None:
        return StructuredResult(
            ok=False,
            error_code="UNSUPPORTED_PROVIDER",
            error_message=f"provider '{config.provider}' is not supported",
            provider=config.provider,
            model_requested=config.model,
        )

    mode: StructuredOutputMode = mode_override or capability.structured_mode
    use_wire_model: type[BaseModel] = (
        IntentFrameWire
        if (model_cls is IntentFrame and capability.transport in ("anthropic", "claude_cli"))
        else model_cls
    )
    schema = prepare_wire_schema(use_wire_model.model_json_schema(), transport=capability.transport, mode=mode)
    effective_system = system_prompt
    if mode in ("json_object", "prompt_json"):
        effective_system = (
            f"{system_prompt}\n\n"
            "Return ONLY a single valid JSON object conforming strictly to this JSON Schema "
            f"(no markdown, no explanation):\n{json.dumps(schema, ensure_ascii=False)}"
        )

    repairs_allowed = min(max(max_repairs, 0), MAX_ALLOWED_REPAIRS)
    repair_attempted = False
    total_in = 0
    total_out = 0
    model_actual: str | None = None
    prompt_now = user_prompt
    deadline = time.monotonic() + max(0.05, timeout_seconds)

    async def invoke(prompt: str, attempt_timeout: float) -> tuple[str | None, str | None, str | None, int, int, str | None]:
        if capability.transport == "claude_cli":
            return await _call_cli(config, effective_system, prompt, schema, attempt_timeout)
        async with httpx.AsyncClient(timeout=attempt_timeout, transport=transport) as client:
            if capability.transport == "anthropic":
                return await _call_anthropic(client, config, effective_system, prompt, schema, mode, max_tokens)
            return await _call_openai_compat(client, config, effective_system, prompt, schema, schema_name, mode, max_tokens)

    last_code = "UNKNOWN_ERROR"
    last_msg = "structured extraction failed"

    for attempt in range(repairs_allowed + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0.01:
            last_code, last_msg = "TIMEOUT", "structured extraction timed out"
            break
        try:
            text, actual, err_code, in_tok, out_tok, err_msg = await asyncio.wait_for(
                invoke(prompt_now, remaining), timeout=remaining
            )
        except asyncio.TimeoutError:
            last_code, last_msg = "TIMEOUT", "structured extraction timed out"
            break
        except httpx.TimeoutException:
            last_code, last_msg = "TIMEOUT", "structured extraction timed out"
            break
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError, IndexError, llm.LLMError) as exc:
            last_code, last_msg = "TRANSPORT_ERROR", redact_secrets(f"provider call failed ({type(exc).__name__})", config)
            log.warning("structured call failed (%s) for provider=%s", type(exc).__name__, config.provider)
            break

        total_in += in_tok
        total_out += out_tok
        model_actual = actual or model_actual

        if err_code:
            last_code, last_msg = err_code, redact_secrets(err_msg or err_code, config)
            break

        parsed, parse_err = _extract_json_object(text or "")
        if parse_err is not None:
            last_code, last_msg = "INVALID_JSON", redact_secrets(parse_err, config)
        else:
            try:
                raw_validated = use_wire_model.model_validate(parsed)
                validated = (
                    raw_validated.to_intent_frame()
                    if isinstance(raw_validated, IntentFrameWire) and model_cls is IntentFrame
                    else raw_validated
                )
                return StructuredResult(
                    ok=True,
                    value=validated,  # type: ignore[arg-type]
                    provider=config.provider,
                    model_requested=config.model,
                    model_actual=model_actual,
                    structured_mode=mode,
                    repair_attempted=repair_attempted,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    prompt_tokens=total_in,
                    completion_tokens=total_out,
                )
            except ValidationError as exc:
                first_err = exc.errors()[0] if exc.errors() else {"loc": (), "msg": "validation failed"}
                loc = ".".join(str(x) for x in first_err.get("loc", ()))
                last_code = "VALIDATION_ERROR"
                last_msg = redact_secrets(f"{loc}: {first_err.get('msg', 'invalid')}" if loc else str(first_err.get("msg", "invalid")), config)

        if attempt < repairs_allowed and _is_retryable_validation_error(last_code):
            repair_attempted = True
            prompt_now = (
                f"{user_prompt}\n\n"
                f"Your previous output failed JSON Schema validation ({last_msg[:200]}). "
                "Respond again with ONLY a single corrected JSON object that satisfies the schema."
            )
            continue
        break

    return StructuredResult(
        ok=False,
        error_code=last_code,
        error_message=redact_secrets(last_msg, config),
        provider=config.provider,
        model_requested=config.model,
        model_actual=model_actual,
        structured_mode=mode,
        repair_attempted=repair_attempted,
        latency_ms=round((time.perf_counter() - started) * 1000),
        prompt_tokens=total_in,
        completion_tokens=total_out,
    )
