# Submission and deployment report

2026-12-27.

| | |
|---|---|
| Repository | https://github.com/shouryasarkar713/twiggy-genie |
| Branch | https://github.com/shouryasarkar713/twiggy-genie/tree/submission/2026-12-27 |
| Live | https://twiggy-genie-c39d.onrender.com |
| Host | Render, free plan, Docker, one instance, Oregon |
| Checked commit | `7fc85185263dcc3b7a8b5ee52fff7ea159601ab5`; later commits change documents only |

## Checked on the live service

| What | Result |
|---|---|
| `/health`, `/ready` | 200; all 10 migrations applied |
| Page loads; sign-up, sign-in, wrong password refused | yes |
| Restaurants, filter by price, menu | yes |
| `scripts/verify_deployment.py`, official MCP client | 20 of 20: a missing or forged token is refused, eight tools with schemas, unsafe dish refused, cart, same key not applied twice, no order without a preview, single-use id, no access for another user, place, track, cancel |
| The hidden-test way: `/api/eval/token`, then tools without keys | search, add, preview, place, cancel |
| Chat with the NVIDIA model, six messages | search, preview, a doubled order refused at the ₹300 limit, a question that changed nothing, order placed after "yes", cancelled |

Six messages are a check that the parts work together, not a measure of quality.

## Not so on the live service

- **Data does not last.** The free plan has no disk. Every restart, redeploy or idle sleep starts an empty database, and everybody must sign up again.
- A chat turn takes 2 to 25 seconds; the NVIDIA endpoint is a trial with rate limits.
- `/api/eval/token` is open, 60 a minute per address, because the assignment's tests need it. Writes without a key are accepted for the same reason.
- The state machine, the reading comparison and telemetry are off.
- Orders are simulated. No restaurant and no payment is involved.
