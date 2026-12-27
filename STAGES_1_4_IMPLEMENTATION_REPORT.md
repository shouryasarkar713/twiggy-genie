# Stages 1–4 Implementation Report

> **Branch**: `feat/stages-1-4-foundation` (isolated worktree at `E:\Twiggy\twiggy-genie-stages1234`)
> **Base commit**: `677611ddd8548bc064dca442a887e0fa632445d8` (`fix/stage-0-final-closure`)
> **Stage 0 isolation**: `E:\Twiggy\twiggy-genie` (`fix/final-genie-correctness`) and `E:\Twiggy\twiggy-genie-runtime` (`fix/cart-transaction-mcp-unification`) were NOT modified. No push, merge, PR, or deploy performed.
> **H19 rule**: H19 was NOT created, read, or inspected.

---

## 1. What Was Implemented

### Stage 1 — Typed `IntentFrame`, `structured_call()`, and Shadow Mode (Commit `2611ca7`)
- `app/genie/intent_frame.py` — Frozen Pydantic v2 schema (`INTENT_FRAME_SCHEMA_VERSION = "1.0.0"`) with 16 `IntentCategory` values, `CartOperation`, `DietaryStatement`, `BudgetConstraint`, `ConversationRef`, `ExtractionError`, `fail_closed()`, and `intent_json_schema()`.
- `app/genie/providers.py` — Explicit `ProviderCapability` registry covering all 7 configured providers (`openai`, `anthropic`, `gemini`, `groq`, `openrouter`, `nvidia`, `claude_cli`) with `verified_live_structured=False` for all 7 until live API checks run.
- `app/genie/structured.py` — Shared `structured_call()` reusing `llm.base_url(config)`, `ModelConfig`, and `claude_cli` helpers. Supports `json_schema_strict`, `json_object`, `prompt_json`, and `cli_json_schema`; validates locally with Pydantic; rejects truncated/refused outputs; caps validation-repair attempts at 1; never silently falls back to another provider or model; redacts secrets.
- `app/genie/shadow.py` — Read-only shadow interpreter (`extract_intent`, `compare_with_legacy`, `run_shadow`) persisting compact parity records to `intent_shadow_logs`.
- `app/migrations/004_intent_shadow.sql` — Additive SQLite table `intent_shadow_logs`.
- `app/config.py` — Added `GENIE_INTENT_SHADOW` (default `"0"`) and `GENIE_INTENT_SHADOW_TIMEOUT` (default `"15"`).
- `app/genie/agent.py` — Hooked `shadow.run_shadow()` strictly behind `settings.intent_shadow_enabled`, strictly after `save_state(...)`, using read-only snapshots.
- `tests/test_stage1_intent_shadow.py` — 55 tests.

### Stage 2 — Pure Deterministic FSM & Optimistic Concurrency (Commit `e2c1f26`)
- `app/genie/fsm.py` — Pure, immutable `transition(state, event, context) -> TransitionResult` with 9 phases, 22 event kinds, bounded duplicate-event detection (32 IDs), explicit confirmation security gates, unresolved-allergy blocking, tighter-constraint invalidation, error/recovery handling, preserving `ORDER_COMPLETED` on `CLARIFICATION_NEEDED`, and `event_from_intent_frame()` delegating confirmation eligibility to `app.genie.nlu` (and routing negated `cart_edit`, `cancel_order`, `decline_order`, `postpone_order`, `lift_limit`, and `change_limit` safely to `CLARIFICATION_NEEDED`).
- `app/genie/fsm_store.py` — `load_fsm_state`, `save_fsm_state` with atomic CAS (`WHERE id = ? AND user_id = ? AND version = ?`) raising `OptimisticConcurrencyError` (HTTP 409), `recover_interrupted()` failing closed on interrupted transitions, and sequential `execute_effects()` halting on first error.
- `app/migrations/005_conversation_version.sql` — Additive `ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0`.
- `app/genie/agent.py` — Updated `save_state()` to use explicit column names `(id, user_id, state, updated_at)` and increment `version = conversations.version + 1` on `ON CONFLICT (id) DO UPDATE` (scoped by `WHERE conversations.user_id = excluded.user_id`) so legacy writes remain compatible with `conversations.version` and invalidate stale CAS writers.
- `app/config.py` — Added `GENIE_FSM_ENABLED` (default `"0"`).
- `tests/test_stage2_fsm.py` — 48 tests.

### Stage 3 — Deterministic Replies & SQLite Telemetry (Commit `89159f2`)
- `app/genie/replies.py` — Plain Python response helpers (`ReplyResult`) grounded strictly in authoritative handler results; never invents prices, totals, ETAs, order IDs, or statuses; never claims success on `ok=False` or incomplete payloads.
- `app/genie/telemetry.py` — Dependency-free SQLite structured traces (`TraceRecord`, `build_trace`, `record_trace`, `query_traces`, `prune_traces`, `hash_user_id`, `redact_dict`, `summarize_tool_ledger`). Redacts API keys, bearer tokens, passwords, prompts, completions, and PII; catches all write failures so telemetry can never affect commerce results.
- `app/migrations/006_turn_traces.sql` — Additive `turn_traces` table with indexes.
- `app/config.py` — Added `GENIE_REPLIES_ENABLED` (default `"0"`), `GENIE_TELEMETRY_ENABLED` (default `"0"`), and `GENIE_TELEMETRY_RETENTION_DAYS` (default `"30"`).
- `tests/test_stage3_replies_telemetry.py` — 14 tests.

### Stage 4 — Hardening Groundwork & Documentation (Commit `0ed7a1b`)
- `tests/test_stage4_providers.py` — 13 mocked provider capability/contract tests across all 7 providers.
- `tests/test_stage4_mcp_contracts.py` — 5 MCP contract, input-validation, error-envelope, confirmation, REST/MCP parity, and non-invasive `apply_cart_changes` Stage 0 dependency scaffold tests.
- `tests/test_stage4_security.py` — 7 security tests (JWT validation, cross-user ownership isolation, confirmation expiry/reuse, chat prompt injection, restaurant description exclusion, allergy/diet/budget enforcement, unexpected args & secret redaction).
- `docs/architecture/STAGES_1_4_IMPLEMENTATION.md`
- `docs/security/OAUTH_2_1_DESIGN.md` (design only — NOT implemented)
- `docs/security/STAGE_4_HARDENING_MATRIX.md`
- `STAGES_1_4_IMPLEMENTATION_REPORT.md`

---

## 2. Files Changed & New Migrations

### Modified existing files (minimal, surgical edits)
- `app/config.py` (+9 lines: 6 opt-in properties, all disabled by default)
- `app/genie/agent.py` (+33/-4 lines: disabled-by-default shadow hook after `save_state`, explicit column list in `save_state` incrementing `version = conversations.version + 1` on `ON CONFLICT (id) DO UPDATE`)

### New migrations (all additive)
- `app/migrations/004_intent_shadow.sql`
- `app/migrations/005_conversation_version.sql`
- `app/migrations/006_turn_traces.sql`

### No new mandatory runtime dependencies
`requirements.txt` and `requirements-dev.txt` were NOT modified. MCP SDK remains pinned at `mcp==1.30.0`. Python 3.11 compatible.

---

## 3. Verification Record

All test commands in this Windows sandbox required `$env:NO_PROXY="127.0.0.1,localhost"` because the sandbox sets `http_proxy=http://127.0.0.1:55744`, which otherwise breaks loopback requests with HTTP 400.

### Focused tests run and passed (after review hardening fixes)
| Command / Test File | Result | Notes |
|---|---|---|
| `pytest tests/test_stage1_intent_shadow.py tests/test_stage2_fsm.py tests/test_stage3_replies_telemetry.py tests/test_stage4_providers.py tests/test_stage4_security.py tests/test_stage4_mcp_contracts.py -v` | **142 passed** in 27.70s | Mocked HTTP transports + local server + end-to-end `run_turn` shadow timeout/error isolation (mocked under `GENIE_PLANNER=rules`) + strict wire-schema sanitizers + FSM negation/safety gates (incl. negated `change_limit` and `ORDER_COMPLETED` preservation) + reply/telemetry regressions |
| `pytest tests/test_mcp.py tests/test_agent.py tests/test_group_orders.py tests/test_stage0_final.py -q` | **496 passed, 1 failed** in 290.80s | Only failure is `test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data` (hardcoded migration list below) |

### Existing test failing (intentionally NOT modified)
| Test | Result | Cause |
|---|---|---|
| `tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data` | **1 failed** | Hardcodes `assert db.migrate() == ["002_group_sessions.sql", "003_ai_connections.sql"]`. Our 3 new additive migrations (`004`, `005`, `006`) migrate cleanly and idempotently; test assertion was NOT weakened/edited and must be updated deliberately upon integration. |

### Local security / dependency checks
- `python -m pip_audit --version`: **not installed** in this environment.
- `python -m bandit --version`: **not installed** in this environment.
- `python -m pip check`: reported one pre-existing unrelated global-environment mismatch (`openai-agents 0.20.0 has requirement websockets<17,>=15.0, but you have websockets 13.1`). `openai-agents` is not in `requirements.txt`.

### Tests NOT run
- Complete repository pytest suite (remaining files outside `test_stage1..4*`, `test_mcp.py`, `test_agent.py`, `test_group_orders.py`, `test_stage0_final.py`) was NOT run.
- Live LLM provider calls (OpenAI, Anthropic, Gemini, Groq, OpenRouter, NVIDIA, Claude CLI) were NOT run; all provider tests are mocked / stand-in only.
- Independent H19 blind evaluation set was NOT created, inspected, or run.

---

## 4. Features Still Disabled by Default

- `GENIE_INTENT_SHADOW=0`
- `GENIE_FSM_ENABLED=0`
- `GENIE_REPLIES_ENABLED=0`
- `GENIE_TELEMETRY_ENABLED=0`
- OAuth 2.1 (design doc only; not implemented)
- MCP SDK major upgrade (deferred; pinned `mcp==1.30.0`)
- Legacy cleanup (inventory documented; nothing removed)

---

## 5. Known Limitations & Dependencies on Stage 0

1. **`test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data`** fails on its hardcoded migration list `["002_group_sessions.sql", "003_ai_connections.sql"]` because `004`–`006` were added.
2. **`apply_cart_changes` MCP tool** is NOT yet registered on `app/mcp_server.py` at baseline `677611d`. Reconcile once Stage 0 publishes it (scaffold present in `tests/test_stage4_mcp_contracts.py`).
3. **Stage 2 FSM runtime integration** is intentionally NOT wired into `agent.py`'s live turn loop yet because Stage 0's transaction layer is still evolving.
4. **Stage 3 replies & telemetry** are implemented as tested standalone modules, not yet hooked into `agent.py`'s streaming loop behind their flags.
5. **Live structured-output compatibility** is unverified for all 7 providers (`verified_live_structured=False`).
6. **Shadow-mode `run_turn` test coverage**: `tests/test_stage1_intent_shadow.py` includes `test_shadow_failure_never_fails_user_turn` (runs with `GENIE_PLANNER=rules` and no API key) plus `test_run_turn_shadow_enabled_failing_or_slow_never_breaks_turn` and `test_run_turn_shadow_hook_exception_does_not_drop_done_event`, which mock `structured.structured_call` / `nlu.parse` under `GENIE_PLANNER=rules`. Exercising `shadow.run_shadow` end-to-end inside `run_turn` against a live LLM API remains a next test.
7. **Anticipated rebase conflicts with Stage 0**: `app/genie/agent.py` (around `save_state` and end of `run_turn`), `app/config.py`, and possibly `tests/test_group_orders.py` / `app/migrations/` numbering if Stage 0 adds a migration `004_*`.

---

## 6. Exact Next Steps

1. Wait for independent Stage 0 acceptance.
2. Rebase `feat/stages-1-4-foundation` onto accepted Stage 0; renumber migrations `004`–`006` if Stage 0 introduces its own `004_*.sql`; update `test_group_orders.py`'s expected migration list explicitly.
3. Reconcile `tests/test_stage4_mcp_contracts.py` against canonical `apply_cart_changes`.
4. Wire Stage 3 `telemetry.record_trace()` into `agent.py` behind `GENIE_TELEMETRY_ENABLED=1` and run the full pytest suite cleanly.
5. Run live structured-output smoke tests against configured providers (recording real `verified_live_structured` results).
6. Enable `GENIE_INTENT_SHADOW=1` in staging to measure IntentFrame parity before wiring Stage 2 FSM into live execution.
