"""Stage 1 shadow-mode IntentFrame interpreter.

Runs strictly read-only beside the authoritative legacy turn path:
- Never executes MCP tools or modifies carts, orders, confirmations, constraints, or budgets.
- Bounded by `settings.intent_shadow_timeout_seconds`.
- Disabled by default (`GENIE_INTENT_SHADOW=0`).
- Failures are caught and recorded safely without ever failing the user's request.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass

import httpx

from .. import db
from ..config import settings
from . import nlu, structured
from .intent_frame import INTENT_FRAME_SCHEMA_VERSION, IntentFrame
from .model_config import ModelConfig

log = logging.getLogger("twiggy.genie.shadow")

INTENT_SYSTEM_PROMPT = """You are a strict read-only intent parser for Twiggy, a food delivery app in India.
Your job is ONLY to interpret the user's latest message into a structured IntentFrame JSON object.
You have NO tools and NO authority to execute actions, place orders, or modify state.

Supported languages: English, Hinglish, Hindi/Devanagari, and mixed utterances.

Rules:
- Map the primary goal to `intent` (search_restaurants, get_menu, get_suggestions, cart_edit, view_cart,
  preview_order, confirm_order, decline_order, postpone_order, track_order, cancel_order, get_order_history,
  set_constraint, question, clarification, or unknown).
- Put every requested cart change into `cart_operations` (add, remove, set, replace, clear).
  If quantity is omitted for an add, set `quantity: null` and `quantity_missing: true`.
  If a dish or reference is ambiguous (e.g. "the second one", "remove that"), populate `references` and mark `is_ambiguous: true` when unclear.
- Distinguish allergy/diet restrictions (`kind: "allergy"` or `"diet_restriction"`) from ingredient questions (`kind: "ingredient_question"`).
  An ingredient question like "does it contain peanuts?" is NOT an allergy declaration.
- Distinguish budget changes (`set_limit`, `set_ceiling`, `change_limit`, `lift_limit`) from budget refusals (`refuse_amount`, e.g. "I can't spend 900").
- Flag `contains_quoted_text: true` if the message quotes or reports someone else's words.
- Flag `is_negated: true` if the core action is negated (e.g. "don't remove it", "mat add karo").
- Set `needs_clarification: true` whenever intent, dish identity, or quantity is genuinely ambiguous.
- Output ONLY valid JSON conforming strictly to the IntentFrame schema (schema_version "1.0.0")."""


@dataclass(frozen=True)
class ShadowExtraction:
    frame: IntentFrame
    ok: bool
    provider: str | None = None
    model: str | None = None
    structured_mode: str | None = None
    repair_attempted: bool = False
    latency_ms: int = 0
    error_code: str | None = None


def _hash_user(user_id: str) -> str:
    return "uh_" + hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:16]


def _render_user_prompt(
    message: str,
    *,
    history: list[dict] | None = None,
    pending_summary: dict | None = None,
) -> str:
    parts: list[str] = []
    if pending_summary:
        parts.append(
            "Pending order preview context (read-only): "
            + json.dumps(
                {
                    "total": pending_summary.get("total"),
                    "restaurant": pending_summary.get("restaurant_name") or pending_summary.get("restaurant_id"),
                    "item_count": len(pending_summary.get("items") or []),
                },
                ensure_ascii=False,
            )
        )
    if history:
        recent = [
            {"role": m.get("role"), "content": structured.redact_secrets(str(m.get("content", ""))[:200])}
            for m in history[-4:]
        ]
        parts.append("Recent turns (context only, JSON): " + json.dumps(recent, ensure_ascii=False))
    parts.append(f"Latest user message:\n{message}")
    return "\n\n".join(parts)


async def extract_intent(
    config: ModelConfig | None,
    message: str,
    *,
    history: list[dict] | None = None,
    pending_summary: dict | None = None,
    timeout_seconds: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ShadowExtraction:
    """Interpret one message into a validated IntentFrame without executing anything.

    Never raises; fails closed to IntentFrame.fail_closed(...).
    """
    timeout = settings.intent_shadow_timeout_seconds if timeout_seconds is None else max(0.05, timeout_seconds)
    prompt = _render_user_prompt(message, history=history, pending_summary=pending_summary)
    try:
        result = await asyncio.wait_for(
            structured.structured_call(
                config,
                system_prompt=INTENT_SYSTEM_PROMPT,
                user_prompt=prompt,
                model_cls=IntentFrame,
                schema_name="intent_frame",
                max_repairs=1,
                timeout_seconds=timeout,
                transport=transport,
            ),
            timeout=timeout + 0.5,
        )
    except asyncio.TimeoutError:
        frame = IntentFrame.fail_closed("TIMEOUT", "shadow interpretation timed out")
        return ShadowExtraction(
            frame=frame,
            ok=False,
            provider=config.provider if config else None,
            model=config.model if config else None,
            latency_ms=round(timeout * 1000),
            error_code="TIMEOUT",
        )
    except Exception as exc:
        code = "SHADOW_ERROR"
        frame = IntentFrame.fail_closed(code, f"shadow extraction failed ({type(exc).__name__})")
        return ShadowExtraction(
            frame=frame,
            ok=False,
            provider=config.provider if config else None,
            model=config.model if config else None,
            error_code=code,
        )

    if result.ok and result.value is not None:
        return ShadowExtraction(
            frame=result.value,
            ok=True,
            provider=result.provider,
            model=result.model_actual or result.model_requested,
            structured_mode=result.structured_mode,
            repair_attempted=result.repair_attempted,
            latency_ms=result.latency_ms,
        )

    frame = IntentFrame.fail_closed(
        result.error_code or "EXTRACTION_FAILED",
        structured.redact_secrets(result.error_message or "extraction failed", config),
        repair_attempted=result.repair_attempted,
    )
    return ShadowExtraction(
        frame=frame,
        ok=False,
        provider=result.provider,
        model=result.model_actual or result.model_requested,
        structured_mode=result.structured_mode,
        repair_attempted=result.repair_attempted,
        latency_ms=result.latency_ms,
        error_code=result.error_code or "EXTRACTION_FAILED",
    )


def compare_with_legacy(
    frame: IntentFrame,
    parsed: nlu.Parsed,
    *,
    legacy_planner: str,
    legacy_tools: list[str],
    awaiting_confirmation: bool,
) -> dict:
    """Compare shadow IntentFrame against legacy deterministic NLU and executed tools."""
    frame_allergies = sorted(
        {s.value.lower() for s in frame.dietary_statements if s.kind == "allergy" and not s.is_negated}
    )
    legacy_allergies = sorted({a.lower() for a in parsed.allergens})
    frame_diet = next(
        (s.value.lower() for s in frame.dietary_statements if s.kind == "diet_restriction" and not s.is_negated),
        None,
    )
    frame_budget_amount = (
        frame.budget.amount
        if frame.budget and frame.budget.kind in ("set_limit", "set_ceiling", "change_limit")
        else None
    )
    return {
        "schema_version": frame.schema_version,
        "intent": frame.intent,
        "legacy_planner": legacy_planner,
        "legacy_tool_names": sorted(set(legacy_tools)),
        "awaiting_confirmation": awaiting_confirmation,
        "allergy_match": frame_allergies == legacy_allergies,
        "frame_allergy_count": len(frame_allergies),
        "legacy_allergy_count": len(legacy_allergies),
        "diet_match": (frame_diet == parsed.diet) or (frame_diet is None and parsed.diet is None),
        "budget_amount_match": frame_budget_amount == parsed.max_total,
        "needs_clarification": frame.needs_clarification,
        "cart_operation_count": len(frame.cart_operations),
        "contains_quoted_text": frame.contains_quoted_text,
        "is_negated": frame.is_negated,
    }


def _persist_shadow_log(
    *,
    user_id: str,
    conversation_id: str,
    extraction: ShadowExtraction,
    legacy_planner: str,
    comparison: dict,
) -> bool:
    try:
        with db.write() as conn:
            conn.execute(
                """INSERT INTO intent_shadow_logs (
                    id, conversation_id, user_ref, schema_version, intent_category,
                    language, confidence, needs_clarification, has_error, error_code,
                    provider, model, structured_mode, repair_attempted, latency_ms,
                    legacy_planner, comparison, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "shd_" + uuid.uuid4().hex[:16],
                    conversation_id,
                    _hash_user(user_id),
                    INTENT_FRAME_SCHEMA_VERSION,
                    extraction.frame.intent,
                    extraction.frame.language,
                    extraction.frame.confidence,
                    1 if extraction.frame.needs_clarification else 0,
                    0 if extraction.ok else 1,
                    extraction.error_code,
                    extraction.provider,
                    extraction.model,
                    extraction.structured_mode,
                    1 if extraction.repair_attempted else 0,
                    extraction.latency_ms,
                    legacy_planner,
                    json.dumps(comparison, ensure_ascii=False),
                    time.time(),
                ),
            )
        return True
    except Exception as exc:
        log.warning("could not persist intent shadow log (%s)", type(exc).__name__)
        return False


async def run_shadow(
    *,
    config: ModelConfig | None,
    user_id: str,
    conversation_id: str,
    message: str,
    parsed: nlu.Parsed,
    history_snapshot: list[dict] | None,
    pending_snapshot: dict | None,
    legacy_planner: str,
    legacy_tools: list[str],
    awaiting_confirmation: bool,
    force: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ShadowExtraction | None:
    """Run shadow extraction when enabled (or force=True for tests).

    Strictly read-only: accepts snapshots only and never propagates exceptions.
    """
    if not force and not settings.intent_shadow_enabled:
        return None
    try:
        extraction = await extract_intent(
            config,
            message,
            history=history_snapshot,
            pending_summary=pending_snapshot,
            transport=transport,
        )
        comparison = compare_with_legacy(
            extraction.frame,
            parsed,
            legacy_planner=legacy_planner,
            legacy_tools=legacy_tools,
            awaiting_confirmation=awaiting_confirmation,
        )
        await asyncio.to_thread(
            _persist_shadow_log,
            user_id=user_id,
            conversation_id=conversation_id,
            extraction=extraction,
            legacy_planner=legacy_planner,
            comparison=comparison,
        )
        return extraction
    except Exception as exc:
        log.warning("shadow mode failed safely (%s)", type(exc).__name__)
        return None
