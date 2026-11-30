```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: bff0e6140db424c4485511da05a67a5f87c1a9d0
end_head: 5e8123d97297d74005f0cc3133e966d1a41cab0e   # the code commit; the handoff commit follows it
commit: 5e8123d97297d74005f0cc3133e966d1a41cab0e
changed_files:
  - src/home_manager/documents/item_tables.py
  - tests/receipt_engine_baseline.py
  - tests/receipt_engine_data/flat_baseline.json
  - tests/receipt_engine_fixtures.py
  - tests/test_receipt_engine.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py -q"
    exit_code: 0     # 158 passed
  - command: ".venv/bin/python -m pytest tests/test_bill_engine.py tests/test_paystub_engine.py tests/test_table_engine.py -q"
    exit_code: 0     # 751 passed (unchanged)
  - command: ".venv/bin/ruff check src/home_manager/documents/item_tables.py tests/receipt_engine_baseline.py tests/receipt_engine_fixtures.py tests/test_receipt_engine.py"
    exit_code: 0
escalations: []
```

## Resume of the earlier worker's files
Four files and `item_tables.py` were left uncommitted by the worker that hit the rate limit. I finished them and committed them. The full suite was not run.

**Baseline: kept, not regenerated.** `tests/receipt_engine_data/flat_baseline.json` was written at 11:58, before any `src/` file existed. I checked it is valid JSON with `extraction_version` `typed-extraction-v58-tenders-every-receipt` and two receipts. Each receipt has its lines, items, amounts, issues (`[]`), review status and `right_edges`. Receipt 1 has 5 items and receipt 2 has 4. `tests/receipt_engine_baseline.py` was not re-run. The P-check (G11) is the test `test_pcheck_the_flat_text_receipts_have_unaligned_amounts`, which asserts the baseline's right edges differ by more than the column tolerance.

## What the code commit holds
- `documents/item_tables.py` is the P3 reader, `read(result) -> ItemReading`. It handles:
  - marks, codes (4 or more digits), percent and unit words;
  - count, weight, volume, reference, wrap and side lines joined under their row;
  - anchors with `ANCHOR_WORDS`, the positional kinds, after-total lines, unplaced lines and `pages_without_tables`;
  - columns and headings, a table continued on a later page, and several receipts in one file.
- `tests/receipt_engine_fixtures.py` has every contract fixture, the expected literals and the FR-155 recount helper.
- `tests/test_receipt_engine.py` has 158 tests: the P-checks, SC-146 step 2 and (b)–(f), SC-147/148/154 columns, SC-149/150/151 step 1, SC-169 steps 1 and 3, SC-156 (a)–(c), receipt pairs, invoices, the word lists, FR-155 accounting and FR-173 determinism.

## Changes I made to the resumed files
- **P-check edge test:** it compared preview-unit boxes against a point tolerance. It now divides by `fx.scale(layout)`. ONLINE-ODD and INV-JOIN failed before this.
- **Row line ids:** `ItemRow.line_ids` cites every saved layout line the row's own words sit in (the code and label line, then the amount line, since the reader saves them as separate lines), then each joined line. The test asserted exactly one line per row and was wrong.
- **SC-156 (a):** the flat receipts' Subtotal, Tax and Total lines are anchors wherever they are printed (FR-154). The test now asserts those anchors and their amounts against the baseline, instead of "no anchors".
- **Unit word after a number:** a number followed by a unit word in its own run (`3.49 EA`, `3.49 LB`) is label text (FR-151). Such a line is no row. The mark test now asserts that for `EA` and `LB`. A mark of `N` or `ABC` is kept. `USD`, `CR` and `ABCD` are never marks, but the row stays.
- **Recount helper:** `AMOUNT_WORD` accepts a joined 1–3 capital mark (`4.29BF`) so GROC-JOINED's accounting is independent of the reader.
- **SC-146 (f):** the test used to build the shuffled content stream and assert only that the shuffle differed. It now reads it and compares the rows and anchors with RC-GROC's.
- **Cleanups:** I removed the unused `pcheck_columns` helper (it had the same unit bug) and fixed ruff's B023 and import order in `item_tables.py`.

## Incident
While rewriting the SC-146 (f) test, one replace deleted the SC-147 to SC-155 and SC-169 tests (11 functions, 17 cases). I rewrote them from the contract, the fixtures and the string constants in the compiled `.pyc` of the earlier file. The count is 158 again, as before the edit. The rewritten bodies are mine, not the earlier worker's text, so a reviewer should read them against the contract (`test_sc147` through `test_sc169_step3`).

## Notes for later slices
- `COUNT_LINE`, `NOT_CODES` and `UNIT_WORDS` are defined in `item_tables.py`. `extraction.py` is untouched and keeps its own copy until SL-03 imports them back.
- `ItemReading.other_tables` is always empty. SL-02's role pass moves tables with no line-total column there, and `ItemReading.tables` holds every table with a numeric column.
- Not built (SL-02): roles, money off, worked-out totals, guesses, the adapter, `for_lines`.
- No docs changed. The word lists are documented in SL-11.

## Open issues
None. The orchestrator runs the full suite once, after the last slice.
