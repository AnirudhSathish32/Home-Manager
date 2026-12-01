```yaml
slice: SL-13
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: af717a8e43856758969ca3e206db4fc3d5d98557
end_head: 66134f664d6946dc44776e3569a60b63cf1b7b79   # the code commit; the handoff commit follows it
commit: 66134f664d6946dc44776e3569a60b63cf1b7b79
changed_files:
  - src/home_manager/finance/ledger.py              # CR2-1
  - src/home_manager/documents/item_tables.py       # CR2-2 (settle), CR2-4 (prepare, read(..., prepared_pages))
  - src/home_manager/finance/receipt_tables.py      # CR2-4 (ItemTables.prepared, for_lines reuses it)
  - tests/receipt_engine_fixtures.py                # RC-CROSS, RC-SMALL-3P (RECORD_FIXTURES)
  - tests/test_receipt_engine.py                    # CR2-2, CR2-4
  - tests/test_receipt_corrections.py               # CR2-1 (exchange_outputs takes any number of lines)
  - tests/test_evals.py                             # CR2-3
  - docs/money.md, docs/documents.md                # what is built; no heading renamed
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_segments.py tests/test_evals.py tests/test_eval_tasks.py -q"
    exit_code: 0     # 559 passed (394 s)
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q"
    exit_code: 0     # 257 passed, 120 skipped (the generator's own: a file recorded by the other test); zero misses (280 s)
  - command: ".venv/bin/python -m pytest tests/test_bill_engine.py tests/test_bill_engine_generator.py tests/test_paystub_engine.py tests/test_table_engine.py -q"
    exit_code: 0     # 1032 passed (290 s)
  - command: ".venv/bin/ruff check <every changed .py file>"
    exit_code: 0
escalations: []
```

## Per finding

**CR2-1 (ledger.py `guard_line_corrections`).** Amounts are compared unsigned (`same()`) only when all of these hold: the receipt's direction is return, this reading's lines share one sign, the previous reading was not an exchange (the `stored` lines, signed, and the old `read` amounts do not each hold both signs), and the correction was not made on a bought line (remembered > 0) that now prints negative. Anything else compares signed. SL-08's whole return (remembered −2500, printed +2500 before the sign flip, one-sign history) still applies. The two checks on the history are made separately: `stored` is post-flip and `read` is pre-flip, so their union would look mixed on a whole return. Regressions in `tests/test_receipt_corrections.py`: `test_cr2_1_a_purchases_correction_is_held_when_the_exchange_is_read_again_with_only_returned_lines` (the reviewer's repro through Extract and the real services: MUG +450, PAN −500, LAMP −450, code on line 1, read again with LAMP and PAN; held with its reason "that line now prints -4.50, not 4.50.", the correction rows unchanged, the persisted items `(1, LAMP, None), (2, PAN, None)`, receipt in To check); it **fails on the old code** (confirmed by reverting `ledger.py`). `test_cr2_1_a_returned_lines_correction_is_held_when_a_bought_line_takes_its_place_in_an_exchange` (the reverse, passes on both). (b) `test_cr1_1_a_purchases_correction_is_held_...` and (c) `test_cr1_1_a_whole_returns_correction_still_applies_...` pass unchanged.

**CR2-2 (item_tables.py `settle`).** The `anchored` carry-over from the whole-file settling is gone. A part decides a positional anchor (summary charge, order discount) from its own events: with a total, as before (after the subtotal, or no row between it and the total); after its total never; with no total of its own, only in a part reading and only when the part has a subtotal before it (SC-161 c: page 2's subtotal comes before its Shipping and the amount due is on page 3). Whole-file reading (`keep=None`) is unchanged. Regressions in `tests/test_receipt_engine.py` (new fixture RC-CROSS: page 1 Coffee 4.50, Muffin 3.25, Subtotal 7.75; page 2 Shipping 5.00, Notebook 10.00, Total 15.00): `test_cr2_2_a_part_decides_its_positional_anchors_on_its_own_lines_not_the_whole_files` (the file read whole keeps Shipping a summary charge, page 2 alone and page 2 as a part both give Shipping and Notebook as table rows with only `total 15.00` as an anchor; page 1's part gives Coffee and Muffin and its subtotal) — **fails on the old code** (reverted `item_tables.py` to check). `test_cr2_2_a_part_with_a_subtotal_and_no_total_keeps_the_charge_printed_after_its_subtotal` (INV-JOIN: pages 1 and 2 as one part keep both Shipping anchors; passes on both, it is the SC-161 c guard at engine level). SC-161 c itself, RC-PAIR (SC-159), RC-STACK and RC-STACK-PROSE pass unchanged.

**CR2-3 (tests/test_evals.py).** Both restored-charge assertions moved from the pay-stub test into `test_receipt_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`, now over `added = everything[59:]` (three receipts, two bills): `charges == [[], [3], [], [], []]`, Handling is row 3, goods sum to the subtotal and Handling is 144. Nothing else touched.

**CR2-4 (item_tables.py `prepare`, receipt_tables.py `for_lines`).** `item_tables.prepare(result)` tokenizes each native page and classifies its lines once; `read(result, keep=None, prepared_pages=None)` takes them (copying each line's class entry before it settles it, so one preparation serves any number of parts). `receipt_tables.read` prepares and stores the pages on `ItemTables.prepared`; `for_lines` passes them on and keeps them on its result. Table ids are unchanged (the same builder runs). Test `test_cr2_4_each_page_is_tokenized_once_for_a_file_whatever_the_number_of_parts` (a counter on `item_tables.tokenize_page`, new fixture RC-SMALL-3P, three pages and three parts, a part read twice): 3 calls after `read`, still 3 after the parts, and the parts' table ids equal the file's; **fails on the old code** (12 calls).

## Deviations and notes
- No contract value changed; nothing escalated. `charge_tables.py` and bills/pay stubs untouched (their suites pass).
- `exchange_outputs` in `test_receipt_corrections.py` now sizes `item_categories` to the number of lines (it was fixed at 3); no assertion edited.
- A subtotal-less part with a positional anchor and a total now reads it as an item whenever an item row lies between the anchor and the total (the old rule's own wording), so a whole file of several receipts no longer gives one part another part's decision. Parts of a file read whole are not affected.
- `docs/money.md` (the guard's sign rule) and `docs/documents.md` (a part's own anchors, the pages prepared once) updated; no heading renamed.
- Not run, by instruction: the full suite. Nothing under `P:\` was read. Scratch patch files were in `/tmp` only (used to check each regression fails on the old code, then reapplied).
