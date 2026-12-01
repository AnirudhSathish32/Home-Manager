```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: f0bcb0370c302f043bb3e9ad5aa45058568a0970
end_head: c7e9cfcc6e42d97789d56b6f395a7e8cc0268f8b   # the code commit; the handoff commit follows it
commit: c7e9cfcc6e42d97789d56b6f395a7e8cc0268f8b
changed_files:
  - src/home_manager/documents/bill_split.py
  - src/home_manager/documents/extraction.py
  - tests/test_invoice_engine.py        # 12 new tests (SC-161, SC-164 (4), SC-165 INV-MULTI, retry/duplicate/restart, D-P9) + helpers
  - tests/test_bill_split.py            # the SC-163 edit: the sc128 invoice test and the `answer(..., invoice_at=...)` helper
checks:
  - command: ".venv/bin/python -m pytest tests/test_invoice_engine.py -k \"sc161 or sc164 or sc165 or multi or not_invoice\" -q"
    exit_code: 0     # 15 passed, 12 deselected
  - command: ".venv/bin/python -m pytest tests/test_bill_split.py tests/test_bill_engine.py tests/test_bill_engine_record.py tests/test_paystub_split.py tests/test_receipt_segments.py tests/test_library.py -q"
    exit_code: 0     # 522 passed
  - command: ".venv/bin/python -m pytest tests/test_invoice_engine.py -q"   # extra: the whole file
    exit_code: 0     # 27 passed
  - command: ".venv/bin/ruff check src/home_manager/documents/bill_split.py src/home_manager/documents/extraction.py tests/test_invoice_engine.py tests/test_bill_split.py"
    exit_code: 0
escalations: []
```

## What the code commit holds
- **`bill_split.py` (P8.1).** `INVOICE_KEYS`, `INVOICE_KEY_LABELS` (the labels live here, not in `charge_tables.KEY_LABELS`), `INVOICE_LABEL`, `INVOICE_LABEL_KIND`; `NAMES` gains `invoice number` / `invoice date`. `key_of(line, invoice=False)`: with `invoice=True` the invoice labels also match; an invoice number is its first word, compared lowercased; an invoice date is read like a statement date. `bill_parts(lines, anchors=None, invoice=False)`: with `invoice=True` the keys are `KEYS + INVOICE_KEYS` (invoice number and date come after `account` for naming a differing key). With `invoice=False` nothing changes.
- **`extraction.py`.**
  - **`ExtractionService.bill_parts` (P8.2)** now returns `(parts, changed, reasons, invoice)` and takes `items` and `invoice=None`. `None` decides from the text: some line is an invoice-number key line (`key_of(line, True).kind == "invoice_number"`, D-P3). With invoices, `anchors` are the bill engine's plus `receipt_tables.split_anchors(items)` (copied, never mutating the engine's lists), and the rule is called as `bill_split.bill_parts(lines, anchors, invoice=True)`. Without them it is called exactly as before, so the existing `lambda lines` / `lambda lines, anchors=None` monkeypatches in `test_bill_split.py` still work. A rule that raises still gives `BILL_SPLIT_FAILED` with one `log_failure`. The user's own split returns early with `invoice=False`.
  - **`run` (P8.3).** The per-part classification and reading is now a `while True` pass (at most two). After the first pass, for a bill file with more than one reading:
    - some parts are invoices and some are not: today's one-document re-read with the same note, now read by the engine (the old D16 `any(...)` is now `any and not all`);
    - every part is an invoice: the split stands (no code needed: `record` already stores `BILL_SPLIT_NOTE` and `split=len(parts)>1`);
    - invoice keys were used and no part reads as an invoice: the file is split by today's rule (`bill_parts(..., invoice=False)`), and when those parts differ the loop runs again (D-P9). The second pass classifies and reads the new parts, or reads the whole file once if today's rule gives one part.
- **`tests/test_bill_split.py` (the SC-163 edit, as the contract lists it).** `test_sc128_a_part_that_reads_as_an_invoice_makes_the_file_one_document_on_todays_path` keeps its name, its one-document and note assertions. Its last assertion flips: the whole file's lines questions carry `page-1-items-1`, `page-2-items-2`, `page-3-items-3` (the item engine), none of the bill engine's charge table. The `answer` helper asks an invoice's summary once, and for `whole_invoice` it adds one summary and one (empty) lines answer per run of the whole file (the engine's runs; the old single answer was too few). I changed no other test in the file.

## Tests (tests/test_invoice_engine.py, 12 new)
- **SC-161.** Step 1 (INV-MULTI: 3 segments, EXP-INV-TEXT / EXP-INV(2) / EXP-INV(3) with their lines, quantities, unit prices and invoice amounts, C-auto, `Split from a file holding several bills`, segments not confirmed, spans by page, each summary asked once, 4 classifications, no `-layout-table-` ids; spending 17238, 3206 and 4330 on their due dates, 24774 in all). Step 1 through the real app's `GET /api/documents/{id}/segments` (3 segments, not confirmed). Step 2 (INV-MIXED: one document, the note, no segments). Step 3 (INV-JOIN: 2 segments, invoice 1 holds one reason naming `Page 2`, invoice 2 is EXP-INV(3)). Step 4 (a rule that raises: one document, `BILL_SPLIT_FAILED` as an issue, one `log_failure` naming `RuntimeError`, no log record with `ACME` or `172.38`). Step 5 (key labels: the three invoice-number labels are one key, the invoice date reads like a statement date, `invoice=False` sees none; a rule-level check that the same file splits only with `invoice=True`). Step 6 (INV-2042 alone beside INV-MULTI: both count).
- **SC-164 (4).** INV-MULTI seeded as one undecided invoice (v58, engine fault double, a split rule returning one part), then Extract again: 3 segments, segment 0 keeps its receipt id, 1 and 2 are new.
- **SC-165 (INV-MULTI).** A second run on the same reading: the same rows of `receipts`, `receipt_items`, `receipt_tax_lines`, `record_corrections`, `financial_evidence_links`, `document_segments`, the same notes, guesses and issues, the same question counts, equal engine reading.
- **Variants.** Retry (part 2's summary a model error: the run fails and nothing is in `receipts` or `document_segments`; Extract again gives the step 1 end state, 3 rows each); duplicate capture (one blob, 3 invoices); restart (`record` raises `KeyboardInterrupt`, `recover`, then the clean end state).
- **D-P9 (`-k not_invoice`).** A two-page mini bill (`bf.mini_pages(1, 1)`) with `Invoice Number INV-5001` / `INV-5002` on its pages: invoice keys give 2 parts and today's rule 1 (asserted at the rule); both parts read as no invoice, so the file is split again and read as one document (no segments, no split note, `invoice` None). I checked the test fails when the second-pass branch is disabled.

## Things for the orchestrator
1. **Spending dates.** The contract's "spending counts 17238, 3206 and 4330" holds on each invoice's **due date** (10-31, 11-07, 11-14), not on one month: October holds only 17238. I assert it per day and 24774 over 2026-10-01 – 2026-11-30. The ledger code is unchanged; INV-TEXT's SC-160 step 2 already counts on its due date.
2. **`category_splits` ids in SC-165.** Each publication deletes and rewrites an invoice's `category_splits` rows (new ids), as before this change; the contract's SC-165 list does not name that table. I compare it without its row id (`stable()`), and compare the contract's tables exactly (SL-03's `snapshot` helper, imported).
3. **SC-164 (4) seed.** At START_HEAD an INV-MULTI file already split into parts and re-read as one document (the D16 branch), so "recorded as one undecided invoice" can't come from the new code. The test seeds it with the previous version, the engine fault double and a monkeypatched split rule that returns one part (same call signature as the real one).
4. **`bill_parts` return shape.** It now returns 4 values (the `run` call is its only caller; `bill_split.bill_parts` keeps its single `BillSplit` return).
5. **INV-JOIN's reason wording.** The key that names page 2 is `due date` (a different due date on page 2 is the first differing key in `KEYS`), so the reason reads "Page 2 prints its own due date (...) but no amount due ...". The test asserts `Page 2`, `no amount due` and `before it`, not the key name (G8).
6. **Not run (by instruction).** The full suite, and the SL-06 regression files (`test_bill_printed_total`, `test_bill_corrections`, `test_layout_consumers`, `test_bills_ledger`, etc.). `bill_split.bill_parts`'s default path and `bill_tables`' own call of it are unchanged. No failure to compare against START_HEAD arose, so I made no worktree.

## Open issues
None blocking. Docs ("Several bills in one file" saying invoice files split) are SL-11's. The bill-split module docstring does not yet mention invoice keys; SL-11's docs cover it.
