```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 969b5663dcdd0e8a401be2bc3b2d450f4b5afaf3
end_head: 6f9b9e25d643604737455d6c44f4f353e473eb22   # the code commit; the handoff commit follows it
commit: 6f9b9e25d643604737455d6c44f4f353e473eb22
changed_files:
  - src/home_manager/documents/extraction.py
  - tests/test_invoice_engine.py            # new
  - tests/test_bill_engine_record.py        # the three invoice tests (+ a `line_answers` helper, + the `receipt_tables` import)
  - tests/test_bill_account_holder.py       # the one test's name only
checks:
  - command: ".venv/bin/python -m pytest tests/test_invoice_engine.py -k \"sc155 or sc160 or sc164\" -q"
    exit_code: 0     # 10 passed, 3 deselected (the file holds 13 tests)
  - command: ".venv/bin/python -m pytest tests/test_invoice_engine.py -q"   # extra: the whole new file
    exit_code: 0     # 13 passed
  - command: "the SL-06 regression list (9 files: test_bill_engine_record, test_bill_account_holder, test_bill_kinds, test_bills_ledger, test_invoice_ingestion, test_bill_printed_total, test_bill_corrections, test_layout_consumers, test_recurring_bills), one pytest -q"
    exit_code: 0     # 707 passed, 1 skipped (the opt-in browser test, test_bills_ledger.py:391)
  - command: ".venv/bin/ruff check src/home_manager/documents/extraction.py tests/test_invoice_engine.py tests/test_bill_engine_record.py tests/test_bill_account_holder.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_bill_split.py -q"   # extra, informational: SL-07's file, not in this slice's list
    exit_code: 1     # 130 passed, 1 failed: test_sc128_a_part_that_reads_as_an_invoice_makes_the_file_one_document_on_todays_path (expected, see below)
escalations: []
```

## What the code commit holds
All source is in `documents/extraction.py`. `receipt_tables.py` and `item_tables.py` needed no change: `targets_of` already ignores a balance due, and `split_anchors` is SL-07's.
- **`run`.** The item engine is read once for a `bill` with a text page too (same `try`, same `log_failure`, same `ITEMS_FAILED`).
- **`extract` / `read_form` (P7.1).** New `on_invoice=None`. When a suppressed bill's summary reads as an invoice, `read_form` calls it and reads the rows with the tables it returns, instead of raising `InvoiceBill`. The summary is asked once. `InvoiceBill` and its `except` stay, for a call with no `on_invoice`. `engine_tables` is now computed after the switch. `unchecked` (model amounts not checked against citations) is true whenever the tables hold an `item_engine` table, for a receipt or a bill.
- **`read`.** For a bill, the item engine's reading is held apart (`invoice_items`) and a non-invoice bill never sees it (FR-171, even when the engine failed). `on_invoice` (a closure in `read`) does the pass-1 INFO fix: it resets `bill_part` and `from_columns`, drops `BILL_FAILED_NOTE`, takes the part with `receipt_tables.for_lines`, adds `ITEMS_FAILED_NOTE` when the engine failed on a text part, recomputes the layout notes for the item part (removes the bill-engine ones that no longer apply, adds the fresh ones), and returns `items_tables_of(...)` or `without_printed_tables(...)`. Then `anchor_items(..., invoice=True)` runs, `engine_lines = item_lines`, and the engine's notes, guesses and `NO_ITEM_TABLE` notes are record notes (bills already store them in `details["notes"]`/`["guesses"]`).
- **`anchor_items(invoice=True)` (P5, P7.3).** Rows are `BillLine`s: `amount` is a magnitude, money off is `line_kind="credit"` with the note "…recorded as a credit" (as `anchor_bill`). The summary-charge, order-discount and tax anchors are each a line of their own (`other`, `credit`, `tax_fee`), the label printed with a `8.25%` rate removed, in printed order among the rows; a model line citing one takes it and keeps its category. The summary is the invoice's: `invoice_subtotal`, `invoice_total`, `balance_due`, `invoice_tax` (plain tax anchor, else the coded ones' sum) and `payments_received` (tender anchors labelled `amount paid`/`paid`/`payment(s)`/`deposit(s)`, distinct values summed, G10), each citing its amount word and cell. Each line's engine entry carries `invoice: goods|summary_charge|order_discount|tax`.
- **`bill_lines` (P7.3).** When some line carries that flag (an engine-read invoice), the invoice check is `subtotal − discount + charges + tax = total` ("Invoice subtotal less discounts plus charges and tax (X) does not equal its total (Y).") and a new goods check `goods lines = subtotal` ("Invoice goods and service lines add up to X, but its subtotal is Y."), both when subtotal and total are printed. Lines = total, total − payments = balance and the partial/paid reasons are today's. An invoice not read by the engine (image, no item table, engine fault) keeps today's `subtotal + tax = total`.
- **Name collision fixed on the way.** `PAYMENT_WORDS` already exists in `extraction.py` (a regex); my tuple is `PAID_LABELS`.

## Tests
- **`tests/test_invoice_engine.py` (new, 13 tests).** SC-160 step 1 (INV-TEXT with every stub amount wrong, one `BillSummary`, no grid, `8.25%` no amount, cells cited), step 2 (spending 17238 in 2026-10), (b) stub without Shipping and Sales Tax, (c) INV-DISC, (d) INV-SUBBAD (two reasons: goods 150.00 vs subtotal 160.00, and 182.38 vs 172.38), step 6 (held correction); SC-155 steps 1 and 2 (INV-RATE: `0.085` kept, unit price 9, no precision issue, display text `0.085` from `Ledger.record`); SC-164 (3); FR-165 (engine fault: note, model amounts, one summary); FR-164 (text page, no table: `NO_ITEM_TABLE` note, one summary); FR-171 (a non-invoice bill ignores an engine fault). Stubs use the fixtures already in `tests/receipt_engine_fixtures.py`. Summary amounts are "wrong but printed" (read off other printed lines), as SL-03 did.
- **Edited, as SC-163 lists them.** `test_bill_engine_record.py`: the three invoice tests now assert the new behaviour (summary once, the line request carries `page-1-items-1` and no `-layout-table-`/charge table; Widget 10000 and Gadget 20000 from engine cells quoted `100`, `200`; the fault test checks `ITEMS_FAILED_NOTE`, Widget 100 and Gadget 100 (the model's `1`, printed), no printed grid). I **rewrote their bodies and kept their old names** (the contract names them and doesn't ask for renames; each got a docstring saying what it asserts now). A shared helper `line_answers` splits the `BillLines` answers per run of lines the item engine makes; `invoice_run`'s stub counts changed (`BillSummary` 1, `BillLines` per run). `test_bill_account_holder.py`: renamed to `test_fr136_an_invoice_is_read_by_the_item_engine_and_has_no_account_holder`; assertions untouched (it passes through the shared helper).
- No other existing test edited or deleted. `test_bill_split.py` and `test_bill_corrections.py` untouched.

## Things for the orchestrator
1. **`test_bill_split.py::test_sc128_a_part_that_reads_as_an_invoice_makes_the_file_one_document_on_todays_path` now fails** (its `answer(…, invoice_at=…)` helper still gives an invoice two summaries). It is SL-07's listed edit and not in SL-06's regression list; the other 130 tests of the file pass. The D16 re-read branch in `run` (`:5291`) is untouched; it now reads the whole file through the engine, which SL-07 (P8.3) rewrites.
2. **SC-160 step 6 wording vs the ledger.** The contract says "Install labor (line 2) has no member". After the second reading Widget A (line 1) has no member and the correction is held with the expected reason, but Install labor keeps `alex` (source `user`) through `_replace_items`' name-and-amount identity rule, the same rule SC-119's Basic Plan relies on in `test_bill_corrections.py`. I changed no ledger code, so my test asserts the held reason, Widget A with no member, and Install labor's item id unchanged, and does not assert Install labor's member. The contract sentence probably means the held correction wasn't applied to it.
3. **Layout waiver for an invoice** uses every text page with a layout (as SL-03's receipts do, deviation 1), not only pages with an item table as P7.1's `pay_layout_notes(..., None)` reads. Same reason as SL-03 (a page whose only issue is `unresolved_columns` is waived).
4. **`NO_ITEM_TABLE` is also added to an invoice** page with no item table (FR-164 reads "receipt" but the plan's P7.1 reads such an invoice like a photographed one). Not contract-pinned beyond my own test.
5. **Not done for invoices (by design):** worked-out line totals (FR-163) copy the product as the line amount but store no `line_total_worked_out` detail or note on a bill line; the `discount` field of a model line; fuel/weight fields. No invoice scenario uses them.

## Open issues
None blocking. Docs are SL-11's. SL-07 inherits item 1.
