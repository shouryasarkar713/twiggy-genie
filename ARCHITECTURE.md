# Architecture

## Components

```mermaid
flowchart LR
  W[Web page] -- REST + SSE --> A[FastAPI]
  X[Claude / Cursor / Inspector] -- Streamable HTTP, bearer --> M[/mcp/]
  W -- chat SSE --> G[Genie agent]
  G -- MCP client, user's token --> M
  G -- tool calling --> L[Model: NVIDIA NIM by default; Gemini, Claude, OpenAI-compatible]
  A --> S[Services: users, catalog, cart, orders, groups]
  M --> S
  S --> R[rules.py, pricing.py, clock.py]
  S --> D[(SQLite)]
  T[Simulator, 1 s tick] --> S
```

One process, one container. REST and MCP are thin adapters over the same services, so a rule cannot exist on one path and be missing on the other. Genie reaches Twiggy only through the MCP endpoint, so it has no power another assistant lacks, except that its code holds the consent gate.

| Module | Responsibility |
|---|---|
| `services/` | business rules and transactions |
| `rules.py` | diet and allergen decisions |
| `pricing.py`, `clock.py` | fees, ETA, opening hours, the single source of "now" |
| `mcp_server.py`, `api.py` | protocol adapters, authentication |
| `limits.py` | rate and size limits, caller address |
| `genie/agent.py` | one chat turn: consent, restrictions, planner choice |
| `genie/llm.py` | provider adapters (tool calling, streaming, usage) |
| `genie/planner_llm.py` | prompt, context and tool loop |
| `genie/tools.py` | the MCP client, with code-added restrictions |
| `genie/conflicts.py` | answers a request the user's diet or allergies rule out, without substituting anything |
| `genie/grounding.py` | filters model sentences against tool results and transaction events |
| `services/group_orders.py`, `group_api.py` | shared-link groups ([docs](docs/GROUP_ORDERS.md)) |
| `services/suggestions.py`, `weather.py` | time and weather suggestions ([docs](docs/RECOMMENDATIONS.md)) |
| `services/speech.py`, `voice_api.py`, `web/voice.js` | voice ([docs](docs/VOICE.md)) |
| `services/idempotency.py` | one result per write key |
| `genie/outcomes.py` | what a turn did, from the record |
| `genie/fsm.py`, `fsm_store.py`, `orchestrator.py`, `cart_adapter.py`, `replies.py` | the state machine path (off by default) |
| `genie/providers.py`, `structured.py`, `shadow.py` | one structured answer from any provider; reading a message into an `IntentFrame` |
| `genie/telemetry.py` | one row of categories per turn (off by default) |
| `preflight.py`, `logs.py`, `backup.py` | running it for real |
| `genie/nlu.py` | yes/no, cancel intent, stated restrictions; also the offline planner's parser |

## Data

| Table | Purpose and relations |
|---|---|
| `restaurants` ← `dishes` ← `dish_allergens` | seeded catalogue |
| `users` | scrypt password hash, diet, allergens, budget, address |
| `group_sessions` ← `group_members`, `group_lines`; `group_order_lines` | shared-link groups and who ordered what |
| `carts` (1 per user) ← `cart_items` | one restaurant per cart; `version` only increases |
| `confirmations` | user, cart version, snapshot hash, limits, expiry, `used_at`; reconfirm rows point to their preview |
| `orders` ← `order_events` | item and price snapshot; `confirmation_id` UNIQUE |
| `conversations` | agent state per user and conversation |
| `idempotency_records` | user, operation, key, hash of the arguments, first answer |
| `fsm_effects`, `turn_traces`, `intent_shadow_logs` | state machine claims, telemetry, reading comparisons; unused by default |
| `group_orders` ← `group_items` | shared-code group carts, retired |

Migrations are applied in order at startup ([docs/MIGRATIONS.md](docs/MIGRATIONS.md)). Writes use `BEGIN IMMEDIATE`.

## Authentication

Login, sign-up or `/api/eval/token` issues an HS256 JWT (user id, issuer, audience, time of issue, expiry). The secret is `JWT_SECRET` or generated once; there is no default. REST and `/mcp` verify it on every request. No tool or endpoint takes a user id. Another user's order looks exactly like a missing one.

## Ordering and confirmation

```mermaid
sequenceDiagram
  participant U as User
  participant C as Assistant
  participant S as Twiggy
  C->>S: add_to_cart
  C->>S: preview_order
  S-->>C: cart, total, confirmation_id
  C->>U: show preview
  U->>C: yes
  C->>S: place_order(confirmation_id)
  Note over S: one write transaction: owner, unused, unexpired,<br/>same cart version and snapshot, safe, open, in budget
  alt over ₹2000 or over default budget
    S-->>C: RECONFIRMATION_REQUIRED + second id
    C->>U: ask again
    U->>C: yes
    C->>S: place_order(both ids)
  end
  S-->>C: order PLACED
```

### Who may confirm

The authority is the signed-in account. A session proves which account is asking; it does not prove who is holding the
device, and nothing in this application identifies a speaker. Whoever can type into a signed-in chat can order with it,
within that account's restrictions, budget and second confirmation for large orders. The confirmation classifier is told to
treat passed-on words, or a message saying someone else wrote it, as not a clear instruction. That reads what one message
says; it is a caution, not authentication, and a later plain "yes" is accepted. Telling people apart would need a separate
step at confirmation time (for example a PIN or the device's own unlock), which does not exist.

## Guardrails

| Rule | Enforced at |
|---|---|
| Diet and allergens | search, menu, add, quantity change, group add and checkout, preview, place |
| Spending limit | preview refuses above the stated limit, and above the default budget unless accepted; place re-checks |
| Above ₹2,000 | second single-use id |
| Closed restaurant | search, cart, group, preview, place |
| Injected text | descriptions are not sent over MCP or to the model; REST cleans them for display |

Only structured fields decide safety. Unknown data blocks. Keeping injected text out is one layer; the real defence is that a hijacked model still cannot pass these checks.

## Agent

One turn (`genie/agent.py`):

1. A pending preview and a bare yes (no question mark, nothing added): **code** places the order. The model is never offered `place_order`.
1a. A message that is wholly a cart instruction (set, add to, take from, remove, empty, replace) is carried out by code (`genie/cart_commands.py`); the model is offered neither `replace_cart_item` nor `clear_cart`.
2. A change, a condition or a new restriction drops the pending preview, so "yes but make it two" orders nothing. A question or an unrelated remark keeps it. Words the message only quotes, reports or supposes are not instructions.
3. Restrictions heard in the message are stored and added by code to every later tool call. Restrictions the model passes are stored too. Both can only tighten.
4. The model gets the profile, stored restrictions, current cart, dishes offered earlier and the IST time, plus the server's own tool schemas. It loops over tool calls (at most 10 rounds).
5. If it created a preview, code prints the priced summary from the server's data.

Code gates on model actions:

- no `place_order`;
- one cart operation, `change_cart`: the changes of a turn are one plan, checked as dry runs and written once, in one transaction, when the model finishes. A refused part drops the whole plan. The model may then send the whole of it once more; a plan that leaves out something the user asked for is refused, so the safe half is never saved;
- a number for a dish already in the cart that could be the total or how many more ("pani puri bhi do plate") is asked about;
- `cancel_order` only for a plain instruction to cancel;
- replacing another restaurant's cart only if the user's message agrees;
- a dish or cuisine the user named is never swapped for another without their agreement;
- at most six searches per turn, and an identical search is not repeated;
- a cart the model changed is previewed by code if the model does not do it;
- after a message that is not about the order, no preview is made waiting, so a later yes cannot order;
- a model adding when the user asked to swap is turned into an atomic replacement;
- a sentence claiming a search, refusal or change that the record of calls does not show is removed;
- an over-budget preview is shown when the user named or picked the food (ordering still takes two yeses);
- a stated limit, a stated number per dish and a food the user says upsets them are enforced on the model's calls (the food is left out for that chat only, never saved);
- when a change the model tried is refused, code states why, and success wording is removed if nothing succeeded;
- malformed arguments become tool errors, truncated responses run nothing, and a failed or undelivered turn withdraws the preview.

### Writing the cart

Every compound change goes through the registered MCP tool `apply_cart_changes`, handled by `services/cart.apply_batch`: all operations in one `BEGIN IMMEDIATE` transaction with one version bump, or none.

- **External MCP clients** call it over `/mcp` with their bearer token.
- **Genie** calls the same tool over its own MCP session to `/mcp` (loopback), with a token for the signed-in user: dry runs while the model is still working, then one commit. Code's own multi-line edits, swaps and "my usual" use it too. No module in `app/genie/` writes the cart directly.
- `expected_version` is required, so a batch resent without a key answers `CART_CHANGED` and is not applied twice. With an `idempotency_key` the resent call returns the original result (below).
- A single `add_to_cart`, `update_cart_item` or `replace_cart_item` is atomic by itself. Separate calls from an external client are separate transactions: the server cannot know they belong to one request.

### Retrying a write

Each write tool, and each REST write through the `Idempotency-Key` header, takes a key chosen by the client. `services/idempotency.py` stores the first answer in the **same transaction** as the change, per user and operation:

| Then | Answer |
|---|---|
| same key, same arguments | the first answer again, `replayed: true`; nothing is done |
| same key, other arguments | `IDEMPOTENCY_KEY_REUSED` |
| the first call failed inside the server | nothing was kept, so the key can be used again |
| no key | refused in production; accepted elsewhere (`REQUIRE_IDEMPOTENCY_KEY`) |

Genie keys its own calls. If a reply is lost it asks what became of the key: the original result, or a mark that makes a late copy fail. If even that cannot be asked, the outcome is *unknown* and the user is told to check before trying again. Keys are kept 48 hours. This prevents a repeat of the same request; it cannot know that a new key means the same wish. Starting and joining a group order take no key: a repeat makes a second group or guest, never an order.

No database transaction is open while a model is being waited for. See [ADR-001](docs/architecture/ADR-001-twiggy-agent-architecture.md).

A model that is missing, rate limited or failing produces an "unavailable" reply. There is no silent fallback. `GENIE_PLANNER=rules` is a separate, explicit offline mode.

### NVIDIA NIM

`LLM_PROVIDER=nvidia` uses `https://integrate.api.nvidia.com/v1/chat/completions` with native `tools` / `tool_calls`, a key from `NVIDIA_API_KEY` that is never sent elsewhere, `temperature` 0.1 and `max_tokens` 4096. Streaming chunks are assembled by call index; the last usage figure of a response counts; `429` and `5xx` are retried with `retry-after`; an error chunk, `length` or `content_filter` ends the turn without running anything. Reasoning text is ignored and never shown.

Model selection: `scripts/nim_models.py` lists what a key can call, `scripts/nim_probe.py` sends one identical tool-calling request per model, and `scripts/pilot.py` runs six identical tasks through the real agent.

If the model is unavailable the chat says so; it never switches provider or planner.

Provider differences are confined to `llm.py`: Claude uses content blocks, with all tool results returned in one message, and stops the loop on truncated or refused responses; the others use `tool_calls` messages, keep Gemini's thought signatures and retry throttled requests.

The default model is `nvidia/nemotron-3.5-super-vl-120b-a12b`. `scripts/nvidia_smoke.py` checks the integration through the running app with real calls.

A spending ceiling is read by code and applied to the all-inclusive total at preview and placement; a ceiling said of
every order outlives the order. Lowering it is easy; raising or lifting it needs a plain statement. Casual quantity
corrections are carried out by code (`genie/cart_commands.py`) without the model.

### The state machine (off by default)

`GENIE_FSM_ENABLED=1` sends chat turns through `genie/orchestrator.py` instead of `genie/agent.py`. The model (or code, for plain words) only fills in an `IntentFrame`; `genie/fsm.py` decides, and drops whatever the user's own words do not bear out.

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant D as SQLite
  participant M as /mcp
  O->>O: frame + own words → event → transition
  O->>D: save new state and claim the effect (version check)
  Note over O,D: the loser of the version check does nothing
  O->>M: the registered tool, key derived from the claim
  M-->>O: result
  O->>D: settle the effect
  Note over O,D: worker died: after the 90 s lease the next one<br/>asks what became of the key, and never runs it blindly
```

A preview can be confirmed only by the id that was on the user's screen; an edit in the same message withdraws it. Off, because it has far less live evidence than the default path.

## What the model says

Model text is released one sentence at a time, so it still streams. `genie/grounding.py` replaces a sentence that claims an order was placed or cancelled without that transaction event this turn (`genie/tools.py` records events only for successful `place_order` and `cancel_order`; tracking and history never count), or that everything is closed when it is not; and drops one naming a dish, restaurant or price no tool result supports, describing ingredients, or promising safety. Removed sentences are listed in the turn's `filtered` field. When a turn ends with a preview waiting for "yes", a `replace` event swaps the whole reply for the text code wrote, so no question from the model stands beside the preview. This is a second line: money, carts and orders never depend on model text.

A turn that tried to change something and ends without a preview gets its facts from the record of calls and the cart as saved (`genie/outcomes.py`), not from the model: done, refused, or not certain, then the cart. Of the model's text only its questions and offers stay. If the user asked for a change and the model never tried, the reply says so. Because wording checks can be beaten, code also appends "Nothing has been ordered by this message." to any reply that talks about ordering when nothing was ordered and no preview is shown.

### What the model may change

A dish ruled out by diet or allergy is never swapped: code says why and asks before even listing alternatives. In LLM mode, removing a line, raising a quantity and choosing which order to cancel must match the user's own words, measured against the cart as it was when they wrote. The default budget is a preference: only the user's words (naming the dish, choosing one offered, or stating a higher limit) let a preview exceed it, ordering it takes two yeses, and alternatives offered are searched within the budget.

## Which model answers

Three routes reach the same tools and backend rules; none of them places an order by itself.

1. **Model APIs** (`app/genie/llm.py`): one adapter for Anthropic, one for OpenAI-compatible endpoints.
2. **The Claude Code CLI** (`app/genie/claude_cli.py`): one `claude -p` process per chat turn, under the computer
   owner's own login, its tool calls handed back to the planner over a private loopback MCP bridge. The application
   itself is the local companion: there is no separate agent process and no hosted relay.
3. **External assistants** (`/mcp`, or `app/mcp_stdio.py`).

`model_config.ModelConfig` says which of 1 or 2 answers a turn: the account's active connection
(`app/services/ai_connections.py`), else the server's `LLM_PROVIDER`. A model that cannot be used is an error message,
never a substitute. A separate companion for a hosted copy was not built: Anthropic's terms do not clearly allow it
and it would add an exposed local interface.

## Lifecycle

PLACED → ACCEPTED (1 min) → PREPARING (2 min) → OUT_FOR_DELIVERY (after prep) → DELIVERED (at ETA), in simulated minutes, derived from elapsed time so it survives restarts. Cancel is allowed until it leaves the restaurant. ETA = longest preparation time + distance at 25 km/h.

## Evaluation

`evals/run.py` and `evals/scenarios.py` start a fresh server, create users through `/api/eval/token`, chat over HTTP and judge carts and orders against the raw dataset with separately written logic. Model and rule-planner reports have different names and are never overwritten.

Claude Haiku 5.5 is used for evaluation only, through the Claude Code CLI and its own login (`evals/claude_cli.py`, `claude_server.py`, `claude_run.py`). Nothing under `app/` imports these, and the deployed application never starts the CLI. Evaluation results say nothing about the NVIDIA model, and the NVIDIA smoke test says nothing about conversation quality.

## Group access

Guests hold a per-group token stored as a hash. It becomes read only when the group ends and is revoked, with the guest's restrictions erased, `GROUP_RETENTION_SECONDS` (24 h) after placement or expiry. The older code-based `/api/groups` routes answer 410.

## Deployment

A Docker image running as an unprivileged user, a volume or disk at `/srv/var` for the database, `/health` for "alive" and `/ready` for "can serve". Production refuses to start without its secrets or beside a second server (`app/preflight.py`). Backups: `app/backup.py`. CI builds and verifies the image. See [docs/deployment/DEPLOYMENT.md](docs/deployment/DEPLOYMENT.md).

## Decisions

| Decision | Reason | Cost |
|---|---|---|
| One Python process | one deployment, shared rules | no independent scaling |
| SQLite | real transactions, nothing to operate | one instance, needs a disk |
| Stateless MCP | works behind proxies | no server-pushed notifications |
| Consent and cancel decided in code | cannot be prompted away | only clear phrasings work |
| Fail closed on unknown allergens | a wrong "safe" can hurt someone | some users find nothing |
| Preview printed by code | the approved figures are real | slightly repetitive replies |
| No planner fallback | a user must know when the AI is not answering | chat is down when the model is |
