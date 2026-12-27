# Evaluation results (curated)

Only results that a document in this repository relies on. The runners write new output to `evals/reports/`, which Git ignores; a run is copied here by hand when it is published. Superseded runs were removed on 2026-12-28 and can be read in the Git history at commit `2314399`.

| Path | What | Relied on by |
|---|---|---|
| `claude_haiku/release_2026-12-27/full_193.json` | the 193 conversations on the submitted code | README, [docs/EVALUATION.md](../../docs/EVALUATION.md) |
| `claude_haiku/release_2026-12-27/repeat_32_run1..3.json` | the 32 hardest, three more times | the same |
| `intent_reading/haiku_2026-12-27.json` | 48 single messages against hand-written meanings | docs/EVALUATION.md |
| `nvidia/nvidia_final2_intents.json`, `nvidia_holdout13.json` | the production model on earlier code | README, docs/EVALUATION.md |
| `nvidia/nvidia_final_intents.json`, `nvidia_diag_*`, `nvidia_pilot_*`, `nvidia_cmp2_*`, `nvidia_holdout12.json` | the choice of reasoning effort | docs/EVALUATION.md, the archive |
| `nvidia/nemotron-3-ultra_intents_2026-12-23.*` | the previous default model | README, docs/EVALUATION.md |
| `nvidia/llm_r8_*.md`, `llm_r11_holdout3*` | runs quoted in the walkthrough and the security audit | WALKTHROUGH.md, docs/SECURITY_AUDIT.md |
| `nvidia/smoke.json` | integration check of the NVIDIA adapter | docs/EVALUATION.md, the archive |
| `offline/` | the rule planner (no model) on the submitted code | docs/EVALUATION.md |
| `examples/` | transcripts of four failures that led to fixes | |

The release files hold one line per conversation, and the full transcript of each failure. Confirmation ids and subscription allowance data were removed. Users and orders are synthetic.

Datasets are not here: see `data/`, `evals/cases/` and `evals/*.json`.
