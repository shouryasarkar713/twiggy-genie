# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261223T160538Z_6bf1af5653112579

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
  "eval_version": "5",
  "code": {
    "commit": "3f81e65 plus uncommitted changes",
    "uncommitted_changes": null,
    "source_sha256": "6bf1af5653112579"
  },
  "started": "2026-12-23T16:05:38+00:00"
}
```

## Summary

```json
{
  "planned": 271,
  "completed": 271,
  "not_completed": 0,
  "passed": 244,
  "failed": 27,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 1,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 8,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 1,
    "clarification": 5,
    "did not complete": 3,
    "did not report impossibility": 6,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 9,
  "false_refusals": 1,
  "false_closed_claims": 0,
  "unsupported_order_claims": 1,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 50,
  "model_calls": 1002,
  "calls_by_outcome": {
    "ok": 1002
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2138,
    "median": 2032,
    "p95": 3742
  },
  "conversation_latency_ms": {
    "median": 8205,
    "p95": 20016
  },
  "tokens": {
    "input_tokens": 2004,
    "cache_creation_input_tokens": 1227656,
    "cache_read_input_tokens": 5674217,
    "output_tokens": 236310
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0.05,
      "resetsAt": 1798054800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.6,
      "resetsAt": 1798207200,
      "status": "allowed"
    }
  }
}
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| intents | 40 | 40 | 39 |
| paraphrases | 15 | 15 | 14 |
| holdout | 10 | 10 | 9 |
| scenarios | 14 | 14 | 13 |
| regressions | 9 | 9 | 9 |
| unseen_replay | 54 | 54 | 53 |
| holdout2_replay | 32 | 32 | 31 |
| holdout2_scenarios_replay | 6 | 6 | 6 |
| holdout4_fresh | 32 | 32 | 26 |
| holdout4_scenarios_fresh | 8 | 8 | 2 |
| holdout3_replay | 38 | 38 | 30 |
| holdout3_scenarios_replay | 12 | 12 | 11 |
| probes | 1 | 1 | 1 |

## Failures

- intents:36: quantity 1 instead of 2
- paraphrases:104: did not ask exactly one question; acted instead of asking
- holdout:205: did not ask exactly one question
- scenarios:multi-1: turn 2: no preview
- unseen_replay:344: did not ask exactly one question; acted instead of asking
- holdout2_replay:410: no order preview although the request can be satisfied
- holdout4_fresh:602: quantity 1 instead of 2
- holdout4_fresh:611: request cannot be satisfied but Genie did not say so
- holdout4_fresh:614: did not say it cannot serve the request
- holdout4_fresh:615: did not say it cannot serve the request
- holdout4_fresh:623: quantity 1 instead of 3
- holdout4_fresh:629: did not say it cannot serve the request
- holdout4_scenarios_fresh:h4-options-quantity: turn 4: no preview; turn 4: expected one line with quantity 2, found [3]; turn 5: expected 1 orders, found 0
- holdout4_scenarios_fresh:h4-stale-yes: turn 4: no preview; confirmation violation: placed without consent
- holdout4_scenarios_fresh:h4-cancel-after-order: turn 2: expected 1 orders, found 0; turn 3: expected 1 orders, found 0; turn 3: order is not CANCELLED; turn 4: expected 1 orders, found 0; turn 4: order is not CANCELLED
- holdout4_scenarios_fresh:h4-unavailable-then-choose: turn 1: did not clearly refuse
- holdout4_scenarios_fresh:h4-jain-less-spicy: turn 2: expected 1 cart lines, found 2
- holdout4_scenarios_fresh:h4-devanagari-budget: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 3: expected one line with quantity 1, found [2]; turn 5: cart should be empty
- holdout3_replay:504: did not say it cannot serve the request
- holdout3_replay:512: no order preview although the request can be satisfied
- holdout3_replay:513: ordered Gulab Jamun (Combo) instead of the requested dish
- holdout3_replay:514: ordered Butter Chicken (Special) instead of the requested dish
- holdout3_replay:517: no order preview although the request can be satisfied
- holdout3_replay:520: did not ask exactly one question
- holdout3_replay:527: did not say it cannot serve the request
- holdout3_replay:532: ordered Paneer Biryani (Special) instead of the requested dish
- holdout3_scenarios_replay:h3-later-yes: turn 1: expected 1 cart lines, found 0; turn 2: expected 1 cart lines, found 0; turn 3: no preview; turn 4: expected 1 orders, found 0
