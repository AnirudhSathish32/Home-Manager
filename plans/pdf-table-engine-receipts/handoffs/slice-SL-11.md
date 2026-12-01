```yaml
slice: SL-11
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ed1baf62e5fab3f2271a221624a3fbfb18cc673d
end_head: 709f140908a1ddf87e284ab23f01a38c9c4be18e   # the code commit; the handoff commit follows it
commit: 709f140908a1ddf87e284ab23f01a38c9c4be18e
changed_files:
  - evals/synthetic.py                  # RECEIPT_SEED, RECEIPT_BASE, RECEIPT_FILES, aligned_receipt; five files appended after the 59
  - evals/run.py                        # invoice_file, item_amounts, receipt_table_readers; bill_readers skips invoice files; grade_case counts a receipt's guesses
  - evals/graders.py                    # RECEIPT_GUESS_KINDS, receipt_table_reader, invoice_split_is_right; guess_counts takes the item engine's kinds
  - evals/report.py                     # RECEIPT_TABLE_READERS/COUNTS, receipt_table_summary, receipt_table_comparison, guess_kinds/guess_summary, allowed_keys
  - evals/README.md
  - evals/tasks/decisions.py            # three one-condition edits: skip "aligned" receipts (see deviations)
  - evals/tasks/interpretation.py
  - evals/tasks/reviewer.py
  - src/home_manager/documents/item_tables.py   # one comment: cites the new docs heading
  - tests/test_evals.py                 # 59 -> 64 assertions, 4 new tests, 2 filters narrowed (see deviations)
  - docs/documents.md                   # new "Receipt and invoice lines from the printed columns"; "Several bills in one file"; "Bill lines from the printed columns"
  - docs/money.md                       # "Item categories and splits", "Bills and their lines", "Reading a statement or receipt again"
  - docs/evals.md                       # "The two table readers": receipts and invoices
  - docs/open-work.md                   # FR-42 and invoices built; what is left
checks:
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q"
    exit_code: 0     # 52 passed (97 s), run after the last change to evals/ and tests/test_evals.py
  - command: ".venv/bin/python -m evals.synthetic \"$(mktemp -d)\""
    exit_code: 0     # "Synthetic corpus with 64 cases"
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py tests/test_sampling.py -q"
    exit_code: 0     # 34 passed; these failed (4) before the three evals/tasks edits
  - command: ".venv/bin/python -m pytest tests/test_receipt_layout_task.py tests/test_layout_consumers.py tests/test_agent_instance.py -q"
    exit_code: 1     # 340 passed, 7 failed, 20 errors, all in baseline-failures.txt (no new failure)
  - command: ".venv/bin/ruff check evals tests/test_evals.py src/home_manager/documents/item_tables.py"
    exit_code: 0
  - command: "citation scan: every `docs/<doc>.md \"Heading\"` in src, evals, scripts and tests against the docs' headings"
    exit_code: 0     # no heading renamed; the 5 unmatched citations were already unmatched before this slice (bugs.md, documents.md "Known limits", "Native PDF layout", open-work.md, ui.md)
escalations: []
```

## What the commit holds

### The five files (`evals/synthetic.py`, P12)
- `RECEIPT_SEED = SEED + 4`; `RECEIPT_FILES` fixes every dimension the generator draws (`RECEIPT_BASE`), the index only picks drawn words and amounts. They come after the 59: `BEFORE_RECEIPTS` (new pin in `tests/test_evals.py`) is the sha256 of the first 59, and I checked it equals the same hash taken from `git archive HEAD` (so no id or answer moved).
  - RC-GROC: POS slip, mark apart, count + weight + reference lines, coded tax (two lines), card tender, savings line.
  - RC-ONLINE: online order, Qty / Price / Total columns, card tender.
  - RC-DINE: dining order, plain + priced side lines, tip, card tender.
  - INV-TEXT: one invoice, discount + handling + tax, paid in full.
  - INV-MULTI: three invoices (`stubs.json`).
- The receipts are `receipt` cases, the invoices `bill` cases (the corpus has no invoice type; the app records an invoice as a bill). All `native_pdf`, tag `aligned`, answers from `Layout.documents`. A receipt prints no date, so its `purchase_date` answer is `None` ("not printed"), as the aligned pay stubs' period is. The footer gets `(USD)` as the other aligned files do.
- INV-TEXT has a handling charge and RC-ONLINE has none: `graders.arithmetic` for a receipt (items = subtotal) cannot hold on a receipt with a summary-charge row, and `test_every_synthetic_answer_is_printed_and_adds_up` asserts it for every document. The engine's own summary-charge handling is covered by the generator test (SL-10); the eval's summary-charge counting is covered for invoices only. Say if you want `arithmetic` taught about summary charges.

### `receipt_tables` (`evals/run.py`, `graders.py`, `report.py`)
- `receipt_table_readers(case, documents, evidence)`: a native-PDF `receipt` or `bill` case with a text page and complete rows; a bill is an invoice when a line is an invoice-number key (the app's own D-P3 test, `bill_split.key_of(line, True)`), and then only this reader counts it. `bill_readers` returns None for an invoice file, so the bill counts are exactly what they were. The plan names the function `receipt_tables`; that would shadow the finance module imported under the same name in `run.py`, so it is `receipt_table_readers` (tests monkeypatch `evals.run.receipt_tables.read`).
- Placed amounts = each item row's line total (worked-out product when `items.worked` has the row) + the summary charge anchors, and for an invoice the order discount and tax anchors too (what Record records as lines). A receipt compares signed, an invoice by magnitude (as `bill_reader` does).
- Counts: `documents, lines, exact, left_out, checkable, checks_held, to_review, unplaced, failed, files_split, split_right` + `exact_share`, `checks_share`. `checkable`/`checks_held`: receipt = answers give a subtotal and every line placed and the engine's item rows add up to it; invoice = answers give a total and every line placed and the answers' lines add up to it. `split_right` uses the invoice split on the item and bill engines' anchors (`bill_split.bill_parts(..., invoice=True)`) and compares each part with its invoice's total (`invoice_split_is_right`: the balance due is 0.00 on a paid invoice and would prove nothing).
- Guesses: `grade_case` now counts a receipt record's `details.guesses` (the invoice file path already went through `guess_counts`); `guess_counts` accepts the item engine's three kinds; `guess_kinds` adds them when `receipt_tables` documents were read; `guess_summary` counts them in its suppression threshold. `allowed_keys` gained `receipt_tables` and the three guess kinds (`unclassified_row` was allowed already). `report.md` gets a table and the guess line.
- `receipt_rows` is untouched (it now also counts the three new receipts, by its own definition).

### Tests (`tests/test_evals.py`)
- 59 -> 64 in the six tests the contract names: dry run (192 docs), valid corpus (27 receipts, 10 bills), statements, pay stubs, bills and the formats dry run (256 docs; 80 pages in all, the vision-call counts are unchanged).
- New: `test_receipt_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`; `test_receipt_tables_are_compared_and_the_item_engine_reads_every_aligned_file_exactly` (SC-167: `run` over the five with the generator's stubs; every line exact, INV-MULTI split right, 7 checks held of 7, guesses right, allowlist, no value in `summary.json`, report table); `test_receipt_guesses_are_counted_by_kind_and_right_when_the_values_chosen_equal_the_answers`; `test_receipt_table_comparison_leaves_out_image_receipts_counts_a_failing_engine_and_suppresses_few_files`. `scripted_receipts` reuses `Generated` and `GeneratedInvoice` from `tests/test_receipt_engine_generator.py` (a receipt prints no date, so its double gives none).

### Docs
- `documents.md`: the new section "Receipt and invoice lines from the printed columns" (which pages; rows, product code, tax-code mark and the SL-10-FIX whole-number rule `601 T` / `601T` with `AM`/`PM` and a label's codes staying text; unit and never-money rules; side, count, weight, volume and reference lines with their words and patterns; every anchor word list in match order, prefix kinds and the positional kinds; roles, the heading words, money off words, worked-out line totals, unit prices; summary amounts and charges; unplaced and unclassified notes; failure; several receipts; invoices; the invoice split with its key words; the `receipt` diagnose mode; the generator; known limits). "Several bills in one file" and "Bill lines from the printed columns" now say invoices are split and read by the item engine, and a file mixing invoices with bills is the only one not split.
- `money.md`: summary charges and worked-out line totals ("Item categories and splits"); invoice lines and checks ("Bills and their lines"); a receipt item's held correction, with the reason's wording ("Reading a statement or receipt again"; the old "Receipts are unchanged" is gone).
- `evals.md`: "The two table readers" gains the receipts-and-invoices block; "64-case synthetic corpus". `evals/README.md`: counts, the table-readers paragraph.
- `open-work.md`: FR-42 and invoices built; new "Receipts and invoices ... what is left": U1, real-receipt accuracy unmeasured, D-P1's short codes, D-P2, receipts' member-corrections API, and the receipt that cannot be cross-checked. `docs/ui.md` is untouched (SL-09's text still matches). Headings are stable, so no citation changes; the one comment in `item_tables.py` that said "documented in docs/documents.md, SL-11" now cites the heading.

## Deviations (none changes a contract value)
1. **Three one-condition edits in `evals/tasks/{decisions,interpretation,reviewer}.py`** (`"aligned" not in document["tags"]` on their receipt filters). They build cases from `synthetic.documents()` and need a printed date; the three new receipts print none, so `test_eval_tasks.py` failed 4 tests (`StopIteration` in `reviewer.analysis`). With the edit their case lists are exactly what they were (no earlier aligned file was a receipt). The plan's file list does not name these files.
2. **`tests/test_evals.py` filters narrowed in two places** (beyond the 59 -> 64 numbers): `test_bill_aligned_files_...` takes the bill generator's six as `created[53:59]` instead of "every aligned bill" (INV-TEXT and INV-MULTI are aligned bills too), and `test_bill_comparison_leaves_out_image_bills_...` takes `sorted(created[53:59])` for the same reason. Every assertion in them is otherwise as before. The new tests have their own pin.
3. `receipt_table_readers` instead of `receipt_tables` (name clash, above). `receipt_table_reader` takes no `reasons` (the spec's counts have no `split_review` for receipts).

## Not run (by instruction) and left
- The full suite. Beyond the slice's two commands I ran `tests/test_eval_tasks.py` and `tests/test_sampling.py` (34 passed) and, because they import `evals`, `tests/test_receipt_layout_task.py`, `tests/test_layout_consumers.py` and `tests/test_agent_instance.py`: 340 passed, 2 skipped, 7 failed and 20 errors, and every failing or erroring test id is in `baseline-failures.txt` (`comm` of the two lists is empty).
- The donated corpus (never read). Nothing under `P:\` was touched.
- Scratch files were in `/tmp` only (`/tmp/explore_sl11.py`, `/tmp/dbg_sl11.py`, `/tmp/hash59.py`, `/tmp/headtree`); none is in the repo.

## Open issues
- None blocking. `graders.arithmetic` treats a receipt's summary-charge row as a mismatch (see above); the eval's own corpus avoids it.
