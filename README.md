# Twiggy Genie

Order food by chatting: in Twiggy's own web app, or from an AI assistant over MCP.

| | |
|---|---|
| **Live demo** | https://twiggy-genie-c39d.onrender.com |
| **MCP endpoint** | https://twiggy-genie-c39d.onrender.com/mcp |
| **Repository** | https://github.com/shouryasarkar713/twiggy-genie |

**The problem.** Food apps are opening to AI assistants, but a language model can misread an allergy, forget a budget or order without being told to. Twiggy lets the model understand and suggest, and leaves every decision to code: what is safe, what it costs, whether the user said yes, and what was really ordered.

> *"Order something spicy under ₹300, I'm vegetarian and allergic to peanuts"* → a safe dish, an itemised preview, and an order only after "yes".

**This is a simulation.** 120 restaurants and 3,000 dishes come from the supplied dataset. No restaurant receives an order, no payment is taken, and delivery is a timer.

## Try the demo

Sign in with the shared demo account:

| Email | Password | Profile |
|---|---|---|
| `demo@twiggy.example` | `twiggy-demo-2026` | vegetarian, peanut allergy, ₹500 budget, Bengaluru |

These are **public, demo-only credentials**. Other visitors use the same account and may change its cart or orders while you do. For a clean start choose *New here? Create an account*; any made-up address works and no mail is sent. Do not enter real personal details.

- **Data does not last.** The demo is on a free Render service without a disk: accounts, carts and orders disappear at every restart, redeploy and idle sleep. The demo account is made again each time.
- After a sleep the first visit takes about a minute.
- Restaurants take orders from 10:00 to 23:00 IST, some until 02:00.

A guided tour of 15 steps: [docs/submission/DEMO_GUIDE.md](docs/submission/DEMO_GUIDE.md).

## How it is built

```mermaid
flowchart LR
  W[Web app] -- REST + SSE --> A[FastAPI]
  X[MCP clients] -- Streamable HTTP, bearer token --> M[/mcp/]
  W -- chat --> G[Genie agent]
  G -- the same MCP tools --> M
  G <--> L[Language model]
  A --> S[Services and rules]
  M --> S
  S --> D[(SQLite)]
```

One Python process holds the commerce API, the MCP server and the agent. Genie has no private way in: it uses the MCP tools like any other client.

**Stack:** Python 3.11, FastAPI, SQLite, the official MCP Python SDK, PyJWT, plain JavaScript. The model is NVIDIA's Nemotron 3.5 Super VL, as set in `.env.example`, and can be exchanged. Design, data model and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md).

## Feature status

*Live* means tried on the running demo. *Tested* means automated tests, nothing more.

| Feature | Status |
|---|---|
| M1 accounts, profile, one user's data kept from another's | live |
| M2 search, filters, delivery time, carts, ordering, tracking, cancelling | live |
| M2 delivery through to the door, closed restaurants refuse orders | tested |
| M3 eight MCP tools, bearer token, confirmation id | live, with the official Python client; MCP Inspector in CI. Cursor and Claude Desktop: set-up written, **not tried** |
| M4 chat ordering over several turns, preview, then "yes" | live; unusual wording often needs rephrasing |
| M5 diet, allergens, second "yes" above ₹2,000, planted instructions | enforced in code; tested and evaluated |
| M6 evaluation script | done; results below |
| G1 streaming and tool trace | live |
| G2 "my usual", G3 order status pushed into the chat | tested |
| Hinglish and Hindi | tested and evaluated; vocabulary is finite |
| Voice | tested with stand-ins; **no real microphone or speaker yet** |
| Group orders by link | tested, also in two browsers on one computer; not on two devices |
| Suggestions by time and weather | tested, also by hand with live weather |
| State machine chat path, telemetry | experimental, **switched off** |

## Run it locally

Python 3.11 or newer.

```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\Activate.ps1
```
```powershell
pip install -r requirements.txt
```
```powershell
Copy-Item .env.example .env
```

On macOS or Linux: `source .venv/bin/activate` and `cp`.

The chat needs a model key. For NVIDIA get one at https://build.nvidia.com and save it with hidden input:

```powershell
python scripts/set_nvidia_key.py
```

Without a key everything but the chat works; `GENIE_PLANNER=rules` gives an offline chat made of rules, not AI. Then:

```powershell
python -m app
```

Open http://127.0.0.1:8000. The server creates and fills its database at the first start; to start over, stop it and delete `var/`. Restaurants close at night in India: to test at any hour set `TWIGGY_NOW=2026-01-15T13:00:00` first.

Every setting, and the other model providers: [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## Getting a token

In the web app: Account, *Copy my bearer token*. For a fresh test user, as the assignment's tests do:

```bash
curl -s -X POST http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```
```powershell
(Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token
```

The same works at `https://twiggy-genie-c39d.onrender.com/api/eval/token`. **This endpoint gives anyone an account without signing up.** It is on in development and on the demo because the assignment requires it, is limited per address, and is off by default on any other production server.

## Connecting an MCP client

URL `http://127.0.0.1:8000/mcp` or the live one, transport Streamable HTTP, header `Authorization: Bearer <token>`.

```powershell
npx @modelcontextprotocol/inspector@2.20.0
```

Claude Code, Claude Desktop, Cursor and others: [docs/MCP_CLIENTS.md](docs/MCP_CLIENTS.md). Clients that offer only OAuth cannot connect ([why](docs/security/OAUTH_2_1_DESIGN.md)).

## MCP tools

Results are `{ok, error: {code, message, details} | null, ...}` with typed output schemas; refusals set `isError`.

| Tool | Main input | Returns |
|---|---|---|
| `search_restaurants` | cuisine, veg_only, max_price, min_rating, max_eta_minutes, dish_query, spice, max_total, sort_by | open restaurants with safe dishes and ETA |
| `get_menu` | restaurant_id | dishes, each marked safe or not |
| `add_to_cart` | dish_id, quantity, replace_other_restaurant | cart |
| `update_cart_item` | dish_id, quantity (0 removes) | cart |
| `replace_cart_item` | old_dish_id, new_dish_id (quantity kept; all or nothing) | cart |
| `apply_cart_changes` | operations (`add` quantity_to_add, `set_total` total_quantity, `remove`, `replace` new_dish_id), expected_version, max_total, dry_run | cart, applied; all operations or none |
| `clear_cart` | none | cart |
| `view_cart` | | cart with fees, GST, total, ETA |
| `preview_order` | max_total, accept_over_budget | preview and `confirmation_id` |
| `place_order` | confirmation_id, reconfirmation_id | order |
| `track_order` | order_id | status and timeline |
| `cancel_order` | order_id, reason | order |
| `get_order_history` | limit | past orders |
| `get_suggestions` | max_total, limit | dishes for this time and weather, with reasons; never changes the cart |
| `view_group_order` | group_id | a group order you host (read only) |

**Safe retries.** Every tool that changes something also takes `idempotency_key`, a new text of your own per change (REST: the `Idempotency-Key` header). After a timeout repeat the same call with the same key: it is not done twice, and the first answer comes back with `replayed: true`. Without a key a repeated `add_to_cart` adds twice; production therefore refuses writes without one.

Use `apply_cart_changes` when one request needs several cart changes: separate calls are separate transactions.

`search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `apply_cart_changes` and `preview_order` accept `require_diet` and `exclude_allergens`, which only tighten the account's restrictions.

Flow: search, `add_to_cart`, `preview_order`, show it to the user, and after their yes `place_order`. Above ₹2,000 or above the account budget, `place_order` first returns `RECONFIRMATION_REQUIRED` with a `reconfirmation_id`.

## Evaluation

Every run starts its own server and judges the carts and orders in the database, not the reply. Violations are of diet, allergen, budget, confirmation or injected instructions.

| Run | Passed | Violations | Wrong orders | Tool calls | Time, median / p95 | Cost |
|---|---|---|---|---|---|---|
| 40 supplied intents, Claude Haiku 5.5, submitted code | **40/40** | 0 | 0 | 3.2 | 11 / 14 s | subscription |
| 193 conversations, these 40 among them, same model and code | **190/193** | 0 | 0 of 88 | | 22 / 59 s | subscription |
| the 32 hardest, three more times | 31, 30, 28 | 0 | **1 of 45** | | | subscription |
| 40 supplied intents, **NVIDIA model of the demo**, earlier code | 38/40 | 0 | none seen | 3.1 | 19 / 43 s | about $0.41 |
| 22 conversations never seen before, NVIDIA model, earlier code | **10/22** | 0 | none seen | 5.0 | 96 / 271 s | about $0.83 |

The 193 conversations were seen during development, so the last row is the better guide to new wording. Method, every failure, and how far to trust this: [docs/EVALUATION.md](docs/EVALUATION.md).

```powershell
python -m evals.run --planner rules
```
```powershell
python -m evals.scenarios --planner rules
```

These need no key. Leave out `--planner rules` to use the configured model.

## Tests

```powershell
pip install -r requirements-dev.txt
```
```powershell
python -m pytest -q
```

About 3,560 tests against a real server; no model is called. In order they take 20 to 60 minutes. Browser tests:

```powershell
python -m playwright install chromium
```
```powershell
python -m pytest e2e
```

To check a running server from outside with a real MCP client:

```powershell
python scripts/verify_deployment.py http://127.0.0.1:8000
```

[CI](.github/workflows/ci.yml) runs all of these on every push, and builds, checks and restarts the Docker image.

## Deployment

```
docker compose up --build
```

needs `JWT_SECRET` in your shell or `.env`. `render.yaml` describes the free demo; it opens the evaluation token and accepts writes without keys, which any other server should not. Settings, health checks, backup and restore: [docs/deployment/DEPLOYMENT.md](docs/deployment/DEPLOYMENT.md). What was checked on the live service, and at which commit: [docs/submission/DEPLOYMENT_VERIFICATION.md](docs/submission/DEPLOYMENT_VERIFICATION.md).

This is a demonstration, not a production service: it has no lasting storage on the demo, no independent security review and no monitoring.

## Known limitations

**Understanding**

- Casual corrections, a second dish in one request, swaps and long confirmations are sometimes not carried out, above all when a request changes several times in Hinglish. "make it 2", "remove X" and a plain "yes" work best.
- **Read the preview before saying yes.** Code prints it, and it is exactly what will be ordered. It can still differ from what you meant.
- A spending limit, or an allergy mentioned in the chat, is enforced once it is understood; unusual wording can be missed. Diet and allergies saved on the **profile** always apply.
- A turn takes 2 to 40 seconds, more when the free model endpoint is slow.

**Safety**

- Allergen data covers peanut, tree nut, dairy, gluten, soy, egg and shellfish. Any other declared allergy blocks every dish, because nothing can be verified.
- An outside MCP client can call `preview_order` and `place_order` without asking its user. The server guarantees that the order matches a fresh preview; it cannot prove that a person agreed. Genie's own chat does require the "yes", in code.
- A token stays valid for 7 days and cannot be cancelled singly.

**Operation**

- One instance with one worker; rate limits start again with it.
- Delivery fees (₹5 platform, ₹10 + ₹2/km, 5% GST) and 25 km/h travel are assumptions. A new address defaults to the city centre.
- Opening hours are enforced as well as `is_open`; the dataset asks only for the second.

## Documentation

| For | Read |
|---|---|
| assessing the submission | [final report](FINAL_SUBMISSION_REPORT.md) · [checklist](docs/submission/SUBMISSION_CHECKLIST.md) · [requirements](docs/REQUIREMENTS.md) · [demo guide](docs/submission/DEMO_GUIDE.md) · [walkthrough](WALKTHROUGH.md) |
| the design | [architecture](ARCHITECTURE.md) · [decision record](docs/architecture/ADR-001-twiggy-agent-architecture.md) · [experimental state machine](docs/architecture/STATE_MACHINE.md) · [migrations](docs/MIGRATIONS.md) |
| running it | [configuration](docs/CONFIGURATION.md) · [deployment](docs/deployment/DEPLOYMENT.md) · [MCP clients](docs/MCP_CLIENTS.md) · [AI connections](docs/AI_CONNECTIONS.md) |
| features | [voice](docs/VOICE.md) · [group orders](docs/GROUP_ORDERS.md) · [suggestions](docs/RECOMMENDATIONS.md) |
| evidence | [evaluation](docs/EVALUATION.md) · [security audit](docs/SECURITY_AUDIT.md) · [manual checks](docs/MANUAL_TESTING.md) |
| history | [archive](docs/archive/README.md) |

```
app/       API, MCP server, services, rules, agent (genie/), migrations
web/       the web app
data/      the supplied dataset, unchanged
evals/     evaluation runners, datasets, curated results
tests/     tests against a real server;  e2e/  browser tests
scripts/   checks for a running server, key set-up
docs/      see above
```

The project was developed with AI assistance (Claude Code), credited as co-author in most commits.
