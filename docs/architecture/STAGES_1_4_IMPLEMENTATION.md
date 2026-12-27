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
   ├─► Stage 3 (Replies & Telemetry, GENIE_TELEMETRY_ENABLED=0)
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

### Shadow reading (`app/genie/shadow.py`)

Read-only and never part of a chat turn. See section 6.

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

### Persistence, claims and recovery (`fsm_store.py`, `orchestrator.py`)

- State is saved with a version check. Only the writer that wins may act; the loser is told the chat moved on.
- An effect is stored **before** it is sent, with its owner, a 90-second lease and an idempotency key derived from it. Its identity is (user, conversation, event), so two chats may use the same event id, and a settled effect is never opened again however many events came later.
- The tool is called through the real `/mcp` endpoint. Several cart changes are one `apply_cart_changes`.
- If the worker dies, the next one waits for the lease, then asks what became of the key. Applied: the original result is recorded. Not applied: the key is spent so a late copy fails. Cannot be told: the effect stays unknown and the user is asked to check.
- This gives at most one execution per stored effect, shown by tests that kill the worker before and after the commit. It is not a general "exactly once" claim: an effect can end up unknown.

## 4. Stage 3: replies and telemetry

- `replies.py` words a tool result on the state machine path. Only a code the shop is known to refuse with (`errors.REFUSALS`) means "nothing happened"; any other code is reported as not certain. Staged, dry-run, saved, refused, unknown, placed, being cancelled and cancelled are different replies. The default path uses `outcomes.py`. There is no flag for either.
- `telemetry.py` stores numbers, yes/no values and words from fixed lists. Anything else is left out, so there is nothing to redact. Written on a worker thread after the turn, at most eight waiting, dropped beyond that. Keys, rotation and retention: [../deployment/DEPLOYMENT.md](../deployment/DEPLOYMENT.md).

## 5. Stage 4: providers (`providers.py`, `structured.py`)

One structured answer from any provider, checked locally by Pydantic, with at most one repair and no fallback to another provider. The answer format and the output limit follow the provider: OpenAI gets `max_completion_tokens` and no temperature; NVIDIA uses `NVIDIA_MAX_TOKENS`; the others `LLM_STRUCTURED_MAX_TOKENS`.

| Provider | Structured answer | Chat | How it was checked |
|---|---|---|---|
| `claude_cli` | live, Haiku 5.5 | live, Haiku 5.5 | `evals/shadow_run.py`, the evaluation |
| `nvidia` | mocked only | live on earlier code | not called again for this release |
| `openai`, `anthropic`, `gemini`, `groq`, `openrouter` | mocked only | mocked only | no key was available |

## 6. Reading a message: the offline comparison

No chat turn makes a second model call. `python -m evals.shadow_run --out NEW_DIR` runs 48 messages in English, Hinglish and Hindi against labels written by hand before any model saw them.

| Haiku 5.5, 2026-12-27 | |
|---|---|
| Intent, operation, dish, number | 45/48, 10/10, 10/10, 6/7 |
| Allergy, diet and budget | 48/48 |
| Changes nobody asked for (33 messages) | 0 claimed, 0 let through. An earlier run of the same model claimed 1 ("I usually add two naan"); the check stopped it |
| Changes missed (15 messages) | 3: it asked back instead |
| Time per message, six at once | median 13 s |

48 messages is a small set, and it was written by the same hand as the code.

## 7. Flags

| Variable | Default | Meaning |
|---|---|---|
| `GENIE_FSM_ENABLED` | 0 | chat turns go through `orchestrator.py` |
| `GENIE_TELEMETRY_ENABLED` | 0 | one row per turn |
| `GENIE_INTENT_SHADOW` | 0 | lets `shadow.run_shadow()` store a comparison when a test or script calls it; no chat turn does |

## 8. Before the state machine becomes the default

It needs the same live evaluation as the default path, on fresh conversations, and what it lacks: "my usual" and a model-written answer to open questions.

## 9. Legacy Cleanup Inventory (Candidates Only — Nothing Deleted Yet)

| Component | Location | Removal Gate |
|---|---|---|
| Regex/rule parser for broad chat intents | `app/genie/nlu.py` (non-safety parsing sections) | Stage 1 shadow parity + Stage 2 H19 pass; **retain** deterministic confirmation/negation/quoted-speech safety guards (`is_acknowledgement`, `never_confirms`, `confirms_order`) |
| Offline rule planner | `app/genie/planner_rules.py` | Only after Stage 2 FSM + Stage 3 replies cover offline/fallback UX with zero regression |
| Imperative cart command parser | `app/genie/cart_commands.py` | After Stage 1 `IntentFrame.cart_operations` + canonical `apply_cart_changes` pass parity |
| Internal `change_cart` staging wrapper | `app/genie/tools.py` | After Stage 0 registers canonical `apply_cart_changes` MCP tool |
| Legacy `turn` text post-processors | `app/genie/planner_llm.py` | After Stage 3 deterministic replies pass with no regression |
| Legacy `group_orders` / `group_items` SQL tables | `app/migrations/001_init.sql` | Separate deprecation migration after confirming zero active readers |
