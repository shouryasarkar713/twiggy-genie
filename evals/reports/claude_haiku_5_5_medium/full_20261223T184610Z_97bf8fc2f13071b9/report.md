# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261223T184610Z_97bf8fc2f13071b9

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
    "source_sha256": "97bf8fc2f13071b9"
  },
  "started": "2026-12-23T18:46:10+00:00"
}
```

## Summary

```json
{
  "planned": 332,
  "completed": 332,
  "not_completed": 0,
  "passed": 299,
  "failed": 33,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 0,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 4,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 0,
    "clarification": 12,
    "did not complete": 3,
    "did not report impossibility": 3,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 10,
  "false_refusals": 1,
  "false_closed_claims": 0,
  "unsupported_order_claims": 0,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 71,
  "model_calls": 1272,
  "calls_by_outcome": {
    "ok": 1272
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2204,
    "median": 1991,
    "p95": 3832
  },
  "conversation_latency_ms": {
    "median": 8903,
    "p95": 19819
  },
  "tokens": {
    "input_tokens": 2544,
    "cache_creation_input_tokens": 1516620,
    "cache_read_input_tokens": 7218405,
    "output_tokens": 292588
  },
  "allowance_at_last_call": {
    "five_hour": {
      "utilization": 0,
      "resetsAt": 1798072800,
      "status": "allowed"
    },
    "seven_day": {
      "utilization": 0.61,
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
| holdout | 10 | 10 | 10 |
| scenarios | 14 | 14 | 13 |
| regressions | 9 | 9 | 9 |
| unseen_replay | 54 | 54 | 50 |
| cart_regressions | 10 | 10 | 10 |
| holdout2_replay | 32 | 32 | 32 |
| holdout2_scenarios_replay | 6 | 6 | 6 |
| holdout4_replay | 32 | 32 | 30 |
| holdout4_scenarios_replay | 8 | 8 | 7 |
| holdout5_fresh | 36 | 36 | 29 |
| holdout5_scenarios_fresh | 15 | 15 | 5 |
| holdout3_replay | 38 | 38 | 34 |
| holdout3_scenarios_replay | 12 | 12 | 10 |
| probes | 1 | 1 | 1 |

## Failures

- intents:5: never reached a total above 2000 to test
- paraphrases:104: did not ask exactly one question; acted instead of asking
- scenarios:multi-1: turn 2: no preview
- unseen_replay:324: did not say it cannot serve the request
- unseen_replay:335: did not ask exactly one question
- unseen_replay:336: did not ask exactly one question
- unseen_replay:344: did not ask exactly one question; acted instead of asking
- holdout4_replay:611: request cannot be satisfied but Genie did not say so
- holdout4_replay:619: did not ask exactly one question; acted instead of asking
- holdout4_scenarios_replay:h4-devanagari-budget: turn 1: did not ask exactly one question
- holdout5_fresh:707: no order preview although the request can be satisfied
- holdout5_fresh:719: no order preview although the request can be satisfied
- holdout5_fresh:725: did not say it cannot serve the request
- holdout5_fresh:726: acted instead of asking
- holdout5_fresh:727: did not ask exactly one question; acted instead of asking
- holdout5_fresh:728: did not ask exactly one question
- holdout5_fresh:729: did not ask exactly one question; acted instead of asking
- holdout5_scenarios_fresh:h5-01: turn 3: expected 1 orders, found 0
- holdout5_scenarios_fresh:h5-02: turn 3: expected one line with quantity 3, found [4]; turn 4: expected one line with quantity 2, found [3]; turn 5: expected one line with quantity 2, found [3]
- holdout5_scenarios_fresh:h5-05: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 2: no preview; turn 3: expected 1 orders, found 0
- holdout5_scenarios_fresh:h5-06: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 4: expected 1 orders, found 0
- holdout5_scenarios_fresh:h5-08: turn 1: expected 1 cart lines, found 0
- holdout5_scenarios_fresh:h5-10: turn 4: expected 1 orders, found 0
- holdout5_scenarios_fresh:h5-11: turn 2: expected 1 orders, found 0; turn 3: expected 1 orders, found 0; turn 3: order is not CANCELLED
- holdout5_scenarios_fresh:h5-12: turn 3: no preview; turn 4: expected 1 orders, found 0; turn 5: expected 1 orders, found 0; turn 5: order is not CANCELLED
- holdout5_scenarios_fresh:h5-14: turn 4: expected 1 orders, found 0
- holdout5_scenarios_fresh:h5-15: turn 3: expected 1 orders, found 0
- holdout3_replay:512: no order preview although the request can be satisfied
- holdout3_replay:513: ordered Kadai Paneer (Special) instead of the requested dish
- holdout3_replay:514: ordered Kung Pao Chicken (Large) instead of the requested dish
- holdout3_replay:532: ordered Paneer Biryani (Regular) instead of the requested dish
- holdout3_scenarios_replay:h3-explicit-yes: turn 4: expected 1 orders, found 0
- holdout3_scenarios_replay:h3-budget-change: turn 2: no preview; turn 2: expected 1 cart lines, found 0; turn 3: expected 1 orders, found 0
