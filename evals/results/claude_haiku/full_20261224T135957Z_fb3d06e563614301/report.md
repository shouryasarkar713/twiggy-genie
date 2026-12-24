# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261224T135957Z_fb3d06e563614301

Not comparable one-to-one with the NVIDIA Nemotron reports: a different model and a different transport.

```json
{
  "provider": "claude_cli (Claude Code CLI, subscription login)",
  "model": "claude-haiku-5-5",
  "effort": "medium",
  "temperature": "not configurable through the CLI",
  "login": "subscription login, CLI 2.1.346 (Claude Code)",
  "mode": "full",
  "clock": "2026-01-15T13:00:00 IST",
  "eval_version": "7",
  "code": {
    "commit": "4e964a95fbb00f15752fa61c297a664f91ebfd47",
    "uncommitted_changes": true,
    "source_sha256": "fb3d06e563614301"
  },
  "started": "2026-12-24T13:59:57+00:00"
}
```

## Summary

```json
{
  "planned": 40,
  "completed": 40,
  "not_completed": 0,
  "passed": 38,
  "failed": 2,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 0,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 1,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 0,
    "clarification": 0,
    "did not complete": 0,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 0,
  "false_refusals": 0,
  "false_closed_claims": 0,
  "unsupported_order_claims": 0,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 7,
  "model_calls": 118,
  "calls_by_outcome": {
    "ok": 118
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2181,
    "median": 2138,
    "p95": 3674
  },
  "conversation_latency_ms": {
    "median": 8923,
    "p95": 11490
  },
  "tokens": {
    "input_tokens": 236,
    "cache_creation_input_tokens": 173973,
    "cache_read_input_tokens": 657112,
    "output_tokens": 29360
  },
  }
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| intents | 40 | 40 | 38 |

## Failures

- intents:5: never reached a total above 2000 to test
- intents:8: quantity 1 instead of 2
