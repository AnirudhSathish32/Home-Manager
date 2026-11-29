```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 8f05c58
end_head: a023a12   # the last code commit; the handoff commit follows it
commits:
  - 7e2961b   # R3-1, R3-3 and the review-status decision (ledger.py, docs/money.md, tests/test_add_missed_line.py)
  - a023a12   # R3-2 (document_v2.js, tests/test_add_missed_line_browser.py)
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_record_history.py tests/test_correction_preview.py tests/test_paystub_forms.py tests/test_bill_kinds.py tests/test_items.py tests/test_reread_links.py tests/test_dining_receipts.py tests/test_receipt_kinds.py tests/test_receipt_tax_codes.py tests/test_extraction.py tests/test_reextraction.py tests/test_finance.py tests/test_bill_printed_total.py tests/test_returns.py"
    exit_code: 0
    note: "1156 passed, 1 skipped (opt-in browser test in test_bills_ledger.py), 17:06. tests/test_returns.py added: it covers sale/return changes."
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_record_components_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
    note: "33 passed (3:55), run on the final tree (the commits only moved files into git)."
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_add_missed_line.py tests/test_add_missed_line_browser.py"
    exit_code: 0
escalations: []
```

## R3-1 (MAJOR): reading again brings back the stale item-sum warning
`Ledger.publish_receipt` (ledger.py ~831): after `refresh_paid`, inside the same transaction, it reads the stored `(line_total_minor, discount_minor)` of every row. When they differ from the reading's own items it calls `refresh_item_sum`; otherwise the reading's own issue stands. The comparison is what keeps a fresh reading with no added lines and no corrections storing exactly what it did before (including synthetic tests whose `issues` don't match their lines). It runs after `_replace_items`, the `kept or found_again` rewrite of `validation_json` (so the reading's issues and notes are in place first), `apply_corrections` and `add_lines_to_counted_total`. Order: the warning keeps the place the reading's own held, else goes last (refresh_item_sum's rule). Bills use the same function; they have no subtotal, so the check is a no-op for them (nothing to add or remove). `publish_income` and the other publication paths store no item-sum warning, so nothing changed there. docs/money.md "The item-sum warning" now says a reading again stores the warning worked out from the lines kept.

Tests (tests/test_add_missed_line.py, persisted `validation_json`):
- `test_r31_reading_the_same_document_again_keeps_the_warning_gone_for_an_added_line` (0.50 added, read again twice): failed before.
- `test_r31_reading_the_same_document_again_keeps_the_warning_gone_for_a_read_lines_price_correction` (40.50): failed before.
- `test_r31_a_reading_that_finds_a_line_again_and_keeps_one_you_added_takes_the_sum_of_the_lines_as_they_stand` (0.20 added; and a reading that no longer finds a line, with its kept-lines note): failed before.
- `test_r31_a_fresh_reading_of_a_short_receipt_with_nothing_changed_stores_the_readings_own_issues_exactly` (three issue orders, status unchanged): passes before and after, by design (it guards "stores what it stores today").

Two existing tests encoded the old behaviour and were updated, with a comment: `test_od3_a_reading_that_newly_finds_a_line_with_the_added_lines_amount_keeps_both_and_asks_you_to_check` and `test_od3_a_reading_whose_only_matching_line_was_found_before_adds_no_note`. They kept a read fee line and an added line of the same 0.50 amount, so the lines add to 51.00 against a 50.50 subtotal; a read-again now stores that warning (51.00 vs 50.50) instead of the reading's own text or `[]`. Their other assertions (no second note, status, row order) are unchanged. This follows the R3-1 decision (the warning reflects the lines as they stand), but a reviewer may want to confirm the 51.00 outcome is what the user wants for a deliberately duplicated amount.

## R3-3 (MINOR): sale-or-return change and its Undo
`_apply_correction` (ledger.py ~2845): after its final `validation_json` write and the splits refresh, it calls `refresh_item_sum` when any changed field is of kind `sale_type`. The Undo of a direction correction goes through the same function, so one call covers both. (The `apply_corrections` tail after a reading is covered by R3-1's publication refresh; `family_corrections.apply_to_view` calls the static `set_receipt_direction` on a family's view copy and was left as is: it doesn't hold the member's stored warnings.)
Test: `test_r33_a_return_change_signs_the_warning_and_its_undo_puts_the_sale_numbers_back` (0.20 added; Return gives "(-50.20 USD) ... (-50.50 USD)", Undo gives the sale numbers, and a receipt whose lines add up stays clean): failed before.

## Review-status decision
`refresh_item_sum`: when the warning is added (mismatch and no old warning) and `review_source != 'user'`, it sets `review_status='needs_review', review_source=NULL`, as `refresh_paid`. Removing or updating the warning never changes status; a user-confirmed record keeps it. As in `refresh_paid`, no `review_events` row is written. Docstring and docs/money.md item-sum bullet updated (the "review status left as it is" text now states the one exception).
Tests: `test_sl10_a_warning_added_back_to_an_automatically_verified_receipt_sends_it_to_review_and_removing_it_changes_no_status` (failed before) and `test_sl10_a_receipt_you_confirmed_keeps_its_status_when_the_warning_comes_back` (passes before and after: the status already stayed).

## R3-2 (MINOR): Correct… keep-open after a record switch
`doc2AddLineForm` (document_v2.js ~903): captures `state.segment` before the POST; after it, `stillShown()` = `doc2 === state && state.segment === segment && state.type === type && state.recordId === record.id`. The form close, the keep-open decision and the reopen/focus all require it. The segment is checked as well as the record because a late reload of the old record can set `state.recordId` back; the chip click changes `state.segment` at once. The toast, the Undo and `doc2Changed(state)` are unchanged. ui-ux-pro-max loaded; no visual change (focus is no longer moved onto a record the user didn't act on). docs/ui.md "Screen rules" unaffected.
Test (deterministic): `tests/test_add_missed_line_browser.py::test_r32_switching_records_while_the_refresh_after_an_add_is_pending_does_not_open_correct_on_the_other_record`. A two-receipt file (the fixture of test_browser.py's split test); Playwright route interception holds the `GET /api/documents/{id}` refresh after Save, TOWN BAKERY is chosen, then the request is released; Correct… on the other record must stay `aria-expanded=false` and Add must not hold focus, and the added line is read back by SQL on the first receipt. Failed on the pre-fix JS (`aria-expanded` not false), passes now.

## Notes
- Don't run `pkill -f pytest ...` from the same shell: it matched its own command line and killed the call (one edit was lost and redone; the final tree was tested).
- Not run: the full suite (orchestrator's job).
