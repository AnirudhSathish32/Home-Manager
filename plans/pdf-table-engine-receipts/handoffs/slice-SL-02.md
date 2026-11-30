```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: bbf2c3d9f79e45fa41807857fa05a5ed3c10cd18
end_head: 70deade74154f321acc903f60cdd41b17a3d526a   # the code commit; the handoff commit follows it
commit: 70deade74154f321acc903f60cdd41b17a3d526a
changed_files:
  - src/home_manager/finance/receipt_tables.py   # new
  - tests/test_receipt_engine.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py -q"
    exit_code: 0     # 228 passed (158 from SL-01, +1 parametrized case from the tightening, +69 new)
  - command: ".venv/bin/ruff check src/home_manager/finance/receipt_tables.py tests/test_receipt_engine.py"
    exit_code: 0
escalations: []
```

## What the code commit holds
`finance/receipt_tables.py` (P4), built on `documents/item_tables.py` and the pay-stub and bill adapters' helpers, none of them changed.
- **`read(evidence, currency=None)`** reads with `item_tables.read`, decides each table's roles, moves a table with no line total (and no worked-out proof) to `other_tables`, and adapts the rest. It returns `ItemTables(reading, roles, adapted, guesses, notes, engine_pages, line_pages, lines_of, worked)`, plus three extra fields: `raw`, `base` and `currency`. `raw` and `base` are what `for_lines` decides again from.
- **Roles, in FR-156's order.**
  - (a) A product triple. G1 says which of the pair is the quantity: all whole numbers, then fewer decimals, then a quantity heading, then the left column. When several columns could be the line total, the one that adds up wins, then a heading, then the right-most with an `item_column` guess. That is ONLINE-WAS-EQ.
  - (b) A column whose signed values add up to a target.
  - Then FR-163's worked-out proof, then (c) headings and (d) a single column.
  - Every other column is `other`. An integer column under a quantity heading is `quantity`.
- **`decided_by`** is `product`, `sum`, `heading`, `single`, `guess` or `worked_out`.
- **Targets** (`targets_of`): the printed subtotal and that plus an order discount already inside it, else the subtotal worked out from the total.
  - The inside-discount rule calls `splits.discount_off(subtotal + charges, …)`. I did not touch `document_checks` or `splits`: passing `subtotal + charges` gives the P7.8 rule with no change to them.
- **Money off** (`signed`, `money_off`): a minus, parentheses, a trailing minus or `CR` make an amount negative, and so does an unsigned amount whose label starts with a `MONEY_OFF_WORDS` word. An explicit `+` is never money off. The adapter sets `row.money_off`.
- **Worked out** (FR-163, G2): every row of the table gets a `Worked(quantity_text, unit_price_text, product)`, one `line_total_worked_out` guess, and the note `Line N: no line total is printed; worked out as 2 × 7.99 = 15.98, which with the other lines makes the subtotal 80.96.` N counts from 1 within the part.
- **OD-9:** an integer column is money when the currency's exponent is 0 or its values make a target. `currency=None` counts as two decimals.
- **Adapter:** `SimpleNamespace(id, page, pages, source="item_engine", header_rows, rows, roles {cell index: role}, spans, order)`.
  - Each row is `(id "<table>-row-<r>", line_id, line_ids, cells, label, code, mark, money_off, worked, joined, page)`.
  - Cell 0 is the label, with the code and mark words left out. `line_ids` run own lines first, then joined lines.
- **`for_lines(items, line_ids, currency=None)`** keeps the part's rows, anchors, unplaced lines, after-total lines and pages without tables, then decides roles and worked-out totals again on that part. Its input is not changed.
- **`split_anchors(items)`** returns `{evidence line id: [("amount_due", value)]}` for `total` and `balance_due` anchors (P8.2).

## Tests (`tests/test_receipt_engine.py`)
**SL-01 gaps tightened**, using contract values only:
- SC-149 now asserts the anchor labels `shipping` and `discounts`.
- SC-150 now asserts `delivery fee`.
- SC-147's heading-word citation test is parametrized over RC-ONLINE and ONLINE-ODD.
- SC-154 b now asserts the contract's exact anchor list.
- SC-148 a/b assert Qty r 290, Was r 360, Price r 430 and Total r 520, each within 5 pt.
  - A column of 1s ends up to 3.3 pt short of its `r`, so the tolerance is 5 pt. The columns are at least 70 pt apart.

**New tests:**
- SC-146 step 2 roles (five variants).
- SC-147 step 1 roles (three variants).
- G1 on INV-TEXT, INV-RATE and a JPY tie.
- SC-148 a/b engine steps, plus a heading variant and the unheaded two-column and all-`other` cases.
- SC-151 signs: all four variants, an explicit `+`, six money-off words, and the returned item staying unsigned.
- SC-154 step 1 engine: the contract's note wording, plus a total-derived target, half-up rounding and the "nothing worked out" cases.
- SC-169 steps 1 and 3, and OD-9 per currency.
- `targets_of`.
- The adapter: ids, line ids, joined lines, roles by cell index, a blank cell, no layout.
- `for_lines`: a pair, a cut inside a page, two worked-out receipts numbered from 1 each, pages without tables, and input unchanged.
- `split_anchors`, determinism, and an import check.

No existing test was deleted or rewritten. Edits to existing tests: `test_sc148_a`/`b` gained the position assertion, and `test_sc147_step1_the_heading_words…` was parametrized over RC-ONLINE and ONLINE-ODD.

A mutation check, restored afterwards, showed the tests catch these breaks:
- worked-out turned off,
- the label money-off rule turned off,
- the inside-discount rule turned off.

Turning off G1's whole-number rule changes nothing. Its cases are all covered by the fewer-decimals rule, so it is redundant, not untested.

## Notes for later slices
- **A split cut by `for_lines` keys on a row's own saved lines.** In the synthetic fixtures a row's label and amount are separate saved lines, in label-then-amount order across the page. A part's `line_ids` must hold a row's lines for the row to belong to it. SL-03/SL-05 should cut by evidence lines as Record's `segments` do. My cut test builds its ids from the rows' own `line_ids` for that reason.
- **Cell ids.** When a row's words are one cell of a projected native table, the adapter keeps that projected cell id (FR-66, `native=True`). The `<row id>-cell-<n>` form holds only where no table is projected (RC-GROC). The test says so.
- **A one-row table is not a table** (SL-01's support rule). It is not a role bug.
- **Whole-file `read` judges every table against the union of the file's anchors.** Its worked-out target comes from the file's first total, so it is exact only for one receipt. Record must use `for_lines` per part, and SL-03 should call `for_lines` even for one-part files.
- The decimal-places text for unit prices (P7.5, `printed_rate`) is not here. SL-04 imports `bill_tables.printed_rate`. `ItemRow.amounts` keeps the printed token text.
- No docs changed. The word lists and roles are documented in SL-11.

## Open issues
None. The orchestrator runs the full suite once, after the last slice.
