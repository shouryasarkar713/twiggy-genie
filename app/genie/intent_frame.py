"""Typed IntentFrame schema (Stage 1) for structured interpretation of user messages.

An IntentFrame represents *what the model understood* from a message without granting it any
authority to execute tools or mutate commerce state. Deterministic application code and the
existing commerce backend remain authoritative for validation, safety, confirmation, and writes.
"""
from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

INTENT_FRAME_SCHEMA_VERSION = "1.0.0"

IntentCategory = Literal[
    "search_restaurants",
    "get_menu",
    "get_suggestions",
    "cart_edit",
    "view_cart",
    "preview_order",
    "confirm_order",
    "decline_order",
    "postpone_order",
    "track_order",
    "cancel_order",
    "get_order_history",
    "set_constraint",
    "question",
    "clarification",
    "unknown",
]

LanguageTag = Literal["en", "hinglish", "hi", "mixed", "unknown"]

CartAction = Literal["add", "remove", "set", "replace", "clear"]

DietaryStatementKind = Literal[
    "allergy",
    "diet_restriction",
    "adverse_reaction",
    "preference",
    "ingredient_question",
    "clear_provisional",
]

BudgetConstraintKind = Literal[
    "set_limit",
    "set_ceiling",
    "change_limit",
    "lift_limit",
    "refuse_amount",
    "this_order_only",
    "question",
]

ReferenceKind = Literal[
    "ordinal",
    "pronoun",
    "last_item",
    "last_order",
    "pending_preview",
    "previous_restaurant",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def _has_text(value: str | None) -> bool:
    return isinstance(value, str) and bool(value.strip())


class CartOperation(_StrictModel):
    """One requested cart change extracted from the user's message.

    No field here executes a write; operations are passed as a group to authoritative code.
    """

    action: CartAction
    item_name: str | None = Field(default=None, max_length=120)
    dish_id: str | None = Field(default=None, max_length=40)
    replacement_item_name: str | None = Field(default=None, max_length=120)
    replacement_dish_id: str | None = Field(default=None, max_length=40)
    quantity: int | None = Field(default=None, ge=0, le=20)
    quantity_missing: bool = False
    relative_delta: int | None = Field(default=None, ge=-20, le=20)
    reference: str | None = Field(default=None, max_length=80)
    is_ambiguous: bool = False

    @model_validator(mode="after")
    def _check_action_semantics(self) -> "CartOperation":
        has_target = _has_text(self.item_name) or _has_text(self.dish_id) or _has_text(self.reference)
        has_replacement = _has_text(self.replacement_item_name) or _has_text(self.replacement_dish_id)

        if self.action == "add":
            if not has_target and not self.is_ambiguous:
                raise ValueError("add operation requires a target (item_name, dish_id, or reference) or is_ambiguous=True")
            if self.quantity == 0:
                raise ValueError("add operation cannot have quantity 0")
            if self.relative_delta == 0 and self.quantity is None:
                raise ValueError("add operation cannot have relative_delta 0 without quantity")
            if self.quantity is None and self.relative_delta is None and not self.quantity_missing:
                object.__setattr__(self, "quantity_missing", True)
        elif self.action == "set":
            if not has_target and not self.is_ambiguous:
                raise ValueError("set operation requires a target (item_name, dish_id, or reference) or is_ambiguous=True")
            if self.quantity is None and not self.is_ambiguous:
                raise ValueError("set operation requires total quantity or is_ambiguous=True")
        elif self.action == "remove":
            if not has_target and not self.is_ambiguous:
                raise ValueError("remove operation requires a target (item_name, dish_id, or reference) or is_ambiguous=True")
        elif self.action == "replace":
            if not has_target and not self.is_ambiguous:
                raise ValueError("replace operation requires an old target (item_name, dish_id, or reference) or is_ambiguous=True")
            if not has_replacement and not self.is_ambiguous:
                raise ValueError("replace operation requires a replacement item or is_ambiguous=True")
        return self


class DietaryStatement(_StrictModel):
    """Distinguishes real allergy/diet statements from ingredient questions or preferences."""

    kind: DietaryStatementKind
    value: str = Field(min_length=1, max_length=60)
    is_negated: bool = False
    is_uncertain: bool = False


class BudgetConstraint(_StrictModel):
    """Distinguishes setting/changing/lifting a limit from refusing an amount or asking a question."""

    kind: BudgetConstraintKind
    amount: int | None = Field(default=None, ge=0, le=1_000_000)
    is_negated: bool = False
    is_standing: bool = False

    @model_validator(mode="after")
    def _check_amount(self) -> "BudgetConstraint":
        if self.kind in ("set_limit", "set_ceiling", "change_limit") and self.amount is None:
            raise ValueError(f"{self.kind} requires an amount")
        return self


class ConversationRef(_StrictModel):
    """A conversational reference such as 'the second one', 'it', or 'my last order'."""

    kind: ReferenceKind
    value: str = Field(min_length=1, max_length=80)
    resolved_id: str | None = Field(default=None, max_length=64)


class ExtractionError(_StrictModel):
    """Structured error recorded when extraction or validation fails."""

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=300)
    repair_attempted: bool = False


class IntentFrame(_StrictModel):
    """Immutable structured interpretation of one user message.

    Frozen schema v1.0.0. Always validated locally via Pydantic before leaving Stage 1.
    """

    schema_version: str = Field(default=INTENT_FRAME_SCHEMA_VERSION, max_length=16)
    intent: IntentCategory
    language: LanguageTag = "unknown"
    restaurant_query: str | None = Field(default=None, max_length=120)
    restaurant_id: str | None = Field(default=None, max_length=40)
    cuisine: str | None = Field(default=None, max_length=60)
    search_query: str | None = Field(default=None, max_length=200)
    cart_operations: list[CartOperation] = Field(default_factory=list, max_length=12)
    dietary_statements: list[DietaryStatement] = Field(default_factory=list, max_length=16)
    budget: BudgetConstraint | None = None
    max_eta_minutes: int | None = Field(default=None, ge=1, le=240)
    references: list[ConversationRef] = Field(default_factory=list, max_length=8)
    order_id: str | None = Field(default=None, max_length=64)
    cancel_reason: str | None = Field(default=None, max_length=200)
    contains_quoted_text: bool = False
    is_negated: bool = False
    needs_clarification: bool = False
    clarification_reason: str | None = Field(default=None, max_length=240)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    raw_summary: str = Field(default="", max_length=300)
    extraction_errors: list[ExtractionError] = Field(default_factory=list, max_length=8)

    @field_validator("confidence", mode="before")
    @classmethod
    def _check_confidence_strict(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("confidence must be a number, not bool")
        if isinstance(value, (int, float)) and not math.isfinite(value):
            raise ValueError("confidence must be finite")
        return value

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        if value != INTENT_FRAME_SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version '{value}'; expected '{INTENT_FRAME_SCHEMA_VERSION}'")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> "IntentFrame":
        if any(op.is_ambiguous for op in self.cart_operations) and not self.needs_clarification:
            object.__setattr__(self, "needs_clarification", True)
            if not self.clarification_reason:
                object.__setattr__(self, "clarification_reason", "One or more cart operations are ambiguous.")
        return self

    @classmethod
    def fail_closed(
        cls,
        code: str,
        message: str,
        *,
        repair_attempted: bool = False,
    ) -> "IntentFrame":
        """Safe fallback frame when extraction fails; grants zero authority and asks for clarification."""
        return cls(
            intent="unknown",
            language="unknown",
            needs_clarification=True,
            clarification_reason="Could not reliably interpret this message.",
            confidence=0.0,
            extraction_errors=[
                ExtractionError(code=code[:64], message=message[:300], repair_attempted=repair_attempted)
            ],
        )


def _strip_titles(schema: object) -> object:
    if isinstance(schema, dict):
        return {k: _strip_titles(v) for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]
    return schema


def intent_json_schema() -> dict:
    """Return the cleaned JSON Schema for IntentFrame."""
    return _strip_titles(IntentFrame.model_json_schema())  # type: ignore[return-value]
