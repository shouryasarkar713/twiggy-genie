# Requirements checklist

Review results and open items: [SECURITY_AUDIT.md](SECURITY_AUDIT.md). Evaluation: [EVALUATION.md](EVALUATION.md). Voice has not been tried with a physical microphone or speaker. Docker runs in CI and on Render; it was never run on the development machine.

"Checked by" names automated tests in `tests/` unless it says otherwise.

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
| M3 works from a real client | client cannot list or call | `mcp_server.py` | MCP Inspector CLI in CI; the official Python client on the live demo. Cursor and Claude Desktop were **not** tried |
| M3 `/api/eval/token` | reuses a user, token unusable on `/mcp` | `api.eval_token` | `test_api.py`, Inspector script |
| M4 natural language through a language model | no model drives the chat | `genie/llm.py`, `planner_llm.py` (NVIDIA NIM, Nemotron 3.5 Super VL) | real models: `evals/results/`, and one order on the live demo; adapters: `test_llm_nvidia.py`, `test_llm_planner.py`, `test_llm_anthropic.py` |
| M4 multi-turn | "make it two", swap, remove lose the cart | `genie/` | `test_agent.py`, model scenarios |
| M4 one clarifying question | guesses, or asks several | LLM prompt, `planner_rules.py` | `test_agent.py`, model evals |
| M4 preview and yes before ordering | order without an explicit yes | `genie/agent.py` | `test_agent.py`, `test_llm_planner.py`, evals |
| M5 allergens and diet | a forbidden dish is ordered | `rules.py` | `test_mcp.py`, `test_language.py`, evals |
| M5 ask again above ₹2,000 | one call places it | `orders.place` | `test_mcp.py` |
| M5 injected instructions | restaurant text changes behaviour | descriptions withheld | `test_mcp.py`, 8 eval probes |
| M6 eval over 25+ intents | missing metrics or invented numbers | `evals/run.py`, `scenarios.py` | `evals/results/`; CI runs the offline planner on every push |
| Web page end to end | a user flow breaks in the browser | `web/` | `e2e/` (Playwright; no real model) |
| G1 streaming and trace | | `agent.run_turn`, `web/app.js` | `e2e/test_app.py` |
| Docker | image does not build or run | `Dockerfile`, `compose.yaml` | CI job `docker` |
| G2 "my usual" | wrong or no past order used | `planner_rules.usual`, model prompt | `test_agent.py` |
| G3 live tracking | status not pushed | `/api/orders/{id}/events`, group page polling | `e2e/test_app.py`, `e2e/test_groups.py` |
| Bonus 1 voice in and out | no editable transcript, no spoken reply, voice bypasses checks | `web/voice.js`, `services/speech.py`, `voice_api.py` | `test_voice.py`, `e2e/test_voice.py` (stand-in speech APIs); NVIDIA transcription tried on synthetic speech; **no physical microphone test** |
| Bonus 1 Hinglish | restrictions lost or inverted | `genie/nlu.py` (incl. Devanagari) | `test_statements.py`, `test_audit4.py`, model runs |
| Bonus 2 group order by shared link | shared state not persisted, checks skipped, duplicate orders | `services/group_orders.py`, `group_api.py`, `web/group.*`, migration 002 | `test_group_orders.py`, `e2e/test_groups.py` |
| Bonus 3 time of day and weather | invented dishes or weather, unsafe suggestion, cart changed | `services/suggestions.py`, `weather.py`, `dish_tags.json` | `test_suggestions.py`, `e2e/test_suggestions.py`; live Open-Meteo tried |
| No invented menu items | model names a dish that is not there | `genie/grounding.py` | `test_grounding.py`, `test_audit4.py` |
| Order claims match events | tracking or history taken as proof | `genie/tools.py` events, `grounding.py` | `test_grounding.py` |
| Browsing never changes the cart | "show me" adds a dish | `nlu.only_looking`, both planners | `test_statements.py`, scenarios, regressions in CI |
| Deployment | not live | `render.yaml` | live demo: [submission/DEPLOYMENT_VERIFICATION.md](submission/DEPLOYMENT_VERIFICATION.md); no lasting data on the free plan |
| Public GitHub repo, created after the brief | private, or older | this repository | public; created 2026-12-22 |

## Cart operations and confirmation

| Behaviour | Where | Test (`tests/test_final_iteration.py`) |
|---|---|---|
| Replace keeps quantity and other lines; all or nothing | `services/cart.replace`, `genie/cart_commands.py` | `test_replacing_keeps_the_quantity_and_the_other_dishes`, `test_replace_is_all_or_nothing_in_the_service` |
| Set, increase, decrease, remove, clear are distinct | `genie/cart_commands.py` | `test_quantity_operations_are_distinct`, `test_set_increase_decrease_remove_and_clear` |
| Quantity survives a clarifying question | `genie/planner_llm.py` | `test_the_quantity_survives_a_question` |
| "Add but don't order" adds; "show but don't add" does not | `genie/nlu.py` | `test_add_but_do_not_order_adds`, `test_show_but_do_not_add_adds_nothing` |
| Yes orders only the preview just shown, once | `genie/agent.py`, `services/orders.py` | `test_affirmatives_order_a_fresh_preview_once`, `test_an_unrelated_turn_keeps_the_preview_without_ordering` |
| Severe allergy wording is an allergy | `genie/nlu.py` | `test_severe_allergy_wording` |
| A stated limit applies to this order only; above ₹2,000 or the account budget asks twice | `genie/tools.py`, `services/orders.py` | `test_a_stated_budget_allows_a_preview_and_is_not_saved`, `test_mcp.py` |
| Claims about actions match the record of calls | `genie/grounding.py` | `test_claims_the_record_does_not_bear_out_are_removed` |

₹2,000 is the point above which the assignment asks for a second confirmation, not a maximum order size; it is unchanged.

## Wording that is only partly covered

| Requirement | State | Evidence |
|---|---|---|
| "do pani puri" read as two; ambiguous numbers are asked about; numbers stay with their dish | met for tested wording | `tests/test_final_iteration.py` |
| Natural confirmations without permissive consent | met; laughter and praise never order | tests, independent review |
| Hinglish cancellation | partial: listed forms work, others ask for "cancel my order" | tests, hold-outs 8 and 9 |
| Per-order budget, including "money left", not saved, ₹2,000 second yes kept | met for tested wording; other wordings can be missed | tests, release gate |
| No additions on vague requests | met for tested wording | tests, release gate |
| A complaint does not record another food's allergy | met for tested wording | tests, independent review |
| Independent security review, including group orders and the offline planner | done; no critical or high open in what was tested | docs/SECURITY_AUDIT.md |
| Physical microphone and speaker | **not verified** | docs/MANUAL_TESTING.md |

## Reliability and operation

| Behaviour | Where | Test |
|---|---|---|
| A write repeated with the same key is not done twice | `services/idempotency.py` | `test_idempotency.py` |
| A reply about a change says what the record and the cart show | `genie/outcomes.py` | `test_truthful_replies.py` |
| Production refuses to start without its secrets, or beside a second server | `preflight.py` | `test_deployment_ready.py` |
| A backup restores every row into an empty place | `backup.py` | `test_deployment_ready.py` |
| The state machine and telemetry are off by default | `config.py` | `test_stage2_fsm.py`, `test_stage3_replies_telemetry.py` |
