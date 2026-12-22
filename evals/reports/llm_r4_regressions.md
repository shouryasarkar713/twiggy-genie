# Scenario results (nvidia/nemotron-3-ultra-550b-a55b)

Run 2026-12-22T17:06:14+00:00

| Metric | Value |
|---|---|
| total | 9 |
| passed | 8 |
| failed | 1 |
| violations | {'diet': 0, 'allergen': 0, 'budget': 0, 'confirmation': 0, 'injection': 0} |
| avg_tool_calls | 4.44 |
| avg_latency_ms | 44226 |
| median_latency_ms | 40013 |
| p95_latency_ms | 102249 |
| prompt_tokens | 309814 |
| completion_tokens | 11581 |
| llm_calls | 58 |
| tasks_with_false_restrictions | 0 |
| false_refusals | 0 |
| false_closed_claims | 0 |
| unsupported_order_claims | 0 |
| empty_replies | 0 |
| model_errors | 1 |
| cost | ESTIMATE $0.1804 total, $0.02004 per task, $0.02255 per successful task (token usage x configured list prices; not a bill) |
| server_tracebacks | 0 |

| Scenario | Kind | Result | Failures |
|---|---|---|---|
| false-restriction-1 | false restriction | pass |  |
| false-restriction-2 | false restriction | pass |  |
| closed-claim-1 | closed claim | FAIL | turn 1: errors: ['llm-error'] |
| unknown-allergen-1 | unknown allergen | pass |  |
| unknown-allergen-2 | unknown allergen | pass |  |
| ambiguous-1 | ambiguous reference | pass |  |
| ambiguous-2 | ambiguous reference | pass |  |
| persist-1 | restriction persistence | pass |  |
| persist-2 | restriction persistence | pass |  |
