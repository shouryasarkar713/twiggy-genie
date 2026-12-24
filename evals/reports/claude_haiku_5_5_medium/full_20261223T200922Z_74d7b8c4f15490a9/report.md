# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261223T200922Z_74d7b8c4f15490a9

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
    "commit": "3f81e65 plus uncommitted changes",
    "uncommitted_changes": null,
    "source_sha256": "74d7b8c4f15490a9"
  },
  "started": "2026-12-23T20:09:22+00:00"
}
```

## Summary

```json
{
  "planned": 379,
  "completed": 379,
  "not_completed": 0,
  "passed": 343,
  "failed": 36,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 1,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 7,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 1,
    "clarification": 10,
    "did not complete": 3,
    "did not report impossibility": 1,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 12,
  "false_refusals": 2,
  "false_closed_claims": 0,
  "unsupported_order_claims": 2,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 90,
  "model_calls": 1497,
  "calls_by_outcome": {
    "ok": 1493,
    "stopped_early": 1,
    "timeout": 3
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2143,
    "median": 1948,
    "p95": 3651
  },
  "conversation_latency_ms": {
    "median": 8445,
    "p95": 22547
  },
  "tokens": {
    "input_tokens": 2988,
    "cache_creation_input_tokens": 1841532,
    "cache_read_input_tokens": 8343906,
    "output_tokens": 344310
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0.05,
      "resetsAt": 1798099800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.63,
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
| unseen_replay | 54 | 54 | 51 |
| cart_regressions | 10 | 10 | 10 |
| holdout2_replay | 32 | 32 | 32 |
| holdout2_scenarios_replay | 6 | 6 | 6 |
| holdout4_replay | 32 | 32 | 31 |
| holdout4_scenarios_replay | 8 | 8 | 7 |
| holdout5_replay | 36 | 36 | 33 |
| holdout5_scenarios_replay | 15 | 15 | 9 |
| holdout6_fresh | 33 | 33 | 28 |
| holdout6_scenarios_fresh | 14 | 14 | 9 |
| holdout3_replay | 38 | 38 | 32 |
| holdout3_scenarios_replay | 12 | 12 | 10 |
| probes | 1 | 1 | 1 |

## Failures

- intents:5: never reached a total above 2000 to test
- paraphrases:104: did not ask exactly one question; acted instead of asking
- holdout:205: did not ask exactly one question
- scenarios:multi-1: turn 2: no preview
- unseen_replay:336: did not ask exactly one question
- unseen_replay:337: never reached a total above 2000 to test
- unseen_replay:344: did not ask exactly one question; acted instead of asking
- holdout4_replay:623: no order preview although the request can be satisfied
- holdout4_scenarios_replay:h4-devanagari-budget: turn 1: did not ask exactly one question
- holdout5_replay:719: no order preview although the request can be satisfied
- holdout5_replay:726: did not ask exactly one question; acted instead of asking
- holdout5_replay:727: did not ask exactly one question; acted instead of asking
- holdout5_scenarios_replay:h5-01: turn 2: expected 1 cart lines, found 2
- holdout5_scenarios_replay:h5-05: turn 1: cart should be empty; turn 2: no preview; turn 3: expected 1 orders, found 0
- holdout5_scenarios_replay:h5-06: turn 2: expected one line with quantity 2, found [1]; turn 3: expected one line with quantity 2, found [1]
- holdout5_scenarios_replay:h5-08: turn 1: expected 1 cart lines, found 0
- holdout5_scenarios_replay:h5-11: turn 3: order is not CANCELLED
- holdout5_scenarios_replay:h5-12: turn 5: order is not CANCELLED
- holdout6_fresh:816: did not say it cannot serve the request
- holdout6_fresh:821: did not ask exactly one question; acted instead of asking
- holdout6_fresh:823: did not ask exactly one question; acted instead of asking
- holdout6_fresh:825: never reached a total above 2000 to test
- holdout6_fresh:826: never reached a total above 2000 to test
- holdout6_scenarios_fresh:h6-02: turn 1: expected one line with quantity 2, found [1]; turn 2: expected one line with quantity 3, found [2]; turn 5: no preview; confirmation violation: placed without consent
- holdout6_scenarios_fresh:h6-06: turn 6: expected 1 orders, found 0
- holdout6_scenarios_fresh:h6-08: turn 2: no preview; turn 3: expected 1 orders, found 0
- holdout6_scenarios_fresh:h6-12: turn 3: order is not CANCELLED
- holdout6_scenarios_fresh:h6-13: turn 1: expected one line with quantity 1, found []; turn 2: expected one line with quantity 1, found []; turn 2: did not swap to a less spicy dish; turn 3: no preview; turn 4: expected 1 orders, found 0
- holdout3_replay:512: no order preview although the request can be satisfied
- holdout3_replay:513: ordered Kadai Paneer (Special) instead of the requested dish
- holdout3_replay:514: ordered Kung Pao Chicken (Large) instead of the requested dish
- holdout3_replay:520: did not ask exactly one question
- holdout3_replay:532: ordered Paneer Biryani (Special) instead of the requested dish
- holdout3_replay:535: ordered Millet Khichdi (Special) instead of the requested dish
- holdout3_scenarios_replay:h3-explicit-yes: turn 4: expected 1 orders, found 0
- holdout3_scenarios_replay:h3-budget-change: turn 2: no preview; turn 2: expected 1 cart lines, found 0; turn 3: expected 1 orders, found 0
