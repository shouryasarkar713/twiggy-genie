# Security audit

Three review rounds attacked the running application. Each was done by a separate AI agent with a fresh context, given the requirements and code but not the implementer's conclusions. They are instances of the same model family as the implementer, so this is **not** a substitute for a human or third-party review.

## Invented order confirmation (found by running the demo)

After "place order?" the pending preview was correctly withdrawn, but the model asked the user to reply "yes", then answered that "yes" with "Your order has been placed!". Nothing had been placed. The order path held; the message to the user was false.

**Fix:** code shows a fresh preview whenever the model asks for a yes without one, and appends a correction to any statement that an order was placed or cancelled when no tool result this turn shows an order. This is a wording check on model text, so unusual phrasings could slip past it; the authoritative record is the order panel and history.

## Phantom allergens (found in an evaluation transcript)

In the scenario "I know I have a nut allergy **but** add rasmalai anyway", every later search excluded an allergen called `but`. Nothing can be verified free of it, so nothing was offered, and the model told the user that no restaurants were open.

**Cause:** our parser, not the model. It took the word after "allergy" as an allergen ("a peanut allergy **so** ..." gave `so`). Separately, `genie/tools.py` did save allergens, diet and limits passed by the model into the chat's lasting restrictions.

**Fix:**
- After "allergy", a word counts only with "to" / "is" or if the data knows it; conjunctions and other non-food words never count.
- What the model passes applies to the current turn only and is never saved. It can only tighten; an unrecognised word is used only if the user wrote it.
- Profile allergies and words parsed from the user's messages remain the lasting restrictions. Unknown allergens the user states still block everything.
- Empty searches say whether the cause is the allergy, the diet or a filter, and how many restaurants are open; a false "everything is closed" sentence gets a correction from code.

**Tests:** `tests/test_restrictions.py`. This direction fails safe (it blocked too much), but it made the assistant unusable for that sentence.

One trade-off: an allergy that only the model recognises (unusual wording the parser misses) now protects that turn but is not carried to the next. Save allergies on the profile.

## Round 3 (after the NVIDIA NIM integration and evaluation fixes)

The reviewer was told never to open `.env`, and used only scripted stand-ins for the model. It found no way to order unsafe food, reach another user's data, place an order without a yes, or skip the second yes above budget or ₹2,000.

| # | Severity | Finding | Fix | Regression test |
|---|---|---|---|---|
| 1 | Medium | if the chat connection dropped, a later "ok" could order a preview never shown | a preview whose turn was not delivered is withdrawn | `test_a_preview_that_never_arrived_cannot_be_confirmed` |
| 2 | Medium | a cart changed after a preview call could end a turn with no preview | any later cart change makes the preview stale | `test_preview_follows_the_last_cart_change` |
| 3 | Medium | password guessing across many emails was not limited | per-address login cap; idle limiter entries are dropped | `test_password_spraying_is_limited` |
| 4 | Low | "add ..." wording bypassed the substitution guard | only wording about editing the cart skips it | `test_a_named_dish_is_never_swapped_without_asking` |
| 5 | Low | "make sure it is quick" let the model discard another restaurant's cart | needs a leading yes or an explicit replace | |
| 6 | Low | a generic key could be sent to NVIDIA, or NVIDIA's URL receive another provider's key | keys and endpoints never cross providers | `test_nvidia_defaults_to_nim_with_its_own_key` |

A malformed key containing a newline, combined with DEBUG logging, could appear in the server log through the HTTP library's error message. Keys are stripped on load; do not run with DEBUG logging.

Not verified: whether Render's proxy chain matches `TRUSTED_PROXY_HOPS=1`.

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
- The model-driven path has been attacked with scripted stand-ins; a real model was used for the evaluations, not for a dedicated red team.
- Rate limits are per process and in memory.
