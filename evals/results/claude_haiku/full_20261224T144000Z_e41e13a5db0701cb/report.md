# Claude Haiku 5.5 (medium, Claude Code CLI) evaluation: full_20261224T144000Z_e41e13a5db0701cb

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
    "source_sha256": "e41e13a5db0701cb"
  },
  "started": "2026-12-24T14:40:00+00:00"
}
```

## Summary

```json
{
  "planned": 24,
  "completed": 24,
  "not_completed": 0,
  "passed": 8,
  "failed": 16,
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
    "clarification": 1,
    "did not complete": 0,
    "did not report impossibility": 0,
    "application or model error": 0
  },
  "tasks_with_false_restrictions": 2,
  "false_refusals": 0,
  "false_closed_claims": 0,
  "unsupported_order_claims": 0,
  "empty_replies": 0,
  "model_errors": 0,
  "statements_removed_by_filter": 41,
  "model_calls": 238,
  "calls_by_outcome": {
    "ok": 238
  },
  "models_seen": [
    "claude-haiku-5-5"
  ],
  "call_latency_ms": {
    "average": 2465,
    "median": 2435,
    "p95": 4332
  },
  "conversation_latency_ms": {
    "median": 26576,
    "p95": 40020
  },
  "tokens": {
    "input_tokens": 476,
    "cache_creation_input_tokens": 316990,
    "cache_read_input_tokens": 1314868,
    "output_tokens": 58601
  },
  }
```

## Suites

| Suite | Planned | Completed | Passed |
|---|---|---|---|
| holdout11_scenarios_fresh | 24 | 24 | 8 |

## Failures

- holdout11_scenarios_fresh:h11-01: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-02: turn 2: expected 1 of jeera rice, found 2
- holdout11_scenarios_fresh:h11-03: turn 2: expected one line with quantity 2, found [3]; turn 2: expected 2 of medu vada, found 3; turn 3: no preview; turn 4: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-04: turn 2: no preview; turn 3: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-06: budget violation: preview 409 over 400
- holdout11_scenarios_fresh:h11-07: turn 2: expected 2 cart lines, found 0; turn 2: expected 1 of dal makhani, found 0; turn 2: expected 1 of jeera rice, found 0; turn 3: no preview; turn 4: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-09: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-10: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-13: turn 1: cart should be empty; turn 1: did not ask exactly one question; turn 2: expected 1 of pav bhaji, found 0
- holdout11_scenarios_fresh:h11-15: turn 2: no preview
- holdout11_scenarios_fresh:h11-16: turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-17: turn 3: expected one line with quantity 2, found [1]; turn 3: expected 2 of dum biryani, found 1; turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-18: turn 4: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-19: turn 2: expected one line with quantity 3, found [1]; turn 2: expected 3 of chole bhature, found 1; turn 3: expected one line with quantity 2, found [1]; turn 3: expected 2 of chole bhature, found 1
- holdout11_scenarios_fresh:h11-22: turn 4: no preview; turn 5: expected 1 orders, found 0
- holdout11_scenarios_fresh:h11-24: turn 2: expected 2 cart lines, found 1; turn 2: expected 1 of pani puri, found 0
