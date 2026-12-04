---
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: f735f230ed1a0ecaa38bda5bfbe664d19f03eb23
end_head: "the handoff-only commit that follows fe6e10f5bdd67ac7df800acec23324e11da25d9c (see git log)"
commit: fe6e10f5bdd67ac7df800acec23324e11da25d9c
checks:
  - command: '.venv/bin/python -m pytest tests/test_table_finder_record.py -k "pcheck or sc190 or sc191 or sc192 or sc193 or sc197 or retry or duplicate or restart or recovery" -q'
    exit_code: 0   # 29 passed
  - command: ".venv/bin/python -m pytest tests/test_layout_consumers.py tests/test_statement_rebuild.py tests/test_table_engine_record.py tests/test_investment_confirmations.py tests/test_tax_lots.py tests/test_investments.py tests/test_provenance.py tests/test_extraction.py tests/test_paystub_cleanup.py tests/test_paystub_engine_record.py tests/test_bill_engine_record.py tests/test_bill_split.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_investment_engine_record.py tests/test_vision_indent.py tests/test_pdf.py tests/test_bill_account_holder.py tests/test_bill_printed_total.py tests/test_dining_receipts.py -q"
    exit_code: 0   # 1339 passed (final run, after every edit)
  - command: "git diff --quiet f735f230ed1a0ecaa38bda5bfbe664d19f03eb23 -- tests/table_finder_data/baseline.json src/home_manager/documents/pdf_layout.py"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src"
    exit_code: 0
escalations: []
g16_cf_label_cross_checks: 1   # holds; CF-GRID now 2 (SC-190 step 4)
---

# SL-02: no printed grid in a prompt, no anchoring on it, notes removed, version v61

No STOP. G16 holds (CF-LABEL `cross_checks` 1, CF-GRID 2). The first run of verification command 2 (before the contract-listed test edits had been made) failed exactly 13
tests: the six edit-table tests and the seven R-B1 pins (the pins in `test_sc110…` and `test_sc146…` sit on lines 249 and 330). After the edits all 13 pass and the final full
run of command 2 is 1339 passed. No failure outside the edit table and the seven pins; none of the accepted pre-existing failures
(`baseline-failures.txt`: agent, engine-worksheet, tax-engine, ... tests) is in these 20 files, so there were no pre-existing failures to tell apart.

## `src/` (P2 – P4)
- `documents/layout_context.py`: `context_tables(evidence)` (new): a non-native page's `vision_tables.tables`, nothing for a native page, flat readings as `evidence_tables`
  gave them. `project_page`, `evidence_lines`, `evidence_tables`, `viewer_context` unchanged (FR-203, G9).
- `documents/extraction.py`: `reported_tables` and `without_printed_tables` deleted; every call (`run` classification, `read`, `on_invoice`, the `InvoiceBill` retry,
  `pay_tables_of`) reads `context_tables`; `anchor_paystub` and `read` compare `source == "pay_engine"` only; the headings sentence goes with `summary_context`
  (`if summary_context:`, G2); the generic `anchor_summary` / `anchor_rows` branch is gone; `missed_rows` no longer anchors and lost its `tables` parameter; the two grid-row
  notes (the whole `if header is not None:` block) are gone (H6); `EXTRACTION_VERSION = "typed-extraction-v61-no-printed-grid"` (G15). Two stale docstring phrases
  updated.
- `documents/reasoning.py`: `interpret` uses `context_tables`.
- `documents/native_values.py`: `anchor_rows` / `anchor_summary` are no-op shims (`(list(rows), [{} for _ in rows])`, `(header, {})`); `reference` stays; `ROLES`,
  `SUMMARY_ROLES`, `column` deleted (nothing imports them).
- `pdf_layout.py` and `tests/table_finder_data/baseline.json` untouched (`git diff --quiet` against START_HEAD).

## Tests
- Contract-listed edits (6): `test_layout_consumers` ×3 (the two anchor tests now assert the values stand as given with `refs == [{}]` / `{}`; the pay stub's loop drops
  Classification from the `pdf_text` assertion, asserts C-no-grid on it, and keeps the `pdf_text` label only on requests 1 and −1, which hold the pay engine's table);
  `test_statement_rebuild` ×2 (`fixed == header`, `references == {}`; amounts `[36, 38, -38, 150000, -50000, 38]`, comment changed); `test_table_engine_record` ×1 (same
  amounts, docstring).
- R-B1 pins (7), version string or `LIKE` prefix only: `test_bill_account_holder.py:311`, `test_bill_printed_total.py:367`, `test_bill_engine_record.py:249`,
  `test_receipt_engine_record.py:330`, `test_investment_engine_record.py:884`, `test_vision_indent.py:444` (v61 string), `test_dining_receipts.py:758` (`LIKE 'typed-extraction-v61%'`).
- `tests/test_table_finder_record.py`: 16 new tests besides the 13 P-checks: SC-190 (main, variant b, variant c), SC-191, SC-192 (RIGHT / BAL / DIR, and the missed-row
  pass), SC-193, SC-197 (version + extract again ×2, kept_reviewed, no migration), and the retry, duplicate-capture, restart and engine-fault-recovery variants. They carry the
  C-no-grid, C-no-anchor (spies on the shims plus the five forbidden notes and the two grid-row notes), C-cited, C-docs and C-ledger helpers (`Filed`, `assert_*`).

## Contract wording that did not match the code (expected values untouched; for the orchestrator)
1. **SC-191 step 4 (`GET /api/provenance/tax_form/{id}` for box 2a → page 1, lines `[row-3]`) is not met by `provenance.py` today.** `_extraction` reads
   `result["header"][field]`, and a tax-form box is a row, so `field=2a` answers `page: None, lines: []` (and tax forms are not in `RECORD_TABLES`, so no evidence-link
   fallback). It is not caused by SL-02 (no `provenance.py` change is in this slice's file list). The test asserts what holds: the box's saved locator is
   `["page-1-layout-table-1-row-3"]` with the row's text as quote. Needs a decision: a small `provenance.py` change (SL-06 touches that file; or SL-07), or a spec/contract
   amendment of step 4.
2. SC-191 step 2 says publication `record_type` `investment_tax_form`; the publication's `record_type` is `tax_form` (the run's `document_type` is `investment_tax_form`).
   The test asserts both as they are.
3. SC-190 step 6 says the account holds the two trades' holdings `proposed`; an ETF / stock buy adds no `holdings` row today (the treasury tests assert holdings). The test
   asserts the account's `confirmations` (one, `proposed`, both trades' amounts 250495 and 240200) and `current` None.
4. SC-197 step 3's "rows identical (ids included, `updated_at` excepted)": `investment_events.created_at` also differs between the runs (the rows are rewritten with the
   same ids). The comparison ignores `created_at` as well as `updated_at`; everything else, ids included, is equal.
5. SC-190 variant (c): the error reads `trades.0: the amount is not printed in its cited evidence`; it names trade 1 (`trades.0`), not the number `2,540.95`. Asserted so.

## Open issues
- `docs/open-work.md` still shows another session's uncommitted edit; not staged.
- The two pre-existing `ruff` import-order findings in `tests/test_table_finder_record.py` / the SL-01 files are not fixed here (the repo's tests don't follow isort).
- Each full run of verification command 2 takes about 20 minutes.
