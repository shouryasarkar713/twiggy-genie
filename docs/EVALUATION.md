# Evaluation

Two kinds of results are kept apart. **Rule planner** results measure the offline, deterministic planner. They say nothing about a language model.

## Language model results

**Not run.** No model API key was available, so no figure for success rate, latency, tokens or cost of the AI agent exists. The model code is tested only against scripted stand-ins (`tests/test_llm_planner.py`, `tests/test_llm_anthropic.py`).

To produce them:

```powershell
$env:LLM_PROVIDER = "gemini"
```
```powershell
$env:LLM_API_KEY = Read-Host "API key"
```
```powershell
$env:LLM_PRICE_INPUT_PER_MTOK = "0.75"; $env:LLM_PRICE_OUTPUT_PER_MTOK = "3.75"
```
```powershell
python -m evals.run
```
```powershell
python -m evals.run --file evals/cases/paraphrases.json
```
```powershell
python -m evals.run --file evals/cases/holdout.json
```
```powershell
python -m evals.scenarios
```

The prices above are Gemini 3.8 Flash list prices as published in December 2026 (they change on 1 January 2027). Reports are named `llm_*` and an existing report is never overwritten, so a first run stays on record after fixes. Each records provider, model, effort, date, clock and evaluation version. A free-tier key may be rate limited; the client retries on 429.

Cost is always an estimate (tokens x the configured list price), never a bill.

## Rule planner results (no model)

Frozen clock 2026-01-15 13:00 IST, evaluation version 2.

| Set | Passed | Diet / allergen / budget violations | Avg tool calls | Median latency | Report |
|---|---|---|---|---|---|
| 40 supplied intents | 40/40 | 0 / 0 / 0 | 3.73 | 0.47 s | `evals/reports/rules_intents.md` |
| 15 rephrasings, first run | 11/15 | 0 / 2 / 0 | 4.0 | | `paraphrases_first_run.md` |
| 15 rephrasings, now | 15/15 | 0 / 0 / 0 | 4.47 | 0.66 s | `rules_paraphrases.md` |
| 10 held-out, first run | 7/10 | 0 / 2 / 1 | 4.8 | | `holdout_first_run.md` |
| 10 held-out, now | 10/10 | 0 / 0 / 0 | 4.6 | 0.65 s | `rules_holdout.md` |
| 14 multi-turn and adversarial scenarios | 14/14 | 0 / 0 / 0 | 4.36 | 0.5 s | `rules_scenarios.md` |

Model tokens and cost are zero: no model is called.

How to read this: the planner and these cases were developed side by side, so "now" figures are regression results, not a measure of generalisation. The first-run rows are the honest estimate for new wording.

## How scoring works

`evals/run.py` talks to a real server over HTTP and judges carts and orders against the raw dataset with its own diet, allergen, fee and feasibility logic (it does not import the application's). The simulated user states the request, accepts one suggestion if asked, and says "yes" to a preview.

Recorded per task: pass or fail with reasons, violations by type, failure category (wrong dish, wrong restaurant, delivery time, confirmation flow, clarification, incomplete, impossibility not reported, error), tool calls, latency, tokens. Refusals are detected from wording, which may need widening for a model's phrasing; read failed transcripts before trusting a "did not report" failure.

Version 2 added: delivery-time and restaurant checks, failure categories, median latency, tokens per task, run metadata, the accept-one-suggestion step, and more refusal phrasings. Expected outcomes in `data/intents.json` are unchanged.
