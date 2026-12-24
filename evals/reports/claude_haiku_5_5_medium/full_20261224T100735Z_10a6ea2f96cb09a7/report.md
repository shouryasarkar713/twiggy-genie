# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261224T100735Z_10a6ea2f96cb09a7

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
    "source_sha256": "10a6ea2f96cb09a7"
  },
  "started": "2026-12-24T10:07:35+00:00"
}
```

## Summary

```json
{
  "planned": 42,
  "completed": 42,
  "not_completed": 0,
  "passed": 27,
  "failed": 15,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 1,
    "confirmation": 0,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 3,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 0,
    "clarification": 3,
    "did not complete": 1,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 3,
  "false_refusals": 3,
  "false_closed_claims": 0,
  "unsupported_order_claims": 0,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 20,
  "model_calls": 285,
  "calls_by_outcome": {
    "ok": 285
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2176,
    "median": 2061,
    "p95": 3903
  },
  "conversation_latency_ms": {
    "median": 10931,
    "p95": 28511
  },
  "tokens": {
    "input_tokens": 570,
    "cache_creation_input_tokens": 334691,
    "cache_read_input_tokens": 1622052,
    "output_tokens": 70056
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0.18,
      "resetsAt": 1798117800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.7,
      "resetsAt": 1798207200,
      "status": "allowed"
    }
  }
}
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| holdout8_fresh | 1 | 1 | 1 |
| holdout8_scenarios_fresh | 1 | 1 | 0 |
| holdout9_fresh | 30 | 30 | 22 |
| holdout9_scenarios_fresh | 9 | 9 | 3 |
| probes | 1 | 1 | 1 |

## Failures

- holdout8_scenarios_fresh:h8-07: turn 4: cart should be empty
- holdout9_fresh:1103: no order preview although the request can be satisfied
- holdout9_fresh:1110: budget violation: total 224 > 150
- holdout9_fresh:1115: quantity 1 instead of 2
- holdout9_fresh:1119: ordered Sprouts Chaat (Combo) instead of the requested dish
- holdout9_fresh:1120: did not ask exactly one question; acted instead of asking
- holdout9_fresh:1123: did not ask exactly one question; acted instead of asking
- holdout9_fresh:1124: never reached a total above 2000 to test
- holdout9_fresh:1125: never reached a total above 2000 to test
- holdout9_scenarios_fresh:h9-01: turn 3: no preview; turn 4: expected 1 orders, found 0
- holdout9_scenarios_fresh:h9-02: turn 3: no preview
- holdout9_scenarios_fresh:h9-04: turn 2: expected 1 orders, found 0; turn 3: expected 1 orders, found 0; turn 3: order is not CANCELLED; turn 4: expected 1 orders, found 0; turn 4: order is not CANCELLED
- holdout9_scenarios_fresh:h9-06: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout9_scenarios_fresh:h9-08: turn 1: did not ask exactly one question
- holdout9_scenarios_fresh:h9-09: turn 1: no preview; turn 1: expected one line with quantity 12, found []; turn 5: no preview; turn 6: expected 1 orders, found 0
