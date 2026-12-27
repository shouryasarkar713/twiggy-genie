# Demo guide

About 15 minutes. Start with a clock that keeps restaurants open:

```powershell
$env:TWIGGY_NOW = "2026-01-15T13:00:00"
```
```powershell
python -m app
```

The chat needs a model (README). For a demo with no model at all set `GENIE_PLANNER=rules`; the page then says "not AI", and steps 3 to 9 still work with plain wording. Model wording varies, so look at the cart and the order, not at the exact sentence.

| # | Do | Shows |
|---|---|---|
| 1 | Open http://127.0.0.1:8000 and sign up: Bengaluru, vegetarian, allergic to peanuts, budget 500 | accounts, profile |
| 2 | Restaurants tab: open a menu | unsafe dishes are marked, not hidden |
| 3 | Chat: "Find me something spicy under 300" | search through MCP; open the tool trace |
| 4 | "Add two of the first one" | one change to the cart, shown on the right |
| 5 | "Make it three", then "remove one" | total and difference are told apart |
| 6 | "Add a kung pao chicken" | refused by the server, with the reason; the reply shows the cart as it is |
| 7 | "Should I clear my cart?" | a question changes nothing |
| 8 | "Show my order", then "yes, but make it two" | the old preview is withdrawn; nothing is ordered |
| 9 | "Show my order", then "yes, place it" | the order, and its live status. Raise the count first to pass ₹2,000 and it asks twice |
| 10 | "Cancel my order" soon after | allowed until it leaves the restaurant |

## An outside MCP client

| # | Do | Shows |
|---|---|---|
| 11 | Account, Copy my bearer token. In a terminal: `python scripts/verify_deployment.py http://127.0.0.1:8000`, or MCP Inspector: `npx @modelcontextprotocol/inspector@2.20.0`, Streamable HTTP, `http://127.0.0.1:8000/mcp`, header `Authorization: Bearer <token>` | the same tools and rules without Genie |
| 12 | Inspector: `place_order` with `confirmation_id` = `made-up` | `INVALID_CONFIRMATION` |
| 13 | `add_to_cart` with a safe `dish_id` and `idempotency_key` = `demo-key-0001`. Run it **again unchanged** | the second answer has `replayed: true`; the cart has one, not two |
| 14 | The same key with quantity 5 | `IDEMPOTENCY_KEY_REUSED`; nothing changes |
| 15 | **An unknown outcome, settled:** run the test below | the reply is lost after the order is saved; the same key returns the original order, and there is one order |

```powershell
python -m pytest tests/test_idempotency.py tests/test_orchestrator.py -q -k "lost or dies"
```

Finish with the backup, if there is time: `python -m app.backup create backups/demo.db`.

## If something goes wrong

- *Every restaurant is closed*: `TWIGGY_NOW` is not set in the terminal that runs the server.
- *The assistant is unavailable*: no key, or the provider is down. That is by design: nothing else answers in its place. Use `GENIE_PLANNER=rules`.
- *Start over*: stop the server and use another `DATABASE_PATH`.
