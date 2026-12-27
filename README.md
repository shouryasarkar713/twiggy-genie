# Twiggy Genie

Order food from any MCP-capable assistant, or from Twiggy's own AI chat.

**Live demo: https://twiggy-genie-c39d.onrender.com** (MCP at `/mcp`)

> The demo is on a free Render service **without a disk**. Accounts, carts and orders disappear at every restart, redeploy and idle sleep, and the first visit after a sleep takes about a minute. Restaurants take orders from 10:00 to 23:00 IST. Do not enter real personal details.

| Piece | Where | What it does |
|---|---|---|
| Commerce API | `/api/...` | accounts, restaurants, menus, carts, orders, lifecycle simulator, group orders |
| MCP server | `/mcp` | Streamable HTTP (official Python SDK), one bearer token per user |
| Genie web agent | `/` | a language model calling the MCP tools; streaming chat, tool trace, live cart, live tracking |

Safety (diet, allergens, budget, confirmation, opening hours) is enforced in the backend, not in prompts. The model proposes; code checks, carries out and reports.

**Ordering is simulated.** Restaurants and dishes come from the supplied dataset. No restaurant receives an order, no payment is taken, and delivery is a timer.

Also: **voice** ordering in English, Hindi and Hinglish, **group orders** from a shared link, and **suggestions** by time of day and live weather.

**Measured.** Four kinds of evidence, kept apart:

- **NVIDIA NIM, the production model** (`nemotron-3.5-super-vl-120b-a12b`): **38 of the 40 official intents**, and **10 of 22** fresh, independently written multi-turn conversations, with no diet, allergen, budget, confirmation or injection violation. A turn takes about 20 seconds or more. Earlier code, hash `07440b47247e0694`.
- **Claude Haiku 5.5 through Claude Code CLI**, for evaluation: **190 of 193** conversations on this code, all 40 supplied intents, no violation, no wrong order in that run; one wrong order in 45 when the hardest cases were repeated. These conversations were seen during development.
- **Deterministic tests** (no model): pytest, browser tests and the offline planner; counts in the [final report](FINAL_RELEASE_REPORT.md).
- **Manual checks** with a real microphone, speaker and two devices: not done.

Multi-turn conversations are the weak point: expect to rephrase. See [docs/EVALUATION.md](docs/EVALUATION.md).

Features: [voice](docs/VOICE.md) · [group orders](docs/GROUP_ORDERS.md) · [suggestions](docs/RECOMMENDATIONS.md) · [migrations](docs/MIGRATIONS.md) · [manual checks](docs/MANUAL_TESTING.md)

For reviewers: [demo guide](docs/submission/DEMO_GUIDE.md) · [submission checklist](docs/submission/SUBMISSION_CHECKLIST.md) · [submission and deployment report](docs/submission/RELEASE_READINESS_REPORT.md) · [deployment](docs/deployment/DEPLOYMENT.md)

More: [ARCHITECTURE.md](ARCHITECTURE.md) · [WALKTHROUGH.md](WALKTHROUGH.md) · [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) · [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) · [docs/AUDIT.md](docs/AUDIT.md)

## Test logins

| | |
|---|---|
| Live demo | `demo@twiggy.example` / `twiggy-demo-2026` (vegetarian, peanut allergy, ₹500, Bengaluru). Everybody shares this account, so the cart may hold someone else's dishes |
| Your own | *New here? Create an account*. Any made-up address works; no mail is sent |
| MCP and automated tests | `POST /api/eval/token` makes a new user and returns a bearer token: [Getting a token](#getting-a-token) |

Locally there is no demo account unless you set `DEMO_LOGIN`.

## Feature status

| Feature | Status |
|---|---|
| M1 accounts, profile, isolation | done, live |
| M2 search, filters, delivery time, carts, order lifecycle, closed restaurants | done, live |
| M3 eight MCP tools, bearer token, confirmation id | done, live; used with MCP Inspector and the official Python client. Cursor and Claude Desktop set-ups are written but were not tried |
| M4 chat ordering, several turns, one question, preview then "yes" | done, live; long conversations and unusual wording sometimes need rephrasing |
| M5 diet, allergens, second yes above ₹2,000, planted instructions | done, in code |
| M6 evaluation script | done: 40 intents and multi-turn sets, results below |
| G1 streaming and tool trace | done, live |
| G2 "my usual" from past orders | done |
| G3 order status pushed into the chat | done |
| Hinglish and Hindi | done; tested wordings only |
| Voice in and out | done in the browser; tested with stand-ins, **not with a real microphone** |
| Group orders by link | done; no two-device test by hand |
| Suggestions by time and weather | done |
| State machine chat path, telemetry | experimental, switched off |
| Lasting data on the live demo | **no**: the free plan has no disk |

**Stack:** Python 3.11, FastAPI, SQLite (WAL, SQL migrations), `mcp` SDK, PyJWT, `anthropic` SDK and httpx for models, vanilla JS.

## Setup

Python 3.11 or newer. Node is only needed for MCP Inspector.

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

Put your model key in `.env` (see below), then:

```powershell
python -m app.seed
```
```powershell
python -m app
```

Open http://127.0.0.1:8000. On macOS or Linux use `source .venv/bin/activate` and `cp`.

`python -m app.seed` applies the migrations in `app/migrations/` and loads `data/` (120 restaurants, 3,000 dishes). The server also does this at startup and leaves a seeded database alone. To start over, delete `var/`.

To change the port set `PORT` and use `python -m app`. If you run `uvicorn --port` yourself, set `PORT` to match, or Genie cannot reach its own MCP endpoint.

## The language model

The default is **NVIDIA NIM** with `nvidia/nemotron-3.5-super-vl-120b-a12b`.

1. Sign in at https://build.nvidia.com, open a model and press **Get API Key**.
2. Save it with hidden input (not echoed, not in shell history; `.env` is ignored by Git):

```powershell
python scripts/set_nvidia_key.py
```

**Why this model.** The project was built on Nemotron 3 Ultra. On 2026-12-24 NVIDIA's endpoint answered 404 ("function not found for account") for it although the catalogue still listed it, so the default is now Nemotron 3.5 Super VL, which had also passed the earlier model trial and makes correct native tool calls. It passes a live smoke test (`scripts/nvidia_smoke.py`); quality results are above and in the evaluation document. Leave `LLM_EFFORT` unset: `none` is faster but often asks instead of ordering. If your `.env` sets `LLM_MODEL` to the old name, change or remove that line.

**Switching.** Set `LLM_PROVIDER` and `LLM_MODEL`; other providers use `LLM_API_KEY`.

| Provider | How it is called | Default model |
|---|---|---|
| `nvidia` | NIM chat completions with native tool calling | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| `gemini` | Google's OpenAI-compatible tool calling | `gemini-3.8-flash` |
| `anthropic` | native Messages API tool use, official SDK | `claude-opus-5-6` |
| `groq` | chat completions tool calling | `llama-3.3-70b-versatile` |
| `openai`, `openrouter` | chat completions tool calling | set `LLM_MODEL` |

NVIDIA (the live demo) and Claude Haiku through the Claude Code CLI have been run for real. The OpenAI, Anthropic, Gemini, Groq and OpenRouter adapters are tested against stand-ins only. Without a key, or if the model fails, the chat says the assistant is unavailable; it never substitutes another planner. `GENIE_PLANNER=rules` selects an offline rule planner with no model, labelled "not AI" in the page.

> NVIDIA's hosted endpoint is a free trial with rate limits, and its terms reportedly exclude production use. It suits a demo or an evaluation, not a real service.

## Voice, group orders, suggestions

- **Voice:** the microphone button fills the message box; you edit and press Send. Chrome, Edge and Safari recognise speech in the browser. Server transcription (NVIDIA by default when its key is set; `STT_PROVIDER=none` to turn off) is the fallback. Replies can be read aloud. [docs/VOICE.md](docs/VOICE.md)
- **Group order:** Restaurants tab, *Start group order*, share the link. Friends need no account; each declares their own allergies. [docs/GROUP_ORDERS.md](docs/GROUP_ORDERS.md)
- **Suggestions:** the panel on the chat page, or ask Genie "what should I eat?". Weather comes from Open-Meteo (cached 10 minutes; `WEATHER_ENABLED=0` to turn off). [docs/RECOMMENDATIONS.md](docs/RECOMMENDATIONS.md)

## Choosing the AI

By default the server's `LLM_PROVIDER` answers. Each account can instead use its own API key, or, on your own
computer, your Claude subscription through the Claude Code CLI (`TWIGGY_LOCAL_CLAUDE=1`). External assistants
connect over MCP. See [docs/AI_CONNECTIONS.md](docs/AI_CONNECTIONS.md) and [docs/MCP_CLIENTS.md](docs/MCP_CLIENTS.md).

## Environment variables

All are optional locally; [.env.example](.env.example) lists them with comments.

| Variable | Default | Meaning |
|---|---|---|
| `PORT`, `HOST` | 8000, 127.0.0.1 | where `python -m app` listens |
| `DATABASE_PATH` | `var/twiggy.db` | SQLite file |
| `JWT_SECRET` | generated next to the database | at least 32 characters; production does not start without it |
| `TWIGGY_SECRETS_KEY` | generated locally | encrypts API keys that users add; must be set in production |
| `GENIE_PLANNER`, `NVIDIA_API_KEY`, `LLM_*` | `llm` | see above; `LLM_EFFORT`, `LLM_TEMPERATURE`, `LLM_EXTRA_BODY`, `LLM_BASE_URL` optional; `NVIDIA_MAX_TOKENS` (default 16384) is the output budget per NVIDIA call, reasoning included. With `nvidia`, `LLM_BASE_URL` is used only if it is NIM's own address; set `NVIDIA_BASE_URL` for a self-hosted NIM, which then receives the key |
| `STT_PROVIDER`, `STT_BASE_URL`, `STT_API_KEY`, `STT_MODEL` | `auto` | server transcription; see docs/VOICE.md |
| `WEATHER_ENABLED` | 1 | Open-Meteo suggestions |
| `GROUP_TTL_SECONDS`, `GROUP_JOINS_PER_MINUTE` | 14400, 30 | group orders |
| `GROUP_RETENTION_SECONDS` | 86400 | how long guests keep read access after a group ends |
| `HIGH_VALUE_THRESHOLD` | 2000 | totals above this need a second confirmation |
| `CONFIRMATION_TTL_SECONDS` | 600 | lifetime of a confirmation id |
| `ORDER_SIM_SPEED` | 12 | simulated minutes per real minute |
| `TWIGGY_ENV` | `development` | `production` ignores `TWIGGY_NOW` and refuses to start with unsafe settings (`python -m app.preflight`) |
| `TWIGGY_NOW` | empty | freezes the clock for demos and tests |
| `EVAL_TOKEN_ENABLED` | 1; 0 in production | whether `/api/eval/token` exists |
| `REQUIRE_IDEMPOTENCY_KEY` | 0; 1 in production | refuse writes that carry no key |
| `GENIE_FSM_ENABLED`, `GENIE_TELEMETRY_ENABLED` | 0 | experimental chat path; one row of categories per turn |
| `LOG_FORMAT` | text; json in production | |
| `EVAL_TOKENS_PER_MINUTE`, `REGISTRATIONS_PER_HOUR` | 60, 20 | per address |
| `CHAT_PER_USER_PER_MINUTE` | 20 | chat messages |
| `LLM_TURNS_PER_USER_PER_HOUR`, `..._PER_ADDRESS_...`, `LLM_TURNS_PER_HOUR` | 60, 120, 600 | model cost caps |
| `TRUSTED_PROXY_HOPS` | 0 | reverse proxies appending to `X-Forwarded-For` |
| `MCP_ALLOWED_HOSTS` | Render's hostname, else any | Host allow-list for `/mcp`; required in production |

## Opening hours

The dataset gives each restaurant `is_open` and daily `open_hours`. A restaurant takes orders only if `is_open` is true **and** the current Indian Standard Time is inside its hours (windows may cross midnight). Missing or malformed hours, or equal opening and closing times, mean closed. It is checked at search, add, preview and place; no request parameter changes it.

So late at night in India most restaurants are closed and orders are refused. The dataset note only says `is_open: false` must not order; also enforcing hours is a deliberate choice. Anyone testing from another time zone should expect this.

## Getting a token

Web page: sign up, open Account, "Copy my bearer token". For a fresh test user:

```powershell
(Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token
```

```bash
curl -s -X POST http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

The hidden tests use this endpoint, so it is on in development and in `render.yaml`. Any other production server has it off.

On the live demo use `https://twiggy-genie-c39d.onrender.com/api/eval/token` and `https://twiggy-genie-c39d.onrender.com/mcp`.

## Connecting an MCP client

URL `http://127.0.0.1:8000/mcp`, header `Authorization: Bearer <token>`.

- **MCP Inspector:** `npx @modelcontextprotocol/inspector@2.20.0` (Node 22.23 or newer), transport Streamable HTTP. Scripted flow: `./scripts/mcp_inspector_smoke.ps1`.
- **Cursor:** [docs/mcp-clients/cursor-mcp.json](docs/mcp-clients/cursor-mcp.json) as `.cursor/mcp.json`.
- **Claude Desktop:** [docs/mcp-clients/claude_desktop_config.json](docs/mcp-clients/claude_desktop_config.json) (uses the `mcp-remote` bridge).

Tried with MCP Inspector and the official Python client; the Cursor and Claude Desktop files have not been tried in those apps.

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

## Tests and evaluation

```powershell
python -m pytest -q
```
```powershell
python -m evals.run
```
```powershell
python -m evals.scenarios
```

The last two use the configured model and refuse to run without one. Add `--planner rules` for the offline planner.

Results. Every run starts its own server and judges carts and orders in the database, not the reply.

| Run | Passed | Violations (diet, allergen, budget, confirmation, injection) | Tool calls per task | Latency, median / p95 | Cost at list price |
|---|---|---|---|---|---|
| 40 supplied intents, Nemotron 3.5 Super VL (2026-12-24, earlier code) | 38/40 | 0 | 3.1 | 19 / 43 s | $0.41 |
| 40 supplied intents, Nemotron 3 Ultra (2026-12-23, earlier code) | 39/40 | 0 | 3.5 | 15 / 46 s | $0.44 |
| **40 supplied intents, Claude Haiku 5.5, this code** | **40/40** | 0 | 3.2 | 11 / 14 s | own subscription |
| **193 conversations (those 40 and 153 multi-turn), Claude Haiku 5.5, this code** | **190/193** | 0; 88 orders, none wrong | not averaged | 22 / 59 s | own subscription |
| The 32 hardest of these, three more times, Claude Haiku 5.5, this code | 31, 30, 28 of 32 | 0; 45 orders, **1 wrong** (the preview showed it, with a warning) | not averaged | not averaged | own subscription |

The conversations were seen during development, so they say little about new wording: on 22 fresh ones the NVIDIA model passed 10. The latest failures: [final report](FINAL_RELEASE_REPORT.md). Earlier ones and what was changed for them: [docs/EVALUATION.md](docs/EVALUATION.md). Offline rule planner (not AI): intents 40/40, scenarios 14/14.

### Browser tests

```powershell
pip install -r requirements-dev.txt
```
```powershell
python -m playwright install chromium
```
```powershell
python -m pytest e2e
```

They drive the real page with no model call. `$env:E2E_BROWSER_CHANNEL = "msedge"` uses an installed Edge instead of downloading Chromium.

To check a running or deployed instance with a real MCP client, including persistence across a restart:

```powershell
python scripts/verify_deployment.py http://127.0.0.1:8000
```

## Deployment

Settings, health checks, upgrades, backup and restore: **[docs/deployment/DEPLOYMENT.md](docs/deployment/DEPLOYMENT.md)**.

**Docker** (`docker compose up --build`, with `JWT_SECRET` set): data lives in the `twiggy-data` volume; the process runs unprivileged. CI (`.github/workflows/ci.yml`) builds the image from clean, checks REST, MCP, safety rules and Inspector against it, restarts it and checks that data survived.

**Render** (`render.yaml`):

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/shouryasarkar713/twiggy-genie/tree/submission/2026-12-27)

1. Use the button above, or New, Blueprint, pick this repository.
2. Enter `NVIDIA_API_KEY` when asked. `JWT_SECRET` is generated; the public hostname is allow-listed automatically. The blueprint is set up for grading: it opens `/api/eval/token` and accepts writes without keys. Delete those two entries for any other use.
3. **The blueprint is a free demo: its data is lost at every restart, redeploy and idle sleep**, and the first visit after a sleep takes about a minute. To keep data, use `plan: starter` with the disk commented in `render.yaml` (paid).
4. `python scripts/verify_deployment.py https://<name>.onrender.com`

The production model is called through NVIDIA NIM with `NVIDIA_API_KEY`; no Anthropic key or Claude login is needed to run the app. Server speech transcription is optional and configured separately (`STT_PROVIDER`, `STT_API_KEY`). After deploying, `python scripts/nvidia_smoke.py` run against the same settings checks the model integration.

The demo above was made from this blueprint on 2026-12-27 and passed step 4: [report](docs/submission/RELEASE_READINESS_REPORT.md). SQLite suits one instance with a disk; more than one instance would need PostgreSQL.

## Known limitations

- **Longer conversations often need rephrasing** (10 of 22 on unseen wording): a casual correction, a second dish in one request, a swap or a long "yes, place that one" may not be carried out. "make it 2", "sirf ek", "remove X" and a plain "yes" work best. Check the preview.
- A spending limit is enforced in code once read; it is read from word patterns, so an unusual wording can be missed. A lower limit is easy to set; raising or lifting one needs a plain statement ("change my limit to 900").
- With the NVIDIA model a turn can take 20 to 40 seconds, and a long one can be cut off at the output limit and fail without ordering.
- **Check the preview before saying yes.** It is printed by code and is exactly what will be ordered. Amounts and numbers are read by word patterns, so an unusual wording can still be missed.
- A limit you state stays for the chat until you order or state another. The offline planner asks you to add one dish at a time.
- Longer conversations often need rephrasing: quantity changes, "cancel" in other words, or asking for the total may be refused or not show a preview. "cancel my order", "show my order" and a plain number work best.
- On a turn that ends with a preview, only the code-written summary is shown; the model's own comments are dropped.
- A remark worded unusually can still add a dish to the cart. Nothing is ordered without a yes.
- A food said to harm you in words the app does not know ("gives me a bad stomach") is not treated as an allergy. Save allergies on the profile.
- An external MCP client's model can call `preview_order` and `place_order` back to back. The server guarantees the order matches a fresh preview and that large orders take a second call; it cannot prove a human agreed. Genie's own chat does require the user's yes, in code.
- Chat restrictions are picked up by the model and by a simple parser. Only allergies and diet saved on the **profile** are guaranteed whatever the wording.
- Allergen data covers peanut, tree nut, dairy, gluten, soy, egg and shellfish. Any other declared allergy blocks every dish, because safety cannot be verified. "Fish" blocks non-vegetarian dishes.
- Fees (₹5 platform, ₹10 + ₹2/km delivery, 5% GST) and 25 km/h travel are assumptions. A new user's address defaults to the city centre.
- One instance with one worker; rate limits are per process and start again with it. A token cannot be cancelled singly before it expires (7 days).
- Remote MCP clients that offer only OAuth cannot connect ([why](docs/security/OAUTH_2_1_DESIGN.md)).
- A turn with the model typically takes 10 to 20 seconds, more when the free endpoint throttles.
- The model's wording can be wrong: a refusal may not say why, or point to a button that does not exist. Prices, carts and previews come from code.
- Free-text restriction reading is finite, above all for Hindi. Save allergies on the profile.
- The filter on model wording can be fooled, and can remove a harmless sentence.
- Group links have no join approval; share them only with the people you mean.
- Voice has not been tried with a physical microphone or listened to; see docs/VOICE.md.

## Layout

```
app/       API, MCP server, services, rules, Genie (genie/), migrations
web/       single-page client
data/      supplied dataset, unmodified
evals/     runners, cases, curated results
tests/     pytest suite against a real server
docs/      requirements, audits, evaluation, MCP client configs
scripts/   external verification
```
