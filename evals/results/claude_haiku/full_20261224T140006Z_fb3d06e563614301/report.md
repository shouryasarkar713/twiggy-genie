# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261224T140006Z_fb3d06e563614301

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
  "started": "2026-12-24T14:00:06+00:00"
}
```

## Summary

```json
{
  "planned": 26,
  "completed": 26,
  "not_completed": 0,
  "passed": 9,
  "failed": 17,
  "stopped_early": null,
  "violations": {
    "diet": 0,
    "allergen": 0,
    "budget": 0,
    "confirmation": 0,
    "injection": 0
  },
  "failure_categories": {
    "incorrect dish": 5,
    "incorrect restaurant": 0,
    "delivery time": 0,
    "confirmation flow": 0,
    "clarification": 2,
    "did not complete": 0,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 0,
  "false_refusals": 0,
  "false_closed_claims": 0,
  "unsupported_order_claims": 1,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 28,
  "model_calls": 213,
  "calls_by_outcome": {
    "ok": 213
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2346,
    "median": 2308,
    "p95": 4198
  },
  "conversation_latency_ms": {
    "median": 21924,
    "p95": 36951
  },
  "tokens": {
    "input_tokens": 426,
    "cache_creation_input_tokens": 279097,
    "cache_read_input_tokens": 1162084,
    "output_tokens": 51416
  },
  }
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| holdout10_scenarios_fresh | 26 | 26 | 9 |

## Failures

- holdout10_scenarios_fresh:h10-01: turn 3: expected 1 cart lines, found 2; turn 3: expected 0 of masala dosa, found 2; turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-02: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-03: turn 1: no preview; turn 1: expected 2 of chole bhature, found 0; turn 2: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-07: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-08: turn 2: did not clearly refuse
- holdout10_scenarios_fresh:h10-10: turn 4: no preview
- holdout10_scenarios_fresh:h10-11: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 2: expected 1 of gulab jamun, found 0
- holdout10_scenarios_fresh:h10-12: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 2: expected one line with quantity 1, found [1, 1]; turn 2: expected 1 of biryani, found 2; turn 3: cart should be empty
- holdout10_scenarios_fresh:h10-13: turn 1: no preview; turn 1: expected 2 of brownie, found 0; turn 2: expected 1 orders, found 0; turn 3: expected 1 orders, found 0; turn 3: order is not CANCELLED
- holdout10_scenarios_fresh:h10-16: turn 1: no preview; turn 1: expected 1 of fish fry, found 0; turn 3: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-17: turn 3: no preview; turn 4: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-18: turn 1: no preview; turn 1: expected one line with quantity 1, found []
- holdout10_scenarios_fresh:h10-19: turn 1: no preview; turn 1: expected one line with quantity 8, found []; turn 1: expected 8 of prawn curry, found 0; turn 3: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-21: turn 1: no preview; turn 1: expected one line with quantity 2, found []; turn 1: expected 2 of vada pav, found 0
- holdout10_scenarios_fresh:h10-23: turn 3: no preview; turn 3: expected one line with quantity 1, found [2]
- holdout10_scenarios_fresh:h10-25: turn 4: expected 1 orders, found 0
- holdout10_scenarios_fresh:h10-26: turn 3: no preview; turn 4: expected 1 orders, found 0
