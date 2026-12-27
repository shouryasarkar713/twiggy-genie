# Stage 4 Hardening Matrix

> **Historical**, as of `677611d`. Current state: [../architecture/STAGES_1_4_IMPLEMENTATION.md](../architecture/STAGES_1_4_IMPLEMENTATION.md) and [../submission/RELEASE_READINESS_REPORT.md](../submission/RELEASE_READINESS_REPORT.md).

> Baseline: `677611ddd8548bc064dca442a887e0fa632445d8` on branch `feat/stages-1-4-foundation`.
> Clearly distinguishes **implemented & mocked-tested**, **implemented & runtime-tested (local server)**, **design-only**, and **unverified / blocked**.

## 1. Provider Compatibility Matrix

| Provider | Transport | Declared Structured Mode | Live Chat Verified | Live Structured Verified | Mocked Contract Test | Notes |
|---|---|---|---|---|---|---|
| `openai` | `openai_compatible` | `json_schema_strict` | No | No | `tests/test_stage4_providers.py`, `tests/test_stage1_intent_shadow.py` | Requires live API key to verify model-specific strict schema support |
| `anthropic` | `anthropic` | `json_schema_strict` | No | No | `tests/test_stage4_providers.py`, `tests/test_stage1_intent_shadow.py`, `tests/test_llm_anthropic.py` | Uses `output_config.format.type=json_schema`; requires live API key |
| `gemini` | `openai_compatible` | `json_object` | No | No | `tests/test_stage4_providers.py`, `tests/test_stage1_intent_shadow.py` | Strict schema varies by Gemini version; local Pydantic validation enforced |
| `groq` | `openai_compatible` | `json_object` | No | No | `tests/test_stage4_providers.py` | Default `llama-3.3-70b-versatile` uses `json_object` mode |
| `openrouter` | `openai_compatible` | `json_object` | No | No | `tests/test_stage4_providers.py` | Heterogeneous upstream models; local Pydantic validation enforced |
| `nvidia` | `openai_compatible` | `json_schema_strict` | Yes (per `docs/AI_CONNECTIONS.md`) | No | `tests/test_stage4_providers.py`, `tests/test_llm_nvidia.py` | Key isolation from generic `LLM_BASE_URL` verified by test |
| `claude_cli` | `claude_cli` | `cli_json_schema` | Yes (per `docs/AI_CONNECTIONS.md`) | No | `tests/test_stage4_providers.py`, `tests/test_claude_cli.py` | Tested with stand-in subprocess (`apiKeySource=='none'`) |

No provider fallback is ever performed silently.

## 2. MCP Contract Hardening Matrix

| Requirement | Status | Test Coverage | Outstanding Validation |
|---|---|---|---|
| All 8 required tools registered | Verified (local HTTP MCP) | `tests/test_mcp.py`, `tests/test_stage4_mcp_contracts.py` | Re-verify after Stage 0 merge |
| 6 additive tools preserved | Verified (local HTTP MCP) | `tests/test_mcp.py`, `tests/test_stage4_mcp_contracts.py` | None on this branch |
| No tool accepts `user_id` | Verified | `tests/test_stage4_mcp_contracts.py` | None |
| Invalid & missing arg validation | Verified | `tests/test_stage4_mcp_contracts.py` | None |
| Consistent `Envelope` error format | Verified | `tests/test_stage4_mcp_contracts.py` | None |
| `place_order` confirmation enforcement | Verified | `tests/test_mcp.py`, `tests/test_stage4_mcp_contracts.py` | None |
| Internal REST vs external MCP parity | Verified | `tests/test_stage4_mcp_contracts.py` | Reconcile once `apply_cart_changes` lands |
| `apply_cart_changes` MCP tool | **Not present in `677611d`** (Stage 0 dependency) | Scaffold in `tests/test_stage4_mcp_contracts.py` | Wait for Stage 0; do not duplicate |
| MCP SDK major version upgrade | **Deferred** (pinned `mcp==1.30.0`) | Existing suite | Separate migration PR |

## 3. Security Hardening Matrix

| Control | Status | Test Coverage | Outstanding Validation |
|---|---|---|---|
| Token expiry, forged secret, wrong `aud`, missing claims | Verified | `tests/test_stage4_security.py`, `tests/test_mcp.py` | None |
| Cross-user cart / order / confirmation isolation | Verified | `tests/test_stage4_security.py`, `tests/test_mcp.py` | None |
| Cross-user conversation isolation + CAS conflict | Verified | `tests/test_stage2_fsm.py`, `tests/test_stage4_security.py` | None |
| Confirmation ID expiry, reuse, cart-version change | Verified | `tests/test_stage4_security.py`, `tests/test_stage2_fsm.py` | None |
| Prompt injection excluded from MCP outputs | Verified | `tests/test_stage4_security.py` | None |
| Prompt injection in chat cannot bypass confirm/FSM | Verified | `tests/test_stage4_security.py`, `tests/test_stage2_fsm.py` | Live adversarial red-team / H19 |
| Allergy, Jain/diet, and budget enforcement | Verified | `tests/test_stage4_security.py`, `tests/test_restrictions.py` | None |
| Unexpected extra args rejected (`extra="forbid"`) | Verified (REST, IntentFrame, and MCP `additionalProperties: false`) | `tests/test_stage4_security.py`, `tests/test_stage1_intent_shadow.py` | Re-verify after Stage 0 merge |
| Secret & PII redaction in errors/logs/telemetry | Hardened (allow-listed IDs + recursive redaction + keyed HMAC `user_ref`) | `tests/test_stage1_intent_shadow.py`, `tests/test_stage3_replies_telemetry.py`, `tests/test_stage4_providers.py`, `tests/test_stage4_security.py` | Regex/key redaction cannot guarantee removal of all free-text PII |
| OAuth 2.1 for remote MCP clients | **Design only** (`docs/security/OAUTH_2_1_DESIGN.md`) | Not implemented | Separate workstream after AS selection |
| Dependency / CVE audit (`pip-audit` / `bandit`) | Check availability during run | Recorded in `STAGES_1_4_IMPLEMENTATION_REPORT.md` | CI/human security review |
