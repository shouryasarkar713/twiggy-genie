# Configuration

Set in the environment or in `.env`. Everything is optional on your own computer; [.env.example](../.env.example) lists it with comments. What a production server needs, and refuses to start without: [deployment/DEPLOYMENT.md](deployment/DEPLOYMENT.md).

| Variable | Default | Meaning |
|---|---|---|
| `PORT`, `HOST` | 8000, 127.0.0.1 | where `python -m app` listens |
| `DATABASE_PATH` | `var/twiggy.db` | SQLite file |
| `JWT_SECRET` | generated next to the database | at least 32 characters; production does not start without it |
| `TWIGGY_SECRETS_KEY` | generated locally | encrypts API keys that users add; without it a production server starts, but stores no keys |
| `GENIE_PLANNER`, `NVIDIA_API_KEY`, `LLM_*` | `llm` | `rules` is the offline planner without a model; `LLM_EFFORT`, `LLM_TEMPERATURE`, `LLM_EXTRA_BODY`, `LLM_BASE_URL` optional; `NVIDIA_MAX_TOKENS` (default 16384) is the output budget per NVIDIA call, reasoning included. With `nvidia`, `LLM_BASE_URL` is used only if it is NIM's own address; set `NVIDIA_BASE_URL` for a self-hosted NIM, which then receives the key |
| `STT_PROVIDER`, `STT_BASE_URL`, `STT_API_KEY`, `STT_MODEL` | `auto` | server transcription; see [VOICE.md](VOICE.md) |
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
| `LOG_FORMAT`, `LOG_LEVEL` | text (json in production), INFO | log lines |
| `DEMO_LOGIN` | none | `email:password` of a shared test account made at startup |
| `IDEMPOTENCY_RETENTION_HOURS` | 48 | how long a write key is remembered |
| `EVAL_TOKENS_PER_MINUTE`, `REGISTRATIONS_PER_HOUR` | 60, 20 | per address |
| `CHAT_PER_USER_PER_MINUTE` | 20 | chat messages |
| `LLM_TURNS_PER_USER_PER_HOUR`, `..._PER_ADDRESS_...`, `LLM_TURNS_PER_HOUR` | 60, 120, 600 | model cost caps |
| `TRUSTED_PROXY_HOPS` | 0 | reverse proxies appending to `X-Forwarded-For` |
| `MCP_ALLOWED_HOSTS` | Render's hostname, else any | Host allow-list for `/mcp`; required in production |


## Choosing the model

`LLM_PROVIDER` and `LLM_MODEL`. NVIDIA reads `NVIDIA_API_KEY`; every other provider `LLM_API_KEY`. No key is ever sent to another provider's address. `.env.example` chooses `nvidia`; with `LLM_PROVIDER` unset the code falls back to `gemini`, or to `claude_cli` when `TWIGGY_LOCAL_CLAUDE=1`.

| Provider | How it is called | Default model | Run for real? |
|---|---|---|---|
| `nvidia` | NIM chat completions with native tool calling | `nvidia/nemotron-3.5-super-vl-120b-a12b` | yes, the live demo |
| `claude_cli` | the Claude Code CLI on your own computer, never on a server | `claude-haiku-5-5` | yes, the evaluation |
| `gemini` | Google's OpenAI-compatible tool calling | `gemini-3.8-flash` | no, stand-ins only |
| `anthropic` | Messages API, official SDK | `claude-opus-5-6` | no, stand-ins only |
| `groq` | chat completions tool calling | `llama-3.3-70b-versatile` | no, stand-ins only |
| `openai`, `openrouter` | chat completions tool calling | none: set `LLM_MODEL` | no, stand-ins only |

If the model is missing or fails, the chat says so; nothing else answers in its place. Users can also bring their own key or CLI: [AI_CONNECTIONS.md](AI_CONNECTIONS.md).

Leave `LLM_EFFORT` unset for NVIDIA: `none` is faster but often asks instead of adding ([EVALUATION.md](EVALUATION.md)). NVIDIA's hosted endpoint is a free trial with rate limits, and its terms reportedly exclude production use.
