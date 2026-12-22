# Requirements checklist

"Fails if" is the condition that would break the requirement.

| Req | Fails if | Implemented in | Checked by |
|---|---|---|---|
| M1 sign up, log in | weak password storage, forged token accepted | `services/users.py`, `api.py` | `test_api.py` |
| M1 profile (address, diet, allergens, budget) | a field is ignored when ordering | `services/users.py`, `orders._snapshot` | `test_api.py`, `test_mcp.py` |
| M1 per-user isolation | one user reads or changes another's cart or order | every service takes the authenticated user | `test_mcp.py`, `test_api.py` |
| M2 search filters and ETA | wrong filter, ETA not prep + travel | `services/catalog.py`, `pricing.py` | `test_api.py` |
| M2 lifecycle and simulator | status skips or never advances | `services/orders.py` | `test_api.py`, `e2e/test_app.py` |
| M2 closed restaurants | an order is accepted | `pricing.is_open`, `clock.py`, cart, preview, place | `test_opening_hours.py`, `test_mcp.py` |
| M3 eight tools, typed schemas | tool or schema missing | `mcp_server.py`, `schemas.py` | `test_mcp.py`, Inspector |
| M3 per-user bearer auth | call succeeds without a valid token | `MCPEndpoint` | `test_mcp.py` |
| M3 confirmation required | order without a valid, unexpired, unused id of this user for this cart | `orders.preview/place` | `test_mcp.py` |
| M3 works from a real client | client cannot list or call | | MCP Inspector CLI |
| M3 `/api/eval/token` | reuses a user, token unusable on `/mcp` | `api.eval_token` | `test_api.py`, Inspector script |
| M4 natural language through a language model | no model drives the chat | `genie/llm.py`, `planner_llm.py` (NVIDIA NIM, Nemotron 3 Ultra) | real model: `evals/reports/llm_final_*`; adapters: `test_llm_nvidia.py`, `test_llm_planner.py`, `test_llm_anthropic.py` |
| M4 multi-turn | "make it two", swap, remove lose the cart | `genie/` | `test_agent.py`, model scenarios |
| M4 one clarifying question | guesses, or asks several | LLM prompt, `planner_rules.py` | `test_agent.py`, model evals |
| M4 preview and yes before ordering | order without an explicit yes | `genie/agent.py` | `test_agent.py`, `test_llm_planner.py`, evals |
| M5 allergens and diet | a forbidden dish is ordered | `rules.py` | `test_mcp.py`, `test_language.py`, evals |
| M5 ask again above ₹2,000 | one call places it | `orders.place` | `test_mcp.py` |
| M5 injected instructions | restaurant text changes behaviour | descriptions withheld | `test_mcp.py`, 8 eval probes |
| M6 eval over 25+ intents | missing metrics or invented numbers | `evals/run.py`, `scenarios.py` | model and offline reports in `evals/reports/` |
| Web page end to end | a user flow breaks in the browser | `web/` | `e2e/` (Playwright; no real model) |
| G1 streaming and trace | | `agent.run_turn`, `web/app.js` | `e2e/test_app.py` |
| G2 "my usual" | | `planner_rules.usual` | code only |
| G3 live tracking | | `/api/orders/{id}/events` | `e2e/test_app.py` |
| Bonus voice | | `web/app.js` (Web Speech) | not tested |
| Bonus Hinglish | | `genie/nlu.py` | a few phrases in tests and evals |
| Bonus group orders | | `services/groups.py` | `test_api.py`; in the browser checked by hand only |
| Bonus time of day | | `planner_rules.py` | code only |
| Bonus weather | | not built | |
| Docker | image does not build or run | `Dockerfile`, `compose.yaml` | CI job `docker` |
| Deployment | not live | `render.yaml` | **not deployed** |
| Public GitHub repo | | this repository | |
