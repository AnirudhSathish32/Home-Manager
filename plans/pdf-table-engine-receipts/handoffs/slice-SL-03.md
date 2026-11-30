```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 689757857493c478dbf92673d24db2f3402c5947
end_head: e2f584ea0b41a75e550b9acb70c293587d824e83   # the code commit; the handoff commit follows it
commit: e2f584ea0b41a75e550b9acb70c293587d824e83
changed_files:
  - src/home_manager/documents/extraction.py
  - tests/test_receipt_engine_record.py   # new
  - tests/test_bill_engine_record.py      # the version pin at :249 only
  - tests/test_bill_printed_total.py      # the version pin at :367 only
  - tests/test_bill_account_holder.py     # the version pin at :311 only
  - tests/test_vision_indent.py           # the version pin at :444 only
  - tests/test_dining_receipts.py         # the version pin at :758 only (LIKE 'typed-extraction-v59%')
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -k \"sc146 or sc147 or sc148 or sc152 or sc153_b or sc156 or sc157_a or sc157_b or sc164 or sc165_receipt or sc169 or duplicate\" -q"
    exit_code: 0     # 31 passed (the file holds exactly these 31 tests)
  - command: "the SL-03 regression list (17 files; see below)"
    exit_code: 0     # 1124 passed, 1 skipped (the opt-in browser test in test_receipt_counting.py:153)
  - command: ".venv/bin/ruff check src/home_manager/documents/extraction.py tests/test_receipt_engine_record.py tests/test_bill_engine_record.py tests/test_bill_printed_total.py tests/test_bill_account_holder.py tests/test_vision_indent.py tests/test_dining_receipts.py"
    exit_code: 0
escalations: []
```

The regression list is the plan's: `tests/test_receipts.py test_receipt_kinds.py test_receipt_layouts.py test_receipt_tax_codes.py test_receipt_item_table.py test_receipt_discounts.py test_receipt_counting.py test_receipt_side_lines.py test_vision_indent.py test_extraction.py test_layout_consumers.py test_bill_engine_record.py test_bill_printed_total.py test_bill_account_holder.py test_dining_receipts.py test_paystub_engine_record.py test_table_engine_record.py`, run as one `pytest -q` command. It passed on the final code: 1124 passed, 1 skipped, exit 0. The three invoice tests of `test_bill_engine_record.py` pass unchanged. No regression failed, so there is nothing to compare against START_HEAD.

## What the code commit holds
All of it is in `documents/extraction.py`, plus the tests. `finance/receipt_tables.py`, `documents/item_tables.py` and every other `src/` file are unchanged.
- **Version.** `EXTRACTION_VERSION = "typed-extraction-v59-receipt-engine"`. `COUNT_LINE` and `NOT_CODES` now come from `item_tables` (`extraction` imports them back under the same names, P1). Their text is the same.
- **`run`.** For a receipt with at least one text page that has a layout, it calls `receipt_tables.read(evidence)` once, inside `try`. Any exception is logged with `log_failure(log, "item table read", exc, run=run_id)` and `items = ITEMS_FAILED`. The call goes through the `receipt_tables` module attribute, so the contract's fault double (`monkeypatch.setattr(receipt_tables, "read", …)`) reaches it. Bills and invoices are not read by the item engine here (SL-06). Every `self.read(…)` call gets `items=` and `home_currency=`.
- **`read`.** For each part with a text page it does `receipt_tables.for_lines(items, ids, item_currency(lines, home_currency))`. Even a one-part file goes through `for_lines`, as SL-02's handoff asked.
  - A part whose page holds an item table drops every `pdf_text` table (`items_tables_of`, OD-1) and takes the engine's cells.
  - A text page with no item table is read like a photographed one, with one `NO_ITEM_TABLE` note per page.
  - `ITEMS_FAILED` gives every part `ITEMS_FAILED_NOTE`, no `pdf_text` table and today's layout notes.
  - A part with no text page is read as before.
  - `item_currency` takes the part's one printed ISO code, else the home currency (OD-9).
- **`read_form` and `paystub_table_context`.** `item_engine` tables count as engine tables, map to `pdf_text` and send their `roles`. The row question says the application copies amounts from the cited cells.
- **`anchor_items`** (P5, without summary items). It returns 7 values: header, rows, cell references, summary references, item lines, notes and guesses.
  - **Copy.** Each row's line total comes from its cell, signed per FR-157 (and the worked-out product for a `Worked` row). Quantity and unit price come from their cells, else from the joined count line. Weight, unit and price per weight come from the joined weight line. The code and tax-code mark come from the print, else the model's. The evidence is every line of the row, joined lines included. A blank cell stays blank.
  - **Matching.** A model line takes the first row it cites, and a line citing a row's own lines claims it before one citing only a joined line. A second line on a taken row gets the "printed under" note when it cites only a joined line, else "Two items were read from the printed line". A line citing a printed summary amount is left out as "a printed total". A line citing no row is kept only when `amount_supported`. An engine row no line took is added with its printed label, `taxed` None, a note and an `unclassified_row` guess. `read` then sets that row's category to None after `describe_purchase`.
  - **Summary amounts.** Subtotal, tip, gratuity, order discount and total, and tax (a plain tax anchor, else the sum of the coded ones), are the printed values. Several distinct values give the "printed as A and B; A, the first on page N, was used" note. A dining receipt's tip and total are left to `dining_total.decide` (OD-12).
  - **Tax lines and tenders.** A model tax line citing a coded tax anchor takes the anchor's printed amount, and a coded anchor no line cites is added. A model tender citing a tender anchor takes the anchor's amount. Their evidence is the label line plus the amount's line.
- **Record notes and storage (G6).** Engine notes, `item_part.notes`, the unplaced notes, `NO_ITEM_TABLE` and the `anchor_items` notes are record notes. A receipt read with `item_engine` True stores `details["notes"]` and `details["guesses"]` in its kind's details. A photographed or scanned receipt stores none.
- **Version-pin tests.** Exactly the five edits the contract lists, the version string only. `tests/test_dining_baseline_capture.py` is not edited.

## Tests (`tests/test_receipt_engine_record.py`, 31 tests, new)
- **SC-146:** step 3 (EXP-GROC from STUB-GROC-WRONG: codes, tax codes, quantity 10 at 4.19, tax lines, tender, shares `[445, 4347, 1400]`, C-auto, no grid, model calls); step 4 (the question carries `page-1-items-1` with its roles and cells and no `-layout-table-`); step 5 (a stub listing the total-savings, reference, tender and change lines gets no item and notes naming `TOTAL SAVINGS` and `printed total`); variants (b) joined marks, (c) weight, (d) count that doesn't make the amount, (e) stray line, (f) shuffled stream.
- **SC-147** (RC-ONLINE, ONLINE-ODD, ONLINE-SWAP) and **SC-148** (a) and (b), asserted on the goods rows, quantity and unit price, the summary amounts, the tender, notes and guesses. SC-148 (b) asserts one `item_column` guess whose text is also a note naming `Page 1` and `right-most`.
- **SC-152** (a), (b), (c), **SC-153 (b)** (both reasons, nothing else), **SC-169** steps 2 and 3, and the not-anchoring helper, which runs in every `finished(run)`.
- **SC-156:** (a) both flat receipts equal `flat_baseline.json` plus the page note; (b) RC-SMALL-2P; (c) a reading saved without layout.
- **SC-157** (a) with the `caplog` assertions and (b).
- **SC-164:** step 1; step 2 for an undecided receipt (reused False) and for a verified one (the `receipts`, `receipt_items` and `receipt_tax_lines` rows unchanged); step 3 as the migrations listing at START_HEAD (84 files, last `084_donation_screenshot.sql`).
- **SC-165** receipt (GROC-STRAY, ONLINE-WAS-EQ), and the duplicate-capture variant.

Mutation checks, restored afterwards: the `anchor_items` branch turned off failed 19 of 31 tests, anchored tax lines turned off failed 7, and anchored tenders turned off failed 7.

## Deviations and decisions for the orchestrator
1. **Layout waiver is wider than P6.2's wording.** The plan says `unresolved_columns` is waived only on pages holding an item table. The contract's SC-156 (b) expects C-auto on RC-SMALL-2P, whose page 2 has no table, and the reader does flag that page (`Page 2 PDF layout needs review: unresolved_columns.`). I pass `text_pages=layout_pages` to `pay_layout_notes`, as the bill path does. Every text page with a layout whose only issue is `unresolved_columns` is waived. Other layout issues still stay, and the flat receipts' baseline issues (`[]`) are unchanged. This follows the contract over the plan sentence, and the orchestrator should look at it.
2. **Rows' amounts are not checked in any chunk of a receipt the item engine read.** Today an uncovered chunk's amounts are checked in `ask`, and a miss fails the document. That would make SC-152 (c) (`Gift wrap` citing the `Order #…` line, which is in an uncovered chunk) impossible: the run would fail instead of leaving the line out with a note. `anchor_items` applies `amount_supported` itself and leaves the line out with the note. The change is the `unchecked` flag in `read_form`, and it applies only when a part has engine tables.
3. **The stubs' summary amounts are "wrong but printed".** The contract's STUB-GROC-WRONG (subtotal 60.18, total 64.92) and STUB-ONLINE-WRONG (subtotal 81.96, total 85.05) values are printed nowhere, so the summary question fails its citation check before Record. The summary question's subtotal and total are swapped instead (subtotal 61.92 or 84.05, total 59.18 or 80.96), and the tax is a printed unrelated value. The tax lines' amounts (2.01, 2.73) and the tender's (64.92) are the contract's literals. The item questions' amounts, quantities and unit prices are the contract's wrong values. No expected value changed.
4. **Summary charges are SL-04's.** SC-147, SC-148 and SC-152 therefore assert the three goods rows, not the `Shipping` item, the total check or C-auto on RC-ONLINE. RC-ONLINE's record carries today's total-check issue until SL-04. SL-04's tests should add those assertions, and the tests here don't pin the issue text, so they won't need editing. `anchor_items` returns 7 values, not the plan's 8: `summary_items` is added in SL-04.
5. **Not built here, SL-04's by the plan:** unit-price rates (`printed_rate`, so a unit price like `0.085` is copied as printed text), the money-off note and sign checks (the copied amount of a money-off row is negative text, but `normalize`'s minus rule can flip some forms), the worked-out line notes and marks (a `Worked` row's product is copied as its line total), the `discount` field from the money-off row (a model `discount` is kept only when printed in the row's own lines), and cell evidence for tax lines (the evidence is lines, not the amount's cell).
6. **A held `Item` quirk:** an item the engine adds gets `taxed` None and `tax_code` from its printed mark.

## Open issues
- `ITEMS_FAILED` is flagged on every part of the file, including a part with no text page (a scanned part of a mixed file). The note names item lines the part may not have.
- SC-157 (c) (RC-PAIR with the engine fault), SC-159, SC-157 (c) and the retry and concurrent variants are SL-05's.
- No docs changed (SL-11).
