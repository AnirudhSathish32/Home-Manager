```yaml
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: bf0a697629db9423e174530dd2e68d7dc6c67a3d
end_head: 627432f8b1f023176832a19aa1b3ed465cc8758f   # the code commit; the handoff commit follows it
commit: 627432f8b1f023176832a19aa1b3ed465cc8758f
changed_files:
  - src/home_manager/documents/extraction.py
  - tests/test_receipt_engine_record.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -k \"sc159 or sc157_c or pair_retry or pair_concurrent\" -q"
    exit_code: 0     # 5 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_segments.py tests/test_receipt_worker.py -q"
    exit_code: 0     # 19 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -q"   # extra: the whole feature file, to catch SL-03 and SL-04 tests regressing
    exit_code: 0     # 59 passed (54 from SL-03/SL-04, +5 new)
  - command: ".venv/bin/ruff check src/home_manager/documents/extraction.py tests/test_receipt_engine_record.py"
    exit_code: 0     # after `--fix` sorted one import in the test file; the tests were re-run after it (5 passed)
escalations: []
```

## What the code commit holds
**`documents/extraction.py`, `ExtractionService.read` only.** The rest of FR-167 needed no code: `run` already reads the engine once, `segments` already splits as today, and SL-03 already calls `receipt_tables.for_lines` for each part on that part's evidence line ids (cut by evidence lines, as the split does), so a table cut by a split gives each part its own rows, anchors and checks.

**SL-03's open issue, settled: `ITEMS_FAILED_NOTE` goes to a part only when the part has a text page with a layout.**
- **Before.** `read` gave every part of an `ITEMS_FAILED` file the note, suppressed its printed tables and flagged it `item_engine`. That included a part with no text page.
- **After.** `text_part` is whether the part's lines lie on an `embedded_text` page with a layout. `failed = items is ITEMS_FAILED and text_part` now drives three things:
  - the note,
  - `suppressed` (so a scanned part keeps its vision tables, as before),
  - the `item_engine` flag, which makes `publish` store notes in the receipt's details.
- **`layout_pages`** is now computed whenever `items is not None`, including `ITEMS_FAILED`.
- **Why this reading.** Neither FR-165 nor the contract says which parts get the note.
  - FR-165 says "every part is read that way; the split is unchanged", and P6.5 and D-P7 store notes only on a receipt "whose part has a text page read by this feature".
  - The note says the lines "couldn't be read from the printed columns". A scanned or photographed part has no printed columns to fail on, and is already read the way FR-165 describes, so the note would be false there.
  - SC-157 (c) has two text pages, so both parts get it, and a reading of the contract that gives the note to a scan too would contradict D-P7.
  - A file with no layout at all never reaches `ITEMS_FAILED`, since `run` calls the engine only when some page has a layout.

## Tests (`tests/test_receipt_engine_record.py`, 5 new, 59 in the file)
Test-side edits to the file's own `ReceiptRun`:
- **`scope`.** A set of line ids that restricts `runs`, `nth`, `printed` and the footer lookup to one receipt of a file. A stub for one part is built with it, then the parts' answers are merged by schema in file order.
- **`nth`** falls back to "line contains the text" when no line starts with it. It only gives an answer where it used to raise.
- **`header`** gives no currency when the part holds no footer. The existing tests are unaffected.

New tests:
- **`test_sc159_…`**, one test with ordered checkpoints.
  - **Step 1.** Two receipts. EXP-GROC (429, 4190, 1299; subtotal 5918, tax 274, total 6192; tax lines 101 and 173; the tender) and EXP-SMALL (450, 325; 775, 64, 839). Each has exactly the split reason (nothing else, so no layout reviews on the engine path). Page 2's receipt has no tax line or tender of page 1. Each part's questions carry only its own page. Three classifications and one `ReceiptStarts`. Every line is in exactly one segment.
  - **Step 2.** `confirm_split` drops the reason, and both receipts are C-auto.
  - **Step 3.** Extract again gives the same ids, items and amounts, still confirmed. A further re-extraction leaves every table of SC-165 byte-identical.
  - **Step 4.** `set_split` with a start at `07200120 WATER FILTER` gives three parts and one succeeded run. The first part holds Ruffles and Little Veg, the second Water Filter, the third equals EXP-SMALL. Every line is in exactly one segment, and the split counts as confirmed. Values of the cut parts are not asserted (G8).
- **`test_sc157_c_a_failed_engine_reads_every_receipt…`**
  - The engine fault on RC-PAIR gives two segments, each with `FAILED_NOTE` and the split reason, and the model's printed values. `caplog` holds exactly one `item table read` record naming `RuntimeError`, and none of the fixture's words.
- **`test_sc157_c_a_part_with_no_text_page…`**
  - The open-issue test. Page 2's layout is made `None` (a scan-like part) and the engine is faulted. The page 1 receipt has the note once. The page 2 receipt has no note and no stored notes. A mutation that restores the old rule (`failed = items is ITEMS_FAILED`) fails exactly this test.
- **`test_pair_retry_…`** — part 2's `ReceiptSummary` answer is a model error. The run fails and publishes nothing (no `receipts`, `receipt_items` or `document_segments` rows). Extract again gives SC-159 step 1's end state with 2 segments and 2 receipts, and no duplicate.
- **`test_pair_concurrent_…`** — two `enqueue` calls give one run id, one `extraction_runs` row and 2 receipts.

No existing test was deleted or rewritten. The `ReceiptRun` helper edits above only add behaviour; the 54 earlier tests pass unchanged.

## Deviations and notes for the orchestrator
1. **Split steps use the service methods, not HTTP.** The contract writes `POST …/segments/confirm` and `PUT …/segments`. I called `ExtractionService.confirm_split` and `set_split`, which those routes call through the manager, as `tests/test_paystub_split.py` does. The `pdf_store` fixture has no app. The route wiring is unchanged and covered by `tests/test_bill_split.py`.
2. **SC-157 (c): "each with the failure note and today's SPLIT_NOTE reason."** On the failure path each receipt also carries today's `Page N PDF layout needs review: unresolved_columns.` reviews, because a PDF read like a photographed one keeps them (plan P6.2, SC-156's baseline). The test asserts the split reason is there and that nothing but layout reviews comes with it. The engine path (SC-159) has the split reason alone.
3. **A cut that falls between a label and its amount lets a row appear in both parts.** In RC-GROC a row's label and amount are separate saved lines, all labels first, then all amounts. A start at the Water Filter label puts the three amounts in the second part, and `for_lines` keeps a row for any part that holds one of the row's own lines. So the second part also gets Ruffles and Little Veg as unclassified rows. The contract leaves cut-part values open (G8) and the run succeeds with every line in one segment. I made no change, since `receipt_tables.for_lines` is SL-02's and the contract allows it. Worth a look in review, though.
4. **`confirm_split` leaves `receipt_items.review_status` as it was.** Item rows stay `needs_review` until the next reading (existing behaviour, not mine). The determinism check in step 3 therefore compares a re-extraction with the next one, not with the state before it. `category_splits` row ids are renumbered by every re-extraction of a file of two receipts (`DELETE` then `INSERT`, `ledger.py:1359`). SC-165's table list does not include `category_splits`, so the test drops that table's ids.
5. SC-159's "STUB-GROC (right)" is used literally: classes and codes right, no item amounts (null), as `groc_stub(wrong=False)`. The engine decides every amount.

## Open issues
None. Docs are SL-11's. SL-10's generator covers split files later.
