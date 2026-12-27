# Deploying Twiggy

One Docker image, one process, one SQLite file on a persistent disk. Any host that offers those works. Orders are simulated: no restaurant is contacted and no payment is taken.

The image runs on Render as the free demo in the README; what was checked there, and at which commit: [../submission/DEPLOYMENT_VERIFICATION.md](../submission/DEPLOYMENT_VERIFICATION.md). **Not verified: a persistent disk on Render**, because the demo has none. Backup, restore and restart were checked with real `python -m app` processes in `tests/test_deployment_ready.py`; CI restarts the container and checks its volume.

## What it needs

| | |
|---|---|
| Runtime | the `Dockerfile`, or Python 3.11 with `requirements.txt` |
| Processes | exactly **one instance with one worker**. Chat locks and rate limits live in the process. A second server on the same database refuses to start, and so does `WEB_CONCURRENCY` other than 1 |
| Disk | a persistent volume at `/srv/var` (or the folder of `DATABASE_PATH`), local to the machine. SQLite's locking is not safe on most network file systems |
| Network | HTTPS ended by a proxy in front; the app speaks plain HTTP on `PORT` |
| Outgoing | the chosen model provider; Open-Meteo unless `WEATHER_ENABLED=0` |

## Settings

A server is a production server when `TWIGGY_ENV=production` (the image sets it) or on Render. It then checks its settings before it starts. Check them yourself with:

```
python -m app.preflight
```

| Required | |
|---|---|
| `JWT_SECRET` | 32 or more random characters. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `MCP_ALLOWED_HOSTS` | the public host name, e.g. `twiggy.example.com`. Set by itself on Render |

| Usually wanted | |
|---|---|
| `LLM_PROVIDER`, `LLM_MODEL`, `NVIDIA_API_KEY` or `LLM_API_KEY` | the chat's model. Without one, only users who add their own key can chat |
| `TWIGGY_SECRETS_KEY` | 32 random bytes in base64; needed before users can store their own keys. `python -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())"` |
| `TRUSTED_PROXY_HOPS` | number of proxies in front (1 on Render). With the wrong number, rate limits count the proxy or can be dodged |

| Safe by default in production | Turn on only knowingly |
|---|---|
| `EVAL_TOKEN_ENABLED` off | 1 lets anyone make an account and a token without signing up. **The assignment's hidden tests need it** |
| `REQUIRE_IDEMPOTENCY_KEY` on | 0 accepts writes without a key; a retry after a lost reply can then act twice. **The hidden tests send no keys**, so a graded server needs 0 |
| API pages `/docs`, `/openapi.json` off | |
| `GENIE_FSM_ENABLED`, `GENIE_TELEMETRY_ENABLED` off | the first is experimental; the second stores one row of categories per chat turn, never text |

`render.yaml` describes a **free demo without a disk**: its database is lost at every restart, redeploy and idle sleep. For anything else use a paid plan and its `disk` section. It is also set up for **grading**: it turns the evaluation token on and the key requirement off. Delete those two entries for any other public server.

## Starting

```
docker compose up --build
```

`JWT_SECRET` must be in your shell or `.env`. At startup the server checks its settings, takes the database lock, applies waiting migrations (each in one transaction), loads the catalogue if it is missing, and only then answers.

| Address | Answers |
|---|---|
| `/health` | the process is alive. Use for restarts |
| `/ready` | the database can be read, is on this version's schema and has its catalogue; 503 otherwise. Use for traffic |

Then check it from outside. This creates throwaway accounts and one order, which it cancels; a restaurant must be open (10:00-23:00 IST):

```
python scripts/verify_deployment.py https://twiggy.example.com
```

## Stopping and upgrading

SIGTERM lets open chats finish for up to 25 seconds; give the container 30. An order is one transaction, so a kill at any moment leaves it either placed or not placed, and a client that repeats the call with the same key learns which.

To upgrade: back up, stop the old version, start the new one. Never run both at once. Migrations only go forward. To go back, restore the backup with the old code; the old code does not know tables the new one added.

## Backup and restore

```
python -m app.backup create  /srv/var/backups/2026-01-31.db
python -m app.backup check   /srv/var/backups/2026-01-31.db
python -m app.backup restore /srv/var/backups/2026-01-31.db
```

- `create` is safe while the server runs. It writes one file and its checksum, and never overwrites. **Copy both off the machine**, and run it on a schedule: nothing in the app does.
- `restore` needs the server stopped and no database at `DATABASE_PATH`. It refuses to overwrite one: move the old file away first, with its `-wal` and `-shm` files.
- Keep `JWT_SECRET` and `TWIGGY_SECRETS_KEY` somewhere else. Without the first everybody signs in again; without the second stored API keys are lost.
- A backup holds addresses, allergies and orders. Guard it like the database.

Tested: `test_backup_and_restore_into_a_fresh_place` makes a user, carts, orders, confirmations and a conversation over the network, copies the running server's database, kills it, restores into an empty folder, compares every row of every table, and serves the same user from there.

## Secrets and logs

Logs are one JSON object per line in production (`LOG_FORMAT=text` for people). Bearer tokens, API keys, confirmation ids and e-mail addresses are removed by pattern; chat text is not logged. A pattern can miss a new kind of secret, so treat logs as private.

| Change this | Effect |
|---|---|
| `JWT_SECRET` | everybody signs in again; MCP clients need a new token. This is the way to cancel all tokens at once |
| `TWIGGY_SECRETS_KEY` | users must enter their API keys again |
| `TELEMETRY_HMAC_SECRET` | new rows no longer match older rows of the same account |

A single token cannot be cancelled before it expires (`JWT_TTL_SECONDS`, 7 days).

**Telemetry** needs `TELEMETRY_HMAC_SECRET` (16+ characters), or `TELEMETRY_HMAC_SECRET_FILE` naming a file outside the database folder, to tell accounts apart. With neither, rows name nobody. The account reference is a pseudonym, not anonymous: whoever holds the key can recompute it. Rows are deleted after `GENIE_TELEMETRY_RETENTION_DAYS` (30).

## When something is wrong

| Sign | Look at |
|---|---|
| Exits at once with code 78 | the list it prints; `python -m app.preflight` |
| "Another Twiggy server is using this database" | an old container still running. The lock goes when that process ends; there is no file to delete |
| `/ready` is 503, `/health` is 200 | the log line "readiness check failed"; disk full, permissions, or `waiting` migrations |
| `/mcp` answers 421 | the Host header is not in `MCP_ALLOWED_HOSTS` |
| `/mcp` answers 401 | expired token, or `JWT_SECRET` changed |
| `IDEMPOTENCY_KEY_REQUIRED` | the client sends no key: see below |
| The chat says the assistant is unavailable | provider key, quota or model name; ordering through the pages and MCP goes on |
| A user cannot tell whether an order went through | the Orders page or `get_order_history`; then repeat the call with the **same** key |

## Limits of this setup

- No failover: when the machine is down, Twiggy is down, and what was written since the last backup is only on its disk.
- Rate limits start again with the process.
- Remote MCP clients that insist on OAuth cannot connect (docs/security/OAUTH_2_1_DESIGN.md).
