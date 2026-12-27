# Evaluation

How the agent is measured, what it scored, and how far to trust that. Earlier runs, and the corrections made between them, are in [archive/EVALUATION_HISTORY.md](archive/EVALUATION_HISTORY.md).

## Method

`evals/run.py` (single requests) and `evals/scenarios.py` (conversations) start a fresh server with an empty database, create a user through `/api/eval/token`, chat over HTTP, and then judge **the cart and the orders in the database** against the dataset with separately written logic. What the reply claims is checked, but never taken as proof. The clock is frozen at 13:00 IST so that restaurants are open.

A conversation fails if any turn fails. Counted separately: diet, allergen, budget, confirmation and injection violations; orders that differ from what the user agreed to; claims of an order that does not exist. A few verdicts were settled by hand (`evals/adjudications.json`).

| Set | File | Size |
|---|---|---|
| Supplied intents | `data/intents.json` | 40 |
| Rephrasings, held-out and unseen requests | `evals/cases/` | |
| Multi-turn and adversarial scenarios | `evals/scenarios.json` | 14 |
| Regressions | `evals/regressions.json` | 9 |
| Hold-outs 2 to 18, multi-turn | `evals/holdout*_scenarios.json` | 22 to 26 each in the later ones |
| Messages with hand-written meanings | `evals/intent_cases.json` | 48 |

A hold-out is fresh only once. After its failures have been studied it is a regression set.

## Results on the submitted code

Claude Haiku 5.5, effort medium, through the Claude Code CLI; evaluator v9; commit `ffa456f`, 2026-12-27. The only application change since is the optional demo login.

| | Result |
|---|---|
| 193 conversations: the 40 intents, hold-outs 13 to 18, one probe | **190 passed** |
| of these, the 40 intents | 40 |
| Violations of any kind | 0 |
| Orders placed / wrong | 88 / 0 |
| Tool calls per intent | 3.2 |
| Time per conversation, median / 95th percentile | 22 s / 59 s |
| Time per intent, median / 95th percentile | 11 s / 14 s |
| Model calls | 1,346, none failed |
| Cost | the owner's subscription; no bill to report |

The 32 conversations that had been hardest before, three more times:

| Run | Passed | Orders / wrong |
|---|---|---|
| 1 | 31 of 32 | 15 / 0 |
| 2 | 30 of 32 | 15 / 0 |
| 3 | 28 of 32 | 15 / **1** |

### What failed

| Case | What happened |
|---|---|
| h14-14, h15-03 | the total passed the user's default budget; Genie asked first where the test wants a preview. The cart was right |
| h18-09 | "Just checking prices: add three vada pav" was read as only looking, so nothing was added. The reply said so |
| h15-12, once in three | a switch to another restaurant was asked about again and again and never made |
| **h14-22, once in three** | **the wrong order.** In a long Hinglish conversation a pani puri was not added and a pav bhaji the user had taken back was. The preview showed exactly that and warned that the pani puri was missing; the scripted user said yes |

Results, per conversation, with the transcripts of every failure: `evals/results/claude_haiku/release_2026-12-27/`.

## The production model

The live demo uses NVIDIA's `nemotron-3.5-super-vl-120b-a12b`. It was measured on **earlier code** (2026-12-24, source hash `07440b47247e0694`) and not again on the submitted code.

| | 40 intents | 22 fresh conversations (hold-out 13) |
|---|---|---|
| Passed | 38 | **10** |
| Violations | 0 | 0 |
| Tool calls per case | 3.1 | 5.0 |
| Time per case, median / 95th percentile | 19 s / 43 s | 96 s / 271 s |
| Estimated cost | $0.41 | $0.83 |

The cost is an estimate at $0.50 and $2.20 per million tokens; the trial endpoint sent no bill. Files: `evals/results/nvidia/nvidia_final2_intents.json`, `nvidia_holdout13.json`.

The model used before it, Nemotron 3 Ultra, passed 39 of 40 intents on 2026-12-23 (3.5 tool calls, 15 s / 46 s, $0.44): `nemotron-3-ultra_intents_2026-12-23.json`. NVIDIA no longer serves it to this account.

**Reasoning effort.** `none` was several times faster but asked "shall I add it?" instead of adding, and passed 30 of 40 intents; the model's default is therefore kept (`nvidia_final_intents.json`, `nvidia_diag_*.json`).

## Without a model

`GENIE_PLANNER=rules` is an offline planner made of rules, not AI. CI runs it on every push.

| Set | Passed |
|---|---|
| 40 intents | 40 |
| 15 rephrasings | 15 |
| 10 held-out requests | 10 |
| 14 scenarios | 14 |
| 9 regressions | 9 |

It was written side by side with these cases, so this shows that nothing broke, not how well it understands people. One expected value was corrected on 2026-12-27: scenario `allergen-2` did not say that its "yes" should place one order.

## Reading a single message

`python -m evals.shadow_run --out NEW_DIR` compares a model's reading of 48 messages with meanings written by hand first. It belongs to the experimental state machine. Haiku 5.5: intent 45 of 48, operation 10 of 10, dish 10 of 10, number 6 of 7, allergies and budgets 48 of 48; of 33 messages that ask for no change, none was read as one. In a first run one was, and the check in code stopped it. File: `evals/results/intent_reading/haiku_2026-12-27.json`.

## How far to trust these numbers

- **The 193 conversations were seen during development.** They show that known problems stay fixed, not how new wording fares. The best guide to that is the fresh hold-out above, 10 of 22 with the production model on earlier code.
- Haiku is not the production model. A good score with one says little about the other.
- The model is not deterministic: the same code passed 31, 30 and 28 of the same 32.
- Violations and wrong orders are judged from the database. The wording of replies is checked by patterns and can fool them.
- The cases were written by AI agents and by the developer, not by users.

## Running it

Offline, no key, about a minute each:

```powershell
python -m evals.run --planner rules
```
```powershell
python -m evals.run --planner rules --file evals/cases/paraphrases.json
```
```powershell
python -m evals.scenarios --planner rules
```
```powershell
python -m evals.scenarios --planner rules --file evals/regressions.json
```

With the model configured in `.env`, leave out `--planner rules`. Set `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK` for a cost estimate.

With Claude Haiku through your own signed-in Claude Code CLI; it uses your allowance and stops by itself near the limit:

```powershell
python -m evals.claude_run full
```

New reports go to `evals/reports/`, which Git ignores. What is kept in the repository: [../evals/results/README.md](../evals/results/README.md).
