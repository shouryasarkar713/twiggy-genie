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

- Feature flag: `GENIE_INTENT_SHADOW=0` (disabled by default; timeout validated positive & finite).
- **Live hook REMOVED** from `app/genie/agent.py::run_turn()` in remediation commit `b988939` due to P1-1..P1-5.
  No shadow or structured extraction call can execute during a live chat turn.
- **Reintroduction requirements:** before re-adding a shadow call site, it must:
  1. Skip whenever `refusal` is set or the turn's model path was denied (e.g., non-local `claude_cli`).
  2. Run only after `done` is emitted, outside the per-conversation lock, with its own bounded concurrency slot (never sharing `claude_cli._slot()`).
  3. Snapshot history and pending preview *before* the legacy turn executes.
  4. Gate on its own opt-in budget and never fire on `rules`-only or exhausted-budget turns.
  5. Be cancellation-safe and incapable of blocking preview withdrawal on disconnect.
- Persists compact parity metrics in `intent_shadow_logs` (`app/migrations/004_intent_shadow.sql`) using keyed HMAC `user_ref`.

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

### Persistence, Optimistic Concurrency & Durable Effect Ledger

- Migration `app/migrations/005_conversation_version.sql` creates an additive `conversation_versions` table with `AFTER INSERT` / `AFTER UPDATE` triggers on `conversations`, **preserving the exact 4-column positional shape** `(id, user_id, state, updated_at)` of `conversations` so unmodified `677611d` / `a1d62a3` rollback writers continue to work cleanly.
- Migration `app/migrations/007_fsm_effects.sql` adds `fsm_effects` for durable pending effects and unbounded `(conversation_id, event_id)` deduplication.
- `app/genie/agent.py::save_state()` enforces ownership (raises `OptimisticConcurrencyError` on mismatch), supports `expected_version` CAS (used by `run_turn()`), and preserves any existing `fsm` key when a 3-arg legacy caller omits it.
- `fsm_store.save_fsm_state()` writes both FSM state and `pending_effect` inside one `BEGIN IMMEDIATE` CAS transaction.
- `fsm_store.load_fsm_state()` auto-recovers interrupted `pending` effects to `ERROR_RECOVERY` with `status="unknown"` while preserving `confirmation_id` and `expected_cart_version` for reconciliation (`reconcile_place_order`, `reconcile_cart_effect`).
- `fsm_store.execute_effects()` refuses >1 mutating `CALL_TOOL` effect, requires explicit `result.get("ok") is True`, and classifies outcomes as `succeeded`, `continuation` (`RECONFIRMATION_REQUIRED`), `failed`, or `unknown` (timeouts/exceptions/missing `ok`).
- `app/genie/cart_adapter.py` translates FSM/IntentFrame cart operations to the canonical Stage 0 `a1d62a3` `apply_cart_changes` contract (pending revalidation once Stage 0 completes).

## 4. Stage 3 — Replies & SQLite Telemetry

### Deterministic Replies (`app/genie/replies.py`)

Plain Python functions returning `ReplyResult(kind, text, grounded, action_succeeded)`:
`action_success`, `clarification_request`, `missing_or_ambiguous_item`, `cart_summary`, `cart_change_result`, `preview_summary`, `confirmation_request`, `order_placed`, `order_cancelled`, `order_tracking`, `restriction_refusal`, `budget_refusal`, `provider_error`, `recoverable_failure`, and `from_tool_result`.

Every figure, ID, quantity, ETA, and status originates strictly from authoritative handler results. Passing `ok=False` or incomplete payloads never produces a success message.

### SQLite Telemetry (`app/genie/telemetry.py`)

- Migration `app/migrations/006_turn_traces.sql` adds `turn_traces` with indexes on `conversation_id`, `user_ref`, `created_at`, and `eval_case_id`.
- Stores `trace_id`, `turn_id`, `conversation_id`, `user_ref` (SHA-256 hash prefix `uh_...`), timestamps, schema version, intent category, FSM phases before/after, event kind, redacted `tools_invoked` (`{name, ok, code}` only), `tool_status`, `provider`, `model`, `planner`, `latency_ms`, `error_category`, `eval_case_id`, `awaiting_confirmation`.
- **Pseudonymization (NOT anonymization):** `user_ref` uses keyed HMAC-SHA256 (`TELEMETRY_HMAC_SECRET` or `.telemetry_secret` outside the SQLite DB). Rotating the secret intentionally breaks historical `user_ref` correlation.
- **Redaction limitations:** Uses allow-listed fields/IDs and recursive redaction (tuples, lists, dicts, exceptions, URLs, headers, tokens, emails), which reduces leakage risk but does NOT guarantee removal of all free-text PII.
- **Retention & Cleanup:** `telemetry.prune_all()` deletes expired rows from both `turn_traces` and `intent_shadow_logs` (default `GENIE_TELEMETRY_RETENTION_DAYS=30`) and runs on an hourly bounded cadence inside `app/main.py::_simulate()`.
- Telemetry errors are caught and logged (exception class only); they never change a cart or order result.

## 5. Stage 4 — Provider Capability Model (`app/genie/providers.py`)

Explicit registry for all 7 providers (`openai`, `anthropic`, `gemini`, `groq`, `openrouter`, `nvidia`, `claude_cli`).
No provider fallback is performed. All 7 currently record `verified_live_structured=False` until live API contract tests are run.

## 6. MCP Execution Boundaries

The 8 required MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) and 6 existing additive tools (`update_cart_item`, `replace_cart_item`, `clear_cart`, `get_order_history`, `view_group_order`, `get_suggestions`) remain registered and intact.
No tool accepts `user_id`. Identity comes solely from the verified bearer token.

**Stage 0 dependency**: `apply_cart_changes` is NOT yet registered on `app/mcp_server.py` at commit `677611d`. Cart atomicity currently runs through `app/services/cart.py::apply_changes` and Genie's internal `change_cart` staging wrapper in `app/genie/tools.py`. Reconcile once Stage 0 publishes the canonical MCP tool.

## 7. Feature Flags (All Disabled by Default)

| Environment Variable | Default | Current Status |
|---|---|---|
| `GENIE_INTENT_SHADOW` | `0` | Reserved; **live call site removed** from `agent.py` (no runtime effect) |
| `GENIE_INTENT_SHADOW_TIMEOUT` | `15` | Timeout for standalone `shadow.extract_intent()`; rejects non-positive/non-finite values |
| `GENIE_FSM_ENABLED` | `0` | **Reserved / unwired** — not read by `agent.py` yet |
| `GENIE_REPLIES_ENABLED` | `0` | **Reserved / unwired** — not read by `agent.py` yet |
| `GENIE_TELEMETRY_ENABLED` | `0` | Controls standalone `telemetry.record_trace()`; not wired into live `agent.py` yet |
| `GENIE_TELEMETRY_RETENTION_DAYS` | `30` | Retention window enforced by hourly `telemetry.prune_all()` in `app/main.py` |
| `TELEMETRY_HMAC_SECRET` | auto-generated file | Server-held HMAC key for `user_ref` pseudonymization (stored outside DB when unset) |

## 8. Integration Sequence

1. Stage 0 development milestone (`9bece30`) is integrated cleanly with R1 and R2 fixes.
2. Independent review of the integrated branch (`integration/stages1-4-on-stage0`) passes.
3. Remediate all outstanding dormant FSM, effect-ledger, cart-adapter, reply, provider, and telemetry activation blockers (P0-1, P0-2, P0-3, P1-9a/b, P1-11, P2-4..P2-6) and implement a new non-blocking shadow design — **do NOT enable `GENIE_INTENT_SHADOW=1` today; its live hook is removed and it is inert**.
4. Only after those blockers pass independent review and H19 evaluation, wire Stage 2 FSM behind `GENIE_FSM_ENABLED=1` with canonical MCP effect handlers and idempotency keys.
5. Enable `GENIE_REPLIES_ENABLED=1` after checking reply parity (including committed `change_cart` vs staged/dry-run outcomes).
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
