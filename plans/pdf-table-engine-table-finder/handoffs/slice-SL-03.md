---
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 6e85c972fd0ca00569d9f4e3572cc0060fe7f2ae
end_head: "the handoff-only commit that follows f849bac9f0075c78a2c9d55ed6b2cc9a01489c5a (see git log)"
commit: f849bac9f0075c78a2c9d55ed6b2cc9a01489c5a
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_unchanged.py -q"
    exit_code: 0   # 12 passed in 770 s (4 guard tests of the real capture + 8 self-tests of the sorting). An earlier run failed on a name clash in the test (`shown`), fixed, no code change.
  - command: ".venv/bin/python -m pytest tests/test_pdf_layout.py tests/test_pdf_imports.py tests/test_table_engine.py tests/test_table_engine_generator.py tests/test_paystub_engine_generator.py tests/test_bill_engine_generator.py tests/test_receipt_engine_generator.py tests/test_investment_engine_generator.py -q"
    exit_code: 0   # 1969 passed, 120 skipped (the generator files recorded by their record tests), 1268 s; unedited
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py tests/test_table_engine_record.py tests/test_statement_rebuild.py tests/test_layout_consumers.py -q"
    exit_code: 0   # 178 passed; run because SL-03 touched src (the statement path)
  - command: ".venv/bin/python -m ruff check src"
    exit_code: 0
escalations: []
src_change: "yes, one category (e) defect: extraction.py, 3 lines (see below). Nothing else under src/."
categories: {a: 1474, b: 0, c: 18 (9 files), c_prime: 0, d: 0, e: 0 (after the fix; 15 before), f: 0, bstop: 0, old_reader_differences: 0}
---

# SL-03: the unchanged guard (SC-198)

No STOP: no header value or status difference (b), no (f) on a (c) file. One category (e) defect was found and fixed in SL-02's code (below).

## What was built
`tests/test_table_finder_unchanged.py` (P10). It records the same synthetic files as `tests/table_finder_baseline.py` does, by calling that script's own capture functions on the
changed code (`new_fixtures`, `named`, `capture_generated`, `capture_old_readers`; `tfb.capture` is wrapped to keep, per file, id -> the words the id resolves to through the saved
layout), compares with `tests/table_finder_data/baseline.json` field by field and sorts every difference mechanically (letter of P10, no reclassifying). It prints the report
(`capsys.disabled()`, so `-q` shows it): per-sub-kind counts of (a), and each (b), (c), (c'), (d), (e), (f), bstop item with file, field, baseline and new value; a (c') item also
prints the words the baseline ids and the new ids resolve to. The capture takes about 13 minutes; it runs once per session.
- Tests: step 1 (every file's saved layout sha256 and `PDF_VERSION` equal, so do the four new fixtures and the three ST-FAULT files; 694 files captured), `pdf_layout.py` has no `git diff`
  against START_HEAD `d6f72ed` (skipped with a reason outside a checkout holding it), step 2 (no (e), (f) or header value / status difference), step 3 (CH-6: `analyze_legacy` rows, tables
  and issues on 15 fixtures + 200 generated files, `rebuild` on S, the `table_readers` counts, PDF import's "not a transactions table" entries for S + DAILY: **0 differences**), and 8
  self-tests of the sorting on hand-edited captured pairs (header value and status stop; evidence-only (b); (e) vs (f); (c) only on a grid-carrying file; (c') prints the words and refuses a moved
  value; (d) is only the two notes on a statement; a changed reading is never expected).
- Compared: S, S + DAILY, W, BL-UTIL, RC-ONLINE, IN-BROK, PS and every file of the five generators (bill 120, receipt 120, investment 120, paystub 120, statement 200). Not compared past their
  reading: CF-GRID, CF-LABEL, TX-1099, LN-GRID and ST-FAULT-RIGHT / -BAL / -DIR (they change on purpose, SC-190 – SC-193; the baseline also holds them under ch5.named / ch3). CH-7 is SC-196's.
- No generated file was `raised` in either capture.

## The category (e) defect and its fix (the only `src/` change)
Before the fix the guard reported 15 (e) differences, all `result.rows.<i>.cell_evidence`: the saved row of S (6 rows), S + DAILY (6) and W (3) held `{}` in the baseline and the key was
absent after SL-02 (these files have no (c) difference, so (e)). Cause: SL-02 deleted the branch of `extraction.run` that, on a text PDF with a printed grid, ran `anchor_rows` and gave
`cell_references` one `{}` per row (`if cell_references: row["cell_evidence"] = reference`). Fix, `src/home_manager/documents/extraction.py` (3 lines after the `if cell_references:` loop):
`elif classification.document_type in ("bank_statement", "credit_card_statement"): for row in result["rows"]: row["cell_evidence"] = {}`. S, S + DAILY and W then equal the baseline's whole
`result`, `evidence_links` and `rows`. Every consumer reads `cell_evidence` with `?.` / `.get`, so nothing behaves differently; the key is kept only for the saved shape.
Caveat for the orchestrator: the baseline's `{}` came from the grid's presence. The fix gives `{}` to every bank / card statement row (also a scanned one, which had `{}` or references from vision
tables); a tax form or other text PDF that used to get `{}` (TX-1099's three rows, a changed-by-design fixture) now gets no key. Neither is in the oracle.

## Passing categories (the full list the test prints; counts are exact)
Runs: 1492 differences in CH-5: (a) 1474, (b) 0, (c) 18 on 9 files, (c') 0, (d) 0, (e) 0, (f) 0, bstop 0; CH-6: 0.

**(a) expected, 1474** (every one: baseline value -> new value, all of them the printed grid going; `grid_tables` baseline `["page-1-layout-table-1"]` (or the page's table ids) -> `[]`):
| group | printed grid ids gone | `reported_tables` key gone (its only entries were grid ids; content keys `["lines","reported_tables"]` -> `["lines"]`) | headings sentence gone (True -> False; no engine or vision table in context) |
|---|---|---|---|
| named (S, S + DAILY, W: 3 requests each; BL-UTIL, IN-BROK, PS, RC-ONLINE: Classification, 1 each) | 13 | 13 | 3 (S, S + DAILY, W: the BankStatementSummary request) |
| generated bill | 32 | 32 | 0 |
| generated investment | 108 | 108 | 0 |
| generated paystub | 115 | 115 | 0 |
| generated receipt | 80 | 80 | 0 |
| generated statement | 334 | 334 | 107 (77 BankStatementSummary, 30 CreditCardStatementSummary) |
No engine kind's summary kept the sentence it had with a table in context; none lost it with one (the guard says the sentence must be present exactly where the baseline had it **and** the request's non-grid `reported_tables` is non-empty).

**(b) header evidence / references: 0.** S, S + DAILY, W and all 200 generated statements have no difference in `result.header`, `summary_cell_evidence` or the statement's locators or evidence link (G3's
evidence / reference difference did not occur on these fixtures; I did not look into why).

**(c) FR-202 request shape, 18 items on 9 generated statements** (the same nine files have no other difference in their record, notes, links or ledger rows). Baseline -> new:
| file | field | baseline | new |
|---|---|---|---|
| generated/statement/case105 | requests[2] Transactions line ids | 67 ids: page-1-layout-line-1 … page-2-layout-table-1-row-15 | 80 ids: page-1-layout-line-1 … page-2-layout-table-1-row-28 |
| case105 | requests[3] Transactions | 23 ids: page-2-layout-table-1-row-16 … page-3-layout-line-8 | 10 ids: page-2-layout-table-1-row-29 … page-3-layout-line-8 |
| case112 | number of Transactions requests | 2 | 1 |
| case112 | requests[2] Transactions | 67 ids: page-1-layout-line-1 … page-2-layout-table-1-row-17 | 76 ids: page-1-layout-line-1 … page-2-layout-line-28 |
| case143 | requests[2] Transactions | 56 ids: … page-2-layout-table-1-row-4 | 80 ids: … page-2-layout-table-1-row-28 |
| case143 | requests[3] Transactions | 32 ids: page-2-layout-table-1-row-5 … page-3-layout-line-6 | 8 ids: page-2-layout-table-1-row-29 … page-3-layout-line-6 |
| case156 | number of Transactions requests | 2 | 1 |
| case156 | requests[2] Transactions | 68 ids: … page-2-layout-table-1-row-20 | 71 ids: … page-2-layout-line-25 |
| case158 | requests[2] Transactions | 67 ids: … page-2-layout-table-1-row-27 | 80 ids: … page-3-layout-table-1-row-5 |
| case158 | requests[3] Transactions | 22 ids: page-2-layout-table-1-row-28 … page-3-layout-line-17 | 9 ids: page-3-layout-table-1-row-6 … page-3-layout-line-17 |
| case169 | requests[2] Transactions | 57 ids: … page-2-layout-table-1-row-5 | 80 ids: … page-2-layout-table-1-row-28 |
| case169 | requests[3] Transactions | 32 ids: page-2-layout-table-1-row-6 … page-2-layout-line-40 | 9 ids: page-2-layout-table-1-row-29 … page-2-layout-line-40 |
| case172 | requests[2] Transactions | 56 ids: … page-2-layout-table-1-row-18 | 80 ids: … page-3-layout-table-1-row-7 |
| case172 | requests[3] Transactions | 27 ids: page-2-layout-table-1-row-19 … page-3-layout-line-12 | 3 ids: page-3-layout-table-1-row-8, page-3-layout-table-1-row-9, page-3-layout-line-12 |
| case22 | requests[2] Transactions | 66 ids: … page-2-layout-table-1-row-26 | 80 ids: … page-3-layout-table-1-row-2 |
| case22 | requests[3] Transactions | 60 ids: page-2-layout-table-1-row-27 … page-4-layout-line-11 | 46 ids: page-3-layout-table-1-row-3 … page-4-layout-line-11 |
| case28 | number of Transactions requests | 2 | 1 |
| case28 | requests[2] Transactions | 64 ids: … page-2-layout-table-1-row-26 | 65 ids: … page-2-layout-line-29 |
The rows requests are cut at 80 lines (`chunks`) instead of the grid-sized chunks (`paystub_chunks`); the three files whose second chunk disappeared now fit one call. No record, note ("too long to read in one call" does
not occur), row, direction, status or ledger difference follows in any of the nine. Their Classification and summary requests have the same line ids. (A request's `grid_tables` was empty for case28's 1-line second chunk; (c) is read at the file level: the file's requests carried the grid.)

**(c') consequences on a (c) file: 0.** The nine (c) files have no evidence difference, so there are no old / new line-id word texts to list. The test prints them when one appears (self-tested).
**(d) H6 notes gone: 0.** No compared file's `notes` differ at all, so no grid-row coverage note went (and no "too long to read in one call" note changed).
**(e), (f), (b) STOP: none** after the fix.

## Notes for later slices / the orchestrator
- The baseline JSON stores request line ids, so (c) prints exact first / last ids; it cannot print the lines' text (the saved layouts are only hashes); (c') reads texts from the changed run's saved layout (the baseline's hashes equal them).
- SL-04, SL-07 and the Final verification re-run `tests/test_table_finder_unchanged.py -q` (about 13 minutes by itself, it records 694 files and the old reader).
- `docs/open-work.md` still shows another session's uncommitted edit; not staged.
