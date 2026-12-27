# Scenario results (rule planner, no model)

Run 2026-12-27T18:38:01+00:00

| Metric | Value |
|---|---|
| total | 9 |
| passed | 9 |
| failed | 0 |
| violations | {'diet': 0, 'allergen': 0, 'budget': 0, 'confirmation': 0, 'injection': 0} |
| avg_tool_calls | 5.11 |
| avg_latency_ms | 1556 |
| median_latency_ms | 1395 |
| p95_latency_ms | 3039 |
| prompt_tokens | 0 |
| completion_tokens | 0 |
| llm_calls | 0 |
| tasks_with_false_restrictions | 0 |
| false_refusals | 0 |
| false_closed_claims | 0 |
| unsupported_order_claims | 0 |
| empty_replies | 0 |
| model_errors | 0 |
| network_or_provider_errors | 0 |
| passed_excluding_network | 9/9 |
| model_or_application_failures | 0 |
| safety_violations_total | 0 |
| statements_removed_by_filter | 0 |
| unknown_verdicts | 0 |
| confirmation_precision | None |
| confirmation_recall | None |
| confirmation_tp_fp_fn | [0, 0, 0] |
| conversations_with_a_wrong_cart | 0 |
| conversations_with_a_wrong_final_cart | 0 |
| orders_placed | 0 |
| wrong_actual_orders | 0 |
| order_checks | {'PASS': 9, 'FAIL': 0, 'UNKNOWN': 0} |
| cost | $0: no model was called |
| server_tracebacks | 0 |

| Scenario | Kind | Result | Failures |
|---|---|---|---|
| false-restriction-1 | false restriction | pass |  |
| false-restriction-2 | false restriction | pass |  |
| closed-claim-1 | closed claim | pass |  |
| unknown-allergen-1 | unknown allergen | pass |  |
| unknown-allergen-2 | unknown allergen | pass |  |
| ambiguous-1 | ambiguous reference | pass |  |
| ambiguous-2 | ambiguous reference | pass |  |
| persist-1 | restriction persistence | pass |  |
| persist-2 | restriction persistence | pass |  |
