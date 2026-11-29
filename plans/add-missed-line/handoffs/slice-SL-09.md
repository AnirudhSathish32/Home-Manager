```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: eef1e27
end_head: 09b5f5b   # the code commit; the handoff commit follows it
commit: 09b5f5b
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_record_components_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
    note: "run 1: 32 passed (3:48); run 2: 32 passed (3:48); run 3: 32 passed (3:47). All three on the final tree."
  - command: ".venv/bin/ruff check tests/test_add_missed_line_browser.py"
    exit_code: 0
escalations: []
```

## Cause
`test_sc02_sc01_sc05_sc06_...` clicked History Undo on "Removed line: Bag fee" and then waited for an "Added line: Bag fee" row to be visible. That row already exists from the original add, so the wait passed at once and the SQL assertion `added(...) == [("Bag fee", 75)]` could run before the Undo request committed (`assert [] == [('Bag fee', 75)]` under load). A test bug, not a product bug: the history list is redrawn only after the Undo request returns, so a redraw is a valid signal.

## Change (tests/test_add_missed_line_browser.py only, ~line 160)
Count the `#doc2-history .history-row` rows before the click, click Undo, then `expect(history).to_have_count(before + 1)` (the undo adds its own entry; nothing is removed from the list). No sleeps; the SQL assertion follows unchanged. No product code touched.

## Scan of the rest of the file (same pattern: a wait already satisfied before the action)
Checked every wait that precedes a SQL assertion in all five tests (lines 74, 105, 119, 126-128, 147-148, 155-158, 196-199, 212-216, 225-228, 265-268, 290-292, 320-328, 368-394). Each waits on state that is new after the action (a new row, a count change, a new history label or a changed amount), so none needed a change. Two spots I left alone, as they are not the same pattern:
- `test_sc08` (~line 289-292): after `Save.dblclick()` the wait is `tr[data-added]` count 1, and the "one row, one chain row" asserts then run. A second request, if the product let one through, could in principle land after them. The count-1 wait is not satisfied by earlier state, and the product guards the double submit, so I did not add a wait.
- Absence checks right after `open_document` (lines 167-168, 98, 124) pass trivially if the page is not drawn; `open_document` waits for `#doc2-steps li`, which is drawn with the decision area.

## Other intermittent failures
None seen: 3 of 3 runs passed in full (32 tests each). I could not identify the 2 tests that failed in the orchestrator's first run; none of the three runs here reproduced a failure.
