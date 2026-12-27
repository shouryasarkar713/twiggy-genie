# Submission checklist

What the assignment asks, where it is, and what shows it. Details per requirement: [../REQUIREMENTS.md](../REQUIREMENTS.md). Test counts and evaluation results: [RELEASE_READINESS_REPORT.md](RELEASE_READINESS_REPORT.md).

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

## Before handing in

- [x] Public repository, branch `submission/2026-12-27`.
- [ ] Let CI finish. It holds the only checks of the Docker image and of the browser pages on a clean machine.
- [x] Live at https://twiggy-genie-c39d.onrender.com, checked with `python scripts/verify_deployment.py URL` (needs 10:00 to 23:00 IST).
- [ ] Open the live address shortly before it is graded: a free service sleeps, and wakes empty.
- [x] A model key is set on the host, and a whole order was made in the chat.
- [ ] After grading set `EVAL_TOKEN_ENABLED=0` and `REQUIRE_IDEMPOTENCY_KEY=1` on the host.
- [ ] Walk through [DEMO_GUIDE.md](DEMO_GUIDE.md) once.
- [ ] Check that no key is in the repository: `git grep -nE "nvapi-|sk-ant-|AIza"` should show only tests and patterns.
