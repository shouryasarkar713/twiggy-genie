# Submission checklist

What the assignment asks, where it is, and what shows it. Details per requirement: [../REQUIREMENTS.md](../REQUIREMENTS.md). Test counts and results: [../../FINAL_SUBMISSION_REPORT.md](../../FINAL_SUBMISSION_REPORT.md).

| Asked for | Where | Shown by |
|---|---|---|
| Accounts, login, profile | `services/users.py`, `api.py` | `test_api.py` |
| Restaurants, menus, filters, delivery time | `services/catalog.py`, `pricing.py` | `test_api.py` |
| Order lifecycle and simulator | `services/orders.py` | `test_api.py` |
| Eight MCP tools over Streamable HTTP with a bearer token | `mcp_server.py` | `test_mcp.py`, `test_stage4_mcp_contracts.py`, `scripts/verify_deployment.py` (official MCP client) |
| No order without a confirmation id for this user and this cart | `services/orders.py` | `test_mcp.py`, `test_stage4_security.py` |
| Second yes above ₹2,000 | `services/orders.py` | `test_mcp.py`, `test_orchestrator.py` |
| Diet and allergens cannot be overridden | `rules.py` | `test_mcp.py`, `test_restrictions.py` |
| Closed restaurants refuse orders | `clock.py`, `pricing.py` | `test_opening_hours.py` |
| Instructions planted in the data do nothing | `mcp_server.py` | `test_mcp.py`, evaluation probes |
| Chat agent on a language model, streaming, tool trace | `genie/`, `web/` | `test_agent.py`, `test_llm_planner.py`, `e2e/` |
| Evaluation over 25+ intents | `evals/` | [../EVALUATION.md](../EVALUATION.md) |
| `POST /api/eval/token` | `api.py` | `test_api.py` |
| Voice, group orders, suggestions (bonus) | `services/speech.py`, `group_orders.py`, `suggestions.py` | `test_voice.py`, `test_group_orders.py`, `test_suggestions.py` |

## The hidden tests

They fetch a token from `/api/eval/token` and call `/mcp` **without** idempotency keys. That works:

- locally, with no settings (`python -m app`);
- on Render from `render.yaml`, which sets `EVAL_TOKEN_ENABLED=1` and `REQUIRE_IDEMPOTENCY_KEY=0`.

A production server without those two settings refuses both, on purpose.

## Done, and what shows it

- [x] Repository public, created 2026-12-22, after the brief opened on 2026-12-21.
- [x] No secret in the tree or the history: scanned by pattern, and for the developer's own model key. Only made-up test values were found.
- [x] The live address opens without signing in to anything, and was checked from outside: [DEPLOYMENT_VERIFICATION.md](DEPLOYMENT_VERIFICATION.md).
- [x] README: set-up, `.env.example`, test logins, feature status, limits.
- [x] ARCHITECTURE.md: diagram, data model, trade-offs.
- [x] `/api/eval/token`, `/mcp` and the eight tool names, exactly as asked, on the live service.
- [x] A model key is set on the host, and a whole order was made in the live chat.
- [x] Docker image built, checked and restarted, in CI.

## Not done

- [ ] Walk through [DEMO_GUIDE.md](DEMO_GUIDE.md) by hand from start to end. Its steps are covered by tests and by the evaluation, one by one, not as a tour.
- [ ] Voice with a real microphone and speaker; a phone; a group order on two devices.
- [ ] Connect from Cursor and Claude Desktop.
- [ ] Evaluate the NVIDIA model on the submitted code.
- [ ] A dependency vulnerability scan, and a security review by someone outside the project.
- [ ] Choose a licence. Without one, others may read the code but not reuse it.

## To remember

- [ ] Keep the demo running until 31 January 2027, and open it shortly before it is graded: it sleeps, and wakes empty.
- [ ] After grading, close the evaluation token and require keys.
