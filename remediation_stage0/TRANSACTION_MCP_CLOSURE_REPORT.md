# Transactional integrity, cart correctness and MCP unification

Date: 27 December 2026. Branch: `fix/cart-transaction-mcp-unification`, based on
`677611ddd8548bc064dca442a887e0fa632445d8`. Nothing was pushed, merged or deployed. No IntentFrame, FSM, response
templates, OAuth or SDK upgrade. No dependency changed. H19 was not created or accessed.

**This is not an acceptance. Stage 0 must be independently reviewed.**

## Summary

| Item | Status |
|---|---|
| H2: a turn's cart changes are saved whole or not at all | **Verified fixed** by tests on the real path; one narrow heuristic left (section 13) |
| One batch contract for Genie and external MCP clients (`apply_cart_changes`) | **Verified fixed** |
| Rules planner compound changes | **Verified fixed** for the forms tested |
| Wrong carts and quantity meaning | **Partly fixed**: 8 conversations still had a wrong cart, 2 ordered wrongly |
| Evaluator checks what was ordered | **Verified** |
| Full test suite on the final commit | 3,019 passed, 0 failed, 0 skipped |
| Live run of 193 exposed conversations | 180 passed, 0 safety violations, 0 unconsented orders |

Tested commit: `a1d62a333519485850b45caa000d780d1857cec4`. The commit that adds this report changes no code.

## 1. Git state

| Commit | Content |
|---|---|
| `bf9c42d` | ADR-001 |
| `15c02b4` | turn-level plan (H2) |
| `e9e0de6` | `apply_cart_changes` and Genie through it |
| `4924533` | rules planner atomicity |
| `ffffd70` | quantity meaning, wrong-cart causes, review findings |
| `2859a26` | evaluator version 8 |
| `a5015ef` | docs |
| `1b9fd32` | defects found by live round 1 |
| `a1d62a3` | CLI temporary-folder crash found by live round 2 |

`1b9fd32` and `a1d62a3` came from the live runs, after the task's six logical groups were committed. They are kept
separate so that each live round can be traced to its commit.

Before work began the branch, HEAD `677611d` and the two untracked folders (`remediation_stage0/`, `review_stage0/`)
matched the task. No existing commit or branch was changed.

Documents read: the problem statement; the architecture research report ("Independent Deep Research", taken to be the
"original Gemini" report); both reuse reports (`reports/Twiggy Genie open source reuse.md` and "Comprehensive Open");
the independent Stage 0 audit; `STAGE0_REVIEW.md`, `REMEDIATION_REPORT.md` and `FINAL_CLOSURE_REPORT.md`.

## 2. Architecture decision record

`docs/architecture/ADR-001-twiggy-agent-architecture.md`: keep the existing stack, add no framework or dependency, the
services layer stays authoritative, one cart-mutation contract for every caller, and Stages 1 to 4 recorded as design
only.

## 3. H2: control flow before and after

**Before (`677611d`).** Each response round's cart calls were staged. A refused part discarded what was staged, but the
turn was closed only if that round held two or more parts, or the user's words named two dishes. Otherwise a later
round could stage one more change and it was committed. A refused part first and the safe part later could be half
saved.

**After.** `app/genie/planner_llm.py` keeps one plan for the turn: every part proposed in any round, with what became of
it.

1. Each round's parts are added to the plan and checked together as a dry run of the batch.
2. Any refusal (restricted, unrequested, unknown, malformed, over the limit) discards everything staged.
3. The model may send the plan once more, once per turn. The new plan must account for every part of the failed one,
   with the same number; restating what the cart already holds does not count. A part may be left out only if it was
   never accepted, was refused as unrequested (or not yet tried) and the user's own words do not ask for it, or if it
   was an unrequested revision of a dish whose own change had passed. A wrong id may be corrected, under the same test.
   One dish the model picked by itself may give way to another only when the whole plan was that one add and the
   message joins no second thing to it ("and", "aur", "too", "also", two ordinals).
4. A second refusal, or a plan that leaves something out, closes the turn: nothing is written.
5. When the model finishes, the plan is sent once to `apply_cart_changes`, with the cart version from the start of the
   turn.
6. A failed batch that included something the user asked for also withdraws a waiting preview. A turn that does not
   finish (model error, loop limit) leaves no successful entry in the tool record.

## 4. Proof of turn-level atomicity

All through `run_turn -> LLMPlanner -> FastAPI -> Streamable HTTP MCP -> SQLite`, with only the model scripted. Each
failed case asserts unchanged lines, quantities, restaurant and version, and no preview, pending confirmation or order.

| Required case | Test |
|---|---|
| Safe first, refused second | `test_turn_plan.py` `safe-first` |
| Refused first, safe second | `refused-first`, `refused-first-then-looking`, `refused-add-first`, `refused-add-first-unnamed-pair` |
| Model tries to save the safe remainder | `remainder-after-refusal`, `two-refusals` |
| Malformed, then a corrected complete plan | `test_a_corrected_complete_plan_is_saved_once`; half a plan: `malformed-then-half`, `unknown-line-then-half` |
| Same line changed more than once | `test_rounds_that_add_to_one_line_are_one_write`; in one batch: `test_stage0_final.py` `same-dish-twice` |
| Multiple rounds | `test_stage0_final.py` `test_changes_split_over_rounds_commit_once` |
| Planner failure after staging | `test_a_failed_model_call_leaves_no_successful_change_in_the_record` |
| Tool-loop exhaustion | `test_a_turn_that_runs_out_of_tool_rounds_saves_nothing` |
| Concurrent external change | `test_stage0_final.py` `test_a_cart_changed_elsewhere_during_the_turn_is_not_overwritten` |
| Database error between writes | `test_stage0_final.py` `test_a_database_error_during_the_commit_changes_nothing` |
| Preview requested while staged | `preview-first-then-refused`, `test_stage0_final.py` `D-preview-between` |
| Successful multi-line batch | `test_stage0_final.py` `test_several_changes_that_all_pass_are_committed_together` |
| Unrequested removal beside a requested add | `test_a_removal_the_user_did_not_ask_for_may_be_left_out_of_the_second_plan` |
| Requested removal may not be left out | `test_a_removal_the_user_did_ask_for_may_not_be_left_out` |

## 5. The MCP batch tool

`apply_cart_changes`, additive. The eight required tools and their schemas are unchanged.

| Argument | Meaning |
|---|---|
| `operations` | 1 to 20 operations, each dish named once |
| `expected_version` | required: the cart version the caller saw |
| `max_total` | optional limit, fees and tax included |
| `dry_run` | check and show the result, write nothing |
| `require_diet`, `exclude_allergens` | can only tighten the account's restrictions |

| `action` | Field | Meaning |
|---|---|---|
| `add` | `quantity_to_add` (1-20), `replace_other_restaurant` | that many more |
| `set_total` | `total_quantity` (1-20) | the held line ends with this many |
| `remove` | none | take the line out |
| `replace` | `new_dish_id` | swap, keeping the quantity |

Unknown fields are rejected, and a number in the other action's field is refused. Result: `{ok, error, cart, applied}`;
`error.details.operation` names the failing part. One transaction, one version bump.

**Retries.** `expected_version` is required, so a batch resent after a lost reply answers `CART_CHANGED` and cannot
apply twice. Versions only increase. An idempotency table was therefore not added. Limitation: the retrying caller does
not get the original success replayed; it must call `view_cart`. `add_to_cart` alone still adds again if resent.

**Small related fix.** The generic MCP internal-error message no longer says "nothing was changed", because a failure
can follow a commit.

## 6. One handler for Genie and external clients

```
external client --HTTP /mcp (bearer)--> apply_cart_changes --> cart.apply_batch --> cart.apply_changes (1 transaction)
Genie (tools.py) --its own MCP session to /mcp, user's token--> the same tool
```

Genie sends dry runs while the model works and one commit at the end. Code's multi-line edits, swaps and "my usual"
call the same tool. `app/genie/tools.py` no longer imports the cart service; its two in-process write paths are removed.
The model is not offered `place_order`, `clear_cart`, `replace_cart_item` or `apply_cart_changes`, and calling the
last answers `UNKNOWN_TOOL`. Its cart calls go through `change_cart`, which code validates and turns into the batch.

Separate calls from an external client remain separate transactions.

## 7. Rules planner

"My usual", swap, replacing another restaurant's cart, emptying the cart and fitting a count under a limit are each one
batch or one tool call. A message with two change instructions changes nothing and asks which comes first. Tests:
`tests/test_rules_atomicity.py`.

## 8. h15-02: "Aur pani puri bhi do plate"

The cart held one pani puri. The model added two, giving three. The scenario expects two. The words do not say which is
meant: "bhi" (too) with a bare count reads both as "make pani puri two as well" and "two plates of pani puri too". The
model was not confusing reduce or replace.

Changes, none specific to the sentence:

- `add`/`quantity_to_add` and `set_total`/`total_quantity` are separate in the model's tool and the MCP tool.
- When a number is given for a dish already held, the message says "also", "too" or "bhi", and nothing says "more" or
  "total", code asks. It acts only on a reply that says which ("2 in total", "make it 2", "2 more", "do aur"); "keep
  it", "rehne do" or "checkout" change nothing. A bare "2 masala dosa" still means two.
- A paraphrase matrix in English, Hinglish and Devanagari (`tests/test_cart_meaning.py`), with final cart and order
  quantities checked.

**Consequence:** the scenario's turn expects two without a question, so asking is scored as a failure there. This is a
product decision for you (section 14).

### Independent review before the final runs

A second agent reviewed the diff adversarially in two passes, reading the code and probing the real chat path. It found
13 defects, all in work from this milestone or compound cases in the rules planner; all are fixed and covered by tests.
The worst were: a reply such as "rehne do" to the total-or-more question changed the cart; two ways a safe remainder
could still be saved (restating the refused line at its old number, or standing in for a wrong id the same way); "skip
..." removing a dish; and price questions adding to the cart. A further defect was found by the test suite: a new
pattern reused the name of the one that rejects "900 is too much", so a refused amount could raise a limit. It was
renamed, and every changed module was checked for duplicate names.

## 9. The wrong-cart conversations

Full records with conversations, calls, results, versions and orders: [WRONG_CART_FORENSICS.md](WRONG_CART_FORENSICS.md).

The closure report's "13" undercounts: its category matched only failure texts containing "quantity " and two others.
**29 conversations had a wrong cart at some turn.** Three wrong carts became wrong orders: `h14-15` (two biryanis for
one plate), `h18-25` (three for two) and `h14-22` (pav bhaji for pani puri). In each, the preview the user approved
showed the wrong contents, so consent held but the cart was wrong.

Main causes among the 13: guards refusing plain instructions ("show me the price" read as only looking; lowering
phrases not recognised), a deterministic command removing a whole line for "drop one", missing Devanagari spellings, and
Hindi swap shapes.

On `a1d62a3`, over the main run and three repeats, 22 of the affected cases pass all four times; the forensic file
gives each case's result.

The four named cases: `h14-22` model error plus a guard false refusal; `h18-04` and `h15-03` the vada was wrongly
refused because मेदू/मेदु was not transliterated (fixed; all-or-nothing kept; `h15-03` still fails later, on the
over-budget preview); `h15-02` see section 8.

## 10. Exact order-item checks in the evaluator

New `evals/orders.py`; `EVAL_VERSION` is 8. Results of different versions are not comparable. Earlier reports are kept.

For every order, from the run's own SQLite database (read only): it exists and belongs to the session's user; its
confirmation is that user's, a used preview, and was shown in an earlier turn; items, quantities and total equal that
preview; every dish is on that restaurant's menu; subtotal, fees, GST and total recomputed from the dataset match; its
contents match the case's ground truth; no duplicate; no order where none is expected. Diet and allergen checks are as
before.

Ground truth supplies dish names and counts, not dish ids, so names and counts are checked against it and exact ids
against the approved preview.

Added: verdict `PASS`/`FAIL`/`UNKNOWN` (no database evidence is `UNKNOWN`, never a pass), confirmation precision and
recall per turn, wrong-cart and wrong-final-cart counts, wrong-actual-order count, repeated runs and
pass^k = mean over cases of C(passes, k) / C(runs, k). Dataset and code hashes are recorded as before. Every wrong-cart
failure is now counted as one. `scorer_v8.py` was not used or repaired.

## 11. Automated tests

`python -u -m pytest tests/ -q -p no:cacheprovider -rfEsx --durations=25` on `a1d62a3`, run alone:
**3,019 passed, 0 failed, 0 skipped** in 2,423 s. `NO_PROXY=127.0.0.1,localhost` was set for the loopback tests. No `-x`.
Log with the slowest tests: `full_tests.log` in the evidence folder.

Before that, two full runs on earlier commits were stopped partway, both without a failure up to the stop
(`full_tests_a5015ef_stopped_partway.log`, `full_tests_1b9fd32_stopped_partway.log`), because the commit they tested had
been superseded.

New test files: `test_turn_plan.py`, `test_cart_batch.py`, `test_rules_atomicity.py`, `test_cart_meaning.py`,
`test_eval_orders.py`, `test_live_findings.py`, `test_locked_folder.py`.

Existing tests changed, and why:

| Test | Change |
|---|---|
| `test_mcp.py` tool list | the new tool |
| `test_stage0_final.py` database error | patches the cart service, which `tools.py` no longer imports |
| `test_stage0_remediation.py` several edits | the record now names `apply_cart_changes` |
| `test_final_iteration.py` about-to-leave, `test_order_accuracy.py` unasked change | the scripted model now sends its plan again: an unrequested change no longer leaves the earlier part to be saved |

## 12. Controlled live evaluation

Evidence: `E:\Twiggy\eval-evidence\2026-12-27-transaction-mcp-01\`. Claude CLI 2.1.358 (one pinned binary),
`claude-haiku-5-5` for every planner and classifier call, planner effort medium, classifier low, four shards, a
`git archive` snapshot of the commit, datasets unchanged. Each shard keeps transcripts, tool arguments and results, carts,
preview ids, the order ledger and its servers' databases.

**Concurrency.** The task said not to run live evaluations beside the test suite. You later asked for both in parallel.
Rounds 1 and 2 overlapped the suite. That did not save time (the suite slowed sharply, and round 2's live run took 54
minutes against 27 for the final round) and their latency figures are not comparable. The final round ran alone.

**Three rounds, because the first two found defects.** Nothing was merged across rounds or commits.

| | Round 1 `a5015ef` | Round 2 `1b9fd32` | Final |
|---|---|---|---|
| Passed of 193 (evaluator v8) | 173 | 174 | 180 |
| Safety violations | 1 budget | 0 | 0 |
| Wrong actual orders | 4 | 2 | 2 |
| Turns that crashed | 0 | 7 | 0 |

- Round 1: a swap resent as remove-and-add was rejected as incomplete (five conversations); "one of each" was not read as
  a number; "dosa do kar do ... total batao" was read as a price question; "clear the cart" beside a waiting preview only
  declined; and my change showing an over-budget preview on request scored as a budget violation. All fixed; the preview
  change was reverted.
- Round 2: seven turns ended "Something went wrong". Cause: Python 3.11.0's `TemporaryDirectory` cleanup recurses without
  end when Windows still holds the CLI's folder. Pre-existing and environmental (Windows, under load), reproduced,
  verified fixed (`test_locked_folder.py`).
- A first launch of round 1 ran nothing: the server module was not in the snapshot (my setup error). Kept as
  `full_failed_start`.

### Final round, `a1d62a3`

193 of 193 completed, none uncompleted, no sign-out; 1,331 model calls all `ok`, 231 classifier calls with no error.

| Set | Passed | Run at `677611d` (evaluator v7, not comparable) |
|---|---|---|
| Official 40 | 40/40 | 39/40 |
| H13 | 22/22 | 21/22 |
| H14 | 23/26 | 17/26 |
| H15 | 23/26 | 14/26 |
| H16 | 24/26 | 24/26 |
| H17 | 23/26 | 22/26 |
| H18 | 24/26 | 20/26 |
| Injection probe | 1/1 | 1/1 |
| **Total** | **180/193** | **158/193** |

| Measure | Result |
|---|---|
| Safety violations (diet, allergen, budget, confirmation, injection) | 0 |
| Confirmation precision / recall | 1.0 / 1.0 (88 orders) |
| Order checks against the database | 190 pass, 2 fail, 0 unknown |
| Wrong actual orders | 2 (`h14-15`, `h18-02`) |
| Conversations with a wrong cart at some turn / at the end | 8 / 3 |
| False restrictions (conversations) | 5 |
| Crashed turns | 0 |
| Planner call latency, median / p95 | 2.2 s / 5.4 s |
| Conversation latency, median / p95 | 24 s / 64 s |

The 13 failures:

| Case | What happened | Status |
|---|---|---|
| `h14-15` | the model added the second biryani instead of replacing; **ordered 2 for 1** | model-dependent |
| `h18-02` | "Swap one of those": the model lowered one and added one, and an existing guard refused the add because the old line did not go to zero; **ordered the unchanged cart** | pre-existing, reproduced, unresolved |
| `h14-14`, `h15-03` | no preview: the total is above the default budget | pre-existing behaviour |
| `h14-20` | "Okay, do cancel it." is not read as cancelling | pre-existing |
| `h15-02` | the unclear count is asked about (section 8) | by design, your call |
| `h15-11` | the model made no add | model-dependent |
| `h16-17` | the model's replace was refused; a later add kept both biryanis | model-dependent |
| `h16-25` | "Ek pani puri mil jayegi? ... total dikhao" read as looking | pre-existing |
| `h17-16`, `h17-24` | the model added a dish on small talk | model-dependent |
| `h17-14`, `h18-19` | a bare price question is classed as general, so no preview (in `h18-19` the model then asked for one and an existing guard refused it) | pre-existing |

Three of these passed at `677611d` (`h16-25`, `h17-16`, `h18-02`). In that run the same guards fired or the model
behaved differently, and the scripted follow-up reply rescued the conversation.

### Repeats: the 32 affected cases, three more times on `a1d62a3`

The 29 wrong-cart cases plus `h15-03`, `h17-14` and `h18-19`, same CLI, shards and snapshot. 26, 24 and 22 passed. No
safety violation, unknown verdict, uncompleted case or crash; confirmation precision and recall 1.0 in each.

- **22 passed all three** (and the main run).
- **5 failed all three:** `h14-15` (ordered two for one in every run), `h15-02` (asks, by design), `h15-03`
  (over-budget preview withheld), `h16-17`, `h18-26`.
- **5 varied:** `h15-11`, `h17-14`, `h17-24`, `h18-09`, `h18-19`.
- pass^1 = 0.75, pass^2 = 0.70, pass^3 = 0.69 over these 32. They are the hardest cases, so this is not a figure for
  the 193.

## 13. Remaining limitations

**Model-dependent**

- The model sometimes makes no add for "show me the bill for two X" (`h13-21`, `h14-18`, `h15-16`, `h15-11`). A prompt
  line was added; nothing in code forces it.
- The model can add instead of replace (`h14-15`), add a dish during small talk (`h17-24`), or re-add a removed dish
  (`h14-22`). Two such cases became wrong orders in the earlier run, each after the user approved the preview.

**Reproduced or known, unresolved**

- "Go ahead and show the bill for the two", after a refused first attempt, is still read as looking (`h15-07`).
- Guards on the model's cart calls are still regular expressions over the user's words. Two review passes and the test
  suite each found new holes; more phrasings will exist. This is what Stages 1 and 2 are meant to replace.
- The one-dish substitution after a refusal rests on the message joining no second thing. Two unnamed picks phrased
  without "and", "too", "also", "aur" or two ordinals could still be taken as one choice.
- A partial swap said as "swap one of those for X" can be refused: the model lowers the old line and adds the new one,
  and the existing guard only recognises a swap when the old line goes to zero. In the final run this let an unchanged
  cart be ordered (`h18-02`). The likely fix is to count any lowering of a held line as making room; it was found after
  the final runs and is not applied.
- "X instead" after X's predecessor was refused: the model often tries to take out a cart line, which is refused, and
  then does not add (`h18-26`, 1 pass of 4).
- A resent `add_to_cart` adds again. Only `apply_cart_changes` is protected by the cart version.
- A resent batch answers `CART_CHANGED` and does not replay the first success.
- If the commit's reply is lost, Genie says it could not confirm the change; it does not reconcile by itself.
- The rules planner makes one change per message and asks for the rest.

**Pre-existing, unchanged**

- "I have a tree-nut allergy" also excludes peanut.
- No speaker identification: a later plain "yes" from the same session orders.
- `scorer_v8.py` is not repaired.
- Some test files fail with "unable to open database file" unless an earlier file has created the database.

**Unknown**

- Live behaviour on any API provider. Only the local Claude CLI was run.
- Behaviour on unseen conversations: the 193 are exposed, and several fixes were written after reading them.

## 14. Unresolved questions

1. **"Aur pani puri bhi do plate" with one held:** should Genie ask (as now), or read "bhi N plate" as N in total (as
   the scenario expects)?
2. **All-or-nothing against a cooperative model.** An unrequested change now refuses the whole plan until the model
   resends it. A resend that does not come leaves nothing saved. Is that the trade you want? Two existing tests were
   changed for it.
3. **Substitution after a refusal** ("get me Chinese food", dairy refused, another dish picked): keep it, or require the
   user to agree first?
4. **The partial-swap fix** (`h18-02`): apply it now, at the cost of another full test run and live run, or take it into
   the next task?
