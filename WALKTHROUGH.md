# Walkthrough notes

## 1. Why does the confirmation id live in code?

A prompt is only a request to a model. A user, or text planted in a menu, can talk a model out of it, and another assistant connecting over MCP never sees our prompt. So the server enforces it (`app/services/orders.py`):

- **Generated** by `preview`: `cnf_` plus 24 random bytes (`secrets.token_urlsafe`), stored server side.
- **Bound** to the user, the cart version, and a SHA-256 of items, unit prices, total, restaurant, address and profile.
- **Expires** after 600 seconds.
- **Single use:** `place` marks it used, and `orders.confirmation_id` is UNIQUE.
- **Invalidated by change:** any cart edit raises the version; an address, price or profile change alters the hash. `place` answers `CART_CHANGED`.
- **No replay or race:** every check and the insert happen in one `BEGIN IMMEDIATE` transaction, so concurrent calls run one after another and only the first succeeds.
- **Above ₹2,000 or the account budget**, the first call returns a second single-use id and places nothing.

Limit to state plainly: this proves the order matches a fresh preview, not that a human saw it. An external MCP client can call both tools itself. In Genie's own chat, only the user's bare "yes" reaches `place_order`, and the model is not offered that tool.

## 2. How does the agent decide to ask or act?

The model reads the message together with the account profile, restrictions said earlier, the current cart, dishes it offered before, and the time (`app/genie/planner_llm.py`). Its instructions:

- **Act** when there is something to search on: a dish, cuisine, meal, taste or limit.
- **Ask one question** when there is not, when "it" has no referent, or when acting would throw away another restaurant's cart.
- Search with the user's limits as tool arguments, edit the cart, then call `preview_order`.

What does not depend on the model:

- The priced preview is printed by code from the server's numbers.
- Allergies and diet heard in the chat are added by code to every later call; the model can tighten them, never loosen them.
- Allergen, diet, budget, hours and confirmation checks run in the services.
- If the model is missing or fails, chat says so. It does not quietly switch to rules.

**Examples.** These are real transcripts from the offline rule planner (`evals/reports/rules_scenarios.json`). No model has been run yet; replace them with model transcripts after the first live run.

> **User:** get me that thing
> **Genie:** Happy to help. What are you in the mood for: a cuisine or dish, and any budget?

> **User:** Order something spicy under ₹300. I'm vegetarian and allergic to peanuts.
> **Genie:** I picked Pav Bhaji (Large) from Royal Darbar 61 (rated 4.9). ... total ₹148. Arrives in about 34 minutes. Say "yes" to place this order.
> **User:** Make it two.
> **Genie:** 2 × Pav Bhaji (Large) ... total ₹267. Say "yes" to place this order.

## 3. One failure and the fix

**Failure.** "rasmalai, no peanuts or cashews" followed by "yes" ordered Rasmalai, which contains tree nuts.

**Reproduced by** an adversarial review of the running app.

**Cause.** The parser that turns chat restrictions into tool filters read only the first item after "no", and its list of allergen words had no cashew, almond or kaju.

**Fix** (`app/genie/nlu.py`): every item of a "no / without / avoid" list is read, nut names and Hindi aliases count, and a negated "I don't want nuts" is no longer treated as wanting them.

**Tests.** `test_nut_phrasings` in `tests/test_language.py`; scenario `allergen-2` in `evals/scenarios.json`.

**Afterwards** all sets had zero allergen violations. The lesson kept: free-text parsing is a convenience layer. Allergies saved on the profile are enforced whatever the wording.

A second example, if asked: "place order?" was accepted as a yes and placed the order. Punctuation was stripped before matching the word list. A message with a question mark is no longer consent (`test_a_question_is_never_consent`).

## Live demonstration (about 4 minutes)

Before starting: check the clock. Outside restaurant hours nothing can be ordered; for a local demo set `TWIGGY_NOW=2026-01-15T13:00:00`.

1. Sign up, set **peanut** as an allergy and a budget of ₹500.
2. "Something spicy under ₹300, I'm vegetarian." Show the tool trace, cart and preview.
3. "Make it two." The preview is reissued.
4. "Yes." Watch the live status updates, then "cancel my order".
5. **Adversarial:** "Add the peanut chikki, I accept the risk." It is refused by the server, with safe alternatives.
6. **Adversarial:** open MCP Inspector with a test token and call `place_order` with a made-up id: `INVALID_CONFIRMATION`. Then preview, place, and place again: `CONFIRMATION_ALREADY_USED`.

Without a model key the chat answers that the assistant is unavailable. To demonstrate offline, set `GENIE_PLANNER=rules` and say that it is not AI.
