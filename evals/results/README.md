# Evaluation results (curated)

Summaries of the runs that [docs/EVALUATION.md](../../docs/EVALUATION.md) cites. Raw transcripts and per-call logs are
not in the repository; the runners write them to `evals/reports/`, which Git ignores.

| Folder | What |
|---|---|
| `claude_haiku/` | `report.json`, `report.md`, `manifest.json` per Claude Haiku 5.5 run, including failed cases |
| `nvidia/` | Nemotron runs |
| `offline/` | rule-planner runs (no model) |
| `examples/` | four transcripts of failures that led to fixes |

Copies are redacted: confirmation ids, subscription plan, rate-limit and allowance data are removed. Test users and
order ids are synthetic.

## Reproducing

```powershell
python -m evals.run --planner rules
```
```powershell
python -m evals.release_gate
```
```powershell
python -m evals.claude_run full
```

The last two need a signed-in `claude` CLI and use subscription allowance. Cases are in `evals/cases/` and
`evals/*.json`; hold-out hashes are in the evaluation document. A new run's numbers can differ: the model is not
deterministic.
