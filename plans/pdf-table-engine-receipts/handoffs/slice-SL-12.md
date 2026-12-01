```yaml
slice: SL-12
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 62b10cb81d7ae86ff01e3793e3142e4baaec31a0
end_head: 2e951d8b82016268c154be07b823a22faa867546   # the code commit; the handoff commit follows it
commit: 2e951d8b82016268c154be07b823a22faa867546
changed_files:
  - src/home_manager/finance/ledger.py              # CR1-1
  - src/home_manager/documents/extraction.py        # CR1-2, CR1-6
  - src/home_manager/documents/item_tables.py       # CR1-3 (proven_rates), CR1-4 (read(result, keep), settle per part)
  - src/home_manager/finance/receipt_tables.py      # CR1-4 (for_lines re-reads the part), FR-164 note for a part with no row
  - evals/graders.py                                # CR1-7
  - evals/synthetic.py                              # CR1-7 (RC-ONLINE charge back, `charges` key on a case)
  - tests/receipt_engine_baseline.py                # CR1-5
  - tests/receipt_engine_fixtures.py                # CR1-3 (RC-SMALL-RATE has no heading), CR1-4 (RC-STACK, RC-STACK-PROSE)
  - tests/test_receipt_corrections.py               # CR1-1
  - tests/test_receipt_engine_record.py             # CR1-2, CR1-4 (and `runs()` takes a part's own engine rows)
  - tests/test_receipt_engine.py                    # CR1-3, CR1-4
  - tests/test_invoice_engine.py                    # CR1-6
  - tests/test_evals.py                             # CR1-7
  - docs/documents.md, docs/money.md, docs/evals.md # what is built; no heading renamed
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_segments.py -q"
    exit_code: 0     # 475 passed (282 s)
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q"
    exit_code: 0     # 257 passed, 120 skipped (the skips are the generator's own: a file recorded by the other test); zero misses (288 s)
  - command: ".venv/bin/python -m pytest tests/test_bill_engine.py tests/test_bill_engine_generator.py tests/test_paystub_engine.py tests/test_table_engine.py -q"
    exit_code: 0     # 1032 passed (295 s)
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py -q"
    exit_code: 0     # 79 passed (115 s); tests/test_evals.py was edited once more afterwards (two assertions in the receipt aligned test) and `-k receipt` was rerun: 8 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -q -k sc156_a"
    exit_code: 0     # both SC-156(a) tests pass against the existing flat_baseline.json (not regenerated)
  - command: ".venv/bin/ruff check <every changed .py file>"
    exit_code: 0
escalations: []
```

## Per finding

**CR1-1 (ledger.py `guard_line_corrections`).** `flat` (compare unsigned) is used only when the receipt's direction is return **and** the lines of this reading all share one sign, which is exactly the case `set_receipt_direction` flips afterwards. A receipt whose lines have both signs (an exchange) compares signed. Regressions (`tests/test_receipt_corrections.py`): `test_cr1_1_a_purchases_correction_is_held_when_a_returned_item_of_the_same_size_moves_into_its_place` (an exchange, lamp −4.50, pan −5.00, mug +4.50; the mug's code on line 3; the rows swap so line 3 is the −4.50 lamp: held with its reason "that line now prints -4.50, not 4.50", correction rows unchanged, receipt in To check; read as before, the code applies and the reason goes) and `test_cr1_1_a_whole_returns_correction_still_applies_...` (SL-08's case). The first fails on the old code, the second passes on both.

**CR1-2 (extraction.py `anchor_items.copy`).** The model's `discount` is no longer copied on an engine-read row (`"discount": None`). The only discount left is the one the existing code builds from a printed money-off row right under the item (`given`: the model's answer says where it goes, its amount is the printed row's, FR-157). Regression (`test_receipt_engine_record.py`): `test_cr1_2_a_model_discount_equal_to_an_items_printed_price_is_cleared_...`: RC-SMALL with a 4.50 discount on Coffee persists no discount, shares [487, 352] (hand-worked), no review reason. Fails on the old code (`('Coffee', 450, 450)`). SC-151 step 2 (the coupon row) still passes.

**CR1-3 (heading-free quantity and unit price).** `tests/receipt_engine_fixtures.py`: RC-SMALL-RATE has no heading again (the contract's fixture). `item_tables.py` `proven_rates`: before the slots are made, a row's lone cells (in no column) are taken as a quantity and a unit price, each its own column, only when their product, rounded half up to the decimal places of an amount the row prints in a column, equals that amount and exactly one pair of lone cells and column amounts does (two readings that fit = nothing). The role pass then finds them by its own product rule, so the expected values are the contract's: Muffin quantity 2, unit price 346 with details text `3.459`, line total 692, product check holds, no precision issue, Coffee 450, C-auto. Bills and pay stubs use other engines; `charge_tables.py` is untouched. Tests: SC-155 step 3 (`test_sc155_step3_...`, now on the headless fixture) and, in `test_receipt_engine.py`, `test_cr1_3_a_heading_free_...` (columns and roles), `test_cr1_3_without_the_proof_...` (6.93 printed: nothing read) and `test_cr1_3_two_pairs_that_fit_equally_well_...` (three 2s before 4.00: nothing read).

**CR1-4 (two receipts on one page).** `item_tables.read(result, keep=None)`: with `keep` (a test of a saved layout line id) the totals and after-total lines are settled on the part's own lines (`Page.owned`; `settle` counts only owned lines for closing a receipt, for starting a new one and for the positional kinds). A positional anchor the whole file's settling kept stays an anchor (`anchored`, found by settling copies first): INV-JOIN's page 2 `Shipping` depends on page 3's total in the whole file, and the part (pages 1–2) has none; without this SC-161 c failed. Rows and columns are still found on the whole page, so a table a split cuts keeps its columns (FR-167); a page with no owned line is read but closes nothing and continues no table (so table ids are unchanged: SC-159's engine test). `receipt_tables.ItemTables` keeps the `evidence` and the page `maps`; `for_lines` re-reads with `keep`, filters as before, and lists a page of the part that has no row of its own in `pages_without_tables` (FR-164 note), restricted to pages the engine read. Regressions: `test_cr1_4_two_receipts_on_one_page_are_each_read_on_their_own_lines` and `test_cr1_4_a_part_with_no_row_of_its_own_gets_the_pages_no_table_note` (engine level, new fixtures RC-STACK and RC-STACK-PROSE in `RECORD_FIXTURES`), and `test_cr1_4_two_receipts_printed_one_above_the_other_on_one_page_each_get_their_own_rows_and_totals` (through Extract with the real services: two receipts, items (450, 325) and (300, 200), totals 839 and 540, shares [324, 216], two receipts and 2 + 2 items persisted, no note or reason beyond the split's). The record test fails on the old code (second part's items have no amounts). RC-PAIR (SC-159) is unchanged: its engine test and every `test_sc159_*` pass without an edit. To make the model double match the real engine for a part, `ReceiptRun.runs()` in `test_receipt_engine_record.py` now takes the rows of `for_lines(..., scope)` when a scope is set (identical for RC-PAIR).

**CR1-5 (baseline selector).** `flat_receipts()` selects receipts with `source == "pdf"`, no `layout` and no `"aligned"` tag: the corpus's original two, in order. `flat_baseline.json` is untouched. Both SC-156(a) tests pass.

**CR1-6 (invoice details).** `extraction.bill_lines` now keeps `engine["worked_out"]` as the item's `line_total_worked_out` detail (formula and locator), as `engine_details` does for a receipt. Test: `test_cr1_6_an_invoice_line_total_worked_out_from_its_quantity_and_unit_price_...` in `test_invoice_engine.py` (INV-TEXT with no Amount column: both goods lines persist the detail with quantity, unit price, line ids and quotes; Shipping and Sales Tax have none; the note; the stored `details_json`). Fails without the change.

**CR1-7 (arithmetic grader).** `evals/graders.arithmetic` for a receipt now follows `finance/document_checks.py`: goods (items not marked `summary_charge`) add up to the subtotal less a discount the subtotal has taken off (`discount_parts`), skipped when an item has its own discount, and subtotal + summary charges + tax + tip − the order discount off the total. A receipt with neither is checked as before. An answers' row cannot carry the mark (rows have exactly two columns), so `evals/synthetic.case` has a new `charges` key (positions of a receipt's summary-charge rows); the first 59 documents' hashed keys are unchanged (their hash test passes). RC-ONLINE has its charge again (`"charge": True`; its answers have Handling 1.44 as the fourth row). `tests/test_evals.py`: the arithmetic test gains the contract-style cases (goods 1000, shipping 500, subtotal 1000, total 1500 true; a missing mark, a wrong total or subtotal false; an order discount after the subtotal and one already inside it), `test_every_synthetic_answer_is_printed_and_adds_up` marks the charge rows, and the receipt aligned test asserts the charge.

## Deviations and notes
- No contract value changed; nothing escalated. CR1-3 has a conservative rule that passes SC-155 step 3 without breaking another scenario (every listed suite passes).
- `tests/test_receipt_engine_record.py` `runs()` changed as above (a test-double fix, no assertion edited). No existing test deleted.
- A page with no line of the part is read by the engine in a part reading (so the table ids match the whole file's) and its tables are filtered out afterwards; the cost is one more engine run per part.
- `docs/documents.md` (heading-free rule, model discount, parts settle on their own lines), `docs/money.md` (guard on a whole return and an exchange), `docs/evals.md` (RC-ONLINE's charge, the receipt arithmetic). No heading was renamed.
- Not run, by instruction: the full suite. Nothing under `P:\` was read. Scratch files were in `/tmp` only.
