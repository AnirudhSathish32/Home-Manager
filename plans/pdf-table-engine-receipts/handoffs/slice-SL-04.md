```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 45823f06dfd02f8f3d9f46c6ada9c0cf78811032
end_head: 189f5452186b6349620d78ae285dd30802f8fd51   # the code commit; the handoff commit follows it
commit: 189f5452186b6349620d78ae285dd30802f8fd51
changed_files:
  - src/home_manager/documents/extraction.py
  - src/home_manager/finance/document_checks.py
  - src/home_manager/finance/document_traces.py
  - src/home_manager/finance/ledger.py
  - src/home_manager/finance/splits.py
  - tests/receipt_engine_fixtures.py
  - tests/test_receipt_engine_record.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -k \"sc149 or sc150 or sc151 or sc153_a or sc154 or sc155 or sc158 or sc165_worked or shares_charge\" -q"
    exit_code: 0     # 23 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -q"   # extra: the whole feature file, to catch SL-03 tests regressing
    exit_code: 0     # 54 passed (run before the last test-only edits; the SL-03 tests are unchanged except as listed below)
  - command: "the SL-04 regression list (13 files: test_dining_receipts, test_dining_baseline_capture, test_receipt_discounts, test_receipt_item_table, test_items, test_add_missed_line, test_splits_by_code, test_spending_splits, test_receipt_tax_codes, test_family_ledger, test_provenance, test_planned_bugfixes, test_bill_engine_record), one pytest -q"
    exit_code: 0     # 592 passed, 1 skipped (the capture-mode baseline test); no baseline failure is in these files
  - command: ".venv/bin/ruff check <the 7 changed files>"
    exit_code: 0
escalations: []
```

Resumed from a worker that died on a rate limit and committed nothing. I reviewed its 7-file diff against the SL-04 row and P5, P7.4 – P7.8, D-P6, kept the source changes as they were (they were right), and finished and repaired the tests.

## What the code holds
- **`extraction.py`:** `anchor_items` returns 8 values (`summary_items`). A summary-charge anchor becomes an item after the goods rows (label as printed, `details.summary_charge`, category the model's if a model line cited the anchor). Money-off rows are recorded negative with the note, and a model `discount` takes its amount from the next money-off row. `printed_rate` unit prices keep their text in `details.unit_price`, with the product check on the printed rate. Worked rows get `details.line_total_worked_out`. Tax lines cite the amount's own word. Count lines cite the count and price words. `normalize` adds charges to the total check (wording "Subtotal, charges, tax and tip less discounts …", today's wording at 0 charges; the dining wording names charges). `receipt_checks` and `unprinted_amounts` use the goods only. `attach_side_lines` carries `item_lines` along.
- **`document_checks.py`:** `dining(…, charges=0)`, `discount_parts` passes `amounts.get("charges")`, `summary_charges(items)`, `goods(items)`, and `item_sum_check` skips summary charges.
- **`splits.py`:** `discount_off(…, charges=0)`. `allocate` is unchanged.
- **`ledger.py`:** `refresh_item_sum` reads `details_json` and passes charges. `split_inputs` selects `details_json` and puts `charges` on the receipt dict. `net_subtotal(receipt, charges=0)` takes charges as an explicit argument, and `shares` passes `receipt["charges"]`. The `totals_mismatch` call passes `found[0]["charges"]` (0 for a bill). A receipt's printed rate goes into `display.unit_price_minor` and `item_table`.
- **`document_traces.py`:** charges in the dining trace, and the new `receipt.worked_line` trace.

## Tests
New or finished in `tests/test_receipt_engine_record.py`: SC-149 steps 2–3, SC-150 (and the delivery-fee wording failure, which the earlier worker left a stub), SC-151 (all five sign forms, step 2, step 4), SC-153 (a), SC-154 (a), (b), SC-155 step 3, SC-158 steps 1–4, SC-165 for ONLINE-QTY (`sc165_worked…`), and the `shares_charge` tests. The RC-ONLINE assertions SL-03 skipped (Shipping item, total-check wording, C-auto) are in SC-147, SC-148 and SC-152 and in SC-149.
- `shares_charge`: hand-worked cases (shares `[600, 400, 500]`, `[480, 320, 400]`, `[480, 320, 400]`, each with `totals_mismatch is False`, no review reason and no item-sum warning, and the same after `correct_item`). RC-ONLINE's shares are `[1545, 2416, 3865, 579]` (Shipping 579; arithmetic in the test). A direct `Ledger.shares` test gives `[660, 440, 500]`.
- Mutation checks (each reverted): `totals_mismatch` without charges, `net_subtotal` without charges (two forms), `discount_off`, `discount_parts`, `refresh_item_sum` and `split_inputs` charges set to 0 were each caught by at least one test. Note: with every item weighted by its amount, leaving charges out of `net_subtotal` changes no share, because `allocate` rescales proportionally. So the plan's three hand-worked cases only catch it through `totals_mismatch`, and the extra `Ledger.shares` test (goods alone taxed) is what catches the share effect.
- **SL-03 tests edited (the same new file, not a contract-listed test):** `online_stub` goods now carry `taxed=True` (the contract's STUB-ONLINE says so) and `ReceiptRun.stub` takes an optional `categories`. No test outside this file and the fixtures file was edited.

## Deviations and things for the orchestrator
1. **RC-SMALL-RATE (SC-155 step 3) is printed with one added heading line** (`Item Qty Price Total` at y 760) in `tests/receipt_engine_fixtures.py`. The contract says "no heading", but under FR-04 a column group of fewer than two rows is no column unless a heading is printed over it, and only MUFFIN prints a quantity and a unit price, so the engine read only the total column. No expected value changed. The contract wording should be corrected, or this accepted.
2. **The `shares_charge` fixtures print two goods rows (6.00 and 4.00), not one 10.00 row.** A lone row makes no table. The plan's totals stand (goods 10.00, Shipping 5.00); the hand-worked shares are therefore three, not `[1000, 500]` and `[800, 400]`, which `[600, 400, 500]` and `[480, 320, 400]` extend proportionally.
3. **The plan's "Shipping gets 599, not 541" is a pre-fix figure from `reviews.md`.** The tests assert the hand-worked shares above (Shipping 579 on RC-ONLINE), not 599. Shipping's empty `taxed` makes the tax spread over every item (`splits.tax_parts`, today's rule).
4. The layout reader splits some fixtures' labels from their amounts into separate lines (RC-COUPON forms with a trailing minus or `CR`, RC-GROC). The tests cite the amount's own line through a `ReceiptRun.printed` helper and assert on texts rather than on a joined first word.

## Open issues
- SL-03's open issue stands (`ITEMS_FAILED_NOTE` on a part with no text page).
- Browser steps of SC-155 step 2 and SC-158 step 5 are SL-09's. No docs changed (SL-11).
