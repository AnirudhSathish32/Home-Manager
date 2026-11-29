```yaml
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: c116adb
end_head: 37ce009   # the code commit; the handoff commit follows it
commit: 37ce009
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_donate_from_viewer_browser.py tests/test_record_components_browser.py \"tests/test_bill_kinds_browser.py::test_sc46_sc46e_phone_the_rows_under_a_bills_lines\""
    exit_code: 0
    note: "31 passed in 3m40s (3 new tests; run once against the finished tree)"
  - command: "bash -c 'grep -q \"Add a line\" docs/ui.md && grep -q \"Added by you\" docs/ui.md && git diff -U0 e492817 -- docs > /tmp/aml-docs.diff && ! grep -qE \"^-#{1,4} \" /tmp/aml-docs.diff'"
    exit_code: 0
  - command: ".venv/bin/ruff check tests/test_add_missed_line_browser.py tests/donation_fixtures.py"
    exit_code: 0
escalations: []
```

## What was built (SL-05, the document page)
`ui-ux-pro-max` was loaded first (`--domain ux` searches: "inline add row form table", "prevent double submit" matched; "undo in history list" found nothing, so general guidance and the repo's own toast/Undo pattern were used); MASTER.md, `pages/document.md` and docs/ui.md "Screen rules" followed (no inline script/style, tokens only, no framework).
- `document_v2.js`: `doc2AddLine` (`#doc2-add-line`, a secondary button; `doc2-row-edit` on receipts and bills, so CSS shows it only while Correct… is open), `doc2AddLineForm` (`#doc2-add-line-form`: receipt Item/Line total/Qty/Unit price, bill Line/Amount/Line holder, pay stub Description/Group/This period/Year to date, each with Why; one key per opened form from `crypto.getRandomValues`, kept across a failed save; Save disabled while saving; a refusal shows the server's message in a `role="alert"` and keeps the values; success closes it, shows "Line added." with Undo, redraws via `doc2Changed`; Esc and Cancel close it and focus the button), `doc2AddLineSync` (hidden on an earlier version, in Trash, and on a confirmed pay stub until Correct… is open; called from `doc2Steps` and from the decision's `onOpen`/`onClose`; removes the form by id only, so a read pay line's open Correct form stays), `doc2ShowRowEdits(false)` closes the form with the row forms, `doc2History` passes `onUndo` only on the latest version, not in Trash and not on a rejected record, and asks first (`confirmAction`) on a record you confirmed. Not drawn on a rejected record. The pay stub control sits after the breakdown parts, so it also shows under "The stub's individual lines weren't read…".
- `receipt.js`: `addedMark()` ("Added by you", `.doc2-added`) and `tr[data-added]` in `receiptCell`/`ledgerRows`, `billLines` and `paystubBreakdown`; **Remove** (`.doc2-row-remove`, asks first) on an added pay line only, `DELETE /api/paystubs/{id}/lines/{position}`.
- `trace.js`: `undoToast(message, undo, redraw)` lifted out of `confirmCorrect` to one top-level helper (both call sites pass `onChange`; Correct's toast unchanged); `historyList` gains `onUndo` and renders an added line's entry as its label plus the server's summary (`from → to` for a change only), with `.history-undo` on the entries whose `undoable` is true.
- `style.css`: `.doc2-added`, `.doc2-add-line`, `.doc2-add-form` (auto-fit grid, one column at 390), `.history-undo`; tokens only.
- Docs: docs/ui.md "The document page" (Add a line, Added by you, History Undo; no heading changed), `design-system/home-manager/pages/document.md`.
- Tests: new `tests/test_add_missed_line_browser.py` (3 tests, one `document_server` seed each): SC-02 on a confirmed receipt (hidden until Correct…, marked row, one DB row, History Undo asks, Cancel changes nothing), SC-01 (marked row, History entry, read again through `manager.start_extraction(..., force=True)` with the same stubbed answers → the line once and no new chain row), SC-05 (price corrected from the row, Delete asks and Cancel keeps it, removal in History, History Undo of the removal), SC-06 (no control on the rejected receipt or the earlier version), SC-04 (bill line with line holder, pay stub Taxes line, both marked), pay line Remove asks first, FR-01 on a confirmed pay stub (hidden until Correct…; a read line's open Correct form and `aria-expanded="true"` survive closing Correct…), SC-08 (400 with no description keeps the form and values, Esc focuses Add a line, Confirm ends ≤ 768 at 1366×768 with the form open, no horizontal scroll at 390/768/1440, Save double-clicked → one row), no page errors or CSP violations. End states are read back by SQL.
- `tests/donation_fixtures.py`: `record_receipt` also returns `"outputs"` (the stubbed answers) so a test can read the document again; no caller used the dict whole.

## Deviations and notes
1. No material deviation. The Add control for a pay stub is built by `doc2AddLine` in `document_v2.js` and placed after `paystubBreakdown`'s parts (including the "lines weren't read" paragraph) rather than inside `receipt.js`; `receipt.js` gained only the mark and Remove.
2. A pay stub's group choices use the short title "Paid by your employer" (P11's wording), not `paystub.GROUPS`' longer "(not taken from your pay)" text.
3. After a successful add the page redraws, as after any row correction, so a receipt's Correct… mode is closed again (Add a line hidden); the toast's Undo and the History tab remain.
4. Removing an added pay line shows a plain "Line removed." notice (the DELETE answer has no correction ids); Undo for it is in the History tab.
5. Not run: the full suite and the server tests (the orchestrator's final verification). Trash/Restore re-check of the control (`doc2Steps`) is coded but not covered by a browser test; the earlier-version case is.
