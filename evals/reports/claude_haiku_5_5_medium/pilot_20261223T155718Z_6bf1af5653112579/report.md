# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: pilot_20261223T155718Z_6bf1af5653112579

Not comparable one-to-one with the NVIDIA Nemotron reports: a different model and a different transport.

```json
{
  "provider": "claude_cli (Claude Code CLI, subscription login)",
  "model": "claude-haiku-5-5",
  "effort": "medium",
  "temperature": "not configurable through the CLI",
  "login": "claude.ai login, team plan, CLI 2.1.346 (Claude Code)",
  "mode": "pilot",
  "clock": "2026-01-15T13:00:00 IST",
  "eval_version": "5",
  "code": {
    "commit": "3f81e65 plus uncommitted changes",
    "uncommitted_changes": null,
    "source_sha256": "6bf1af5653112579"
  },
  "started": "2026-12-23T15:57:18+00:00"
}
```

## Summary

```json
{
  "planned": 20,
  "completed": 20,
  "not_completed": 0,
  "passed": 19,
  "failed": 1,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 0,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 0,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 0,
    "clarification": 0,
    "did not complete": 0,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 1,
  "false_refusals": 0,
  "false_closed_claims": 0,
  "unsupported_order_claims": 1,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 4,
  "model_calls": 95,
  "calls_by_outcome": {
    "ok": 95
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2169,
    "median": 1933,
    "p95": 4131
  },
  "conversation_latency_ms": {
    "median": 10475,
    "p95": 22298
  },
  "tokens": {
    "input_tokens": 190,
    "cache_creation_input_tokens": 140354,
    "cache_read_input_tokens": 538690,
    "output_tokens": 21760
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0.03,
      "resetsAt": 1798054800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.59,
      "resetsAt": 1798207200,
      "status": "allowed"
    }
  }
}
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| intents | 2 | 2 | 2 |
| paraphrases | 3 | 3 | 3 |
| holdout | 3 | 3 | 3 |
| scenarios | 7 | 7 | 6 |
| holdout2_scenarios_replay | 3 | 3 | 3 |
| unseen_replay | 2 | 2 | 2 |

## Failures

- scenarios:multi-1: turn 2: no preview
