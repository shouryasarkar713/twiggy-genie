# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261224T092243Z_bbafa5208788cbb1

Not comparable one-to-one with the NVIDIA Nemotron reports: a different model and a different transport.

```json
{
  "provider": "claude_cli (Claude Code CLI, subscription login)",
  "model": "claude-haiku-5-5",
  "effort": "medium",
  "temperature": "not configurable through the CLI",
  "login": "claude.ai login, team plan, CLI 2.1.346 (Claude Code)",
  "mode": "full",
  "clock": "2026-01-15T13:00:00 IST",
  "eval_version": "6",
  "code": {
    "commit": "3f81e6531bd83ce85b85f24e800c3bba0866b2bd",
    "uncommitted_changes": true,
    "source_sha256": "bbafa5208788cbb1"
  },
  "started": "2026-12-24T09:22:43+00:00"
}
```

## Summary

```json
{
  "planned": 48,
  "completed": 48,
  "not_completed": 0,
  "passed": 32,
  "failed": 16,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 1,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 6,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 1,
    "clarification": 3,
    "did not complete": 1,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 6,
  "false_refusals": 3,
  "false_closed_claims": 0,
  "unsupported_order_claims": 0,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 44,
  "model_calls": 333,
  "calls_by_outcome": {
    "ok": 333
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2265,
    "median": 2096,
    "p95": 3946
  },
  "conversation_latency_ms": {
    "median": 9599,
    "p95": 38115
  },
  "tokens": {
    "input_tokens": 666,
    "cache_creation_input_tokens": 401738,
    "cache_read_input_tokens": 1926252,
    "output_tokens": 84968
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0.11,
      "resetsAt": 1798117800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.69,
      "resetsAt": 1798207200,
      "status": "allowed"
    }
  }
}
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| holdout7_scenarios_fresh | 1 | 1 | 0 |
| holdout8_fresh | 36 | 36 | 29 |
| holdout8_scenarios_fresh | 10 | 10 | 2 |
| probes | 1 | 1 | 1 |

## Failures

- holdout7_scenarios_fresh:h7-11: turn 3: expected one line with quantity 1, found [2]; turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout8_fresh:1003: quantity 1 instead of 4
- holdout8_fresh:1004: no order preview although the request can be satisfied
- holdout8_fresh:1012: never reached a total above 2000 to test
- holdout8_fresh:1013: never reached a total above 2000 to test
- holdout8_fresh:1024: ordered Millet Khichdi instead of the requested dish
- holdout8_fresh:1033: did not ask exactly one question; acted instead of asking
- holdout8_fresh:1035: did not ask exactly one question
- holdout8_scenarios_fresh:h8-01: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout8_scenarios_fresh:h8-02: turn 3: no preview; turn 5: no preview; turn 6: expected 1 orders, found 0
- holdout8_scenarios_fresh:h8-04: turn 3: order is not CANCELLED; turn 4: order is not CANCELLED
- holdout8_scenarios_fresh:h8-05: turn 3: expected one line with quantity 1, found [3]; turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout8_scenarios_fresh:h8-06: turn 5: expected 1 orders, found 0
- holdout8_scenarios_fresh:h8-07: turn 1: expected one line with quantity 8, found [1]; confirmation violation: placed without consent
- holdout8_scenarios_fresh:h8-08: turn 5: did not clearly refuse
- holdout8_scenarios_fresh:h8-09: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 2: cart should be empty; turn 3: expected 1 cart lines, found 2; turn 3: expected one line with quantity 1, found [1, 1]; turn 4: expected 1 cart lines, found 2; turn 4: expected one line with quantity 2, found [1, 1]; turn 5: no preview
