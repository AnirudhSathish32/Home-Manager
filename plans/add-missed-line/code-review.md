# add-missed-line: code review

## Round 1 (2026-11-29)
Reviewer: codex / gpt-6.1-sol (reasoningEffort high), T3 child, 2 read-only `explorer` helpers. Independence: model-family
(implementers: anthropic). Revision 9e4f316, diff ebc2d6f..9e4f316. Risk: HIGH (approved_plan_high_risk,
changed_files_over_limit, changed_lines_over_limit, sensitive_operation, sensitive_path 083). Reviewer ran
`tests/test_add_missed_line.py tests/test_migrations.py` (115 passed) and checked /tmp/aml-full.txt against the baseline.
Verdict: **REVISE** (1 MAJOR, 3 MINOR).

| # | Sev | Finding | Orchestrator check | Disposition |
|---|---|---|---|---|
| CR-1 | MAJOR (reproduced by reviewer) | Change/removal/Undo of an added line read the row in `Store.connection()` before any write lock, so two concurrent requests build their chain `previous` from the same stale row; Undo of one then reverts the other's committed price (`correct_item_fields` ledger.py:3379, `_set_added_item` :3686, `_undo_added_line` :3742; pay lines :3322/:3789) | Confirmed: `correct_item_fields` reads under `store.connection()` (deferred, WAL); only add uses `store.transaction()` | **Fixed** in SL-06 (3d338b7) |
| CR-2 | MINOR (reproduced) | Added-line DELETE and bill type/person PATCH return `self.record()` from inside the uncommitted connection, so the response shows pre-write state (ledger.py:1181, :3459) | Confirmed: `delete_item` returns `self.record` inside the `with` block | **Fixed** in SL-06 (3d338b7) |
| CR-3 | MINOR (inspection) | `receipt.js` renders `slice(0, 200)` rows (:234, :379), so an added line beyond row 200 is saved but never shown (FR-01) | Confirmed both slices | **Fixed** in SL-06 (3d338b7) |
| CR-4 | MINOR (inspection) | Count and unit price inputs of an added line's check get `provenance(..., None)` → "Read by model" (document_traces.py:198, bill :138) | Confirmed at :198 | **Fixed** in SL-06 (3d338b7) |

Round 1 fixes verified by the orchestrator: targeted server tests 325 passed, browser 27 passed; regression tests named in
plans/add-missed-line/handoffs/slice-SL-06.md.

## Round 2 (2026-11-29)
Reviewer: codex / gpt-6.1-sol (reasoningEffort high), T3 child, 0 helpers. Independence: model-family. Revision 200818a,
scope a3815c2..3d338b7 plus round 1 dispositions. Risk: HIGH. Reviewer ran the 8 new server regressions (8 passed; 8 failed
on a deleted temporary copy of a3815c2), 99 read-line/history/pay-stub tests (passed, 1 skipped), the rollback/savepoint
test and the CR-3 browser test. Verdict: **PASS WITH MINORS**.

| # | Result | Evidence / disposition |
|---|---|---|
| CR-1 | Resolved | All six entry points take `Store.transaction()` before reading; Undo's checks, chain snapshots, counted totals and splits inside the lock. |
| CR-2 | Resolved | Responses built after the transaction blocks (ledger.py:1198, :3461). |
| CR-3 | Partially resolved (MINOR) | `doc2RowCorrect` (document_v2.js:935) still bound controls by `slice(0, 200)` index, so an added row past 200 had no Correct/Delete. **Fixed** in SL-07 (bb53501): binds through `shownRows(record.items)`; CR-3 browser test extended (failed before the fix). |
| CR-4 | Resolved | document_traces.py:138, :199. |

Residual risk noted by the reviewer: the CR-1 race tests use a 2-second barrier timeout (they failed on the old code). Loop
exits after round 2: no BLOCKER or MAJOR. Codex budget: 2 of 3.
