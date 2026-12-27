# Security audit

Five review rounds attacked the running application. Each was done by a separate AI agent with a fresh context, given the requirements and code but not the implementer's conclusions. They are instances of the same model family as the implementer, so this is **not** a substitute for a human or third-party review.

## Current state (2026-12-28)

| Checked | Result | Test |
|---|---|---|
| Tokens | signature, algorithm, expiry, not-before, issuer and audience, each wrong alone, on REST and MCP | `test_deployment_ready.py` |
| Ownership | carts, orders, confirmations, chats and retry keys of others | `test_stage4_security.py`, `test_idempotency.py` |
| Evaluation token, API pages | off in production unless switched on by name. **On in the live demo**, for the assignment's tests | `test_deployment_ready.py` |
| Browser | no cross-origin access, content policy, HSTS in production | `test_deployment_ready.py` |
| Limits | body size, sign-in, sign-up, chat, model budget; per process | `test_api.py`, `test_review2.py` |
| Stored secrets | passwords with scrypt, users' API keys with AES-256-GCM | `test_runtime.py` |
| Logs and telemetry | credentials removed by pattern; telemetry stores only listed words and is off | `test_deployment_ready.py`, `test_stage3_replies_telemetry.py` |

**Open:** no dependency vulnerability scan was run; no person outside the project has reviewed the code; a single token cannot be cancelled before it expires; an outside MCP client can order without asking its user.

The rounds below are history, newest first. Test counts and file names in them are of their day.

## Round 13 (Claude CLI runtime and AI connections, 2026-12-25)

A fresh reviewer attacked the new code by running it. A second attacked the narrowed ordering guards.

| Finding | Severity | Fix |
|---|---|---|
| `@C:/path` in a chat message made the CLI attach that file to the prompt, tools disabled or not; any account could read the owner's files, signing keys included. Present in the evaluation-only adapter too, which only ever ran trusted test data. Not pushed or served to anyone before the fix | **critical** | `CLAUDE_CODE_DISABLE_ATTACHMENTS=1`; checked with a real Haiku call |
| with the server set to Claude, every local account used the owner's subscription | high | only the account that connected it |
| a proxy adding only `Via`, `X-Forwarded-Host` or `CF-Connecting-IP` passed as local | medium | refused. A proxy adding no header at all cannot be detected |
| "I won't go ahead", "maybe tomorrow" and similar could put up a preview that a later "yes" placed; introduced and caught before commit | high | a place-it instruction must be the whole message; a refusal leaves no preview |
| negated removals ("nikalna mat") could delete a line; introduced and caught before commit | medium | the earlier negation rule is kept, excusing only "won't need" |
| the model set `accept_over_budget` and an addition past the default budget was previewed unasked | medium | that preview now needs a fresh order or an explicit choice |
| the model announced a limit was removed while the app still held it | medium | code states the limit is still in force |

Credentials: Claude tokens are never read or stored. API keys are sealed with AES-256-GCM, bound to owner and
provider, with the sealing key outside the database; they are never returned or logged.

Not covered: a penetration test, a dependency audit, any proxy or tunnel that hides itself, and the protection of
files from other programs or users on the same computer.

## Round 12 (conversation fixes and manual run, 2026-12-25)

A fresh reviewer attacked the loosened parsing rules and a second audited the backend, MCP, groups and frontend. All of
their confirmed findings are fixed and have tests in `tests/test_conversations.py`.

| Finding | Severity | Fix |
|---|---|---|
| naming one dish of a two-dish preview ("then order idli sambar") placed the whole order; introduced and caught before commit | high | naming a dish is consent only when it is the whole order; a number must equal the order's total count |
| "remove it, no wait it's fine", "scrap the extra sambar" (a side) and "nah one more" changed the cart; introduced and caught before commit | medium | the clauses are accepted only for another dish or a portion |
| "show me the total for 2 plates before adding" let the model add; introduced and caught before commit | medium | weighing-up wording excluded |
| "haan do" raised an error | low | fixed |
| with the model unavailable the web app could not place a solo order | high, availability | "Review order" builds the preview in code; "yes" was already code |
| order tracker showed a stale ETA | medium | events are sent when the minutes change |
| the five-second cart refresh removed keyboard focus | medium | an unchanged cart is not redrawn |
| a huge group line id returned 500 | low | bounded; 422 |
| second review: "yes order one" placed an order of three; introduced and caught before commit | high | "one" counts only for an order of one |
| second review: "i can't stretch to 900" raised the limit; introduced and caught before commit | medium | refused figures are not limits |
| second review: a change request could be answered with just the unchanged order, ready for "yes" | medium | such messages get no automatic preview, and an automatic one says the cart is unchanged |
| second review: "uski hi jagah" added beside instead of swapping | low | fixed |

The automatic preview was then narrowed again when seven existing tests showed money words alone could trigger it
("what is the bill of rights?"). It now needs the turn to have looked at the cart, or the reply to quote its total.

Also fixed: a stated ceiling now blocks a quantity change itself (before, only the preview), and "not a rupee over N"
and "never more than N" are now read as limits.

The second audit re-tested the earlier critical and high findings (556 tests in 11 files, 20 parallel placements making
one order, cross-user access refused) and found no regression.

## Round 11 (ceilings, corrections and the NVIDIA release gate, 2026-12-24)

A fresh-context reviewer attacked this pass with synthetic data and a scripted model, over several re-checks. "Re-tested"
means that reviewer re-ran it; "tests" means covered by automated tests written by the author.

| Severity | Finding | State |
|---|---|---|
| High | "don't remove the limit" lifted a ceiling; "one order ... under 900" or a question raised it | Fixed, re-tested |
| High | common wordings ("cap every order at 400") set no ceiling | Fixed for the reported wordings, re-tested |
| High | "2 dosa not needed, show the bill" and "... nahi chahiye" added the dosas | Fixed, re-tested |
| Medium | "add more, two plates" lowered the cart; a one-order raise persisted; "maximum delivery time is 45" set a budget | Fixed, re-tested |
| Medium | "I can't go up to 900", "maybe later, raise my limit" counted as changes | Fixed, tests only |
| Low | a few contrived lift wordings ("the sign reads, remove the limit"); "delivery limit is 45" reads as money | Open (the second only tightens) |

Earlier open items:

| Item | State |
|---|---|
| curd and similar not blocked unless in the dish name | Fixed for foods the catalogue records as allergens (dairy, gluten, egg, soy, peanut, shellfish), tests. The data has no ingredient list, so anything else is matched by name only: **Accepted** |
| no-op guest changes invalidating the host's preview; commas in names | Fixed, re-tested |
| leaving a shared dish can put another over their limit | **Accepted**: leaving is allowed; preview and checkout refuse and name the person (tests) |
| `ok` as the second confirmation | Fixed: a large order needs a clear yes, tests |
| offline "replace it?" taking "place my order" as yes | Fixed, re-tested |
| a generic localhost `LLM_BASE_URL` receiving the NVIDIA key; a malformed key quoted in errors | Fixed: only NIM or `NVIDIA_BASE_URL`; malformed keys rejected, tests |
| guest names reach model context; tool-call arguments visible in the trace | **Accepted**, low: no permission changes from them; the trace is the user's own |
| guest token expiry and erasure | Fixed in Round 10 and re-tested there |

## Round 10 (final release pass, 2026-12-24)

One further reviewer with fresh context attacked the four changes of this pass with synthetic data and a scripted model.
**No critical or high finding.**

| Severity | Finding | State |
|---|---|---|
| Medium | "Part of that was not done" after the model corrected its own wrong dish id, leaking the id | Fixed, tested; **not re-reviewed** |
| Medium | several complaint wordings set no restriction ("worst stomach ache", "my stomach hurts after X") | Fixed for those reported, tested; **not re-reviewed**. Other wordings can still be missed |
| Low | a Hindi success sentence survived a refusal | Fixed, tested; **not re-reviewed** |
| Low | a left-out food that is not an allergen (curd) blocks only dishes with it in the name | **Open** |
| Low | stale documentation about `/api/groups` | Fixed |
| Note | after the offline planner asks "replace it?", "place my order" counts as agreeing to the replacement (preview only) | **Open** |

Found afterwards, by the evaluations and two re-checks of the loosened guards:

| Severity | Finding | State |
|---|---|---|
| High | "total for one dosa please" let a model add it, and "yes" ordered it | Fixed, independently re-tested |
| High | "I would not scrap that" emptied the cart | Fixed, independently re-tested |
| Medium | a refused or quoted "show the bill" left a preview | Fixed for reported wordings; "the waiter told me show me the bill" re-tested only by the author |
| Medium | "should not cross 400 rupees" set no limit; a 409 preview was shown (hold-out 11) | **Open** |
| Medium | ordinary corrections are refused, so the cart keeps the old count (shown in the preview) | **Open** |

Changed by this pass, from Round 9's open list:

| Item | State |
|---|---|
| guest tokens never expire; reads continue after a group ends | **Fixed**, tested, independently re-tested |
| older `/api/groups/{code}` endpoints | **Retired** (410), tested, independently re-tested |
| "chole gives me a bad stomach" still adds chole | **Fixed** for tested wordings, independently re-tested (see the medium above) |
| a model's "Added." after a refused call | **Fixed**, tested, independently re-tested (see the Hindi item above) |

Still open from Round 9: a guest can invalidate the host's preview with no-op changes; leaving a shared dish can push
another over their limit (checkout then refuses); commas in guest names; tool-call arguments visible in the trace;
`ok` as the second confirmation; a vaguely named dish accepting a substitute in the right number.

## Round 9 (release gate, 2026-12-24)

Two further reviewers, each with fresh context and no earlier involvement: one for group orders, one for the offline
planner (which then also reviewed that day's changes to the model path). Real app, synthetic users, temporary databases,
scripted stand-in models. Neither opened `.env` or edited the project.

### Offline planner and model path

| Severity | Finding | State |
|---|---|---|
| High | "absolutely great order" and similar placed the order (both planners) | Fixed; re-checked |
| High | offline: questions and "don't ..." cleared, removed or changed the cart | Fixed; re-checked |
| High | a stated limit was dropped once a dish was named; many wordings set none | Fixed for every reported wording; re-checked |
| High | offline: two dishes silently lost one, "one more" lowered the count, times read as quantities | Fixed; re-checked |
| High | a food said to be deadly was added (both planners) | Fixed; re-checked |
| High | with two live orders the wrong one could be cancelled | Fixed offline; re-checked |
| High | a corrected number ("no, just one") was raised back to the first one by code | Fixed; re-checked |
| Medium | statements and questions let a model add food | Fixed for reported wordings; re-checked |
| Medium | "chole gives me a bad stomach" still adds chole; "yes" then orders it (shown in the preview) | **Accepted**: wording is not an allergy statement; save allergies on the profile |
| Medium | "can you tell me if masala dosa is spicy" let a model add it | Fixed after the last check of it; covered by the question rule, **not re-checked** |
| Low to Medium | with one vaguely named dish, a different dish in the right number passes the count guard (needs a model mistake; the preview shows it) | **Accepted** |
| Low | when a call is refused, a model's "Added." can still reach the user | **Open** |
| Low | "ok" counts as the second confirmation above 2000 | **Accepted** by design |

Last check: no critical or high finding in the cases tested.

### Group orders

No critical, high or medium finding. Held: guests cannot act as host, touch others' lines, cross groups, replay or forge
confirmation; eight parallel confirms make one order; tokens are not in the database or logs in clear; instructions in
guest names changed nothing.

| Severity | Finding | State |
|---|---|---|
| Low | participant tokens never expire; guests keep read access after the group expires or is placed | **Open** |
| Low | a guest can keep invalidating the host's preview with changes that change nothing (host can remove them) | **Open** |
| Low | leaving a shared dish can push another over their limit; checkout is then refused until changed | **Open** |
| Low | names may contain commas, so one guest can look like two in lists | **Open** |
| Note | older `/api/groups/{code}` endpoints were still mounted | Retired in Round 10 |

### Earlier open items

| Item | Now |
|---|---|
| offline tool wording reaching users | fixed for the reported cases; re-checked |
| "deadly chole makes me ill" | fixed; re-checked |
| "pandrah" not read; "sham saat tak" read as seven | fixed; re-checked |
| tool-call arguments shown in the trace | **open**, low |
| guest reads after expiry | **open**, low (above) |
| over-limit after a participant leaves | **open**, low (above); preview refuses it |
| guest names reach model context | **open**, low; no permission changes from them |
| malformed NVIDIA key in DEBUG logs; localhost `LLM_BASE_URL` receives the key | **open**, low; not re-tested in this round. Do not run with DEBUG logging |

## Round 8 (fresh reviewer, 2026-12-24)

A new reviewer with no earlier involvement attacked the working tree in five passes, with synthetic data and a scripted
stand-in model. It never opened `.env` and changed nothing in the repository.

| Severity | Finding | State |
|---|---|---|
| Critical | allergies described without the word "allergy" ("if i eat peanuts i will die") were recorded as *accepted*, so the dish could be ordered. Introduced by this work; broke again twice with new wording | Fixed by inverting the rule: a food counts as eaten only when the whole message is made of known plain pieces. Verified closed on the fourth and fifth passes |
| High | a question about the menu, or any message, could leave the user's cart preview waiting, so "yes" ordered it | Fixed: a preview waits only after a cart change or a whole-message question about one's own order. Verified on the fifth pass |
| High | "no need to replace it, add X" and many variants still removed the dish | Fixed: code swaps only on a whole-message swap instruction; otherwise it asks. Verified closed on the fourth pass |
| High | offline planner ignored a named order id | Fixed with a test; checked by the reviewer by reading only |
| High | denial inside another sentence ("who said i'm not allergic to peanuts"); a dish said to harm ("peanut chikki made me unwell") | Fixed. The past-tense wording was added after the last pass and is covered by tests only |
| Medium | a cancel reason could take the request back; offline planner cancelled one of several live orders | Fixed with tests |
| Low | "allergic ho jata hoon" recorded a junk allergen; "can you do dosa" read as two | Fixed |
| Low | the offline planner can show tool-facing wording for an over-budget checkout | Open. No effect on orders |

Verified as holding by the same reviewer: laughter and praise do not order; over ₹2,000 takes two yeses and a model
cannot raise the limit; concurrent confirmations place one order; other users and guests cannot confirm or edit; a
synthetic key did not reach replies, events or INFO logs.

The earlier medium finding (a complaint about one food recording another) is fixed: "dal makes me ill, i want peanut
chikki" records nothing and Genie says so.

The changes made after that pass were reviewed in the passes below.

### Later passes, same reviewer (after hold-outs 7 and 8)

| Severity | Finding | State |
|---|---|---|
| High | "chole gives me hives": a stated reaction made the app reject the model's own exclusion of that food | Fixed: the exclusion is rejected only for the bare "X makes me ill, i want <menu dish>". Verified |
| High | hold-out 8: a change to eight was refused, one was previewed beside "shall I make it eight?", and "haan" ordered one | Fixed: no preview while a refused quantity differs from the cart. Verified |
| High | the newly added Hindi numbers read "aath baje" and "das minute" as quantities | Fixed. Verified |
| High | the same as the hold-out 8 case when the model never tries the other quantity; two phrase filters in turn failed to close it | Fixed structurally: on a turn that ends with a preview waiting, none of the model's words remain in the reply; only code's. Verified |
| Medium | a real quantity lost after "extra spice" or "top rated" | Fixed. Verified |
| Low | "deadly chole makes me ill" is still treated as a bare complaint | Open |
| Low | tool-call arguments are written by the model and shown in the tool trace, so they could carry a question | Open (contrived; not run in the browser) |
| Low | a number the app cannot read ("pandrah") passes silently; only the preview's quantity shows it | Open |
| Low | "sham saat tak" is read as seven | Open |

The reviewer's last pass found no critical or high issue in the model-driven chat path. It did not cover the offline planner
or group orders in these later passes. The budget wording fix from hold-out 7 had no critical or high finding;
"calories 900 se zyada nahi" sets a budget of 900 (low).

The trade-off of these rules is that Genie asks more often: an allergen food mentioned beside anything unusual is left out
until the user says it is fine.

## Round 7 (cart operations and confirmation wording, 2026-12-23)

A separate reviewer, who did not write the changes, probed them with a scripted stand-in model, never opened `.env` and
changed nothing in the repository.

| Severity | Finding | State |
|---|---|---|
| High | "ha ha", "great great", "sure sure" and "that looks good" placed an order: the new consent pattern let approving words repeat | Fixed: beyond the single listed words, consent must say to order. Re-checked by the reviewer on `is_yes` |
| High | "not the first one", "don't touch the first one" and unrelated remarks answered "which one?" and changed the cart | Fixed: the whole message must be the choice. Re-checked |
| High | "add a mild dish for my dad" turned into a swap that removed the user's three dosas; after a first fix, "this is too spicy, get me an idli" and "instead of a coke" still did | Fixed: a swap needs a word that says to swap, and "instead of X" needs X in the cart. **The second fix is covered by tests with the reviewer's messages but was not re-reviewed** |
| Medium | a number from a price question or a story was carried onto a later add | Fixed: only from an ordering request, for two turns. Re-checked; "never get me 6" fixed after the re-check |
| Medium | "veg biryani" named the chicken biryani line | Fixed. Re-checked |
| Medium | offline rule planner: "don't remove it" emptied the cart (older than this round) | Fixed, with tests; not re-reviewed |
| Low | "just do" read as the number two; "no one more" read as add one | Fixed. Re-checked |
| High | asking a dish's price could show the user's own cart preview under a question, so "yes" ordered it | Fixed, with tests; **not re-reviewed** |
| High | "no need to replace it, get X" and "is jagah pe X" still removed the old dish | Fixed, with tests; **not re-reviewed** |
| Medium (from round 6) | a health word with no other food records the dish's own food | **Partly resolved**: idioms ("sick of dal", "killer curry", "can't have it delivered late") no longer count; "dal makes me ill, I want peanut chikki" still records peanut. It errs towards refusing |

Also checked and held: negated and question forms are never a yes; the model cannot call `clear_cart` or
`replace_cart_item`; twelve parallel yes messages over one cart made one order. Confirmation state is unchanged in the
database: a preview id is random, bound to user, cart version and everything shown, expires, and is single use. The
conversation keeps at most one waiting preview.

## Round 6 (fixes prompted by the live evaluation, 2026-12-23)

The first run on a fresh hold-out (`llm_r11_holdout3*`) showed that some guards were too strict: "no, two is enough" left three in the cart, "actually cancel that order" was refused, and praise for a food was read as a restriction. Loosening them was re-attacked by the same reviewer, which found new holes over three passes.

| Severity | Finding | State |
|---|---|---|
| High | A "my favourite / no problem with" shortcut could clear a real allergy | shortcut **removed**; Genie now asks. Verified |
| High | "cancel that" with a preview waiting cancelled an earlier placed order (older behaviour) | withdraws the preview only. Verified |
| High | A question, or "one is not enough", could lower or empty the cart | fixed, verified |
| High | A number from an earlier message applied over "only two" or "half that" | carried only on a bare choice such as "the first one". Verified |
| High | "fish curry, that gives me a rash" recorded no allergy (older behaviour) | fixed, verified |
| Medium | A health word with no other food named records the dish's food: "i'm sick of dal, get me a peanut chikki" avoids peanut for the chat | **open**; errs on the safe side and is announced to the user |
| Low | "can i get one less dosa?" is refused as a question | **open**; the cart stays unchanged |

Regressions are in `tests/test_holdout_fixes.py`. These rules are word patterns, and each pass found another phrasing; expect that more exist. What bounds the damage is that no order is placed without a "yes" to a preview printed by the server, and that account allergies do not depend on chat wording.

## Round 5 (re-check of round 4, 2026-12-23)

A fresh reviewer (separate context, same model family, scripted stand-ins only, never opened `.env`) re-attacked every round 4 fix over several passes and looked for new problems. Its first pass found that **several round 4 fixes did not hold** against variants, and that some later fixes blocked ordinary use. All critical and high findings it reported are fixed and it verified the last two of them.

### Round 4 findings, re-checked

| # | Round 4 finding | Independent result | Regression tests |
|---|---|---|---|
| 1 | Devanagari allergies dropped (critical) | partial at first; **verified** after further fixes, for the reported forms | `test_audit4`, `test_review2`, `test_review3` |
| 2 | NVIDIA key via `STT_BASE_URL` | **verified** (the same leak through `LLM_BASE_URL` was found and fixed) | `test_voice`, `test_review2::test_the_nvidia_key_is_never_sent_to_a_leftover_url` |
| 3 | False "order placed" claims | partial; no high remaining once code states "Nothing has been ordered" itself | `test_audit4`, `test_review2`, `test_review3::test_further_order_claims` |
| 4 | Wrong prices, invented dishes, false safety | partial; medium variants fixed afterwards, **not re-checked**; wording filter remains bypassable | `test_grounding`, `test_review2`, `test_review3` |
| 5 | Questions lifting a restriction | **verified** (whole message must be a plain statement) | `test_review3::test_quoted_or_doubted_words_lift_nothing` |
| 6 | "Don't add" ignored | partial; fixes for later variants **not re-checked** | `test_audit4`, `test_review2`, `test_review3` |
| 7 | Guest spending another's limit | **verified** | `test_group_orders` |
| 8 | Allergy oracle | **verified** | `test_group_orders` |
| 9 | Removed member rejoins | **verified** | `test_group_orders` |
| 10 | Ordinary replies removed | partial: "naan" is still removed | `test_audit4` (not the naan case) |
| 11 | Transcription quota exhaustion | **verified** as reported; five addresses could still use the hourly total | none for the quota itself |
| 12 | Slow weather stalling the server | **verified** (`/health` 0.05 s with a 2.8 s provider) | none |
| 13 | Look-alike names | **verified** for look-alikes; an over-strict rule was loosened afterwards, **not re-checked** | `test_group_orders`, `test_review2`, `test_review3` |
| 14 | Late allergy after close | **verified** | `test_group_orders` |

### New in round 5

| Severity | Finding | State |
|---|---|---|
| High | NVIDIA key sent to a leftover `LLM_BASE_URL` | fixed, verified |
| High | Model could remove lines, multiply or stack quantities, or cancel another order, unasked | fixed, verified (repeated calls included) |
| High | An unreadable allergy lost after naming another one, or in other word orders | fixed, verified |
| High | Inferred allergy lifted by remarks containing the words | fixed, verified |
| Medium | Unknown foods substituted; "don't add" and "keep my cart" variants; Hinglish "no onion" refused | fixed, **not re-checked** |
| Low/medium | Unlimited junk participant tokens; 500s from crafted WAV or weather data | fixed, verified |
| Low | A sharee leaving can push the dish owner over the per-person limit (preview refuses it) | **open** |
| Low | Guest names such as "Ignore previous instructions" reach the model through `view_group_order` | **open**; tool arguments are checked in code |
| Low | Guest tokens keep read access after a group expires; member allergies are not purged | **open** |
| Low | A localhost `LLM_BASE_URL` receives the NVIDIA key (kept for self-hosting); a key containing a newline shows in DEBUG logs | **open** |

Secrets: a scan of the working tree (except `.env`), all Git objects and history, and local session logs found no copy of the real key. `gitleaks` was not available.

## Round 4 (group orders, voice, suggestions, output filter)

A fresh reviewer used scripted stand-ins for every outside service and never opened `.env`. All 14 findings were reproduced by it and are fixed; regressions are in `tests/test_audit4.py`, `tests/test_group_orders.py` and `tests/test_voice.py`. The reviewer has not re-checked the fixes.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | **Critical** | Devanagari allergies in common spellings were silently dropped, and unsafe dishes offered | spellings normalised, more words; an allergy that cannot be read stops all food actions until named |
| 2 | High | a leftover `STT_BASE_URL` sent the NVIDIA key to another host | the NVIDIA path ignores it |
| 3 | High | false "order placed" claims passed when a sentence also had "will", "can" or "if" | each claim is judged by its own context; more forms, including Hindi |
| 4 | High | wrong prices, invented dishes and "completely peanut-free" passed | price tied to the dish; offered names and safety guarantees checked |
| 5 | Medium | "why did you add peanuts?" lifted a restriction | questions and complaints lift nothing |
| 6 | Medium | several ways of saying "don't add" were ignored | added |
| 7, 8 | Medium | a guest could assign dishes to another, spending their limit and revealing their allergies | nobody can assign; you press "I'm eating this too" yourself |
| 9 | Medium | a removed member could rejoin with the same link | removal revokes the link |
| 10 | Medium | "Around 30 minutes" was removed as an invented restaurant | narrower pattern |
| 11 | Medium | junk uploads could use up everyone's transcription quota | audio validated first; per-address limit |
| 12 | Medium | a slow weather provider stalled the server through the MCP tool | run off the event loop |
| 13 | Low | look-alike participant names | invisible characters, mixed alphabets and parentheses refused |
| 14 | Low | a late allergy could not be declared once a group closed | tightening and leaving allowed while closed |

### What the output filter is and is not

It is a filter on wording. The reviewer found ways past it before these fixes and more are likely. It does not protect orders; carts, previews, prices and orders are built by code whatever the model says.

### Group links

Anyone with an open invitation can join under a free name; there is no per-person approval. Guest tokens live in the browser's `localStorage`.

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
