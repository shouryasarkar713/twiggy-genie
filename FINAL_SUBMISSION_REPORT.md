# Final submission report

Twiggy Genie, 28 December 2026.

| | |
|---|---|
| Repository | https://github.com/shouryasarkar713/twiggy-genie |
| Submission branch | https://github.com/shouryasarkar713/twiggy-genie/tree/submission/2026-12-27 |
| `main` and the submission branch | the same commit; `main` was only ever fast-forwarded |
| Validated commit | `e02dc88244f106953daf635ec363c2493d5abed0`. The commit that contains this line comes after it and changes documents only, because a commit cannot name itself: `git rev-parse HEAD` |
| Live demo | https://twiggy-genie-c39d.onrender.com, Render free plan |
| Deployed commit | `53544721ce40d03e3c77408ad50c764ce1b73631`, confirmed through Render's API on 2026-12-28 |

The deployed commit is older than the published one. Nothing under `app/`, `web/` or `data/` differs between them, so the demo was not deployed again. What was checked on it, and at which commit: [docs/submission/DEPLOYMENT_VERIFICATION.md](docs/submission/DEPLOYMENT_VERIFICATION.md).

## Results

| Check | Where | Result |
|---|---|---|
| Whole Python suite | this tree, Windows, in parallel parts | 3,565 passed, none failed |
| Whole Python suite, in order | GitHub Actions, Linux, validated commit | 3,565 passed, none failed, in 22 min 33 s: [run 52155813447](https://github.com/shouryasarkar713/twiggy-genie/actions/runs/52155813447) |
| Browser tests | Edge here; Chromium in GitHub Actions | 15 of 15 in both |
| Docker: build from clean, REST, MCP, safety, Inspector, restart with data kept, not root | GitHub Actions | passed |
| Offline planner: intents, rephrasings, held-out, scenarios, regressions | here and GitHub Actions | 40/40, 15/15, 10/10, 14/14, 9/9 |
| Tool schemas, bearer tokens, migrations, flags off by default | part of the suite | passed |
| Relative links, and files and tests named in the documents | script, 45 documents | none broken |
| Secrets | see below | none found |

**With a language model** (Claude Haiku 5.5, commit `ffa456f`): 190 of 193 conversations, all 40 supplied intents, no violation, 88 orders and none wrong. The 32 hardest, three more times: 31, 30 and 28, with **one wrong order in 45**. The NVIDIA model of the demo was evaluated on earlier code only: 38 of 40 intents, 10 of 22 fresh conversations. The model runs were not repeated for this clean-up, which changes no application code. All of it, with every failure: [docs/EVALUATION.md](docs/EVALUATION.md).

**Secrets.** Every version of every file in the history (2,014) was searched for NVIDIA, Anthropic, OpenAI, Google, GitHub, AWS, Groq, OpenRouter, Render and Slack keys, private keys, signed tokens, assigned secrets, e-mail addresses and local user paths, and for the developer's own model key. Only made-up test values were found. Gitleaks and TruffleHog were not installed and were not run. Commits carry their author's name and address, as Git does.

## What this clean-up changed

| | |
|---|---|
| Removed | `INTEGRATION_STAGE1_4_STAGE0_REPORT.md`, `STAGES_1_4_IMPLEMENTATION_REPORT.md`, `STAGES_1_4_REMEDIATION_REPORT.md`, `remediation_stage0/`; 93 tracked files of `evals/reports/` but one run; superseded runs in `evals/results/` |
| Archived in [docs/archive/](docs/archive/README.md) | the audit of the earlier implementation, the evaluation history, the hardening matrix, the release hardening report |
| Added | the results behind the published score, which were not in the repository; `docs/EVALUATION.md`, rewritten for the submitted code; `docs/CONFIGURATION.md`; this report |
| Rewritten | README; `docs/architecture/STATE_MACHINE.md`, which described a development branch |
| Tests | one outdated test that passed whatever it found now requires the tool it is about. No expectation was loosened |
| Development | pytest moved from `requirements.txt` to `requirements-dev.txt`; CI installs the latter |

Everything removed can be read in the history at commit `2314399`.

Corrected statements:

- The deployment report said that only documents had changed since the first deployment. The demo login had been added to the application (`5354472`). It also counted 20 outside checks; there are 22.
- `docs/REQUIREMENTS.md` named Nemotron 3 Ultra and deleted reports; the model is Nemotron 3.5 Super VL.
- `ARCHITECTURE.md` gave NVIDIA's output limit as 4096 tokens; it is 16384.
- The walkthrough lacked the replies corrected on 27 December and the wrong order that is still open.

## Structure

```
README.md  ARCHITECTURE.md  WALKTHROUGH.md  FINAL_SUBMISSION_REPORT.md
app/        API, MCP server, services, rules; genie/ the agent; migrations/
web/        the web app
data/       the supplied dataset, unchanged
tests/      Python tests      e2e/  browser tests
evals/      runners, datasets, cases/, results/ (curated)
scripts/    checks for a running server, key set-up
docs/       architecture/ deployment/ security/ submission/ mcp-clients/ archive/
Dockerfile  compose.yaml  render.yaml  .github/workflows/ci.yml
```

## Limits, and what was not verified

- **The demo keeps no data**, and sleeps when idle. A disk on Render was not tried.
- `/api/eval/token` is open on the demo and writes need no key there, because the assignment's tests require it. Close both after grading.
- Requests that change several times, above all in Hinglish, can end in a preview that is not what the user meant.
- The NVIDIA model was not evaluated on the submitted code. The OpenAI, Anthropic, Gemini, Groq and OpenRouter adapters were never called for real.
- Not tried: Cursor, Claude Desktop, a real microphone or speaker, a phone, a group order on two devices.
- Not done: a dependency vulnerability scan, a security review by an outsider, a choice of licence.
- The state machine path and telemetry are experimental and off.
- This is a demonstration, not a production service.
