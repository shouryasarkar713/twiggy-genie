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
- `tests/test_stage1_intent_shadow.py` — 44 tests.

### Stage 2 — Pure Deterministic FSM & Optimistic Concurrency (Commit `e2c1f26`)
- `app/genie/fsm.py` — Pure, immutable `transition(state, event, context) -> TransitionResult` with 9 phases, 22 event kinds, bounded duplicate-event detection (32 IDs), explicit confirmation security gates, unresolved-allergy blocking, tighter-constraint invalidation, error/recovery handling, and `event_from_intent_frame()` delegating confirmation eligibility to `app.genie.nlu`.
- `app/genie/fsm_store.py` — `load_fsm_state`, `save_fsm_state` with atomic CAS (`WHERE id = ? AND user_id = ? AND version = ?`) raising `OptimisticConcurrencyError` (HTTP 409), `recover_interrupted()` failing closed on interrupted transitions, and sequential `execute_effects()` halting on first error.
- `app/migrations/005_conversation_version.sql` — Additive `ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0`.
- `app/genie/agent.py` — Updated `save_state()` to use explicit column names `(id, user_id, state, updated_at)` so legacy writes remain compatible with `conversations.version`.
- `app/config.py` — Added `GENIE_FSM_ENABLED` (default `"0"`).
- `tests/test_stage2_fsm.py` — 25 tests.

### Stage 3 — Deterministic Replies & SQLite Telemetry (Commit `89159f2`)
- `app/genie/replies.py` — Plain Python response helpers (`ReplyResult`) grounded strictly in authoritative handler results; never invents prices, totals, ETAs, order IDs, or statuses; never claims success on `ok=False` or incomplete payloads.
- `app/genie/telemetry.py` — Dependency-free SQLite structured traces (`TraceRecord`, `build_trace`, `record_trace`, `query_traces`, `prune_traces`, `hash_user_id`, `redact_dict`, `summarize_tool_ledger`). Redacts API keys, bearer tokens, passwords, prompts, completions, and PII; catches all write failures so telemetry can never affect commerce results.
- `app/migrations/006_turn_traces.sql` — Additive `turn_traces` table with indexes.
- `app/config.py` — Added `GENIE_REPLIES_ENABLED` (default `"0"`), `GENIE_TELEMETRY_ENABLED` (default `"0"`), and `GENIE_TELEMETRY_RETENTION_DAYS` (default `"30"`).
- `tests/test_stage3_replies_telemetry.py` — 12 tests.

### Stage 4 — Hardening Groundwork & Documentation (this commit)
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
- `app/genie/agent.py` (+29/-4 lines: disabled-by-default shadow hook after `save_state`, explicit column list in `save_state`)

### New migrations (all additive)
- `app/migrations/004_intent_shadow.sql`
- `app/migrations/005_conversation_version.sql`
- `app/migrations/006_turn_traces.sql`

### No new mandatory runtime dependencies
`requirements.txt` and `requirements-dev.txt` were NOT modified. MCP SDK remains pinned at `mcp==1.30.0`. Python 3.11 compatible.

---

## 3. Verification Record

All test commands in this Windows sandbox required `$env:NO_PROXY="127.0.0.1,localhost"` because the sandbox sets `http_proxy=http://127.0.0.1:55744`, which otherwise breaks loopback requests with HTTP 400.

### Focused tests run and passed
| Command / Test File | Result | Notes |
|---|---|---|
| `pytest tests/test_stage1_intent_shadow.py -v` | **44 passed** in 21.53s | Mocked HTTP transports + local server for shadow isolation |
| `pytest tests/test_stage2_fsm.py -v` | **25 passed** in 26.46s | Pure FSM + adapter + real SQLite CAS & concurrent threads |
| `pytest tests/test_stage3_replies_telemetry.py -v` | **12 passed** in 19.34s | Reply grounding + real SQLite traces, redaction, pruning, failure isolation |
| `pytest tests/test_stage4_providers.py -v` | **13 passed** | Mocked HTTP transports + stand-in subprocess for `claude_cli` |
| `pytest tests/test_stage4_mcp_contracts.py -v` | **5 passed** in 76.77s | Real Streamable HTTP MCP server + REST parity |
| `pytest tests/test_stage4_security.py -v` | **7 passed** | Real HTTP/MCP auth, ownership, injection, restrictions |
| `pytest tests/test_mcp.py -q` | **42 passed** | Existing MCP regression suite |

### Existing test failing (intentionally NOT modified)
| Test | Result | Cause |
|---|---|---|
| `tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data` | **1 failed** | Hardcodes `assert db.migrate() == ["002_group_sessions.sql", "003_ai_connections.sql"]`. Our 3 new additive migrations (`004`, `005`, `006`) migrate cleanly and idempotently; test assertion was NOT weakened/edited and must be updated deliberately upon integration. |

### Local security / dependency checks
- `python -m pip_audit --version`: **not installed** in this environment.
- `python -m bandit --version`: **not installed** in this environment.
- `python -m pip check`: reported one pre-existing unrelated global-environment mismatch (`openai-agents 0.20.0 has requirement websockets<17,>=15.0, but you have websockets 13.1`). `openai-agents` is not in `requirements.txt`.

### Tests NOT run
- Full pytest suite (462+ tests) was NOT run due to sandbox loopback latency (~1–2 min per small MCP test file) and avoiding contention while Stage 0 work may run concurrently.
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
6. **Shadow-mode `run_turn` test coverage** (`test_shadow_failure_never_fails_user_turn`) used `GENIE_PLANNER=rules` with no API key; exercising `shadow.run_shadow` end-to-end inside `run_turn` against a live or scripted LLM mock server remains a good next test.
7. **Anticipated rebase conflicts with Stage 0**: `app/genie/agent.py` (around `save_state` and end of `run_turn`), `app/config.py`, and possibly `tests/test_group_orders.py` / `app/migrations/` numbering if Stage 0 adds a migration `004_*`.

---

## 6. Exact Next Steps

1. Wait for independent Stage 0 acceptance.
2. Rebase `feat/stages-1-4-foundation` onto accepted Stage 0; renumber migrations `004`–`006` if Stage 0 introduces its own `004_*.sql`; update `test_group_orders.py`'s expected migration list explicitly.
3. Reconcile `tests/test_stage4_mcp_contracts.py` against canonical `apply_cart_changes`.
4. Wire Stage 3 `telemetry.record_trace()` into `agent.py` behind `GENIE_TELEMETRY_ENABLED=1` and run the full pytest suite cleanly.
5. Run live structured-output smoke tests against configured providers (recording real `verified_live_structured` results).
6. Enable `GENIE_INTENT_SHADOW=1` in staging to measure IntentFrame parity before wiring Stage 2 FSM into live execution.
