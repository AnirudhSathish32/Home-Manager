# Plan reviews: add-missed-line
Plan: plans/add-missed-line/plan.md · Spec sha256 1ffca7405a75b16befed79e8508c99d9c83dbfb5d64619c3b0bea3bfe48514dc ·
Review-Risk: HIGH · Route: `route_task.py --skill review-plan --caller plan-feature --feature add-missed-line` → via=subagent,
general-purpose, claude-opus-5-5, max_subs=0.

Planner: claude / claude-opus-5-5 (design sub-agent, plan-feature), HEAD e492817 on branch `donate-from-viewer`. An earlier
planning attempt stopped on a provider rate limit before writing anything (delegations.log, 2026-11-28T08:02:55Z).

## Pass 1 (2026-11-28): no result
The pass-1 dispatch (delegations.log `subagent-review-plan-1`, 2026-11-28T11:10:09Z) returned no result: the planning round
stopped on a provider rate limit before the review came back. Nothing from it is used.

## Planner corrections before pass 2 (2026-11-28)
A new planning round (delegations.log 2026-11-28T17:08:23Z) re-checked the draft against the code at e492817 and fixed:
- **Pay line signs (money).** The draft stored an added pay line "signed as entered"; a reading stores every non-earnings
  amount as a magnitude (`documents/extraction.py:4182-4183`) and the gross − taken = net check relies on it, so a tax line
  typed "-12,000.00" would have broken the check and the tax-year withholding. P2, P3, P6, P12, SL-02, SL-04, Risks.
- **Tax-year effect of `other`.** The draft named only "How your taxes were figured"; the tax-year projection
  (`finance/tax_year.py:131-147`) and the paycheck plan (`finance/plan_tracking.py:86-93`) also read pay line categories.
  P5, OD-6, Risks, Review-Risk-Rationale; SL-02 pins the default.
- **The added row's review status** is the record's (as `review()` sets every line, `ledger.py:2118-2119`), not `verified`.
  P3, SL-01.
- **The chain's invariant was too strong**: family routing (`finance/family_routing.py:126-134`), a kind Undo
  (`ledger.py:909-910`), sale-or-return and `review()` change line fields without a correction. Each chain row's `previous`
  is now read from the row, and Undo writes back only the fields the undone change changed. Integration table, P2, P6, SL-04.
- **Delete of an added line** no longer deletes position-keyed corrections at its position (a read line's history). P6, SL-04.
- **Page:** `undoToast` is local to `confirmCorrect` (`trace.js:581-588`), so SL-05 lifts it; an open Add form closes with
  Correct…; the confirmed-pay-stub rule's mechanism named. P11.
- `Store.transaction()` (`library/storage.py:306-327`) for the add path instead of a raw `BEGIN IMMEDIATE`; `seed_bill` and
  `seed_paystub` named by module; raw `|` in three table cells (broke the tables) removed.
Scratch check: migration 083's SQL applied to an in-memory schema built from 001–082 (SQLite 3.45.1) gives version 83, and
its CHECK accepts a 32-hex lower-case key only.

## Pass 2 (2026-11-28)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-2`). Evidence it gathered
itself: spec gate APPROVED and hash matches; migration 083's SQL applied to a 001–082 in-memory schema (SQLite 3.50.4): version
83, CHECK and partial UNIQUE refuse what they should; a synthetic-library probe of a bill whose total is its lines' sum;
`test_migrations.py` + sc121 29 passed; ruff only the 2 known findings; every ledger line reference, test id and fixture checked
at e492817. Comprehensive pass (pass 1 had no result).
Verdict: **REVISE** (2 MAJOR, 3 MINOR, 3 INFO).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M-1 | MAJOR (verified: `extraction.py:3782-3783`, `splits.py:191-195`; probe) | A bill that prints no new charges counts its lines' sum; the plan kept `total_minor`, so adding the missed 38.42 water line counted rent 1,412.57 and water 37.43 against an unchanged 1,450.00, with the Charge lines check passing; SL-01's test locked it in | **Fixed, escalated as OD-9 (default: the total follows).** New P4a: when the bill isn't an invoice, its saved header doesn't print the new charges as this total (`donation_answers.printed` on `document_traces.reading`), they aren't worked out (FR-118), no `total` correction stands (`donation_answers.standing`), and the total equals the lines' sum just before the change, `total_minor` moves by the change; the same after a reading (P7). P3, P4, P6, risks, docs, spec-gap note. SL-01 tests the following case (split 1,450.00 + 38.42), a printed new-charges bill and a corrected total (no move); SL-03 the reading after; SL-04 change and Undo. A read line's price correction keeps today's behavior (open-work). |
| M-2 | MAJOR (verified) | P2 (each chain row's `previous` read from the row; `value` equals the row) contradicted P6 (Undo row = the inverse of the undone row's JSON while writing back only changed fields) | **Fixed.** P6 restated: the Undo makes the row undo what the chosen row did, then writes its chain row with `previous` = the row before and `value` = the row after; per case (add, removal, change). SL-04 asserts it after every Undo. |
| m-1 | MINOR (verified: `document_v2.js:814-824`, `receipt.js:562`) | Using `hideEdits` for a confirmed pay stub would close a read pay line's open Correct form and leave its button expanded when Correct… closes; no browser test of the rule and no server test of a pay stub in Trash | **Fixed.** P11: a confirmed stub doesn't use `hideEdits`; `onOpen`/`onClose` toggle only `#doc2-add-line` and its form. SL-05 browser check on a confirmed stub (incl. the open pay-line form staying open); SL-02 adds the Trash refusal. |
| m-2 | MINOR (risk) | Undo of a removal re-created a line without P3's rules (rejected, earlier version, Trash) | **Fixed.** P6: a removal undone runs P3 step 1 first, same messages; error section; SL-04 tests the three refusals. |
| m-3 | MINOR (verified) | SL-03 changes `publish_income`/`_replace_items` but didn't run `tests/test_paystub_engine_record.py` (FR-69 at `:786`) or `tests/test_reread_links.py` | **Fixed.** Both added to SL-03's command. |
| I-1 | INFO | History Undo on a confirmed receipt changes lines without Correct… open | **Fixed.** P11/OD-1: it asks first on a record you confirmed; SL-05 tests Cancel. |
| I-2 | INFO (verified: `splits.py:182-183`) | "Not matched to an item" only appears on dining receipts; SC-03's receipt has no live warning, only the stored one (OD-4) | **Fixed.** P4 text: a dining receipt's row; on SC-03's receipt the Paid shares change and the stored warning stays. |
| I-3 | INFO (verified: `ledger.py:1114`) | Read lines on a dining receipt skip category memory; P5 checked memory first | **Fixed.** P5 skips memory on a dining receipt, as `_replace_items` does. |
| Gaps | — | FR-01's confirmed-pay-stub rule and pay-stub Trash rule untested | **Fixed** with m-1. |

Exit check after pass 2: two MAJORs fixed in the plan (M-1 with OD-9 for the user); pass 3 (the last in this round) verifies
them and the MINOR fixes.

## Pass 3 dispatch with no result (2026-11-28)
The first pass-3 dispatch (delegations.log `subagent-review-plan-3`, 2026-11-28T17:44:19Z) stopped on a provider session limit
after 19 tool calls, before any finding. Nothing from it is used; pass 3 was dispatched again after the limit reset
(`subagent-review-plan-3b`) on the unchanged plan.

## Pass 3 (2026-11-28)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-3b`). Evidence it gathered
itself: spec gate APPROVED and hash matches; HEAD e492817, only `plans/add-missed-line/` untracked before and after; the whole
plan, spec, reviews.md and the code paths P2–P11 cite; every named test id and fixture exists; 67 baseline ids; one probe in
/tmp (deleted) with the stub model server and a synthetic bill, reading `document_traces.reading()` at the end of publication.
Verdict: **REVISE** (1 MAJOR, 1 MINOR, 2 INFO). Previous findings: M-1 partial (fixed for add, change, removal and Undo; not for
the reading after, N-1); M-2 holds; m-1, m-2, m-3, I-1, I-2, I-3 and the coverage gaps hold.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| N-1 | MAJOR (verified: `extraction.py:4962-4983` publishes before the run's `result_json` is saved; `family_routing.py:330`, `:380` publish with `run_id` None; `extraction.py:77` a receipt header has no `new_charges`; probe) | P4a took "no saved header" as "new charges not printed": a bill printing New charges 1,488.42 whose lines add up to it, with a "Late fee 25.00" added, read again → `total_minor` 1,513.42, a printed amount changed; a family copy or a receipt recorded as a bill likewise at add time | **Fixed in the plan, not yet re-reviewed.** P4a acts only on the reading's own evidence: `bill_lines` sets `record["total_from_lines"]` in the one branch that counts the lines' sum (`extraction.py:3782-3783`, never an invoice); `publish_bill` passes it and `publish_receipt` stores it in a new `receipts.total_from_lines` (migration 083, `NOT NULL DEFAULT 0 CHECK`, 081's pattern; 0 for every existing record, so older bills keep their totals until read again). No saved header is read. P1, P4a, P7, OD-9, risks. SL-01 tests the flag's values, the printed-equals-lines bill, a receipt recorded as a bill and a no-reading publication (no move); SL-03 the reading after (stays 1,488.42). SL-01 now runs `test_bill_engine_record.py`, `test_bill_kinds.py` and `test_reread_links.py` whole (planner's run at e492817: 199 passed, 4 min). Planner's scratch check: the revised 083 applies to a 001–082 schema (version 83). |
| N-2 | MINOR (verified) | SL-05 lifts `undoToast` and changes `historyList` but didn't run `tests/test_record_components_browser.py` or `tests/test_planned_bugfixes_browser.py` | **Fixed.** Planner's run at e492817 (`--browser`): `test_record_components_browser.py` 3 passed; both tests of `test_planned_bugfixes_browser.py` fail before reaching anything this feature changes (`:31`, a field Correct button receipts hide until Correct… is open since 38b0893; `:109`, the Records table). SL-05 runs the first file; final step 2 runs both and names the two failures; risks updated. The document page's toast Undo stays covered by `test_document_v2_browser.py:101`, `:347`. |
| N-3 | INFO (risk) | OD-3 matched on the typed description, which rarely equals the printed one | **Adopted.** P7/OD-3 match on the amount among lines the reading newly finds (pay lines: group and this period); SL-03 tests a match and a non-match. |
| N-4 | INFO (verified: `extraction.py:3709`) | An added bill line was signed by the bill's direction; a reading signs bill lines by kind | **Fixed.** P3: an added bill line is a charge (positive), as a reading stores a line that isn't a credit; OD-5 says a credit can't be added yet. |

Exit check after pass 3 (the last allowed in this round): N-1, a MAJOR, was fixed in the plan after the last review, so no
review has verified it. **NOT READY.** The next round needs one verification pass on N-1 (P1, P4a, P7, SL-01, SL-03) and the
N-2–N-4 edits before plan approval; OD-1 – OD-9 then go to the user.

## Pass 4 (2026-11-28): verification
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` native subagent of the orchestrator (recorded
`subagent-review-plan-4b`; the planner's own pass-4 dispatch `subagent-review-plan-4` returned no result because of a provider
rate limit). Read-only. Evidence it gathered itself: spec gate APPROVED, hash matches; HEAD e492817; the code paths named below;
a scratch copy under /tmp (deleted) with the plan's 083 applied: `test_statement_accounts.py`, `test_paystub_split.py`,
`test_document_split.py` 84 passed without 083, 20 failed with it (`duplicate column name: added_key`); `test_migrations.py`
etc. 72 passed, 1 failed (`test_081_…`); forward-only builds (`test_spending_splits`, `test_investments`, `test_text_index`) pass.
Previous findings: N-1 holds in design (the lines' sum is counted only at `extraction.py:3782-3783`; no reading-less publication
can set the flag); N-2, N-3 hold; N-4 holds for the add, incomplete for a line put back by Undo (R-3).
Verdict: **REVISE** (1 MAJOR, 3 MINOR, 2 INFO). The user settled OD-1 – OD-9 with the defaults before this pass.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| R-1 | MAJOR (verified: scratch run) | 083 is the first plain `ADD COLUMN` since 081; three tests rewind a built library (`test_statement_accounts.py:318-335`, `test_paystub_split.py:88-96`, `test_document_split.py:326-332`) without dropping 083's columns, so 083 re-runs and fails: 20 new full-suite failures no slice runs | **Fixed (orchestrator, plan edit).** SL-01 adds 083's indexes and columns to the three rewind helpers and runs the three files. |
| R-2 | MINOR (verified) | `test_migrations.py:840-842` asserts 081's columns are the table's last; 083 appends `total_from_lines` | **Fixed.** SL-01 names the change: check 081's columns by name after 080's list. |
| R-3 | MINOR (verified: `ledger.py:3404-3409`, `:3391-3394`) | Undo of a removed bill line re-signs it by the receipt's direction: on a credit bill the line comes back negative and P4a moves the sum the wrong way | **Fixed.** P2/P6: a bill line is always positive (added, changed, put back); only a receipt line takes the receipt's direction. SL-04 test on a negative-total bill. |
| R-4 | MINOR (risk) | Undoing a `total` correction on a `total_from_lines` bill after a line was added leaves the total short of the lines' sum until the next reading; P7's "no `total` correction stands" after a reading is untested | **Fixed as documented limitation + test.** docs/open-work.md entry beside OD-9's (no printed amount changes); SL-03 re-reads a flag-1 bill with a corrected total and asserts it stays. |
| R-5 | INFO (verified: `family_routing.py:381-383`, `ledger.py:820`) | (a) P7 didn't repeat P4a's "a bill, not an invoice" condition after `apply_corrections`; (b) a family delivery could carry `total_from_lines` into `publish_bill` | **Fixed.** P7 calls the P4a helper with all its conditions after `apply_corrections`; `publish_receipt` stores 1 only when `source["run_id"]` is not None (SL-01's no-reading test covers both). |
| R-6 | INFO (verified: `ledger.py:2174`) | `total_from_lines` would appear in every receipt record's API answer | **Fixed.** `record()` pops it with `added_key`. |

Exit check after pass 4: no BLOCKER; the one MAJOR (R-1) and all MINORs are plan edits to test lists, one sign sentence and
one condition, with no design change; the reviewer judged "a short check of SL-01's file list and command is enough before
approval". The orchestrator applied them and checked SL-01's command names the three rewind files and the 081 change. This is
one pass beyond the policy's 3, recorded for the user at approval.

## Pass 5 (2026-11-28): full pass on the final text
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` native subagent (recorded `subagent-review-plan-5`), at the
user's request ("go through a review pass until the verdict is acceptable"). Read-only. Evidence: spec gate APPROVED, hash
matches; HEAD 5881652; every code reference behind R-1 – R-6 read; scratch copy under /tmp (deleted) with 083, R-1's rewind
edits, R-2's change and the sc121 count: `test_migrations.py` + sc121 29 passed; `test_backup.py` 15 passed; the three rewind
files 2 failed, 82 passed, and all passed with S-1's two edits. Previous findings: R-1 partial (S-1); R-2, R-3, R-4, R-6 hold;
R-5 holds in design, its test didn't exercise the guard (S-3).
Verdict: **REVISE** (1 MAJOR, 2 MINOR, 2 INFO).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| S-1 | MAJOR (verified: scratch run) | Two tests compare a rewound and an upgraded library and see 083's columns: `test_paystub_split.py::test_sc75_…` (`snapshot()` `:109`, `SELECT *`) and `test_document_split.py::test_sc13_…` (`without_081_columns` `:753-754`) | **Fixed (orchestrator, plan edit).** SL-01 names both changes; sc13 strips `,NULL` on the upgraded dump only. Verified passing in the reviewer's scratch run. |
| S-2 | MINOR (verified: `ledger.py:2954-2957`) | SL-04's P4a sequence undid the add after a change, which "changed again since" refuses | **Fixed.** The sequence ends with Delete; Undo of the add is tested on a second line never changed. |
| S-3 | MINOR (verified) | R-5's `run_id` guard and its after-a-reading kind condition were untested | **Fixed.** SL-01 publishes a flagged record with `run_id` None (column 0, no move); SL-03 re-reads a flag-1 bill with a standing `document_kind` correction (no move). |
| S-4 | INFO (risk) | P7 didn't say which rows the lines'-sum comparison sums | **Fixed.** P7: rows with `added_key IS NULL` (read and kept); a kept line means no move. |
| S-5 | INFO | SL-01's command note "those three" became ambiguous | **Fixed.** Names the three bill files. |

Exit check after pass 5: plan-text edits only; a further pass follows at the user's request until the verdict is acceptable.

## Pass 6 (2026-11-28): full pass on the final text
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` native subagent (recorded `subagent-review-plan-6`). Read-only.
Evidence: spec gate APPROVED, hash matches; HEAD 798057e; every file, node id, fixture, helper and doc heading named exists
(except `tests/test_add_missed_line.py`, which the plan creates); scratch `git archive HEAD` copy (deleted) with 083 verbatim,
R-1's rewind edits, R-2's change, the sc121 count and S-1's edits: `test_migrations.py`, `test_statement_accounts.py`,
`test_paystub_split.py`, `test_document_split.py`, `test_backup.py` and sc121: **128 passed** (122 s). S-1 – S-5 hold.
Verdict: **PASS WITH MINORS** (0 BLOCKER, 0 MAJOR, 1 MINOR, 3 INFO).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| T-1 | MINOR (verified: `ledger.py:3404-3409`) | P2's invariant "value equals the row's chain fields" conflicts with magnitudes in the JSON vs a signed `line_total_minor` on a return | **Fixed.** Money compared as magnitudes; the oracle checks compare the same way. |
| T-2 | INFO (verified: `extraction.py:3663`, `:3768-3783`) | An invoice with no read total reaches the lines'-sum branch and would store flag 1 (no move, since P4a also requires no invoice) | **Fixed.** The flag is set only when `not invoice`. |
| T-3 | INFO (verified: `delete_item` `:1144-1167`) | Removing a read line on a flag-1 bill also makes the total differ; only a price correction was named | **Fixed.** P4a and the open-work entry name both. |
| T-4 | INFO (verified: `document_v2.js:814-824`) | `doc2ShowRowEdits` removes only `.doc2-row-form`; the Add form must be removed by id | **Fixed.** P11 says it is removed by its id on close. |

Exit check after pass 6: no BLOCKER or MAJOR; the verdict is acceptable. Ready for the user's plan approval.
