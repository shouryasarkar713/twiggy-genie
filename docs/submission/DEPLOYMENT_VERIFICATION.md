# Deployment verification

What was checked on the running demo, and at which commit. The published branch can be ahead of the demo: commits that change no application code are not deployed.

| | |
|---|---|
| Address | https://twiggy-genie-c39d.onrender.com |
| Host | Render, **free plan**, Docker, one instance, Oregon, no disk |
| Deployed commit | `53544721ce40d03e3c77408ad50c764ce1b73631`, live since 2026-12-27 22:41 IST; confirmed through Render's API on 2026-12-28 |
| Deploys from | branch `submission/2026-12-27`, on every push whose message does not say `[skip render]` |

## Which commit was checked how

| Commit | Checks on the live service |
|---|---|
| `7fc8518`, the first deployment | everything in the table below |
| `9670885`, documents only | the 22 outside checks, passed; the data of the first deployment was gone, as expected |
| `5354472`, **now deployed** | the 22 outside checks, passed; sign-in with the demo account |

`5354472` is not a documents-only commit. It added the optional shared demo account, in `app/config.py`, `app/main.py` and `app/seed.py`, and two tests had been corrected just before (`ee14116`). The chat with the model and the keyless tool calls were **not** repeated on it; nothing they use had changed.

Since `5354472` nothing under `app/`, `web/` or `data/` has changed. Later commits touch documents, evaluation data and results, tests, CI and development requirements: `requirements.txt` no longer installs pytest, which the next image will therefore not contain.

## What was checked on 2026-12-27

| What | Result |
|---|---|
| `/health`, `/ready` | 200; all 10 migrations applied |
| Page loads; sign-up, sign-in, wrong password refused | yes |
| Restaurants, filter by price, menu | yes |
| `scripts/verify_deployment.py`, official MCP client | 22 of 22: missing and forged tokens refused, the eight tools with schemas, unsafe dish refused, the same key not applied twice, no order without a preview, single-use id, nothing of another user's, place, track, cancel |
| As the assignment's tests do it: `/api/eval/token`, then tools without keys | search, add, preview, place, cancel |
| Chat with the NVIDIA model, six messages | search and preview, a doubled order refused at the stated ₹300, a question that changed nothing, an order after "yes", its cancellation |
| Server logs | no errors |

Six messages show that the parts work together. They do not measure quality.

## What the demo does not do

- **Keep data.** Every restart, redeploy or idle sleep starts an empty database. A paid plan with a disk would keep it; that was not tried on Render. CI restarts the container with a volume and finds its data again.
- **Close its test entrance.** `EVAL_TOKEN_ENABLED=1` lets anyone create an account and a token without signing up, at most 60 a minute per address. `REQUIRE_IDEMPOTENCY_KEY=0` accepts writes that could act twice when a client repeats them. The assignment's automated tests need both. After grading set them to `0` and `1`, in `render.yaml` as well as on the host, or the next blueprint sync puts them back.
- **Protect the demo account.** Its password is public on purpose.
- **Run anything experimental.** The state machine and telemetry are off.
- **Order food.** No restaurant and no payment is involved.
