# Audit of the previous implementation

> **Archived.** History, not the current state: see [README.md](README.md).

Subject: an earlier implementation of the same brief, kept unmodified outside this repository.

## Baseline

- Its own tests: 51/51 passed (run on a scratch copy).
- Its committed evaluation results: 0 intents had been run.

So the passing tests did not show the problems below.

## Reproduced defects

| Severity | Defect |
|---|---|
| Critical | The default JWT secret was public in the source; a forged token was accepted |
| Critical | Allergy added after filling the cart: the allergen dish was ordered |
| Critical | One confirmation id placed several orders in 20 of 20 concurrent trials |
| High | `preview_order(budget=100000)` overrode the user's ₹100 budget |
| High | A ₹3,712 order was placed in one call by sending `confirm_high_value=true` |
| High | Address changed after preview: user confirmed ₹425 and was charged ₹406 |
| High | A sesame-allergic user could add dishes although the data records no sesame |
| Medium | `/api/eval/token` rejected a lowercase city name |

## Found by reading the code

- Preview and place never re-checked diet or allergens.
- Group checkout passed `checked=True`, skipping the guardrails.
- CORS allowed any origin.
- Multi-step writes ran without transactions.

## Decision

The faults sat in the data flow (where checks happen, what a confirmation is bound to, transaction boundaries), so the project was rebuilt rather than patched. Each defect above is addressed in the new design: see [ARCHITECTURE.md](../../ARCHITECTURE.md).

## Later reviews

Defects found in the rebuilt code, and their fixes, are in [SECURITY_AUDIT.md](../SECURITY_AUDIT.md).
