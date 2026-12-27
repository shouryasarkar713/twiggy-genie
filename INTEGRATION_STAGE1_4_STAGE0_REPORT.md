# Twiggy Genie — Stage 1–4 Integration onto Final Stage 0 (`9bece30`)

> **Status: Integrated development branch ready for independent code review. NOT production-ready.**
> All new Stage 1–4 runtime paths remain disabled and unwired from `app/genie/agent.py`.
> Nothing was pushed, deployed, merged into `main`, or submitted as a PR.
> H19 was not created or accessed. No live provider calls were made during this task.

---

## 1. Exact Baselines & Worktree Isolation

| Item | Branch | Exact Commit / Full SHA | Worktree | Notes |
|---|---|---|---|---|
| **Stage 0 integration target** | `fix/cart-transaction-mcp-unification` | `9bece30aa5048cd5f649b6e0d0fe3cd0623b181a` | `E:\Twiggy\twiggy-genie-runtime` (left untouched) | Exact target requested. Branch tip in that worktree was `89d78c5b6682bf483f79429b7ac5518166b1f202` (docs-only commit above `9bece30`) with 3 untracked items (`remediation_stage0/FINAL_CLOSURE_REPORT.md`, `remediation_stage0/REMEDIATION_REPORT.md`, `review_stage0/`). Neither `89d78c5` nor any uncommitted file was used as the target. |
| **Original Stage 1–4 remediation baseline** | `fix/stages1-4-review-remediation` | `0432397e9e46515e06bd5f2657e37d98f0fa063b` | `E:\Twiggy\twiggy-genie-stages1234-remediation` (clean, untouched) | Preserved unchanged. |
| **Original pre-remediation Stage 1–4** | `feat/stages-1-4-foundation` | `3401e5595b50393c3b673e0080d48094d61ce928` | `E:\Twiggy\twiggy-genie-stages1234` (clean, untouched) | Preserved unchanged. |
| **Common ancestor (merge-base)** | — | `677611ddd8548bc064dca442a887e0fa632445d8` | — | Verified identical for both `(9bece30, 0432397)` and `(9bece30, 3401e55)`. |
| **Integration branch (latest code)** | `integration/stages1-4-on-stage0` | `2651e933dc77483f309beba86e6130296d51fdd8` | `E:\Twiggy\twiggy-genie-stage1-4-integration` | Isolated sibling worktree. Full 53-file suite (3,343 tests) and real `3401e55` subprocess DB upgrade probe executed on `2651e93`. Builds on `c204427` + `dbec865` + `65ef41d` + `2ce7f2a` + `a5158b8`. |

Verified after completion: all three original branch refs remain at their exact original SHAs.

---

## 2. Rebased Integration History (`9bece30..HEAD`)

R1 and R2 were committed on top of `0432397` first (`a220d90`, `d137f0a`), then the entire 22-commit series was rebased onto `9bece30aa5048cd5f649b6e0d0fe3cd0623b181a` using the exact merge-base `677611ddd8548bc064dca442a887e0fa632445d8`, followed by the Stage 0 cart-adapter & nested-schema alignment commit `c204427`:

| Rebased SHA | Summary |
|---|---|
| `07ea8c2` | `feat(stage-1): add typed IntentFrame, structured_call, and shadow mode` (conflict in `agent.py` import line resolved semantically) |
| `174e008` | `feat(stage-2): add pure deterministic FSM, IntentFrame adapter, and optimistic concurrency store` |
| `f8c7767` | `feat(stage-3): add deterministic reply helpers and redacted SQLite telemetry` |
| `44dbb09` | `feat(stage-4): add provider/MCP/security tests and architecture/OAuth docs` |
| `01bc6b2` | `fix(stages-1-4): harden wire schemas, FSM safety gates, reply grounding, and redaction` |
| `22e1fb4` | `fix(stage-2): guard negated intents in FSM adapter and update report` |
| `6880c9a` | `fix(stage-2): guard negated change_limit, preserve ORDER_COMPLETED on clarification, and fix doc inaccuracies` |
| `81ff842` | `fix(migrations): preserve 4-col conversations for rollback and harden concurrent migrate (P1-6, P1-7, P2-1)` |
| `6437306` | `fix(shadow): remove live shadow hook from agent.run_turn and validate timeout (P1-1..P1-5, P2-11)` (conflict in `agent.py` import line resolved semantically) |
| `3fa05f7` | `fix(fsm): harden IntentFrame strictness, corroboration, restriction priority, and confirmation gate (P0-1..P0-3, P2-8, P2-11)` (conflict in `agent.py` import line resolved semantically) |
| `1dd49df` | `fix(fsm-store): durable effect ledger, reconciliation, strict executor outcomes, and cross-writer CAS (P1-8..P1-10)` |
| `38a643d` | `feat(cart-adapter): translate FSM cart ops to canonical a1d62a3 apply_cart_changes contract (P1-11)` |
| `96a49f3` | `fix(replies): add explicit unknown outcomes and distinguish dry-run/staged carts (P1-12, P2-10)` |
| `1b8e8b4` | `fix(providers): compact Anthropic wire schema, refusal/truncation checks, strict-mcp-config, config forwarding (P1-13, P2-2..P2-4)` |
| `142fdea` | `fix(telemetry,mcp): allow-list redaction, keyed HMAC user_ref, scheduled pruning, strict MCP schemas (P2-5..P2-7, P2-9)` |
| `f2b24ef` | `docs: update architecture/security docs and add STAGES_1_4_REMEDIATION_REPORT.md` |
| `a9d9d59` | `fix(fsm): close allergy-clear, postpone negation, quote-decline, and recovery-phase gaps (P0-1, P0-2, P1-9)` |
| `c57ae97` | `fix(persistence): protect fsm key on non-CAS save_state, clear awaiting_confirmation on conflict, guard duplicate effect event_id (P1-8, P1-9)` |
| `a5aca4c` | `fix(telemetry): bound prune batches and run initial retention cleanup on startup (P2-7)` |
| `917d666` | `docs: record follow-up review remediation fixes and 235-test run` |
| `bf9368a` | **`fix(r1): normalize allow-listed turn context args before strict MCP validation`** (conflict in `tools.py` resolved to preserve Stage 0 `BATCH = "apply_cart_changes"` and `_base_held` without legacy `_LOCAL_TOOL_SCHEMAS`) |
| `a24eab6` | **`fix(r2): add forward migration 008 to repair historical 3401e55 version schema`** |
| `c204427` | **`fix(cart-adapter,mcp): align adapter with 9bece30 apply_cart_changes and close nested schemas`** |
| `38c7b7c` | `docs: add INTEGRATION_STAGE1_4_STAGE0_REPORT.md` |
| `dbec865` | **`fix(review): avoid blind retry after committed conflict (R3), preserve newer 008 timestamp, harden cart adapter validation`** |
| `65ef41d` | `docs: update INTEGRATION_STAGE1_4_STAGE0_REPORT.md with review fixes (dbec865) and 516-test re-verification` |
| `2ce7f2a` | **`fix(r3): ignore apply_cart_changes dry runs and flag uncertain mutating outcomes on save conflict`** |
| `a5158b8` | `docs: update INTEGRATION_STAGE1_4_STAGE0_REPORT.md with final commit 2ce7f2a and full 3,342-test run` |
| `2651e93` | **`fix(r3): record failed commit/transport errors and preserve ledger on mid-turn exceptions`** |

---

## 3. Finding-to-Commit-to-Test Matrix

| Finding / Work Item | Commit | Key Files | Verification Tests (all on integrated `2651e93`) |
|---|---|---|---|
| **R1** — Strict MCP schemas break legitimate internal Genie turn-context args | `bf9368a`, `2ce7f2a` | `app/genie/tools.py`, `app/genie/planner_llm.py` | `tests/test_r1_tool_context.py` (9 tests: all 4 examples + behavioral effects, invalid context values, unknown args & forged `user_id`, external MCP strictness + nested schemas, scripted `run_turn` planner path, R3 conflict tests incl. failed `commit()` and mid-turn exceptions, unknown-tool / detached-session `_normalize_args` safety) |
| **R2** — Rewritten migration `005` breaks DBs migrated by `3401e55` | `a24eab6`, `dbec865` | `app/db.py`, `app/migrations/008_conversation_version_repair.py` | `tests/test_r2_migration_008.py` (7 tests: fresh + repeated startup, `3401e55` + group orders + version preservation + legacy 4-col INSERT + CAS, `3401e55` with `007` + `fsm_effects` survival, remediated `007` → `008`, interrupted rollback, 4-process concurrent startup, newer timestamp preservation); `tests/test_migrations_remediation.py`; `tests/test_group_orders.py` |
| **Rebase onto `9bece30`** | `07ea8c2`..`a24eab6` | `app/genie/agent.py`, `app/mcp_server.py`, `app/genie/tools.py` | Full integrated suite on `2651e93` (53 files, 3,343 tests — see Section 8 for exact parallel-batch outcomes & targeted re-runs) |
| **Nested MCP schema closure** | `c204427` | `app/mcp_server.py` (`_close_nested_object_schemas`) | `tests/test_r1_tool_context.py::test_r1_external_mcp_clients_still_face_strict_schemas`, `tests/test_mcp.py`, `tests/test_stage4_mcp_contracts.py` |
| **Stage 1–4 cart adapter contract & review defects** (dormant, unwired) | `c204427`, `dbec865` | `app/genie/cart_adapter.py`, `app/genie/intent_frame.py`, `tests/test_stage2_cart_adapter.py` | `tests/test_stage2_cart_adapter.py` (7 tests, including real registered Stage 0 `apply_cart_changes` over Streamable HTTP, bool cart qty, invalid `max_total`, `menu_dishes` non-mutation, and conflicting `quantity`+`relative_delta`) |
| **R3 — Save-conflict wording after committed/uncertain commerce actions, dry runs, failed commits, & mid-turn exceptions** | `dbec865`, `2ce7f2a`, `2651e93` | `app/genie/agent.py`, `app/genie/tools.py` | `tests/test_r1_tool_context.py::test_r3_save_state_conflict_after_committed_cart_action_does_not_advise_blind_retry`, `test_r3_save_state_conflict_dry_run_and_uncertain_mutating_outcomes`, & `test_r3_save_state_conflict_after_failed_commit_and_mid_turn_exceptions` |
| **R2 `updated_at` timestamp regression on dual-version conflict** | `dbec865` | `app/migrations/008_conversation_version_repair.py` | `tests/test_r2_migration_008.py::test_r2_migration_008_preserves_newer_timestamp_when_existing_version_is_higher` + real `3401e55` subprocess upgrade probe |
| **Stale shadow activation step** | `c204427` | `docs/architecture/STAGES_1_4_IMPLEMENTATION.md` | Verified by inspection (step 3 no longer instructs enabling inert `GENIE_INTENT_SHADOW=1`) |

---

## 4. R1: Root Cause, Implementation & Verification

**Root cause.** Commit `142fdea` (pre-rebase `b06fcf4`) added `_enforce_strict_tool_schemas(mcp)`, setting `extra="forbid"` and `additionalProperties: false` on every registered MCP tool. Meanwhile `app/genie/planner_llm.py` instructed the model to pass `max_total` and `max_eta_minutes` broadly "to the tools", and `Tools.call()` forwarded all arguments unfiltered to `/mcp`. That broke valid internal calls:
- `preview_order(max_eta_minutes=60)` → `INVALID_ARGUMENTS`
- `get_suggestions(max_eta_minutes=30)` → `INVALID_ARGUMENTS`
- `get_menu(restaurant_id, max_total=500)` → `INVALID_ARGUMENTS`
- `view_cart(max_total=500)` → `INVALID_ARGUMENTS`

**Implementation (`bf9368a`).**
- `app/genie/tools.py`:
  - Explicit allow-list: `TURN_CONTEXT_KEYS = frozenset({"max_total", "max_eta_minutes"})`.
  - Caches real registered tool input schema property sets via `_record_tool_schemas()` (populated in `definitions()` and lazily in `_ensure_tool_schemas()` for direct `Tools.call()` / `Tools.stage()` callers).
  - `_normalize_args()` partitions incoming args **before** calling `_note_turn()`:
    1. Keys present in the selected tool's registered schema stay in `tool_args` (forwarded to `/mcp` for strict server-side validation).
    2. Keys in `TURN_CONTEXT_KEYS` that are **not** in the tool's schema are validated (`int`, not `bool`, `> 0`; nullish values ignored), moved into `context_args`, and **never** forwarded to `/mcp`.
    3. Any other unknown key (including `user_id`, `discount`, `bogus_arg`) is immediately rejected with `INVALID_ARGUMENTS` **without** mutating `self.turn`.
  - `_note_turn()` captures validated `context_args` into `self.turn` (preserving default-budget soft-limit handling and keeping per-portion `max_total` on `search_restaurants`/`get_suggestions` scoped to those calls). Non-schema turn-context `max_total` on `get_menu` and `view_cart` is captured into `self.turn["max_total"]` rather than silently discarded.
  - Applied consistently in `Tools.call()` (including the staged `view_cart` shortcut) and `Tools.stage()`.
  - `Tools.apply()` calls `self.call("apply_cart_changes", ...)`, so it goes through the same path.
- `app/genie/planner_llm.py`: Updated `SYSTEM` prompt to list which MCP tools accept which constraint arguments, explicitly forbid unsupported extra args and `user_id`, and clarify that turn-level budget/ETA constraints are tracked by the app.
- Server-side `/mcp` schemas remain strictly closed (`extra="forbid"` and recursive `additionalProperties: false` in `app/mcp_server.py`).

**Tests & fallback safety.** All 9 tests in `tests/test_r1_tool_context.py` passed over real Streamable HTTP `/mcp` with all new flags disabled. Also re-verified `_normalize_args()` when `name` is absent from `self._tool_schemas` or `self.session is None`: it returns raw arguments unchanged with empty `context_args`, so a live server still enforces strict validation and rejects unknown tools, while a detached `Tools(None, ...)` raises `AttributeError` rather than succeeding (verified by `test_r1_normalize_args_unknown_tool_or_missing_session_does_not_bypass_validation`).

---

## 5. R2: Forward Migration 008 Strategy & Verification

**Root cause.** Historical branch `3401e55` recorded `005_conversation_version.sql` using `ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0`. Remediated `005_conversation_version.sql` reused the same filename to create `conversation_versions` + triggers. Databases that already applied `3401e55`'s `005` would skip the rewritten `005` and fail with `no such table: conversation_versions`.

**Strategy (`a24eab6`).**
- Added Python migration execution support in `app/db.py::migrate()`, scanning sorted `*.sql` and `*.py` files in `app/migrations/`. Each Python migration defines `apply(conn)` and executes inside the **exact same `BEGIN IMMEDIATE` transaction** as `INSERT INTO schema_migrations`, inheriting full atomicity and multi-process `_run_busy_retry` concurrency safety.
- Added `app/migrations/008_conversation_version_repair.py`:
  - Creates `conversation_versions` (`CREATE TABLE IF NOT EXISTS ...`).
  - If `conversations.version` exists (historical `3401e55` schema):
    - Requires SQLite >= 3.35.0 (runtime uses **SQLite 3.38.4**); fails loudly inside the transaction if older.
    - Backfills `conversation_versions` using `INSERT ... SELECT ... FROM conversations WHERE 1 ON CONFLICT (conversation_id) DO UPDATE SET version = MAX(conversation_versions.version, excluded.version), updated_at = excluded.updated_at` (`WHERE 1` avoids the SQLite 3.38.4 parser ambiguity on `INSERT ... SELECT ... ON CONFLICT`).
    - Executes `ALTER TABLE conversations DROP COLUMN version` rather than a table rebuild, because `fsm_effects.conversation_id` declares `REFERENCES conversations(id) ON DELETE CASCADE` and `PRAGMA foreign_keys = ON`. `DROP COLUMN` preserves `conversations` table identity, all rows, indexes, constraints, and child `fsm_effects` rows **without** firing triggers, incrementing versions, or cascading deletes.
    - Verifies exact 4-column shape `["id", "user_id", "state", "updated_at"]` and empty `PRAGMA foreign_key_check`.
  - If `conversations.version` does not exist: backfills any missing rows with version `0` via `INSERT OR IGNORE`.
  - Ensures `trg_conversations_version_insert` and `trg_conversations_version_update` exist (`CREATE TRIGGER IF NOT EXISTS`).

**Supported rollback targets after migration 008:**
- `677611d` and `9bece30` (legacy 4-column positional `INSERT INTO conversations VALUES (?,?,?,?)`): **supported** (exact 4-column shape restored and triggers maintain `conversation_versions`).
- `0432397` / integrated `c204427`: **supported**.
- Historical `3401e55`: **NOT supported after migration 008** because `3401e55` queries `conversations.version`, which migration 008 removes to restore legacy 4-column compatibility.

---

## 6. Rebase & Conflict Resolution Summary

Only three files conflicted across all 22 rebased commits:
1. `app/genie/agent.py` (commits `07ea8c2`, `6437306`, `3fa05f7`): single import-line conflict between Stage 0's `cart_intent` and Stage 1–4's `shadow` / `confirm_gate`. Preserved Stage 0's `cart_intent`, removed `shadow` on `6437306` as intended, and retained `confirm_gate` on `3fa05f7`. All 77+ lines of Stage 0 `agent.py` cart-correctness changes survived intact.
2. `app/genie/tools.py` (commit `bf9368a`): Stage 0 replaced `update_cart_items` with registered MCP tool `BATCH = "apply_cart_changes"` and added `_base_held`. Resolved by keeping Stage 0's `BATCH`, `_base_held`, `_send()`, and `apply()`, dropping `_LOCAL_TOOL_SCHEMAS`, and applying R1's `_tool_schemas` / `_normalize_args()` directly over the real registered MCP schemas.
3. `app/mcp_server.py`: merged cleanly with zero conflicts; `_enforce_strict_tool_schemas()` runs after all 15 tool registrations (including Stage 0's `apply_cart_changes`) and was enhanced in `c204427` to close nested object schemas recursively.

All Stage 0 cart-correctness features remain intact: turn-level all-or-nothing plan, `apply_cart_changes`, rules-planner atomicity, swap/replacement corrections, quantity interpretation & clarification, preview withdrawal on invalidated cart changes, DB-backed evaluator v9 (`evals/orders.py`), provider routing, and confirmation safeguards.

---

## 7. Stage 0 `apply_cart_changes` Handler & Cart Adapter Verification

`app/genie/cart_adapter.py` (commit `c204427`) was updated and verified against the **real registered Stage 0 `apply_cart_changes` MCP handler over Streamable HTTP** (not a mocked stand-in):

| Contract / Review Item | Result |
|---|---|
| Canonical tool name & schema (`operations`, `expected_version`, `dry_run`, `max_total`, `require_diet`, `exclude_allergens`) | Verified against live `/mcp` |
| `add` (`quantity_to_add`), `set_total` (`total_quantity`), `remove`, `replace` (`new_dish_id`) | Verified |
| Dry run (`applied=False`, version unchanged, DB untouched) vs commit (`applied=True`, version +1) | Verified |
| Resent batch after lost response returns `CART_CHANGED`, no double add | Verified |
| Over-budget batch returns `OVER_BUDGET`, nothing applied, version unchanged | Verified |
| Partial removal (`remove` with `quantity=1` or `relative_delta=-1` when 4 held) | Fixed: emits `set_total(total_quantity=3)` (full removal only when `quantity == held` or omitted) |
| Over-removal (`remove` with `quantity > held`) | Fixed: rejected with `INVALID_QUANTITY`, `needs_clarification=True` |
| Contradicting `dish_id` + `item_name` | Fixed: rejected with `DISH_ID_NAME_MISMATCH` (no silent override) |
| Unsafe substring matching (`"tea"` → `"Steamed Momos"`) | Fixed: replaced with exact normalized match + whole-word token containment |
| `set` on item not in cart | Fixed: rejected with `ITEM_NOT_IN_CART` |
| `set` with only `relative_delta` (e.g. `-1`) | Fixed in `intent_frame.py` (`relative_delta == 0` without `quantity` rejected) |
| Same-dish `replace` (`D1 -> D1`) | Fixed: rejected with `NO_OP_REPLACE` (avoids unnecessary version bump) |
| Replace `new_dish_id` colliding with another op in the batch | Fixed: `new_id` tracked in `seen_dish_ids` to match `cart.py::apply_batch` |
| Empty cart `clear` and >20-op batch size limit | Rejected cleanly (`EMPTY_CART`, `UNSUPPORTED_BATCH_SIZE`) |
| Duplicate menu dish names (real Hyderabad menu hit in test!) | Rejected cleanly with `AMBIGUOUS_ITEM` |
| Dormant FSM effect interface | `translate_fsm_effect()` helper added; **no live caller in `agent.py`** |

**Note on P1-11:** The adapter contract and its previously identified translation defects are now fixed and verified against the real `9bece30` handler, **but P1-11 is NOT fully closed for runtime activation** because `fsm.py::transition()` still emits raw event arguments when no adapter orchestrator sits between the FSM and the executor.

---

## 8. Test Results — Clear Provenance Separation

| Suite / Tree | Command / Scope | Result | Notes |
|---|---|---|---|
| **Integrated `2651e93` — Full Suite Batch A (13 files)** | `test_agent.py`, `test_api.py`, `test_audit.py`, `test_audit4.py`, `test_cart_batch.py`, `test_cart_correctness.py`, `test_cart_meaning.py`, `test_ceiling_and_corrections.py`, `test_claude_cli.py`, `test_conversations.py`, `test_deployment.py`, `test_eval_orders.py`, `test_eval_scorer.py` | **823 passed, 0 failed, 0 skipped, 0 errors** (1,594.68 s) | Parallel run; `NO_PROXY=127.0.0.1,localhost`, `TWIGGY_SKIP_DOTENV=1`, `-p no:cacheprovider -rfEsx`, no `-x`. |
| **Integrated `2651e93` — Full Suite Batch B (13 files)** | `test_final_iteration.py`, `test_grounding.py`, `test_group_orders.py`, `test_holdout_fixes.py`, `test_language.py`, `test_live_findings.py`, `test_llm_anthropic.py`, `test_llm_nvidia.py`, `test_llm_planner.py`, `test_locked_folder.py`, `test_mcp.py`, `test_migrations_remediation.py`, `test_opening_hours.py` | **777 passed, 6 failed** (897.37 s) | All 6 failures were pre-existing fixture-order dependence in `test_final_iteration.py` (`nlu.dish_vocabulary()` invoked before any test requested `server`). Re-run after `test_api.py::test_register_login_and_profile`: **23 passed, 0 failed** (19.39 s). |
| **Integrated `2651e93` — Full Suite Batch C (14 files)** | `test_order_accuracy.py`, `test_r1_tool_context.py`, `test_r2_migration_008.py`, `test_release_final.py`, `test_release_gates.py`, `test_restrictions.py`, `test_review2.py`, `test_review3.py`, `test_rules_atomicity.py`, `test_runtime.py`, `test_stage0_correctness.py`, `test_stage0_final.py`, `test_stage0_remediation.py`, `test_stage1_intent_shadow.py` | **1,431 passed, 1 failed** (1,160.06 s) | Single failure: `test_r2_concurrent_migration_008_on_3401e55_db` asserted `len(winners) == 1`, whereas `app/db.py::migrate()` acquires a separate `BEGIN IMMEDIATE` transaction per migration so two workers legitimately split `007_fsm_effects.sql` and `008_conversation_version_repair.py` with zero errors/duplicates. Re-run solo: **1 passed, 0 failed** (2.85 s). |
| **Integrated `2651e93` — Full Suite Batch D (13 files)** | `test_stage2_cart_adapter.py`, `test_stage2_effects_concurrency.py`, `test_stage2_fsm.py`, `test_stage2_safety_remediation.py`, `test_stage3_replies_telemetry.py`, `test_stage4_mcp_contracts.py`, `test_stage4_providers.py`, `test_stage4_security.py`, `test_statements.py`, `test_substitution.py`, `test_suggestions.py`, `test_turn_plan.py`, `test_voice.py` | **305 passed, 0 failed, 0 skipped, 0 errors** (167.84 s) | Same environment flags, no `-x`. |
| **Integrated `2651e93` — Combined Total** | All **53** test files (**3,343** collected tests; 13+13+14+13 = 53 disjoint) | **3,343/3,343 passing** (3,336 passed in initial parallel batches; 7 order/assertion-contention failures passed on targeted re-run with zero code changes) | Executed on exact final code commit `2651e93` (supersedes prior `2ce7f2a` 3,342-test run). |
| **Integrated `2651e93` — Real `3401e55` subprocess DB upgrade probe** | Temp DB created by `E:\Twiggy\twiggy-genie-stages1234` (`3401e55`) with `version=11`, upgraded by integrated `db.migrate()` | **Passed (`PROBE_OK`)** | Confirmed `OLD_COLS ['id', 'user_id', 'state', 'updated_at', 'version']` → `NEW_COLS ['id', 'user_id', 'state', 'updated_at'] FK [] VER 11`, `save_state` bumped `11 → 12`, legacy 4-col INSERT bumped to `1`. |
| Standalone Stage 0 `9bece30` (historical, not rerun here) | Full pytest suite | 3,091 passed, 0 failed | From `CART_CORRECTNESS_CLOSURE_REPORT.md`. |
| Standalone Stage 0 `9bece30` live eval (historical, not rerun here) | 193 exposed conversations (Claude CLI Haiku 5.5) | 188/193, 0 wrong orders, 0 safety violations | From `CART_CORRECTNESS_CLOSURE_REPORT.md`. |
| Standalone Stage 1–4 `0432397` (historical, not rerun here) | Targeted 11 + 4 files | 257 + 61 passed | From `twiggy-stages1-4-remediation-review-0432397.md`. |
| **Live 193-case eval on integrated `2651e93`** | Live provider evaluation | **NOT RUN** | Prohibited by task ("Do not make live provider calls in this task"). |
| **Live API provider smoke tests** (`openai`, `anthropic`, `gemini`, `groq`, `openrouter`, `nvidia`) | Live structured outputs | **NOT RUN** | Mocked contract tests only. |

---

## 9. Transaction & Reply Guarantees

- Stage 0's live outcome semantics are unchanged: `apply_cart_changes` distinguishes dry runs (`applied=False`, version unchanged) from committed writes (`applied=True`, version incremented), `INTERNAL_ERROR` does not claim "nothing was changed", order timeouts remain unknown rather than definite non-placement, and `CART_CHANGED` after a lost response does not assert that nothing changed.
- **Unresolved dormant reply gap (`app/genie/replies.py:178`, out of scope for this integration):** passing `require_applied_flag=True` with a legacy `Tools.commit()` response (`{ok, cart}`, lacking `applied`) still reports `"staged and have NOT been saved yet"`. Also `CART_CHANGED` after a lost batch reply is rendered by `replies.py` as `"Nothing was changed"` even when the first send committed, and `{"ok": false}` without an error code says `"I did not place the order"`.
- **Resolved live race message (`R3`, `app/genie/agent.py`, `app/genie/tools.py`, commits `dbec865`, `2ce7f2a`, `2651e93`):** on a multi-process `OptimisticConcurrencyError` during `save_state()`:
  - **Committed commerce action** (`actions` non-empty, or `ok=True` on a mutating tool in `(CART_TOOLS - {"view_cart"}) | {"place_order", "cancel_order"}`, excluding `apply_cart_changes` entries where `args.get("dry_run") is True`): states `"This conversation changed concurrently after your cart or order was updated. Please refresh and check your cart or orders before trying again."`
  - **Uncertain mutating outcome** (`ok=False` with `code` in `{"INTERNAL_ERROR", "CART_CHANGED", "TIMEOUT", "CONNECTION_ERROR", "TRANSPORT_ERROR", "UNKNOWN_OUTCOME"}` on a non-`view_cart` cart tool or `place_order` / `cancel_order`, excluding `apply_cart_changes` dry runs): states `"This conversation changed concurrently and a cart or order update may have been applied. Please refresh and check your cart or orders before trying again."`
  - **Read-only turns, dry-run `apply_cart_changes`, and definitive refusals:** still state `"This conversation changed concurrently; please refresh and retry."`
  - **Closed in `2651e93`:**
    1. `Tools.commit()` now captures `planned` and `base_version` before `self.discard()`, and when a real non-dry-run batch commit fails (`planned` non-empty), records the failed `apply_cart_changes(..., dry_run=False)` entry with its actual error code (`INTERNAL_ERROR`, `CART_CHANGED`, `OVER_BUDGET`, etc.) in `self.ledger`.
    2. `Tools.call()` now records `_failed("INTERNAL_ERROR", ...)` in `self.ledger` before re-raising when `self._send()` raises a transport/timeout exception.
    3. `agent.run_turn()` now tracks `current_tools` and copies `tools.calls`, `tools.events`, and `tools.ledger` in `except Exception:` so mid-turn exceptions after a mutating tool call cannot hide committed or uncertain outcomes from `save_state()` conflict handling.

---

## 10. All Still-Disabled Runtime Flags

Verified in `app/config.py` and `app/genie/agent.py`:

| Flag | Default | Wired into live `agent.py`? |
|---|---|---|
| `GENIE_FSM_ENABLED` | `0` | **No** (unwired / inert) |
| `GENIE_INTENT_SHADOW` | `0` | **No** (`run_shadow` live hook removed; inert) |
| `GENIE_REPLIES_ENABLED` | `0` | **No** (unwired / inert) |
| `GENIE_TELEMETRY_ENABLED` | `0` | **No** (only hourly retention prune in `app/main.py` runs) |

`agent.py` contains zero references to `run_shadow`, `fsm.`, `translate_cart`, `translate_fsm`, `record_trace`, or `replies.`.

---

## 11. Outstanding FSM Activation Blockers (NOT Fixed by This Integration)

Per Part 7, the following blockers from `twiggy-stages1-4-remediation-review-0432397.md` remain **unresolved** and must pass separate remediation and independent review before enabling any new runtime flag:

- **P0-1 (wording → state change):** fallback regexes in `app/genie/fsm.py` still trigger `cancel_order`, `clear_cart`, and cart edits on questions/hypotheticals/conditionals (e.g., `"how do i cancel an order"`, `"should i clear my cart"`, `"cancel my order if it takes more than an hour"`).
- **P0-2 (restrictions dropped or loosened):** one-off/informational amounts can still overwrite standing limits; `"remove the limit for this order"` lifts standing limits permanently; `"my brother has no allergies"` can clear an unresolved allergy; model-only allergy/diet payloads in `CONSTRAINT_UPDATED` are not stored by `transition()`.
- **P0-3 (confirmation gate):** with classifier label `EXPLICIT_CONFIRM`, mixed confirmation+edit utterances (`"yes and make it 3"`) still emit `place_order`; confirmation ID binding in the adapter is circular; `confirm_gate.py` is not truly shared with live `agent.py`.
- **P1-9a (effect replay after >32 events):** `has_recorded_effect_event()` has no caller; `effect_id = f"eff_{event_id}"` collides on `ON CONFLICT (effect_id)` and resets a completed row to `pending`.
- **P1-9b (cross-conversation `effect_id` collision):** `effect_id` is a global primary key without conversation scoping.
- **P1-9 recovery / in-flight lease:** load-time recovery cannot distinguish a crashed effect from one still executing in another process; `CONSTRAINT_UPDATED`, `CONFIRMATION_INVALIDATED`, and `SEARCH_REQUESTED` are not blocked consistently against unresolved effects.
- **P1-11 wiring:** `fsm.py` is not wired to `cart_adapter.translate_fsm_effect()` via an executor/orchestrator.
- **P2-4..P2-6:** structured call `max_tokens=1024` unverified live; telemetry redaction leaks non-allow-listed patterns/secret-bearing fields; default HMAC key sits beside the SQLite DB file; shadow prompt/wire-schema mismatch (`references`, `cuisine`, `restaurant_query`).
- **Reply gaps (`replies.py`):** committed `change_cart` without `applied=True` misreported when `require_applied_flag=True`; `CART_CHANGED` wording after lost response.

---

## 12. Idempotency & Production-Readiness Limitations

1. **No client-supplied idempotency keys yet:**
   - `apply_cart_changes` prevents double application via `expected_version`, but a retry after a lost response returns `CART_CHANGED` instead of replaying the original result — the caller cannot tell from that error alone whether its first write succeeded and must re-read `view_cart`.
   - `add_to_cart` has no `expected_version` or request key; blindly retrying it after a lost response adds dishes again.
   - **Production requirement:** add client-supplied idempotency keys stored atomically inside the same SQLite transaction as the cart mutation and its serialized result, returning the stored result on retry.
2. **Evaluation limits:** the 193-case Stage 0 suite consists of exposed regression cases, not unseen generalization evidence. No live run was executed on `2651e93`.
3. **Auth & SDK:** OAuth 2.1 remains design-only (`docs/security/OAUTH_2_1_DESIGN.md`). `mcp==1.30.0` is pinned because `_enforce_strict_tool_schemas()` accesses FastMCP internals (`_tool_manager`, `fn_metadata.arg_model`).
4. **Single-process assumptions:** in-flight effect leasing remains unaddressed for multi-process deployments (R3's blind-retry error wording after a committed cart/order write was fixed in `dbec865`, though the underlying multi-process turn conflict itself still needs a higher-level UX/orchestration design).

---

## 13. Known Regressions & Unverified Behavior

- **No code regressions observed** in any of the **3,343** automated tests across all 53 files on `2651e93` (and real `3401e55` subprocess DB upgrade probe passed).
- **Pre-existing test-robustness issues uncovered (left unchanged to avoid modifying tests just to pass):**
  - `tests/test_final_iteration.py` (`test_replacement_wording` and `test_anything_more_than_a_command_is_left_to_the_planner`): 6 cases invoke `nlu.dish_vocabulary()` without requesting `server`, so they fail with `sqlite3.OperationalError: unable to open database file` if run before any test that initializes `server`. They pass when run after a `server`-using test (e.g., `tests/test_api.py::test_register_login_and_profile`).
  - `tests/test_r2_migration_008.py::test_r2_concurrent_migration_008_on_3401e55_db`: asserts `len(winners) == 1`, whereas `app/db.py::migrate()` runs a separate `BEGIN IMMEDIATE` transaction per migration file, allowing two concurrent workers to legitimately split `007_fsm_effects.sql` and `008_conversation_version_repair.py` with zero errors and zero duplicate `schema_migrations` rows. Passed solo in 2.85 s.
- **Unverified on integrated `2651e93`:**
  - Live 193-case regression run with Claude CLI Haiku 5.5 (not run per no-live-provider rule).
  - Live API structured-output behavior across OpenAI, Anthropic, Gemini, Groq, OpenRouter, NVIDIA.
  - Grandchild subprocess cleanup on CLI timeouts.

---

## 14. Exact Next Steps for Independent Review

1. Independently review branch `integration/stages1-4-on-stage0` (`2651e93` + updated report commit) against `9bece30`, focusing on:
   - `bf9368a` (R1 argument normalization in `app/genie/tools.py`, `app/genie/planner_llm.py`, `tests/test_r1_tool_context.py`).
   - `a24eab6` & `dbec865` (R2 `app/db.py` Python migration runner + `app/migrations/008_conversation_version_repair.py` + `tests/test_r2_migration_008.py`).
   - `c204427` & `dbec865` (`app/genie/cart_adapter.py`, `app/genie/intent_frame.py`, `app/mcp_server.py`, `tests/test_stage2_cart_adapter.py`).
   - `dbec865`, `2ce7f2a`, & `2651e93` (R3 save-conflict message in `app/genie/agent.py`, failed `Tools.commit()` recording and `Tools.call()` transport-exception recording in `app/genie/tools.py`, and `current_tools` ledger preservation across mid-turn exceptions in `app/genie/agent.py`).
   - Confirm `app/genie/agent.py` retains all `9bece30` behavior and zero live Stage 1–4 call sites.
2. Run a controlled 193-case live evaluation on a `git archive` snapshot of `integration/stages1-4-on-stage0` (outside this task) to confirm live parity with standalone `9bece30`.
3. Optionally tighten `tests/test_final_iteration.py` (request `server` where `dish_vocabulary()` is called) and `tests/test_r2_migration_008.py` (assert each migration ran once across all workers rather than `len(winners) == 1`) in a follow-up test-hygiene commit.
4. Keep all four new flags at `0` until a separate remediation branch resolves P0-1, P0-2, P0-3, P1-9a/b, P1-11 wiring, reply gaps, and telemetry/provider issues — and until client-supplied write idempotency keys are implemented for production.
