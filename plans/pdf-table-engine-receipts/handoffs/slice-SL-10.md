```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: c77e9368283c5edb43443c692cae148bcca5d2df
end_head: a835e271b1da08c6a56ca3c9c45b0548b5ac8a5f   # the code commit; the handoff commit follows it
commit: a835e271b1da08c6a56ca3c9c45b0548b5ac8a5f
changed_files:
  - evals/receipt_pdf_layouts.py                 # new: the seeded generator (`make(seed, index, **choices)`, `variations`)
  - tests/receipt_engine_generator.py            # new: SEED = 20261201, CASES = 120, `layout`, `build`
  - tests/test_receipt_engine_generator.py       # new: 378 tests
  - scripts/statement_diagnose.py                # the `receipt` mode (P11)
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q"
    exit_code: 0     # 246 passed, 120 skipped (each case runs in the receipt test or the invoice test and skips in the other), 12 xfailed (6 cases, strict, see escalations); 4m43s
  - command: ".venv/bin/python -m pytest tests/test_bill_engine_generator.py -q"
    exit_code: 0     # 281 passed, unchanged (4m04s)
  - command: ".venv/bin/ruff check evals/receipt_pdf_layouts.py tests/receipt_engine_generator.py tests/test_receipt_engine_generator.py scripts/statement_diagnose.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q -k 'diagnose or engine_rows or generator_only'"
    exit_code: 0     # 132 passed, 6 xfailed (12 s): the probe, the engine-level rows and the generator's own rules, run again after the last small edit
escalations:
  - id: SL10-E1
    what: "A generator miss: the item engine reads no row whose amount is a whole number (a currency with no decimals, JPY) and has a tax-code mark apart (`601 T`)."
    where: "`documents/charge_tables.py cells_of` (shared with the bill reader): an integer is a cell only when it stands alone in its run, so `601 T` is no amount and the page has no item table at all. FR-151 (a mark after an amount) and OD-9 (a whole number is money in an amount column) each hold alone; the contract's RC-JPY has no marks. `601T` joined has the same shape (`JOINED_MARK` needs a decimal)."
    cases: "6 of the 120 files: 19, 26, 33, 89, 105, 115 (all JPY with marks apart). They are strict expected failures (`ESCALATED_ROWS`, `ESCALATED_RECORD`), still judged in full, so they fail loudly once the engine is fixed; every variation they hold is also held by a case that passes (a test asserts it)."
    why_not_fixed_here: "The cause is the shared run/cell shape in `charge_tables`, not item-table code; a fix would change how an integer in a run with a mark is read for every reader, or add a new run-splitting step to `item_tables.prepared` that also moves `mark_of` and the integer-column rule (OD-9). That is more than a small fix inside this feature's engine."
    decision_needed: "Fix the engine (read a whole number followed by a mark as an amount and its mark), or accept the limit and say so in the spec (FR-151/OD-9) and `docs/documents.md`. Until then SC-166's \"zero misses\" holds for 114 of the 120 files and the other 6 are named."
```

## What the commit holds

### `evals/receipt_pdf_layouts.py` (P12)
- `make(seed, index, **overrides)` gives a `Layout(pages, documents, choices)`; `draw` balances each dimension with `statement_layouts.pick`; `settle` holds the rules that keep a file decidable. Random draws come from `random.Random(f"{seed}:{index}")` in a fixed order, so the same two numbers give the same bytes.
- It writes no PDF. `tests/receipt_engine_generator.py` re-exports it with `SEED = 20261201`, `CASES = 120`, `layout` and `build` (`make_pdf`), as the bill generator does.
- **FR-174 variations drawn:** kind (POS slip, online order, dining order, fuel, invoice); headings known, unknown, none, one or two lines; product codes before the label; marks apart or joined; quantity × unit price with a line total column, without one (worked out), and price before quantity (no heading); a was column; a unit price with three decimals; count, weight and volume lines; a reference line; unpriced and priced side lines; money off signed, trailing minus, parentheses, or by label; coded tax lines, one TAX line or none; tip and gratuity; a summary charge; an order discount; card and cash tenders with change; a savings line; a printed subtotal or not; two pages with a continuation; one or two receipts a file; JPY; invoices paid, unpaid and partly paid, with discount, shipping and tax, in files of 1 to 3.
- **Expected values come from the inputs:** each item (printed label, model description, line total, quantity, unit price and its printed text when not whole cents, code, mark, weight, money off / charge / worked), the subtotal (the items' sum), discount, tax and per-code tax lines, tip, gratuity, total, tenders, notes (money off, worked out) and guesses; an invoice's lines in printed order, its total, subtotal, tax, payments and balance due.
- **Rules in `settle` (not engine misses):**
  - A table needs two full rows per page to have columns (FR-04), so a two-page file breaks after two full rows.
  - The first row of a quantity table has quantity 2 or more: a unit price equal to its line total on every row can't be told apart (the contract's ONLINE-WAS-EQ).
  - A summary charge, an order discount and a tip print a subtotal (OD-4).
  - A receipt with neither a subtotal nor a tax line, or with money off and no subtotal, can't be cross-checked, so it would wait in To check (the "Amounts could not be cross-checked" issue and the exchange sign check at `extraction.py:2979`). Both are today's rules, outside the engine; I left them out of the draw and name them here rather than hide them.
  - A second receipt in a file is of another kind than the first.

### `tests/test_receipt_engine_generator.py`
- **`test_generator_only_case_engine_rows_are_exact` (120):** every file read by the real reader; the engine's item rows (label, code, mark), no unplaced line, no other table and the guesses equal the expected ones.
- **`test_case_is_recorded_exactly_through_the_real_services` (receipts) and `test_invoice_file_is_recorded_exactly_through_the_real_services` (invoices):**
  - Real reader, `ReceiptService`, `ExtractionService`, `local_model` by schema.
  - The stubs are built from the case: classification, merchant, one description per item row citing its printed line, the tenders the print shows, JPY's currency. Dining also gives its printed total, tip and gratuity (OD-12: the model's reading decides them). An invoice's stub gives its keys and goods lines.
  - They give no item amount, quantity or unit price, no summary amount and no tax line.
  - The assertions are the lists above plus: no unplaced note, `review_status` verified with no issue (so every check holds), the split reason on each of two receipts, a partly paid invoice held with FR-168's partly-paid reason, the split note on files of several invoices, C-money, C-no-anchoring-notes and C-ledger.
- **`-k diagnose` (3 kinds):** `scripts/statement_diagnose.py <pdf> receipt` as a subprocess with `-I` and `TMPDIR` set to a fresh folder.
  - Asserts the folder is empty afterwards, the folder it named (`temporary folder: …`) is gone, no `local_model` request, and the contract's SC-168 counts and forbidden list for RC-GROC and INV-MULTI (`3 invoices: pages 1, 2, 3`).
  - One generated file of each kind, number of documents and number of pages: no document word, amount, date, code or card digit; the rows it counts equal the generated rows; an invoice file's invoices and pages equal the generator's.
  - The line naming the temporary folder is removed before the output is scanned (its random name can hold digits).
- **Generator rules and coverage:** byte-identical PDFs on regeneration and another seed differs; at least 100 files; every FR-174 tag in `variations` occurs, also among the non-escalated cases; the arithmetic of every file holds.
- A miss prints the seed, the case index and the layout choices.

### `scripts/statement_diagnose.py` (P11)
- `receipt` mode: `receipt_section(result)`, after printing `temporary folder: <path>`. Per page: item tables with each column's edge, extent and zone as a percentage of the page width, its kind, role and how decided; counts of rows, joined lines by kind, anchors by kind, other tables, after-total lines, unplaced lines; guesses by kind; and, for a file with an invoice-number key, `N invoices: pages …` from `bill_split.bill_parts(lines, receipt_tables.split_anchors(items), invoice=True)`.
- Shapes and counts only; it prints no label, heading word, amount, date, code or card digit. It needs no model. The docstring and usage lines describe the mode.
- **Deviation from P11's wording:** the plan says "through the same `masked`/`shape` helpers as `bill_section`". `bill_section` uses neither, and `receipt_section` has nothing to mask (counts and kinds only), so it uses neither either.

## Things for the orchestrator
1. **SL10-E1** above is a real engine miss the generator found. The tests are green with it named; the decision is yours (see `decision_needed`).
2. **Run time.** `tests/test_receipt_engine_generator.py` takes about 4m43s, as the bill generator takes about 4 minutes; each of the 120 files goes through the store and the services.
3. **The plan lists no change to `tests/test_receipt_engine_record.py` or `tests/test_invoice_engine.py`.** I import their helpers (`ReceiptRun`, `started`, `scoped`, `SPLIT_REASON`, `InvoiceRun`, `records_of`, `SPLIT_NOTE`) and changed neither file.
4. **Not run (by instruction):** the full suite. Beyond the row's two commands I ran ruff on the four files and the `diagnose or engine_rows or generator_only` subset once more after the last edit.
5. **Docs.** `docs/documents.md` and `docs/evals.md` (the generator's words and the probe) are SL-11's. `evals/README.md`, `evals/synthetic.py` (which draws five files from this generator) are SL-11's.
6. **Scratch files:** I used `/tmp/explore*.py` and a temporary debug test while working; the debug test is deleted and nothing of them is in the commit. The two PDFs I wrote to `/tmp` for a manual run of the probe hold synthetic fixtures only.

## Open issues
- SL10-E1, as above.
