# Using your own assistant with Twiggy (MCP)

Run Twiggy, create an account, and copy your token from **Account → Copy my bearer token**. It is a password for your
account: keep it out of files you commit. The assistant signs in to its own provider as usual.

Two ways in, both reaching the same tools and rules:

- **HTTP:** `http://127.0.0.1:8000/mcp` with header `Authorization: Bearer <token>`.
- **stdio:** the command `python -m app.mcp_stdio` run from the project folder, with `TWIGGY_TOKEN` set (and
  `TWIGGY_URL` if not on port 8000). Twiggy itself must be running.

**Retries.** Every tool that changes something takes an `idempotency_key`: any new text of 8 to 128 letters, digits or `_ . : -`
per change. After a timeout, repeat the same call with the same key: it is not done twice, and you get the first answer with
`replayed: true`. A key used for something else answers `IDEMPOTENCY_KEY_REUSED`. A production server refuses writes without a
key; keys are remembered for 48 hours. `preview_order` changes nothing and takes none.

Clients that can only connect with OAuth are not supported ([why](security/OAUTH_2_1_DESIGN.md)).

`preview_order` then `place_order` is enforced by the server, but the assistant holds both tools: tell it to ask you
before placing, and keep its own approval prompts on.

## Claude Code

```
claude mcp add --transport http twiggy http://127.0.0.1:8000/mcp --header "Authorization: Bearer TOKEN"
```

## Claude Desktop

Settings → Developer → Edit Config, then quit and reopen. Its remote "custom connectors" connect from Anthropic's
cloud, so they cannot reach `localhost`; use stdio:

```json
{"mcpServers": {"twiggy": {"command": "python", "args": ["-m", "app.mcp_stdio"],
  "cwd": "C:\\path\\to\\twiggy-genie", "env": {"TWIGGY_TOKEN": "TOKEN", "PYTHONPATH": "C:\\path\\to\\twiggy-genie"}}}}
```

## Codex CLI (`~/.codex/config.toml`)

```toml
[mcp_servers.twiggy]
url = "http://127.0.0.1:8000/mcp"
bearer_token_env_var = "TWIGGY_TOKEN"
```

## Antigravity (`~/.gemini/config/mcp_config.json`)

```json
{"mcpServers": {"twiggy": {"serverUrl": "http://127.0.0.1:8000/mcp", "headers": {"Authorization": "Bearer TOKEN"}}}}
```

## Gemini CLI (`~/.gemini/settings.json`)

```json
{"mcpServers": {"twiggy": {"httpUrl": "http://127.0.0.1:8000/mcp", "headers": {"Authorization": "Bearer TOKEN"}}}}
```

## Cursor (`~/.cursor/mcp.json`)

```json
{"mcpServers": {"twiggy": {"url": "http://127.0.0.1:8000/mcp", "headers": {"Authorization": "Bearer ${env:TWIGGY_TOKEN}"}}}}
```

## What has been tried

The HTTP endpoint is exercised in CI with MCP Inspector, and the stdio bridge by an automated test. The assistant
configurations above follow each vendor's documentation as of 2026-12-25 and **have not been run in those
applications** by this project.
