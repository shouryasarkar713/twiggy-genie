# Twiggy Genie — Stages 1–4 Independent Review Remediation Report

> **Status:** Remediation branch `fix/stages1-4-review-remediation` (branched from `3401e55` in isolated worktree `E:\Twiggy\twiggy-genie-stages1234-remediation`).
> **Not production-ready:** All new runtime paths remain disabled/unwired. This branch resolves the review findings for independent re-review prior to Stage 0 integration.
> **Original reviewed worktree:** `E:\Twiggy\twiggy-genie-stages1234` (`feat/stages-1-4-foundation`) remains completely untouched and clean at `3401e55`.

## 1. Branch & Commit Summary

Base commit: `677611ddd8548bc064dca442a887e0fa632445d8`
Reviewed baseline: `3401e5595b50393c3b673e0080d48094d61ce928`
Remediation branch: `fix/stages1-4-review-remediation`

| Order | Commit | Scope |
|---|---|---|
| 1 | `e53edfe` | Migration rollback compatibility (`conversation_versions` + triggers preserving 4-column `conversations`), atomic concurrent `db.migrate()`, comprehensive upgrade tests (`P1-6`, `P1-7`, `P2-1`) |
| 2 | `b988939` | Remove live `shadow.run_shadow()` call site from `agent.run_turn()`, validate `intent_shadow_timeout_seconds` (`P1-1`..`P1-5`, `P2-11`) |
| 3 | `2ca6d58` | `IntentFrame` strictness, shared `confirm_gate.py`, `confirmation_id` binding, deterministic corroboration (EN/Hinglish/Devanagari), restriction priority & standing ceilings, `get_order_history` mapping, uncertain allergy clearing (`P0-1`..`P0-3`, `P2-8`, `P2-11`) |
| 4 | `a938188` | Durable `007_fsm_effects.sql` ledger, `PendingEffect`, crash recovery preserving IDs, reconciliation helpers, strict `execute_effects` outcomes, cross-writer CAS & ownership error (`P1-8`..`P1-10`) |
| 5 | `3fa4e3a` | Canonical `app/genie/cart_adapter.py` translating FSM cart ops to Stage 0 `a1d62a3` `apply_cart_changes` contract (`P1-11`) |
| 6 | `9d32a7f` | Explicit `unknown_outcome()` replies, dry-run/staged/applied/failed/unknown cart differentiation (`P1-12`, `P2-10`) |
| 7 | `a5f857a` | Compact `IntentFrameWire` within Anthropic limits, OpenAI/CLI refusal & truncation checks, `--strict-mcp-config`, request config forwarding (`P1-13`, `P2-2`..`P2-4`) |
| 8 | `b06fcf4` | Allow-listed telemetry IDs, recursive secret/URL/exception/email redaction, keyed HMAC `user_ref`, scheduled `prune_all()`, strict MCP `additionalProperties: false` schemas (`P2-5`..`P2-7`, `P2-9`) |
| 9 | `f221207` | Updated architecture/security docs and this remediation report |
| 10 | `395f1db` | Follow-up review fixes: restrict allergy-clearing words & block uncertain/quoted clears, block negated/quoted `postpone_order` & `decline_order`, exit `ERROR_RECOVERY` on `CART_EDIT_COMPLETED` (`P0-1`, `P0-2`, `P1-9`) |
| 11 | `a4f6802` | Follow-up review fixes: preserve `existing["fsm"]` on non-CAS `save_state` even when snapshot contains `"fsm"`, clear `awaiting_confirmation` on save conflict, raise `DuplicateEffectEventError` on `(conversation_id, event_id)` conflict (`P1-8`, `P1-9`) |
| 12 | `2f44276` | Follow-up review fixes: bounded `batch_size=500` retention pruning and run initial prune on first simulator tick (`P2-7`) |

No mandatory runtime dependencies were added. No live provider APIs were called. H19 was not accessed or created. No push, merge, rebase, or deploy was performed.

## 2. Finding-by-Finding Disposition

| ID | Severity | Disposition | Root Cause | Exact Changed Files / Functions | Commit | Verification Tests |
|---|---|---|---|---|---|---|
| **P0-1** | P0 (dormant) | **Fixed** | Adapter trusted model labels & flags for cancel/clear/lift/change_limit/decline/postpone | `app/genie/fsm.py` (`_corroborates_cancel`, `_corroborates_cart_edit`, `_corroborates_lift_limit`, `_amount_in_text`, `_NEGATED_POSTPONE`, `event_from_intent_frame`) | `2ca6d58`, `395f1db` | `tests/test_stage2_safety_remediation.py::test_p0_1_*` (incl. Devanagari, Hinglish, negated postpone, quoted/negated decline) |
| **P0-2** | P0 (dormant) | **Fixed** | `needs_clarification` outranked allergies; `this_order_only`/negated ceilings dropped; `ORDER_PLACED` wiped standing ceilings; no ingredient-question guard; unrelated `"that's all"` or uncertain questions cleared unresolved allergies | `app/genie/fsm.py` (`ConversationState.standing_max_total`, `CONSTRAINT_UPDATED`, `ORDER_PLACED`, `_CLEAR_ALLERGY_WORDS`, `_UNCERTAINTY_WORDS`, `event_from_intent_frame`), `app/genie/fsm_store.py` (`deserialize_state`) | `2ca6d58`, `395f1db` | `tests/test_stage2_safety_remediation.py::test_p0_2_*` |
| **P0-3** | P0 (dormant) | **Fixed** | FSM bypassed `_bare_yes_to_something_else` and did not bind confirmation event to `confirmation_id` | `app/genie/confirm_gate.py` (`bare_yes_to_something_else`, `verify_confirmation_eligibility`), `app/genie/agent.py`, `app/genie/fsm.py` (`USER_CONFIRMED_EXPLICIT`, `event_from_intent_frame`) | `2ca6d58` | `tests/test_stage2_safety_remediation.py::test_p0_3_*`, `tests/test_stage2_fsm.py` |
| **P1-1** | P1 (flag) | **Fixed (removed hook)** | `run_turn()` ran shadow hook even when `refusal` blocked non-local `claude_cli` | `app/genie/agent.py` (removed `shadow` import and `run_shadow()` call site) | `b988939` | `tests/test_stage1_intent_shadow.py::test_run_turn_shadow_hook_exception_does_not_drop_done_event` |
| **P1-2** | P1 (flag) | **Fixed (removed hook)** | Synchronous shadow wait inside conversation lock delayed `done` by ~15.5 s | `app/genie/agent.py` (removed `run_shadow()` call site) | `b988939` | `tests/test_stage1_intent_shadow.py::test_run_turn_shadow_enabled_failing_or_slow_never_breaks_turn` |
| **P1-3** | P1 (flag) | **Fixed (removed hook)** | Shadow call kept `work()` running past `save_state()`, defeating disconnect withdrawal | `app/genie/agent.py` (removed `run_shadow()` call site) | `b988939` | `tests/test_stage1_intent_shadow.py::test_run_turn_shadow_hook_exception_does_not_drop_done_event` (disconnect case) |
| **P1-4** | P1 (flag) | **Fixed (removed hook)** | Shadow ran under `rules` planner and exhausted user budgets | `app/genie/agent.py` (removed `run_shadow()` call site) | `b988939` | `tests/test_stage1_intent_shadow.py::test_run_turn_shadow_hook_exception_does_not_drop_done_event` (`rules` & budget=0 cases) |
| **P1-5** | P1 (flag) | **Fixed (removed hook)** | Shadow snapshotted history/pending *after* legacy turn ran | `app/genie/agent.py` (removed `run_shadow()` call site; snapshot-before requirement documented) | `b988939` | Documented in `docs/architecture/STAGES_1_4_IMPLEMENTATION.md` |
| **P1-6** | P1 (live blocker) | **Fixed (schema redesign)** | `ALTER TABLE conversations ADD COLUMN version` broke unmodified `677611d`/`a1d62a3` `INSERT INTO conversations VALUES (?,?,?,?)` | `app/migrations/005_conversation_version.sql` (`conversation_versions` + triggers), `app/genie/agent.py`, `app/genie/fsm_store.py` | `e53edfe` | `tests/test_migrations_remediation.py::test_legacy_unmodified_677611d_writer_works_and_preserves_versioning`, `tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data` |
| **P1-7** | P1 (blocker) | **Fixed** | Upgrade test checked stale 2-migration list and skipped conversations/versions/new tables | `tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data`, `tests/test_migrations_remediation.py` | `e53edfe`, `a938188` | 6 migration tests (fresh, 001-only, 001–003, group/conv data, FKs, version defaults, idempotency, legacy writer) |
| **P1-8** | P1 (dormant) | **Fixed** | Legacy `save_state()` overwrote newer FSM state (incl. stale snapshot carrying `"fsm"`) and returned silently on ownership mismatch | `app/genie/agent.py` (`load_state_with_version`, `save_state`, `run_turn`) | `a938188`, `a4f6802` | `tests/test_stage2_effects_concurrency.py::test_p1_8_*` |
| **P1-9** | P1 (dormant) | **Fixed** | No durable pending effect; conflicting events allowed; 32-event ring allowed replay; recovery discarded `confirmation_id`; `CART_EDIT_COMPLETED` left `ERROR_RECOVERY`; duplicate `(conversation_id, event_id)` leaked raw `IntegrityError` | `app/migrations/007_fsm_effects.sql`, `app/genie/fsm.py` (`PendingEffect`, `EFFECT_IN_FLIGHT`, `CART_EDIT_COMPLETED`), `app/genie/fsm_store.py` (`DuplicateEffectEventError`, `save_fsm_state`, `load_fsm_state`, `recover_interrupted`, `has_recorded_effect_event`, `reconcile_place_order`, `reconcile_cart_effect`) | `a938188`, `395f1db`, `a4f6802` | `tests/test_stage2_effects_concurrency.py::test_p1_9_*` |
| **P1-10** | P1 (dormant) | **Fixed** | `result.get("ok", True)` treated missing `ok` as success; no `continuation`/`unknown` classification; allowed multiple mutating effects | `app/genie/fsm_store.py` (`execute_effects`, `EffectOutcome`, `MULTIPLE_MUTATIONS_REFUSED`) | `a938188` | `tests/test_stage2_effects_concurrency.py::test_p1_10_*` |
| **P1-11** | P1 (integration) | **Fixed against `a1d62a3`** | FSM emitted internal `change_cart` instead of Stage 0 `apply_cart_changes` | `app/genie/cart_adapter.py` (`translate_cart_operations`), `app/genie/fsm.py` (`CART_EDIT_REQUESTED`) | `3fa4e3a` | `tests/test_stage2_cart_adapter.py` (5 tests mirroring `a1d62a3:app/schemas.py::CartOperation`; **pending revalidation after Stage 0 settles**) |
| **P1-12** | P1 (dormant) | **Fixed** | `place_order` returning `None` or `TIMEOUT` claimed "No order was placed" / "I did not place" | `app/genie/replies.py` (`unknown_outcome`, `order_placed`, `order_cancelled`, `from_tool_result`) | `9d32a7f` | `tests/test_stage3_replies_telemetry.py::test_p1_12_*` |
| **P1-13** | P1 (flag) | **Fixed (schema) / live unverified** | Full `IntentFrame` schema exceeded Anthropic 24-optional / 16-union limits (36 / 18) | `app/genie/intent_frame.py` (`IntentFrameWire`, `count_schema_complexity`), `app/genie/structured.py` (`structured_call`) | `a5f857a` | `tests/test_stage4_providers.py::test_p1_13_anthropic_wire_schema_within_complexity_limits` (<=24 optional, <=16 union verified locally; live API unverified) |
| **P2-1** | P2 | **Fixed** | Concurrent startup migrations raced outside write lock | `app/db.py` (`_split_sql_statements`, `_run_busy_retry`, `migrate`) | `e53edfe` | `tests/test_migrations_remediation.py::test_interrupted_migration_rolls_back_atomically`, `test_concurrent_multiprocess_migration_fresh_and_existing` |
| **P2-2** | P2 | **Fixed** | OpenAI `message.refusal` retried as `INVALID_JSON`; CLI ignored refusal/truncation `stop_reason` | `app/genie/structured.py` (`_call_openai_compat`, `_call_cli`) | `a5f857a` | `tests/test_stage4_providers.py::test_p2_2_*` |
| **P2-3** | P2 | **Fixed** | Structured CLI invocation omitted `--strict-mcp-config` | `app/genie/structured.py` (`_cli_args`) | `a5f857a` | `tests/test_stage4_providers.py::test_p2_2_and_p2_3_*` |
| **P2-4** | P2 | **Fixed (mocked) / live unverified** | Ignored `effort`, `nvidia_max_tokens`, `llm_temperature`, `llm_extra_body`; forced `temperature=0` | `app/genie/structured.py` (`_call_openai_compat`, `_call_anthropic`, `_call_cli`) | `a5f857a` | `tests/test_stage4_providers.py::test_p2_4_provider_request_configuration_forwarded` |
| **P2-5** | P2 | **Fixed** | 12/12 extra redaction cases leaked; `conversation_id`/`eval_case_id` stored raw | `app/genie/telemetry.py` (`_sanitize_id`, `_is_sensitive_key`, `_redact_string`, `redact_value`, `build_trace`, `record_trace`) | `b06fcf4` | `tests/test_stage3_replies_telemetry.py::test_p2_5_redaction_covers_all_probe_t1_and_t2_cases` |
| **P2-6** | P2 | **Fixed** | Unkeyed SHA-256 `user_ref` was reversible given `users` table | `app/config.py` (`telemetry_hmac_secret`), `app/genie/telemetry.py` (`hash_user_id`), `app/genie/shadow.py` (`_hash_user`) | `b06fcf4` | `tests/test_stage3_replies_telemetry.py::test_p2_6_user_ref_uses_keyed_hmac_not_unkeyed_sha256` |
| **P2-7** | P2 | **Fixed** | Nothing called `prune_traces`; `intent_shadow_logs` had no pruning; deletes were unbounded and skipped first hour after boot | `app/genie/telemetry.py` (`prune_traces`, `prune_shadow_logs`, `prune_all`), `app/main.py` (`_simulate`) | `b06fcf4`, `2f44276` | `tests/test_stage3_replies_telemetry.py::test_p2_7_*` |
| **P2-8** | P2 | **Fixed** | `IntentFrame` coerced `true`->1, `"3"`->3, `"no"`->False; incomplete ops accepted; low confidence ignored | `app/genie/intent_frame.py` (`strict=True`, `_check_confidence_strict`, `_check_action_semantics`), `app/genie/fsm.py` (`MIN_STATE_CHANGING_CONFIDENCE`) | `2ca6d58` | `tests/test_stage2_safety_remediation.py::test_p2_8_*` |
| **P2-9** | P2 | **Fixed** | MCP tools accepted extra args (`user_id`, `price`, `bogus`); schemas omitted `additionalProperties: false` | `app/mcp_server.py` (`_enforce_strict_tool_schemas`) | `b06fcf4` | `tests/test_stage4_security.py::test_p2_9_mcp_rejects_extra_arguments_and_sets_additional_properties_false` |
| **P2-10** | P2 | **Fixed** | Dry-run `apply_cart_changes` and staged `change_cart` falsely reported updated/completed | `app/genie/replies.py` (`cart_change_result`, `from_tool_result`) | `9d32a7f` | `tests/test_stage3_replies_telemetry.py::test_p2_10_*` |
| **P2-11** | P2 | **Fixed** | `get_order_history` mapped to clarification; uncertain allergy never cleared; bad timeouts accepted; unused flags undocumented | `app/genie/fsm.py` (`ORDER_HISTORY_REQUESTED`, `clears_allergy`), `app/config.py` (`intent_shadow_timeout_seconds`), docs | `b988939`, `2ca6d58` | `tests/test_stage1_intent_shadow.py::test_shadow_timeout_rejects_invalid_values`, `tests/test_stage2_safety_remediation.py::test_p2_11_*` |

## 3. Migration & Rollback Compatibility Strategy

Migration `005_conversation_version.sql` preserves the **exact 4-column positional shape** of `conversations` (`id`, `user_id`, `state`, `updated_at`) and places optimistic-concurrency versions in a separate additive table `conversation_versions` maintained by `AFTER INSERT` / `AFTER UPDATE` triggers.

- **Supported rollback targets (proven by tests):**
  - Unmodified `677611d` (`INSERT INTO conversations VALUES (?,?,?,?) ... ON CONFLICT ... WHERE conversations.user_id = excluded.user_id`)
  - Unmodified `a1d62a3` (same SQL statement)
  - Both automatically bump `conversation_versions.version` on insert/update and skip trigger execution when cross-user `WHERE` prevents an update.
- **No Stage 0 change is required** for rollback compatibility with `677611d` or `a1d62a3`.
- **Additive migration `007_fsm_effects.sql`:** adds `fsm_effects` (foreign-keyed to `conversations(id) ON DELETE CASCADE` and `users(id)`), leaving all existing tables untouched.
- **Atomic concurrent migrations (`P2-1`):** `app/db.py::migrate()` executes each migration statement inside `BEGIN IMMEDIATE` (using `sqlite3.complete_statement()` so trigger bodies remain intact), re-reads `schema_migrations` inside the write lock, and rolls back atomically on failure.

## 4. Test Verification Record

Environment: Windows, Python `3.11.0`, pytest `9.1.1`, `NO_PROXY=127.0.0.1,localhost`.

| Run | Command / Scope | Result |
|---|---|---|
| Baseline `3401e55` (per review report) | 6 `test_stage*` files + upgrade test | 142 passed, 1 failed (`test_upgrading_an_existing_database_keeps_its_data`) |
| Remediation `b06fcf4` | Prior 11-file focused suite | 219 passed in 40.77s |
| Remediation `2f44276` | Same 11-file focused suite including 16 new regression cases for follow-up review findings | **235 passed in 40.62s** |
| Full repository suite | **Not run** (Stage 0 agent active in separate worktree) | Pending post-Stage-0 integration |
| Live provider API calls | **Not run** (explicitly prohibited in this remediation) | Pending staging smoke tests |
| H19 evaluation | **Not run** | Outside implementation track |

Note: One earlier run of `test_stage1_intent_shadow.py::test_structured_call_total_timeout_budget_shared_with_repair` hit Windows timer jitter (`0.453s < 0.45s`); it passed cleanly in the 219-test run above.

## 5. Remaining Stage 0 Integration Dependencies & Unresolved Risks

1. **Stage 0 `apply_cart_changes` revalidation (pending Stage 0 completion):** `app/genie/cart_adapter.py` targets committed `a1d62a3`. Once Stage 0 finishes and its uncommitted changes settle, revalidate argument names, bounds, `expected_version`, `dry_run`, and `applied` fields, and run an end-to-end test calling the real registered `apply_cart_changes` MCP tool.
2. **Full repository test suite:** Not run while Stage 0's suite is active; must be run on the integrated tree after rebase.
3. **Provider live verification:** All 7 providers remain `verified_live_structured=False`. Anthropic internal complexity limits on models newer than Claude 5.5 are unpublished; CLI `--json-schema` complexity limits are also unverified live.
4. **Shadow reintroduction:** Not present on the live turn path. Reintroducing shadow mode requires an independent bounded task outside the conversation lock, post-`done` emission, pre-turn context snapshotting, refusal/locality gating, and its own budget + concurrency slot.
5. **Telemetry redaction limits:** Allow-listing IDs and recursive regex/key-list redaction materially reduce leakage risk but cannot guarantee removal of all free-text PII. `user_ref` is keyed HMAC pseudonymization (not anonymization); rotating `TELEMETRY_HMAC_SECRET` breaks historical trace correlation.
6. **Synchronous telemetry writes:** `record_trace()` uses synchronous `db.write()` and should be called via `asyncio.to_thread()` if wired into async code.
7. **Windows CLI subprocess cleanup:** `process.kill(); await process.wait()` after timeout was not stress-tested under heavy Windows process load.
8. **Deferred items:** OAuth 2.1 implementation (`docs/security/OAUTH_2_1_DESIGN.md`), MCP SDK major upgrade (kept pinned at `1.30.0`), legacy module cleanup (`nlu.py`, `planner_rules.py`, `cart_commands.py`, internal `change_cart`), and provider 429/5xx retries in `structured_call`.

## 6. Activation Restrictions

- Keep `GENIE_INTENT_SHADOW=0`, `GENIE_FSM_ENABLED=0`, `GENIE_REPLIES_ENABLED=0`, and `GENIE_TELEMETRY_ENABLED=0`.
- `GENIE_FSM_ENABLED` and `GENIE_REPLIES_ENABLED` are reserved flags with no live wiring in `agent.py`.
- Do NOT wire the FSM or shadow mode into live turns until Stage 0 is finalized, integrated, full-suite tested, and live provider smoke tests pass.
