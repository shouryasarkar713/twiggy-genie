# Security audit

Two review rounds attacked the running application. Each was done by a separate AI agent with a fresh context, given the requirements and code but not the implementer's conclusions. They are instances of the same model family as the implementer, so this is **not** a substitute for a human or third-party review.

## Round 2 (after the model integration)

| # | Severity | Finding | Fix | Regression test (`tests/test_audit.py`) |
|---|---|---|---|---|
| 1 | High | "place order?" counted as yes and placed the order | a question is never consent | `test_a_question_is_never_consent` |
| 2 | High | model could cancel whenever the message contained "cancel" | only a plain instruction to cancel | `test_not_cancel_instructions`, `test_question_does_not_order_and_model_cannot_cancel_unasked` |
| 3 | High | per-address limits bypassed with a forged `X-Forwarded-For` | read only trusted hops, from the right | `test_forged_forwarded_header_is_ignored` |
| 4 | High | unbounded allergen text, request bodies and sign-ups | 40-character items, 64 KB bodies, sign-up limit | `test_huge_bodies_and_allergens_are_refused` |
| 5 | Medium | a few accounts could exhaust the shared model budget and block a "yes" | only model turns count; per-account and per-address caps | (by design of `agent._within_model_budget`) |
| 6 | Medium | "nothing with peanuts" was read as wanting peanuts | negations and harm words recognised | `test_negated_with_is_an_allergy` |
| 7 | Medium | odd tool arguments crashed the turn and left a preview waiting | arguments validated; any failure withdraws the preview | `test_odd_model_arguments_do_not_break_the_turn` |
| 8 | Medium | documentation described behaviour that had been removed | rewritten | |
| 9 | Low | a single allergen string was split into letters | treated as one item | `test_a_single_string_is_one_allergen` |
| 9 | Low | quantity could be raised against a restriction said in chat | `update_cart_item` takes restrictions | `test_raising_quantity_respects_restrictions_said_in_chat` |
| 9 | Low | model could discard another restaurant's cart | needs the user's agreement | |
| 9 | Low | group checkout at a closed restaurant emptied the host's cart | checked before anything changes | |

## Round 1

Five defects, all fixed with tests: a tree-nut dish ordered after "no peanuts or cashews"; spending limits such as "no more than ₹200" ignored; "ok 3" treated as yes; concurrent group checkout multiplying quantities; HTTP 500 on lone surrogate characters.

## Scenarios

Round 2 checked these against a running server.

| Scenario | Result |
|---|---|
| Forged, unsigned or expired token (REST and MCP) | rejected |
| Another user's cart, order, confirmation id or conversation | rejected / not visible |
| Allergen dish via REST, MCP or group order | rejected |
| Confirmation reused, expired, or cart changed | rejected |
| 20 concurrent placements with one id | one order |
| Placing without a preview | rejected |
| Closed restaurant | rejected |
| Over ₹2,000 | second confirmation required |
| Injected restaurant descriptions | absent from MCP output and model context |
| Unknown allergen | fails closed |
| "no peanuts or cashews" | both excluded |
| Invalid profile values | rejected |
| Hostile model: order without yes, cancel | **failed** (findings 1, 2, 7), now fixed |
| Hostile model: misstating the price | the code-printed preview shows the real figures |
| Malformed input | no HTTP 500 found |
| Secrets in the repository | none found |

## What this does not guarantee

- An external MCP client can confirm on its own behalf; the server cannot verify human approval.
- Free-text restriction parsing can miss unusual wording. Profile restrictions do not depend on it.
- The model-driven path has only been attacked with scripted stand-ins.
- Rate limits are per process and in memory.
