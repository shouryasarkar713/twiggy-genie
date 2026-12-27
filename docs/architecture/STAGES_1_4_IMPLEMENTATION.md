# Twiggy Genie — Stages 1–4 Architecture & Implementation Design

> Status: Parallel foundation branch (`feat/stages-1-4-foundation`) branched from Stage 0 closure commit `677611ddd8548bc064dca442a887e0fa632445d8`.
> All new runtime paths are **disabled by default** behind environment feature flags.
> No new mandatory runtime dependencies were introduced. Python 3.11 compatible.

## 1. Architecture Overview

The settled architectural principle governs every stage:

> **The LLM interprets language. Deterministic application code decides what is permitted and what actually happens.**

Existing stack kept intact: FastAPI, Pydantic v2, SQLite (WAL + `BEGIN IMMEDIATE`), official MCP Python SDK (`mcp==1.30.0`), existing provider adapters (`anthropic`, `httpx`, `claude_cli`), PyJWT bearer auth, and Python 3.11.

```
User message
   │
   ├─► Authoritative legacy Stage 0 path (remains active until accepted & swapped)
   │      └─► app/genie/agent.py -> nlu.py / confirm_classifier.py / planners -> canonical MCP tools -> SQLite commerce services
   │
   ├─► Stage 1 (Shadow, GENIE_INTENT_SHADOW=0)
   │      └─► app/genie/shadow.py -> structured.structured_call() -> IntentFrame (v1.0.0)
   │          └─► compares with legacy nlu.Parsed -> intent_shadow_logs (read-only, never mutates state)
   │
   ├─► Stage 2 (Pure FSM + Store, GENIE_FSM_ENABLED=0)
   │      └─► app/genie/fsm.event_from_intent_frame() -> fsm.transition(state, event, context)
   │          └─► fsm_store.py (optimistic concurrency on conversations.version)
   │          └─► execute_effects() -> canonical MCP tools (no direct DB mutation)
   │
   ├─► Stage 3 (Replies & Telemetry, GENIE_REPLIES_ENABLED=0, GENIE_TELEMETRY_ENABLED=0)
   │      ├─► app/genie/replies.py (plain Python, grounded solely in authoritative results)
   │      └─► app/genie/telemetry.py -> turn_traces (SQLite, redacted, non-critical)
   │
   └─► Stage 4 (Hardening Groundwork)
          ├─► app/genie/providers.py (explicit capability registry for 7 providers)
          ├─► MCP contract & internal/external parity tests
          ├─► Security hardening tests
          ├─► OAuth 2.1 design (docs/security/OAUTH_2_1_DESIGN.md; not enabled)
          └─► Legacy cleanup inventory (see Section 9)
```

## 2. Stage 1 — IntentFrame Schema (`app/genie/intent_frame.py`)

Frozen schema version: `1.0.0` (`INTENT_FRAME_SCHEMA_VERSION = "1.0.0"`), all models `ConfigDict(extra="forbid", frozen=True)`.

- **Intent categories (`IntentCategory`)**: `search_restaurants`, `get_menu`, `get_suggestions`, `cart_edit`, `view_cart`, `preview_order`, `confirm_order`, `decline_order`, `postpone_order`, `track_order`, `cancel_order`, `get_order_history`, `set_constraint`, `question`, `clarification`, `unknown`.
- **Sub-models**:
  - `CartOperation`: `action` (`add` | `remove` | `set` | `replace` | `clear`), `item_name`, `dish_id`, `replacement_item_name`, `replacement_dish_id`, `quantity` (0..20, `add` forbids 0), `quantity_missing`, `relative_delta`, `reference`, `is_ambiguous`.
  - `DietaryStatement`: distinguishes `allergy`, `diet_restriction`, `adverse_reaction`, `preference`, `ingredient_question`, and `clear_provisional`.
  - `BudgetConstraint`: distinguishes `set_limit`, `set_ceiling`, `change_limit`, `lift_limit`, `refuse_amount`, `this_order_only`, and `question`.
  - `ConversationRef`: `ordinal`, `pronoun`, `last_item`, `last_order`, `pending_preview`, `previous_restaurant`.
  - `ExtractionError`: structured failure record (`code`, `message`, `repair_attempted`).
- **Fail-closed fallback**: `IntentFrame.fail_closed(code, message, repair_attempted=...)` produces `intent="unknown"`, `needs_clarification=True`, `confidence=0.0`, and zero execution authority.

### Shared `structured_call()` (`app/genie/structured.py`)

- Reuses `llm.base_url(config)`, `ModelConfig`, and `claude_cli` helpers.
- Supports `json_schema_strict`, `json_object`, `prompt_json`, and `cli_json_schema`.
- Always validates locally with Pydantic `model_cls.model_validate(...)`.
- Rejects truncated (`length` / `max_tokens`) and refused (`content_filter` / `refusal`) outputs.
- Allows **at most 1** bounded validation-repair attempt (`MAX_ALLOWED_REPAIRS = 1`), only on `INVALID_JSON` or `VALIDATION_ERROR`.
- Never silently switches providers or models.
- Redacts API keys, bearer tokens, and JWT-like strings from errors and logs.

### Shadow Mode (`app/genie/shadow.py`)

- Feature flag: `GENIE_INTENT_SHADOW=0` (disabled by default).
- Bounded timeout: `GENIE_INTENT_SHADOW_TIMEOUT=15` seconds.
- Runs after `save_state(...)` in `app/genie/agent.py` on read-only snapshots.
- Persists compact parity metrics in `intent_shadow_logs` (`app/migrations/004_intent_shadow.sql`).
- Failures never affect the user's turn.

## 3. Stage 2 — Pure Deterministic FSM (`app/genie/fsm.py`, `app/genie/fsm_store.py`)

### Phases (`ConversationPhase`)

`IDLE`, `BROWSING`, `EDITING_CART`, `AWAITING_CLARIFICATION`, `PREVIEW_PENDING`, `AWAITING_RECONFIRMATION`, `ORDER_COMPLETED`, `CANCELLED`, `ERROR_RECOVERY`.

### Transition Contract

`transition(state: ConversationState, event: Event, context: TransitionContext) -> TransitionResult`

- Pure, immutable, deterministic; zero I/O, DB, network, LLM, or clock calls (`context.now` injected).
- Duplicate event detection via bounded `processed_event_ids` ring buffer (32 IDs).
- **Confirmation safety gates**: `USER_CONFIRMED_EXPLICIT` requires:
  1. Phase is `PREVIEW_PENDING` or `AWAITING_RECONFIRMATION`.
  2. `pending_confirmation_id` exists (and `pending_reconfirmation_id` if reconfirming).
  3. `not context.has_tighter_constraint`.
  4. `not context.is_weak_acknowledgement`.
  5. `not context.contains_quoted_text`.
  6. `context.explicit_confirmation_verified is True`.
  7. `not context.confirmation_id_reused`.
  8. `context.now < state.pending_expires_at` (when set).
  9. `state.pending_cart_version == context.cart_version` (when set).
- **Rejected transitions**: `DUPLICATE_EVENT`, `INVALID_EVENT_ID`, `INVALID_TRANSITION`, `UNRESOLVED_ALLERGY`, `NO_PENDING_PREVIEW`, `MISSING_CONFIRMATION_ID`, `MISSING_RECONFIRMATION_ID`, `CONSTRAINT_CHANGED`, `WEAK_ACKNOWLEDGEMENT`, `QUOTED_CONFIRMATION`, `UNVERIFIED_CONFIRMATION`, `CONFIRMATION_REUSED`, `CONFIRMATION_EXPIRED`, `CART_CHANGED`, `EMPTY_CART`, `MISSING_ORDER_ID`.
- **IntentFrame adapter**: `event_from_intent_frame(...)` delegates confirmation verification to `app.genie.nlu` (`is_acknowledgement`, `never_confirms`, `confirms_order`) and prioritizes tighter dietary/budget statements over confirmation.
- **Recovery**: `SIDE_EFFECT_FAILED` clears unverified pending previews and transitions to `ERROR_RECOVERY`; `RECOVER` returns cleanly to `IDLE` or `BROWSING`. `recover_interrupted()` fails closed if `in_flight_event_id` is present after restart.

### Persistence & Optimistic Concurrency

- Migration `app/migrations/005_conversation_version.sql` adds `conversations.version INTEGER NOT NULL DEFAULT 0`.
- `app/genie/agent.py::save_state` updated to use explicit column names `(id, user_id, state, updated_at)` and increment `version = conversations.version + 1` on `ON CONFLICT (id) DO UPDATE` (scoped by `WHERE conversations.user_id = excluded.user_id`) so legacy writes remain compatible and invalidate stale CAS writers.
- `fsm_store.save_fsm_state()` uses atomic CAS (`WHERE id = ? AND user_id = ? AND version = ?`) and raises `OptimisticConcurrencyError` (HTTP 409) on conflict.
- No DB transaction is held open across LLM or network calls.
- `fsm_store.execute_effects()` runs effects sequentially through an injected handler and halts immediately on the first failure without splitting multi-op cart writes.

## 4. Stage 3 — Replies & SQLite Telemetry

### Deterministic Replies (`app/genie/replies.py`)

Plain Python functions returning `ReplyResult(kind, text, grounded, action_succeeded)`:
`action_success`, `clarification_request`, `missing_or_ambiguous_item`, `cart_summary`, `cart_change_result`, `preview_summary`, `confirmation_request`, `order_placed`, `order_cancelled`, `order_tracking`, `restriction_refusal`, `budget_refusal`, `provider_error`, `recoverable_failure`, and `from_tool_result`.

Every figure, ID, quantity, ETA, and status originates strictly from authoritative handler results. Passing `ok=False` or incomplete payloads never produces a success message.

### SQLite Telemetry (`app/genie/telemetry.py`)

- Migration `app/migrations/006_turn_traces.sql` adds `turn_traces` with indexes on `conversation_id`, `user_ref`, `created_at`, and `eval_case_id`.
- Stores `trace_id`, `turn_id`, `conversation_id`, `user_ref` (SHA-256 hash prefix `uh_...`), timestamps, schema version, intent category, FSM phases before/after, event kind, redacted `tools_invoked` (`{name, ok, code}` only), `tool_status`, `provider`, `model`, `planner`, `latency_ms`, `error_category`, `eval_case_id`, `awaiting_confirmation`.
- **Retention & Cleanup**: Call `telemetry.prune_traces(retention_days=...)` (default `GENIE_TELEMETRY_RETENTION_DAYS=30`) on a periodic maintenance task or operator script once enabled.
- Telemetry errors are caught and logged (exception class only); they never change a cart or order result.

## 5. Stage 4 — Provider Capability Model (`app/genie/providers.py`)

Explicit registry for all 7 providers (`openai`, `anthropic`, `gemini`, `groq`, `openrouter`, `nvidia`, `claude_cli`).
No provider fallback is performed. All 7 currently record `verified_live_structured=False` until live API contract tests are run.

## 6. MCP Execution Boundaries

The 8 required MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) and 6 existing additive tools (`update_cart_item`, `replace_cart_item`, `clear_cart`, `get_order_history`, `view_group_order`, `get_suggestions`) remain registered and intact.
No tool accepts `user_id`. Identity comes solely from the verified bearer token.

**Stage 0 dependency**: `apply_cart_changes` is NOT yet registered on `app/mcp_server.py` at commit `677611d`. Cart atomicity currently runs through `app/services/cart.py::apply_changes` and Genie's internal `change_cart` staging wrapper in `app/genie/tools.py`. Reconcile once Stage 0 publishes the canonical MCP tool.

## 7. Feature Flags (All Disabled by Default)

| Environment Variable | Default | Purpose |
|---|---|---|
| `GENIE_INTENT_SHADOW` | `0` | Enable Stage 1 shadow `IntentFrame` extraction |
| `GENIE_INTENT_SHADOW_TIMEOUT` | `15` | Bounded timeout (seconds) for shadow extraction |
| `GENIE_FSM_ENABLED` | `0` | Enable Stage 2 deterministic FSM runtime path |
| `GENIE_REPLIES_ENABLED` | `0` | Enable Stage 3 deterministic reply helpers |
| `GENIE_TELEMETRY_ENABLED` | `0` | Enable Stage 3 SQLite turn trace recording |
| `GENIE_TELEMETRY_RETENTION_DAYS` | `30` | Retention window for `telemetry.prune_traces()` |

## 8. Integration Sequence

1. Stage 0 remediation is independently reviewed and accepted.
2. Rebase `feat/stages-1-4-foundation` onto accepted Stage 0 commit; reconcile `apply_cart_changes` MCP contract test scaffold.
3. Enable `GENIE_INTENT_SHADOW=1` and `GENIE_TELEMETRY_ENABLED=1` in staging; evaluate parity against legacy path (and independent H19 outside this implementation track).
4. Wire Stage 2 FSM behind `GENIE_FSM_ENABLED=1` with canonical MCP effect handlers.
5. Enable `GENIE_REPLIES_ENABLED=1` after checking reply parity.
6. Only after all gates pass, plan legacy cleanup.

## 9. Legacy Cleanup Inventory (Candidates Only — Nothing Deleted Yet)

| Component | Location | Removal Gate |
|---|---|---|
| Regex/rule parser for broad chat intents | `app/genie/nlu.py` (non-safety parsing sections) | Stage 1 shadow parity + Stage 2 H19 pass; **retain** deterministic confirmation/negation/quoted-speech safety guards (`is_acknowledgement`, `never_confirms`, `confirms_order`) |
| Offline rule planner | `app/genie/planner_rules.py` | Only after Stage 2 FSM + Stage 3 replies cover offline/fallback UX with zero regression |
| Imperative cart command parser | `app/genie/cart_commands.py` | After Stage 1 `IntentFrame.cart_operations` + canonical `apply_cart_changes` pass parity |
| Internal `change_cart` staging wrapper | `app/genie/tools.py` | After Stage 0 registers canonical `apply_cart_changes` MCP tool |
| Legacy `turn` text post-processors | `app/genie/planner_llm.py` | After Stage 3 deterministic replies pass with no regression |
| Legacy `group_orders` / `group_items` SQL tables | `app/migrations/001_init.sql` | Separate deprecation migration after confirming zero active readers |
