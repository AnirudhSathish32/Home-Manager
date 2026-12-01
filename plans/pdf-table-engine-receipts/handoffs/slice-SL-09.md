```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9c4454b909aa1b98af4a179446af167aef68a97d
end_head: 690d166d7b60c1511d1fe22197f2f1897feefaba   # the code commit; the handoff commit follows it
commit: 690d166d7b60c1511d1fe22197f2f1897feefaba
changed_files:
  - src/home_manager/app/static/document_v2.js
  - src/home_manager/app/static/receipt.js            # not in the plan's file list; see "Deviation"
  - tests/test_receipt_engine_browser.py              # new: 3 opt-in browser tests
  - docs/ui.md                                        # the notes sentence and Find on a PDF receipt
checks:
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_receipt_engine_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py -q"
    exit_code: 1     # 23 passed, 1 failed: tests/test_document_v2_browser.py::test_document_page_states_find_correct_and_decide (fails without this slice's source changes too; see below)
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_receipt_engine_browser.py -q"
    exit_code: 0     # 3 passed (rerun after the last edit)
  - command: ".venv/bin/ruff check tests/test_receipt_engine_browser.py"
    exit_code: 0
escalations: []
```

## What the commit holds
- **Notes (P10).** `document_v2.js` lists `details.notes` for a receipt too, in the existing `.doc2-notes` list (kept from the earlier worker's edit, comment cites FR-155/160/163).
- **Find (FR-166, SC-158 step 5): a deviation from P10, which says no other JS change.** Row Find on a PDF receipt lit nothing. An item's `cell_evidence.amount.cell_id` is the engine's own id (`page-1-items-1-row-1-cell-1`) and a total's is `page-1-layout-line-10-total`. The viewer's layout has neither, so `highlight` fell through to the Text tab with nothing selected.
  - `receipt.js` adds `citedTargets(cell, fallback)`: the cell id when it is a layout table cell (`-layout-table-`), else `fallback`.
  - The row's Find falls back to `row.line_ids`, so Burger lights both lines.
  - `document_v2.js`'s field Find (the total) falls back to the cell's `word_ids`, so it lights `61.92` only.
  - Layout-table cells behave as before. No money work, no markup or style change, so I did not run the `ui-ux-pro-max` scripts. The CSP and "no framework" rules are untouched.
- **docs/ui.md** `sourceViewer` row: receipts' notes, and that Find on a PDF receipt row lights its lines and the total's Find lights the word.
- **Tests (new file, 3, opt-in).** Kept the earlier worker's file and fixed it.
  - SC-155 step 2: the Printing row reads `Quantity: 120 · Unit price: 0.085`, with no precision issue.
  - SC-158 step 5: this was the failing test. Native PDF evidence lights polygons in the Image overlay, not `.sv-line`. Asserts are now the lit words: Burger (`Burger 14.50`, `No onions`), the B tax line (has `1.73`, not `1.01`) and the total (exactly `61.92`).
  - Notes: RC-ONLINE, GROC-STRAY and ONLINE-QTY each list their stored notes in order; a clean RC-GROC has no list. Removed an unused import and the debug prints.

## Notes for the orchestrator
- `tests/test_document_v2_browser.py::test_document_page_states_find_correct_and_decide` fails (the correction preview row never appears). I reversed my `src` diff and it still failed, so it is not caused by this slice. It is not in `baseline-failures.txt`, and I did not investigate it further.
- The full suite was not run, by instruction.
