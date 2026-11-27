# Plan reviews: donate-from-viewer
Plan: plans/donate-from-viewer/plan.md · Spec sha256 ace9e7f366b2044735ae6d040a730ee722ee1504a0a4568a2ffdd410688a92bb ·
Review-Risk: HIGH · Route: `route_task.py --skill review-plan --caller plan-feature` → via=subagent, general-purpose,
claude-opus-5-5, max_subs=0.

## Pass 1 (2026-11-17)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-1`).
Evidence it gathered itself: spec gate APPROVED and hash matches; the 34 targeted baseline tests pass; a scratch 082
patched into `MIGRATIONS` at runtime passed `test_migrations.py`, all of `test_document_split.py`, the J2 journey and
`test_donations.py` (52 passed; only sc121 needs the planned update); P2/P3 data claims verified.
Verdict: **PASS WITH MINORS** (no BLOCKER, no MAJOR).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| 1 | MINOR (verified) | Spec "Retention": Trash doesn't delete checks; emptying Trash leaves `Donations/checks/<id>` on disk, multiplied by bulk | **Fixed.** P1 + SL-01: `trash.empty()` queues `Donations/checks/<id>`, `cleanup()` accepts only `Donations/checks/<integer>` with the row gone; tests in `tests/test_trash.py`; docs/documents.md "Trash". Moving to Trash still keeps the check (OD-5). |
| 2 | MINOR (risk) | Bulk add can stall: `subprocess.TimeoutExpired` escapes as a 500; failing records at the front stop the loop; counts include always-refused records | **Fixed.** P10: per-record `try` on any `Exception` into `skipped`, a cursor (`after`/`next`), the 20-page limit mirrored in SQL and P5 rule 6; P6 turns non-`ValueError` page failures into a message. SL-05 tests a timeout, failing records first with `limit=2`, the page limit. |
| 3 | MINOR (risk) | 082 must keep the foreign keys (Trash and the runner find checks through them) | **Fixed.** P1 states both `REFERENCES` clauses; SL-01's `test_082_…` asserts `PRAGMA foreign_key_list`. |
| 4 | MINOR (mechanism verified) | Rule 5 (type changed after reading) sent the person to a check typed from the reading | **Fixed.** P5 rule 5 now refuses (`action: null`, reason); SL-03 test. |
| 5 | MINOR (risk) | A crash mid-Donate leaves a `checked` check with no pages | **Fixed.** P7: a built check without `page-*.png` is stale and export refuses it; SL-04 test. |
| 6 | MINOR (user decision) | Redaction is never prompted for checks added in bulk | **Mitigated, escalated.** P12/SL-07: `#donate-review-reminder` under Save donation file while a check from your review is listed. A per-check "Not opened" mark needs an `opened_at` column → OD-7. |
| 7 | MINOR (user decision) | Worked-out `taxes_minor`/`deductions_minor` would export as `correct` None | **Fixed as default, escalated.** P2: no current value while shown worked out (`Ledger.record()["worked_out"]`) → unchecked; SL-02 test; OD-8. |
| 8 | MINOR | `built_from` after a rebuild that changes review state unspecified | **Fixed, differently.** P7: `built_from` only moves up (corrections → review when confirmed), never down, so un-confirming stays stale as FR-08 requires; the two-way rule would export corrections only. SL-04 tests both directions. |
| 9 | MINOR (verified) | SL-04's `-k` filter skipped two eval end-to-end tests that read bundles | **Fixed.** SL-04 runs explicit node ids, including both, and names the two new SC-12 tests. |
| 10 | MINOR (verified) | The "earlier version" fixture would make a new document, not a version | **Fixed.** SL-03/SL-06: keep the document in the Inbox (`organize_after_scan=False`), rewrite and rescan, assert two versions. |
| I-1 | INFO | Bulk SQL restates `proposal()` rules | Kept, with parity tests; "Count drift" risk added. |
| I-2 | INFO | Re-projecting the proposal for re-read checks could be "stale" instead | **Adopted** (P7); listed under alternatives. |
| I-3 | INFO | Text slips (Bill label slice; test_shell_browser pins the Primary list) | **Fixed.** |
| I-4 | INFO | Family guard makes Settings › Donate show the message | Accepted; stated in P11. |
| I-5 | INFO | Final verification step 4 should use a throwaway corpus | **Fixed.** |
| I-6 | INFO | Slices SL-02 – SL-05 are server-only | Accepted. |
| Gaps | — | FR-02 unrecorded; non-PNG unreachable; FR-06 for bulk | **Fixed:** SL-06 `unread_doc` assertion; P5 rule 2 note; SL-05 snapshot after Add all. SC-10 message and SC-13 group/segments stay server-level (accepted). |

Exit check after pass 1: no BLOCKER or MAJOR. A verification pass follows because the fixes add a new file-deleting
change (Trash cleanup) and a new bulk protocol that pass 1 only sketched.

## Pass 2 (2026-11-17)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-2`). Read-only,
no tests run; evidence from the code at f5b43bb. Gate and spec hash re-checked: match.
Verdict: **REVISE** (2 MAJOR, 3 MINOR, 6 INFO). Pass-1 dispositions: all hold; partial gaps on #1 (old orphans, now
MINOR-2) and #4 (Donate page's own Check, now MINOR-1).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M-1 | MAJOR (verified; spec A1 incomplete) | Undoing "Not right? Reject" on an automatically verified record posts `verified` (`trace.js:597-601`) and `review()` writes `review_source='user'` (`ledger.py:2117`): `verified` + `user` with no Confirm, so untouched fields would export `correct` | **Fixed.** P4 "confirmed by you": also the latest `review_events` row goes needs_review/proposed → verified (what Confirm sends, `trace.js:592-595`); one helper used by build, rebuild, `record_state` and the bulk SQL; such records count in `not_reviewed`. Tests in SL-02, SL-03, SL-05. Listed as a spec gap; OD-10. |
| M-2 | MAJOR (verified) | Bulk can create more than 200 checks, all pre-ticked (`donate.js:29`) against the 200 cap (`api.py:289`); nothing marks what was exported, so later files repeat cases intake can't detect | **Fixed, decision flagged before SL-01.** 082 adds `exported_in`/`exported_at`; export sets them after the zip is complete (P7); the list pre-ticks only checks not yet in a file, at most 200, shows "In donation-….zip", `#donate-selection` count, and refuses over 200 on the page (P12). SL-04 server test; SL-07 browser test with 210 SQL-inserted checks. OD-9. |
| m-1 | MINOR (verified) | Rule 5 bypassed by the Donate page's own Check (`start()` types the check from the reading) | **Fixed.** The type-changed refusal moves into `proposal()` (P5 rule 2); SL-03 test through `start()`. |
| m-2 | MINOR (verified) | Page-image folders orphaned before this release (and by account deletion) are never removed | **Fixed.** `trash.queue_orphaned_checks(store)` at store open, before `cleanup()` (`storage.py:270-271`), when no request can run (P1); SL-01 test. |
| m-3 | MINOR (verified) | SL-06 changes `donate.js` but doesn't run `test_donate_browser.py` | **Fixed.** Added to SL-06's command. |
| I-1 | INFO | Reminder can't know a check "wasn't opened" | **Fixed.** Worded as advice (P12). |
| I-2 | INFO | `built_from` only moving up made Confirm-then-Undo outcomes depend on whether a rebuild was saved | **Fixed.** Pass-1 #8 disposition changed: `built_from` is the basis at Donate and never changes; each rebuild picks FR-03 or FR-05 from the record now; `record_state` never saves a rebuild (P5, P7). SL-04 tests "the same whether or not it was opened in between". |
| I-3 | INFO | Export named one stale check at a time | **Fixed.** All stale checks named in one refusal (P7); SL-04 test. |
| I-4 | INFO | Statement with a manual check: `open_check` vs `action: null` | **Fixed.** Statements answer `null` first (P5). |
| I-5 | INFO | Batches bounded by count only (25 × up to 120 s) | **Fixed.** About 20 s time budget per call; the cursor makes stopping early safe (P10); SL-05 test with the budget patched to 0. |
| I-6 | INFO | `IntegrityError` from a CHECK must be re-raised | **Fixed.** P6 looks the key up again and re-raises when no row is found. |
| Gaps | — | No tests for Reject→Undo or more than 200 checks | **Fixed** with M-1 and M-2. SC-13 group/segments and SC-10's page message stay server-level (accepted in pass 1). |

Exit check after pass 2: two MAJORs were fixed in the plan; pass 3 (the last allowed) verifies them.

## Decision change (2026-11-27) and a new review series
The earlier pass-3 dispatch (delegations.log `subagent-review-plan-3`, 2026-11-17) returned no result: the round hit a
rate limit. The user then decided OD-5 (Trash deletes checks, as the spec says), OD-7 (`opened_at`, "Not opened" mark)
and OD-8 (worked-out values stay unchecked, marker in the check view, open-work goal). The plan was revised for these
(P1, P2, P4, P6, P7, P9, P12, P13, API, SL-01 – SL-07, matrix, OD list; new OD-11, OD-12) and a fresh pass, numbered 3
here, verified M-1/M-2 and the changes. Planner note made before review: deleting checks of already-trashed documents
inside 082 was dropped because `tests/test_document_split.py::test_sc07_…` pins that such a check survives later
migrations (OD-12).

## Pass 3 (2026-11-27)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-3b`). Read-only,
no tests run; gate and spec hash re-checked: match.
Verdict: **REVISE** (1 MAJOR, 3 MINOR, 4 INFO). M-1 holds; M-2 holds; OD-5 holds (with m-A, m-B); OD-7 holds; OD-8
partial (M-A).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M-A | MAJOR (verified: `extraction.py:3576-3578`, `:3597-3602`) | OD-8 detection misses bill values the app swapped in: new charges dropped for citing a due-now line while the saved header keeps them; FR-142 b with no carried amounts sets the amount due to the held new charges and writes no flag. Both would export `correct` | **Fixed.** P2 "printed-value test": a field counts as printed only when the run header holds it as `proposed` with a value converting exactly to the stored one (magnitudes); applied to receipt subtotal, bill new charges (`invoice_total` for an invoice) and amount due (`balance_due`/`amount_due` for an invoice), plus the existing `amount_due_worked_out` flag. SL-02 tests both cases, a bill printing both (`correct`) and a return receipt. Integration table and Risks updated. |
| m-A | MINOR (mechanism verified: `manager.py:1444-1448`) | `cleanup()` after every Trash clears the whole queue while model work runs | **Fixed.** `trash.cleanup(store, only=…)` processes only the `Donations/checks/<id>` paths just queued (P1); SL-01 test that a queued `extracted/<run>` stays queued after a Trash action. |
| m-B | MINOR (verified) | Trash then Restore forgets that a document was exported; it is pre-ticked again | **Documented, escalated.** P1 Restore bullet, docs/evals.md text (P13); new OD-13 (default: docs only). |
| m-C | MINOR (verified) | SL-01 misses tests that trash through `library_action` | **Fixed.** SL-01 adds `test_managed_library.py`, `test_text_index.py`, `test_recurring_bills.py` (48 passed at f5b43bb, 25 s, run by the planner). |
| I-1 | INFO | `worked_out` includes non-critical `total_deductions_minor` | **Fixed.** P2: intersected with `CRITICAL[kind]`. |
| I-2 | INFO | Trash cleanup removing the folder under the worker shows the wrong message | **Fixed.** P6 step 5 checks the row before choosing the message. |
| I-3 | INFO | Matrix FR-08 still lists Trash as a stale reason | **Fixed.** Reworded (pre-upgrade checks only). |
| I-4 | INFO | OD-9 and OD-12 shape SL-01 | Accepted; both in the OD list for sign-off before SL-01. |

Exit check after pass 3: one MAJOR fixed in the plan; pass 4 verifies M-A and the MINOR fixes.

## Pass 4 (2026-11-27)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-4`). Read-only,
no tests run; gate and spec hash re-checked: match.
Verdict: **REVISE** (1 MAJOR, 1 MINOR, 2 INFO). Pass-3 items: M-A partial (model path correct; engine path missed);
m-A holds in P1 (slice row stale, m-1); m-B, m-C, I-1, I-2, I-3 hold. Confirmed not falsely marked: printed receipt
subtotals, dining, gift-card and native-PDF receipts, engine bills' printed cells, FR-118, invoices.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| N-1 | MAJOR (verified: `extraction.py:1691-1706`) | The bill engine's one-piece FR-142 b writes the new charges into the saved header's `amount_due` as `proposed` with no flag, so the printed-value test passes and a worked-out amount due exports `correct` | **Fixed.** P2 `amount_due_minor` row: also worked out when the header's `amount_due` evidence cites only lines its `new_charges` cites; audit row cites `:1691-1702`; SL-02 test through the column engine (native-PDF bill fixture). |
| m-1 | MINOR | SL-01's file list still said plain `cleanup()` | **Fixed.** SL-01 names `trash.cleanup(store, only=…)` and the new parameter. |
| I-1 | INFO | A reused check id could lose its pages to Trash cleanup's race | **Accepted**, added to Risks (stale, donate again; no data lost). |
| I-2 | INFO | Older runs without header keys read as worked out | Accepted (safe direction, already in Risks). |

Exit check after pass 4: one MAJOR fixed in the plan; pass 5 (the last in this round) verifies N-1 and m-1.

## Pass 5 (2026-11-27)
Reviewer: claude / claude-opus-5-5 / fresh `general-purpose` subagent (recorded `subagent-review-plan-5`). Read-only,
no tests run; gate and spec hash re-checked: match.
Verdict: **PASS WITH MINORS** (no BLOCKER, no MAJOR). Pass-4 items: N-1 holds (engine's one-piece case cites the same
line for both fields, `extraction.py:1680-1697`; three-piece caught by the flag); SL-02 fixture feasible
(`tests/bill_engine_fixtures.py:232` `total_pages()`); m-1 holds; I-1 holds.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| m-1 | MINOR (verified, not run) | The evidence-subset rule can mark a printed amount due `unchecked` when the reading cites one line for both new charges and amount due | **Accepted (safe direction), named in Risks** "Worked-out detection". Narrowing by the line's label is left to the implementer only if a test shows it matters. |

Exit check after pass 5: no BLOCKER or MAJOR remains. The plan is ready for the user's decisions on the open ODs and
then plan approval.
