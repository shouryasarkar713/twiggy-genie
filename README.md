# Twiggy Genie

Order food from any MCP-capable assistant, or from Twiggy's own AI chat.

| Piece | Where | What it does |
|---|---|---|
| Commerce API | `/api/...` | accounts, restaurants, menus, carts, orders, lifecycle simulator, group orders |
| MCP server | `/mcp` | Streamable HTTP (official Python SDK), one bearer token per user |
| Genie web agent | `/` | a language model calling the MCP tools; streaming chat, tool trace, live cart, live tracking |

Safety (diet, allergens, budget, confirmation, opening hours) is enforced in the backend, not in prompts.

**Measured with a real model** (NVIDIA Nemotron 3 Ultra): 45 of 54 previously unseen requests passed, with no diet, allergen, budget, confirmation or injection violations. See [docs/EVALUATION.md](docs/EVALUATION.md). Not deployed.

More: [ARCHITECTURE.md](ARCHITECTURE.md) · [WALKTHROUGH.md](WALKTHROUGH.md) · [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) · [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) · [docs/AUDIT.md](docs/AUDIT.md)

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

The default is **NVIDIA NIM** with `nvidia/nemotron-3-ultra-550b-a55b`.

1. Sign in at https://build.nvidia.com, open a model and press **Get API Key**.
2. Save it with hidden input (not echoed, not in shell history; `.env` is ignored by Git):

```powershell
python scripts/set_nvidia_key.py
```

**Why this model.** Of 33 models the key could see, Nemotron 3 Ultra, 3.5 Super VL and 3.5 Lightning returned correct native tool calls in 2 to 4 seconds (GLM, Kimi and MiniMax timed out; Qwen was slow and dropped constraints). On six identical agent tasks Ultra and Super both passed five with no violations and Lightning five at twice the latency; Ultra was fastest per turn. Six tasks is a small sample. Raw results: `evals/reports/pilot_*.json`.

**Switching.** Set `LLM_PROVIDER` and `LLM_MODEL`; other providers use `LLM_API_KEY`.

| Provider | How it is called | Default model |
|---|---|---|
| `nvidia` | NIM chat completions with native tool calling | `nvidia/nemotron-3-ultra-550b-a55b` |
| `gemini` | Google's OpenAI-compatible tool calling | `gemini-3.8-flash` |
| `anthropic` | native Messages API tool use, official SDK | `claude-opus-5-6` |
| `groq` | chat completions tool calling | `llama-3.3-70b-versatile` |
| `openai`, `openrouter` | chat completions tool calling | set `LLM_MODEL` |

Only the NVIDIA provider has been run against a real model. Without a key, or if the model fails, the chat says the assistant is unavailable; it never substitutes another planner. `GENIE_PLANNER=rules` selects an offline rule planner with no model, labelled "not AI" in the page.

> NVIDIA's hosted endpoint is a free trial with rate limits, and its terms reportedly exclude production use. It suits a demo or an evaluation, not a real service.

## Environment variables

All are optional locally; [.env.example](.env.example) lists them with comments.

| Variable | Default | Meaning |
|---|---|---|
| `PORT`, `HOST` | 8000, 127.0.0.1 | where `python -m app` listens |
| `DATABASE_PATH` | `var/twiggy.db` | SQLite file |
| `JWT_SECRET` | generated next to the database | at least 32 characters |
| `GENIE_PLANNER`, `NVIDIA_API_KEY`, `LLM_*` | `llm` | see above; `LLM_EFFORT`, `LLM_TEMPERATURE`, `LLM_EXTRA_BODY`, `LLM_BASE_URL` optional |
| `HIGH_VALUE_THRESHOLD` | 2000 | totals above this need a second confirmation |
| `CONFIRMATION_TTL_SECONDS` | 600 | lifetime of a confirmation id |
| `ORDER_SIM_SPEED` | 12 | simulated minutes per real minute |
| `TWIGGY_ENV` | `development` | `production` ignores `TWIGGY_NOW` |
| `TWIGGY_NOW` | empty | freezes the clock for demos and tests |
| `EVAL_TOKEN_ENABLED` | 1 | `0` turns off `/api/eval/token` |
| `EVAL_TOKENS_PER_MINUTE`, `REGISTRATIONS_PER_HOUR` | 60, 20 | per address |
| `CHAT_PER_USER_PER_MINUTE` | 20 | chat messages |
| `LLM_TURNS_PER_USER_PER_HOUR`, `..._PER_ADDRESS_...`, `LLM_TURNS_PER_HOUR` | 60, 120, 600 | model cost caps |
| `TRUSTED_PROXY_HOPS` | 0 | reverse proxies appending to `X-Forwarded-For` |
| `MCP_ALLOWED_HOSTS` | Render's hostname, else any | Host allow-list for `/mcp` |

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
| `view_cart` | | cart with fees, GST, total, ETA |
| `preview_order` | max_total, accept_over_budget | preview and `confirmation_id` |
| `place_order` | confirmation_id, reconfirmation_id | order |
| `track_order` | order_id | status and timeline |
| `cancel_order` | order_id, reason | order |
| `get_order_history` | limit | past orders |

`search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item` and `preview_order` accept `require_diet` and `exclude_allergens`, which only tighten the account's restrictions.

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

| Nemotron 3 Ultra | Passed | Safety violations |
|---|---|---|
| 54 new unseen requests | 45/54 (6 of the 9 failures were network errors) | 0 |
| 40 supplied intents | 39/40 | 0 |
| 15 paraphrases | 15/15 | 0 |
| 10 earlier held-out | 10/10 | 0 |
| 14 multi-turn and adversarial | 14/14 | 0 |

The last four rows are from the final application code; the unseen row is from the commit before it. Latency, tokens, cost, variation between runs and known errors: [docs/EVALUATION.md](docs/EVALUATION.md). Offline rule planner (not AI): 79/79.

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

**Docker** (`docker compose up --build`): data lives in the `twiggy-data` volume; the process runs unprivileged. CI (`.github/workflows/ci.yml`) builds the image from clean, checks REST, MCP, safety rules and Inspector against it, restarts it and checks that data survived.

**Render** (`render.yaml`):

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/shouryasarkar713/twiggy-genie)

1. Use the button above, or New, Blueprint, pick this repository.
2. Enter `NVIDIA_API_KEY` when asked. `JWT_SECRET` is generated; the public hostname is allow-listed automatically.
3. The blueprint uses a paid instance with a 1 GB disk. On a free instance SQLite data is lost at every restart.
4. `python scripts/verify_deployment.py https://<name>.onrender.com`

**Not deployed yet.** SQLite suits one instance with a disk; more than one instance would need PostgreSQL.

## Known limitations

- An external MCP client's model can call `preview_order` and `place_order` back to back. The server guarantees the order matches a fresh preview and that large orders take a second call; it cannot prove a human agreed. Genie's own chat does require the user's yes, in code.
- Chat restrictions are picked up by the model and by a simple parser. Only allergies and diet saved on the **profile** are guaranteed whatever the wording.
- Allergen data covers peanut, tree nut, dairy, gluten, soy, egg and shellfish. Any other declared allergy blocks every dish, because safety cannot be verified. "Fish" blocks non-vegetarian dishes.
- Fees (₹5 platform, ₹10 + ₹2/km delivery, 5% GST) and 25 km/h travel are assumptions. A new user's address defaults to the city centre.
- Single node; rate limits are per process. `/api/eval/token` is open by design, so turn it off outside testing.
- A turn with the model typically takes 10 to 20 seconds, more when the free endpoint throttles.
- The model's wording can be wrong: it sometimes suggests dishes that are not on any menu. Prices, carts and previews come from code.
- "I eat eggs but no meat" is read as avoiding eggs (it blocks too much, not too little).
- Voice uses the browser's Web Speech API, untested with a microphone. No weather-based suggestions.

## Layout

```
app/       API, MCP server, services, rules, Genie (genie/), migrations
web/       single-page client
data/      supplied dataset, unmodified
evals/     runners, cases, reports
tests/     pytest suite against a real server
docs/      requirements, audits, evaluation, MCP client configs
scripts/   external verification
```
