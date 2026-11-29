```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 200818a
end_head: bb53501   # the code commit; the handoff commit follows it
commit: bb53501
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_record_components_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
    note: "31 passed in 3m40s"
  - command: "the extended CR-3 test against the pre-fix document_v2.js (git stash of that file)"
    exit_code: 1
    note: "failed at the first new assertion: [] == ['Correct', 'Delete'] on the added row (the reviewer's finding); passes with the fix"
escalations: []
```

## Change (residual CR-3)
`src/home_manager/app/static/document_v2.js` `doc2RowCorrect`: for a receipt or bill (`record.items`) the rows it binds Correct/Delete to are now `shownRows(record.items)`, the renderer's own selection in `receipt.js` (the first 200 rows plus every added row), not `.slice(0, 200)`. The two files are classic scripts sharing one global scope (as `sourceButton`, `confirmCorrect` already are), so `shownRows` is reused, not copied. Statements keep `record.transactions.slice(0, 200)`; their rows have no added lines. `doc2RowSources` is statement-only and was left as is: it is the only other `.slice(0, 200)` consumer pairing rows by index.

## Regression test
`tests/test_add_missed_line_browser.py::test_cr3_a_line_you_added_past_the_two_hundredth_row_is_still_drawn_marked_and_the_rest_stay_capped` (extended; it seeds 242 read rows plus an added row at 243). It now also asserts: the added row has Correct and Delete, and a read row has Correct and Delete after its Find; correcting the added row's price to 0.75 through its Correct form persists (`receipt_items` row with `added_key`, one more `added_line:` chain version); Delete (confirm accepted) removes exactly that row and the read rows are unchanged (position, description, total compared before and after). It failed before the fix.

## Notes
- The row buttons are hidden until the record's Correct… is open, so the test opens it before each row action, as the SC-05 test does.
- One earlier combined run had `test_sc02_...` fail once; it passed alone and in the final combined run (31 passed), so I read it as a timing flake under load. Not investigated further.
