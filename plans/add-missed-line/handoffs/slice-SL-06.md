```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: a3815c2
end_head: 3d338b7   # the code commit; the handoff commit follows it
commit: 3d338b7
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_record_history.py tests/test_correction_preview.py tests/test_paystub_forms.py tests/test_bill_kinds.py tests/test_items.py tests/test_reread_links.py"
    exit_code: 0
    note: "325 passed, 1 skipped (opt-in browser test) in 5m40s"
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_record_components_browser.py"
    exit_code: 0
    note: "27 passed in 2m53s"
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py src/home_manager/finance/document_traces.py tests/test_add_missed_line.py tests/test_add_missed_line_browser.py"
    exit_code: 0
  - command: "new tests against the pre-fix src/ (git stash of src/): 8 failed; against the fix: 8 passed. CR-3 browser test failed without the receipt.js change, passes with it"
    exit_code: 0
escalations: []
```

## What changed, per finding
| Finding | Change | Regression tests |
|---|---|---|
| CR-1 | `correct_item_fields`, `correct_line`, `correct_income_line`, `remove_pay_line`, `delete_item` and `undo_corrections` now open `with self.store.transaction(), self.store.connection() as db:`, so the write lock (BEGIN IMMEDIATE) is taken before the first read. The added-line lookup, validation, the "changed again since" check, the chain's `previous`, the counted-total move and the writes are one locked transaction, as in `add_item`/`add_pay_line`. I wrapped the whole public function, not only the added branch: read-line behaviour is unchanged except that the lock is taken first (each of those paths writes anyway; an exception still rolls everything back). | `tests/test_add_missed_line.py::test_cr1_a_price_change_and_a_name_change_racing_on_an_added_line_both_land_and_each_version_starts_from_the_one_before`; `::test_cr1_an_undo_racing_a_change_never_puts_back_a_value_another_change_committed`; `::test_cr1_two_changes_racing_on_an_added_pay_line_both_land_and_an_undo_racing_a_change_never_loses_it`; `::test_cr1_two_price_changes_racing_on_a_counted_bills_added_line_keep_the_total_the_sum_of_its_lines` |
| CR-2 | `delete_item` returns `self.record(...)` after its `with` block (the read-line path moved into an `else`); `correct_line` builds `{"record": ...}` after the block too, and its read-line half is now `_correct_read_line` (same statements, no behaviour change). | `::test_cr2_deleting_an_added_line_answers_with_the_record_after_the_delete`; `::test_cr2_changing_an_added_bill_lines_type_and_person_answers_with_the_line_as_stored` |
| CR-3 | `receipt.js`: `shownRows(rows)` keeps the first 200 rows (the cap, from commit 656c1c5, keeps a long statement light) plus every row with `added` true, in position order. Used in `billLines` and `ledgerRows`; the footnote reads "Showing {drawn} of {all} rows.". Rows are drawn by `row.position`, not index, so the mapping is unchanged. No new markup, text nodes only. | `tests/test_add_missed_line_browser.py::test_cr3_a_line_you_added_past_the_two_hundredth_row_is_still_drawn_marked_and_the_rest_stay_capped` (opt-in `--browser`; 240 read lines copied in by SQL because the fake model can't read that many) |
| CR-4 | `document_traces.py`: the count/quantity and unit-price inputs of the receipt `unit_line` check and the bill `product` check use `added_provenance(db, row, item) or provenance(...)`, the same manual provenance the line total gets. | `::test_cr4_the_count_and_unit_price_of_an_added_lines_check_are_entered_by_you_and_a_read_lines_are_read_by_the_model`; `::test_cr4_the_quantity_and_unit_price_of_an_added_bill_lines_check_are_entered_by_you` |

## Notes
- The race tests (`race()` helper) hold two threads at `Ledger._set_added_item` / `_set_added_pay_line` with a `threading.Barrier(2)`. Without the fix both reach it having read the same row. With the fix the second thread is blocked on the write lock, so the barrier times out (2 s, no sleeps) and the first goes on. Each test asserts the chain is unbroken (each version's `previous` equals the version before's `value`) and the row equals the chain's last value. The tests take about 2 s each with the fix.
- `ui-ux-pro-max` was loaded before the `receipt.js` change; no visual change.
- Not run: the full suite (orchestrator). The validation report's two defects were left alone, as instructed.
