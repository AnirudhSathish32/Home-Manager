# Test contract: pdf-table-engine-receipts
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature pdf-table-engine-receipts
--stage spec`. It isn't copied here, because writing it in would change it.

Every expected value comes from `spec.md`, is worked out by hand from the synthetic fixtures below (arithmetic shown), comes
from the existing tests named below (their assertions at `273005f` are the oracle for "unchanged"), comes from a baseline
captured before any implementation commit (SC-156 only, named as such), or comes from a generator's inputs. None comes from
running the code under change. Where the spec leaves an outcome open, it is listed under "Gaps", not invented.

## Conventions for every scenario
- **Environment.** A `tmp_path` library and database only. Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`,
  `P:\EvalCorpus` or their Linux equivalents. Record tests go through the real services, as the bill tests do
  (`tests/test_bill_engine_record.py` `pdf_store`, `started(…)`): `make_pdf` into the Inbox, `capture`, the reading
  (`ReceiptService`, no vision call for text pages), then `ExtractionService.enqueue` + `run` with
  `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")`, home currency USD
  (`HouseholdConfig(home_currency="USD")`). The receipt is the `receipts` row the run publishes (`run["publication"]`,
  `document_kind='receipt'`); an invoice is the `receipts` row with `document_kind='bill'` and `invoice_json` set; for split
  files, `run["publication"]["segments"]`. API steps use `create_app(…)` with `TestClient`. Browser steps are opt-in
  (`RUN_BROWSER_TESTS=1`, the `served()` helper).
- **Engine-level tests** call the engine on the saved reading as a receipt or an invoice, with no store and no model, and
  stay independent of one another. The entry point and result names are the plan's; the facts asserted (item tables,
  columns and roles and how each was decided, rows with label, product code, tax-code mark, amount and joined lines,
  anchors by kind with their amount, other tables, unplaced lines, guesses, notes) are the spec's.
- **Synthetic PDFs only:** `tests/test_pdf.py` `make_pdf` with dict pages of positioned items `(x, y, text)`, 10 pt
  Helvetica, page 612 × 792. Every page ends with a words-only footer at (40, 40): receipts
  `This receipt is for your records. Amounts are in US dollars.`, invoices
  `This invoice is for your records. Amounts are in US dollars.` (RC-JPY: `… Amounts are in Japanese yen.`), so no page is
  sent to the vision model and the footer holds no amount.
- **Right-aligned amounts.** "r R" means the token's right edge is at x R: its left x is R minus its Helvetica width at
  10 pt (digits 5.56 pt; `,` `.` 2.78 pt; `-` `(` `)` 3.33 pt; `$` 5.56 pt; letters by the Helvetica AFM widths, computed in
  the fixture builder; `tests/bill_engine_fixtures.py` `amounts_at`, `heading`, `left` are reused). Labels start at the
  stated left x. A tax-code mark printed "apart" is its own item at x R + 8; "joined" is part of the amount's token
  (`12.99T`, whose digits end at r R). A trailing-minus token `0.50-` has its digits ending at r R (the `-` past it).
- **P-checks.** Before a scenario's first checkpoint the test asserts the reading has the intended shape: every page is
  `embedded_text` (except SC-162's image receipt), and each amount column's saved word boxes agree on their right edge
  within 0.5 pt; for the corpus's flat-text receipts (SC-156) it asserts the opposite: their item amounts' right edges
  differ by more than the engine's column tolerance. A failed P-check is a fixture or reader problem, never a reason to
  change an expected value (for SC-156, see G11).
- **C-net.** The autouse fixture blocking non-loopback sockets stays on. Only `local_model` on loopback is reachable.
- **Shared checks**
  - **C-money:** `receipts.subtotal_minor`, `tax_minor`, `tip_minor`, `discount_minor`, `total_minor`, `amount_due_minor`
    and every `receipt_items.line_total_minor`, `unit_price_minor`, `discount_minor` are integer or null (`typeof`);
    currency as the fixture says; every `minor` in details is an integer.
  - **C-docs:** the sha256 of each fixture's original and every file of its reading folder is unchanged by Extract,
    Extract again, the split actions and the corrections.
  - **C-items(expected):** the record's `receipt_items` ordered by `position` (printed order; SC-162 depends on it) equal
    the expected list of `(description, line_total_minor)` exactly, with no extra item; where listed, also `quantity` (the
    printed text), `unit_price_minor`, `product_code`, `tax_code`, `taxed`, `discount_minor`, `category`.
  - **C-tax-lines(expected):** `receipt_tax_lines` for the receipt, in printed order, equal the expected
    `(code, amount_minor)` list; each line's locator cites the line of its amount.
  - **C-shares(expected):** `tests/test_receipt_tax_codes.py` `shares_of(store, id)[0]` (the receipt's own
    `category_splits`, `transaction_id IS NULL`, per item in position order) equals the list; the record's
    `items[i]["share_minor"]` equal it; every split row of the receipt adds up exactly to `total_minor` (or the expected
    sum where only the sum is given).
  - **C-note(text):** the text (or, where the spec gives no exact wording, every listed fact as a substring) is among the
    record's notes (where today's receipt and invoice notes are kept; the plan names the field if engine notes are kept
    elsewhere, and this check moves with it) and is **not** in the record's issues (`receipts.validation_json`,
    `record["issues"]`).
  - **C-reason(facts):** exactly one entry of `record["issues"]` contains every listed fact; `review_status`
    `needs_review`.
  - **C-auto:** `record["review_status"] == "verified"` and `record["issues"] == []` (counted automatically).
  - **C-no-feature-review:** no issue mentions a column, a guess, an unplaced or unclassified line, an item table, a line
    total worked out, "native source column", "native table row(s) were not accounted for" or "several native table rows".
  - **C-no-anchoring-notes:** no issue and no note contains `no unambiguous native source column`,
    `native table row(s) were not accounted for` or `A row cites several native table rows` (FR-161).
  - **C-no-grid:** every copied amount's evidence cites a word or an engine cell, and no model request after the
    `Classification` request carries a `reported_tables` entry that is a `table_grid` table with `source == "pdf_text"`
    (`layout_context.evidence_tables`).
  - **C-guesses(kind: n):** the record's guess list (the plan names the field; FR-175 kinds `item_column`,
    `unclassified_row`, `line_total_worked_out`) holds exactly the listed guesses, none other.
  - **C-model-calls:** `local_model["requests"]` grows only by the reasoning calls the scenario's stubs answer
    (Classification per part, the receipt split question where today asks it, then the summary and line schemas per
    part); the engine and the invoice split rule add none. An invoice's summary is asked once per part (no `InvoiceBill`
    re-read, FR-168).
  - **C-segments(n):** `document_segments` holds n rows for the file's current hash with ordinals 0 … n−1; the `receipts`
    rows of the file are segments 0 … n−1; every line id of the reading is in exactly one segment's range. For n = 1, no
    `document_segments` row.
  - **C-ledger:** `tests/conftest.py` `assert_ledger_healthy(store)` passes at the end of every record test.
- **Doubles**

| Component | Real or double | Specification |
|---|---|---|
| PDF reader | Real | Every PDF fixture is read by the real reader. |
| Reasoning model | `local_model` by schema (`tests/model_server.py` `by_schema`) | `Classification`: `receipt` with `receipt_kind` (`general` unless stated; `grocery` for RC-GROC and RC-COUPON, `dining` for RC-DINE), or `bill` with `bill_kind` `general` for invoices, citing the merchant line. Receipt summary (`ReceiptSummary` and its kind forms): merchant, date, currency with printed values and lines; amounts, `tax_lines` and `tenders` as the scenario says. Receipt items (`Items` / `GroceryItems`; the plan may add an engine-row schema as the bill phase did, and the stubs move with it): one entry per item row of the fixture with `description`, `category`, `product_code`, `tax_code`, `taxed`, evidence citing the row's first line, amounts as the scenario says. Invoices: `BillSummary` with `invoice_number` and invoice amounts, `BillLines` as the scenario says. `ReceiptStarts` for RC-PAIR. For split files each list holds one answer per part, in file order. |
| Vision model (SC-162 image receipt) | `local_model` vision stub | Returns the transcription lines given in the scenario, as `tests/test_extraction.py` `transcribe` builds image readings. |
| Engine fault (SC-157, SC-162 seed, SC-164 seed) | `monkeypatch` | The receipt/invoice engine's entry point raises `RuntimeError("injected engine fault")`. |
| Invoice split-rule fault (SC-161 variant) | `monkeypatch` | The bill split rule raises `RuntimeError("injected split fault")` on an invoice file. |
| Previous version (SC-156, SC-162, SC-164) | Fixture | `monkeypatch.setattr(extraction, "EXTRACTION_VERSION", "typed-extraction-v58-tenders-every-receipt")` while recording the seed, with the engine fault double so the seed is the model's reading (the new code cannot reproduce v58's `anchor_rows` reading), then the seed's DB state adjusted by SQL where the scenario says, as `tests/test_bill_corrections.py` seeds v39. |
| Clock | Real | No assertion depends on today's date. |
| Receipt layout generator (SC-166) | Real, seeded | Expected values from the generator's inputs, never from the engine. |

- **Test files (new unless stated):** `tests/receipt_engine_fixtures.py` (builders, stubs and the hand-written expected
  values below); `tests/test_receipt_engine.py` (engine level, SC-146 – SC-151, SC-169); `tests/test_receipt_engine_record.py`
  (SC-146 – SC-160, SC-163 – SC-165, SC-169); `tests/test_invoice_engine.py` (SC-155, SC-160, SC-161);
  `tests/test_receipt_corrections.py` (SC-162); `tests/receipt_engine_generator.py` and
  `tests/test_receipt_engine_generator.py` (SC-166, SC-168); `tests/test_receipt_engine_browser.py` (page steps of SC-155,
  SC-158, opt-in); `tests/test_evals.py` (extended, SC-167). The plan may rename them; the traceability table moves with
  them.
- **Cleanup.** pytest removes `tmp_path`; browser tests close through `served()`; the diagnose script's temporary folder is
  asserted gone (SC-168).

## Fixtures
Money is written as printed; expected values are minor units. Header lines are at x 40 from y 780 down, 12 pt apart. Item
rows and summary lines are 16 pt apart; a line "under" a row is 12 pt below it. Amounts are at r 520 unless stated.

### RC-GROC: the grocery POS slip (one page, no heading)
| y | Text (x 40 unless stated) | r 520 | mark x 528 | Kind (expected) |
|---|---|---|---|---|
| 780 | `SYNTH MART` | | | header |
| 744 | `071057174 RUFFLES` | 4.29 | `BF` | item row, code `071057174` |
| 728 | `211180042 LITLE VEGET` | 41.90 | `BF` | item row, code `211180042` |
| 716 | `10 @ 4.19 ea` at x 60 | | | count line joined to the row above |
| 700 | `07200120 WATER FILTER` | 12.99 | `T` | item row, code `07200120` |
| 688 | `Regular Price` at x 60 | 15.99 | | reference line (FR-153), no money |
| 664 | `SUBTOTAL` | 59.18 | | anchor subtotal |
| 648 | `T = GA TAX 7.75000 on $12.99` (one run) | 1.01 | | anchor tax (coded, T) |
| 632 | `B = GA TAX 7.75000 on $46.19` (one run) | 1.73 | | anchor tax (coded, B) |
| 616 | `TOTAL` | 61.92 | | anchor total |
| 600 | `VISA ****4821` | 61.92 | | anchor tender |
| 584 | `CHANGE DUE` | 0.00 | | anchor tender |
| 560 | `TOTAL SAVINGS` | 3.00 | | anchor information |

`Regular Price`'s 15.99 is printed in the amount column on purpose: only FR-153's reference word list keeps it from being an
item (OD-7). Worked by hand: 10 × 4.19 = 41.90; 4.29 + 41.90 + 12.99 = 59.18; 1.01 + 1.73 = 2.74; 59.18 + 2.74 = 61.92.
Shares (`docs/money.md` "Tax codes and tax lines"; codes BF hold B, T holds T): T 1.01 all on Water Filter → 1299 + 101 =
1400; B 1.73 over 429 and 4190 (sum 4619): 173 × 429 / 4619 = 16.07, 173 × 4190 / 4619 = 156.93, largest remainder → 16
and 157 → 445 and 4347; 445 + 4347 + 1400 = 6192. The printed rates are not checked (no tax is worked out from a rate, spec
non-goal).

**EXP-GROC:** C-items `(Ruffles, 429)` code `071057174` tax code `BF`, quantity and unit price null; `(Little Veg, 4190)`
code `211180042` tax code `BF` quantity `10` unit price 419, its locator listing the y 728 and y 716 lines; `(Water Filter,
1299)` code `07200120` tax code `T`; `taxed` true on all three (from the tax lines). `subtotal_minor` 5918, `tax_minor` 274,
`total_minor` 6192, `tip_minor` null; C-tax-lines `(T, 101)`, `(B, 173)`; details `tenders` hold the stub's card tender
with `minor` 6192 (from the `VISA ****4821` anchor) and `last_four` `4821`; C-shares `[445, 4347, 1400]`; item-sum and total checks hold; no unplaced note; C-auto.

**STUB-GROC** (classes right, amounts right): descriptions `Ruffles`, `Little Veg`, `Water Filter`, category `groceries`,
codes and tax codes as printed, quantities and unit prices null (the count line gives them), tax lines T 1.01 and B 1.73,
tender VISA 61.92 last four 4821. **STUB-GROC-WRONG:** STUB-GROC with codes and `taxed` empty, every item amount 1.00 too
high (5.29, 42.90, 13.99), Little Veg quantity `9` unit price `4.66`, subtotal 60.18, tax lines T 2.01 and B 2.73, tax
4.74, total 64.92, tender 64.92: a value from the model is wrong everywhere.

### Variants of RC-GROC
- **GROC-JOINED (SC-146 b):** the marks joined: `4.29BF`, `41.90BF`, `12.99T` as one token each, digits ending at r 520.
- **GROC-SUB (SC-153 b):** `SUBTOTAL 59.28`. Worked by hand: lines 59.18 ≠ 59.28; 59.28 + 2.74 = 62.02 ≠ 61.92.
- **GROC-WEIGHT (SC-146 c, FR-153 weight line):** the Little Veg row and its count line replaced by `4011 BANANAS` 1.36
  `BF` with `2.31 lb @ 0.59/lb` under it at x 60; `SUBTOTAL 18.64`; `B = GA TAX 7.75000 on $5.65` 0.24; `TOTAL 19.89`;
  tender 19.89. Worked by hand: 2.31 × 0.59 = 1.3629 → half up 1.36; 4.29 + 1.36 + 12.99 = 18.64; 18.64 + 1.01 + 0.24 =
  19.89. Expected: Bananas 136 with weight `2.31`, unit `lb`, price per weight `0.59` from
  the weight line (today's `GroceryItem` fields), code `4011`; checks hold; C-auto.
- **GROC-COUNT-BAD (SC-146 d):** the count line printed `10 @ 4.29 ea` (10 × 4.29 = 42.90 ≠ 41.90). Expected: Little Veg
  4190 with quantity and unit price null; one unplaced-line note naming page 1 and `10 @ 4.29 ea`; no review reason from
  it (checks hold: the amounts are unchanged); C-guesses none.
- **GROC-STRAY (SC-146 e, FR-155):** RC-GROC plus `Bottle return slip` x 40 with `0.10` at r 590 (outside every column)
  at y 676 (between the items and SUBTOTAL). Expected: EXP-GROC; C-note contains `Page 1` and `Bottle return slip`;
  C-no-feature-review; C-auto.

### RC-ONLINE: the online order (one page, headed)
Header: `SYNTH SHOP ONLINE` (780), `Order #4401304` (768). Heading at y 740: `Item` x 40, `Qty` r 330, `Price` r 420,
`Total` r 520.

| y | Label (x 40) | r 330 | r 420 | r 520 | Kind |
|---|---|---|---|---|---|
| 724 | `USB-C Cable 2m` | 2 | 7.99 | 15.98 | item row |
| 708 | `Wireless Mouse` | 1 | 24.99 | 24.99 | item row |
| 692 | `Desk Lamp` | 1 | 39.99 | 39.99 | item row |
| 668 | `Subtotal` | | | 80.96 | anchor subtotal |
| 652 | `Shipping` | | | 5.99 | anchor summary charge |
| 636 | `Discounts` | | | -8.00 | anchor order discount |
| 620 | `Tax` | | | 5.10 | anchor tax |
| 604 | `Order Total` | | | 84.05 | anchor total |
| 580 | `Paid with Visa ending 4821` | | | 84.05 | anchor tender |

Worked by hand: 2 × 7.99 = 15.98, 1 × 24.99 = 24.99, 1 × 39.99 = 39.99 (FR-156 a: Qty × Price = Total on every row);
15.98 + 24.99 + 39.99 = 80.96 = subtotal (FR-156 b); 80.96 − 8.00 + 5.99 + 5.10 = 84.05 = total. `discount_off`: 80.96 +
5.10 ≠ 84.05, so the 8.00 comes off after the subtotal and the lines check against 80.96 unchanged.

**EXP-ONLINE:** C-items `(USB-C Cable 2m, 1598)` quantity `2` unit price 799; `(Wireless Mouse, 2499)` quantity `1` unit
price 2499; `(Desk Lamp, 3999)` quantity `1` unit price 3999; `(Shipping, 599)` with its details marking it a summary
charge, category the stub's answer for it (else the receipt's), quantity and unit price null. `subtotal_minor` 8096,
`discount_minor` 800, `tax_minor` 510, `tip_minor` null, `total_minor` 8405; tender card 8405 last four `4821`; item-sum
check over the three goods lines 8096 = 8096 holds (Shipping not in it); total check 8096 − 800 + 599 + 510 = 8405 holds;
C-shares sum 8405; C-auto.

**STUB-ONLINE** (classes right): descriptions as printed, category `electronics` (Desk Lamp `home`), `taxed` true on the
three goods, amounts, quantities and unit prices right; subtotal 80.96, discount 8.00, tax 5.10, total 84.05 each cited on
its line; tender Visa 84.05 last four 4821; Shipping not listed (FR-162 records it from its anchor). **STUB-ONLINE-WRONG:** every amount, quantity and
unit price wrong (16.98, 25.99, 40.99; quantities 3, 2, 2; unit prices 8.99, 25.99, 40.99), subtotal 81.96, tax 6.10,
discount 9.00, total 85.05.

### Variants of RC-ONLINE
- **ONLINE-ODD (SC-147 b):** headings `Product` x 40, `Count` r 330, `Each` r 420, `Sum` r 520.
- **ONLINE-SWAP (SC-147 c):** no heading line; the Price values at r 330 and the Qty values at r 420 (Total r 520).
- **ONLINE-WAS (SC-148 a):** heading `Item` x 40, `Qty` r 290, `Was` r 360, `Price` r 430, `Total` r 520; Was values
  9.99, 29.99, 49.99. 2 × 9.99 = 19.98 ≠ 15.98 and 1 × 29.99 ≠ 24.99 (no product makes a column from Was);
  9.99 + 29.99 + 49.99 = 89.97 ≠ 80.96.
- **ONLINE-WAS-EQ (SC-148 b):** ONLINE-WAS with no heading line and Was printed 15.98, 24.99, 39.99 (equal to Total). Both
  r 360 and r 520 satisfy (a) and (b); no heading decides; r 520 is the right-most.
- **ONLINE-QTY (SC-154 a):** heading `Item` x 40, `Qty` r 420, `Price` r 520; no Total column; rows 2 / 7.99, 1 / 24.99,
  1 / 39.99; summary lines as RC-ONLINE. 7.99 + 24.99 + 39.99 = 72.97 ≠ 80.96; products 15.98 + 24.99 + 39.99 = 80.96.
- **ONLINE-QTY-BAD (SC-154 b):** ONLINE-QTY with `Subtotal 81.96`, `Order Total 85.05`, tender 85.05. Products 80.96 ≠
  81.96; prices 72.97 ≠ 81.96; 81.96 − 8.00 + 5.99 + 5.10 = 85.05 (the total check holds).
- **ONLINE-BADTOTAL (SC-153 a):** RC-ONLINE with `Order Total 85.05` and tender 85.05. 84.05 ≠ 85.05.

### RC-DINE: the delivery order (dining)
Header `SYNTH BURGER BAR` (780). Rows: y 744 `Burger` 14.50; y 732 `No onions` at x 60 (no amount); y 716 `Fries` 4.25;
y 704 `+ Cheese` at x 60 with 1.00 at r 520; y 680 `Subtotal` 19.75; 664 `Delivery Fee` 2.00; 648 `Tax` 1.63; 632 `Tip`
4.00; 616 `Total` 27.38. Worked by hand: 14.50 + 4.25 + 1.00 = 19.75; 19.75 + 2.00 + 1.63 + 4.00 = 27.38.
**STUB-DINE:** `dining`; items Burger, Fries, `+ Cheese` (category `dining`), plus an item `No onions` 0.00 citing y 732;
tip 4.00 and total 27.38 cited on their lines; summary amounts wrong elsewhere (subtotal 20.75, tax 2.63).
**EXP-DINE:** C-items `(Burger, 1450)` locator listing y 744 and y 732; `(Fries, 425)`; `(+ Cheese, 100)`; `(Delivery
Fee, 200)` marked a summary charge; every item counts under the receipt's category (today's one-category rule);
`subtotal_minor` 1975, `tax_minor` 163, `tip_minor` 400, `total_minor` 2738; dining check 1975 + 200 + 163 + 400 = 2738
holds; C-auto.

### RC-COUPON, RC-SMALL, RC-PAIR, RC-JPY
- **RC-COUPON:** header `SYNTH GROCER`; y 744 `MILK` 3.49; y 732 `COUPON` at x 60 with `0.50-` (digits at r 520); y 716
  `BREAD` 2.50; y 692 `SUBTOTAL` 5.49; 676 `TAX` 0.00; 660 `TOTAL` 5.49. 3.49 − 0.50 + 2.50 = 5.49; 5.49 + 0.00 = 5.49.
  Variants for FR-157's other signs, same values: **COUPON-PAREN** `(0.50)`; **COUPON-LEAD** `-0.50`; **COUPON-CR**
  `0.50 CR`; **COUPON-WORD** `COUPON` with an unsigned `0.50`.
- **RC-SMALL:** header `SYNTH CAFE`; `COFFEE` 4.50 (744); `MUFFIN` 3.25 (728); `SUBTOTAL` 7.75 (704); `TAX` 0.64 (688);
  `TOTAL` 8.39 (672). 4.50 + 3.25 = 7.75; 7.75 + 0.64 = 8.39. **EXP-SMALL:** C-items `(Coffee, 450)`, `(Muffin, 325)`;
  subtotal 775, tax 64, total 839.
- **RC-PAIR:** page 1 RC-GROC, page 2 RC-SMALL (each at y 780 down).
- **RC-JPY:** header `SYNTH KONBINI`, `Currency JPY` (768); `4901234567890 ONIGIRI` 150 (744); `4901234567891 GREEN TEA`
  120 (728); `SUBTOTAL` 270 (704); `TAX` 27 (688); `TOTAL` 297 (672). 150 + 120 = 270; 270 + 27 = 297.
- **RC-SMALL-2P (SC-156 b):** page 1: `SYNTH CAFE`, `COFFEE` 4.50, `MUFFIN` 3.25 (the item table). Page 2 at x 40:
  `Also on this order: one bottled water at 1.00.` (780, one run, its 1.00 inside the label run), `SUBTOTAL` 8.75 (756),
  `TAX` 0.64 (740), `TOTAL` 9.39 (724). 4.50 + 3.25 + 1.00 = 8.75; 8.75 + 0.64 = 9.39. Stub: Coffee and Muffin citing
  page 1, `Bottled Water` 1.00 citing the page 2 line.

### INV-TEXT and INV-RATE: invoices (one page, headed)
| y | Text (x 40 unless stated) | r 330 | r 420 | r 520 | Kind |
|---|---|---|---|---|---|
| 780 | `ACME SUPPLY CO` | | | | header |
| 768 | `Invoice Number INV-2041` | | | | key (invoice number) |
| 756 | `Invoice Date 10/01/2026` | | | | key (invoice date) |
| 744 | `Due Date 10/31/2026` | | | | key (due date) |
| 732 | `Bill To: Example Household` | | | | header |
| 708 | (heading) `Description` | `Qty` | `Unit Price` | `Amount` | heading |
| 692 | `Widget A` | 4 | 12.50 | 50.00 | item row |
| 676 | `Install labor` | 2.5 | 40.00 | 100.00 | item row |
| 652 | `Subtotal` | | | 150.00 | anchor subtotal |
| 636 | `Shipping` | | | 10.00 | anchor summary charge |
| 620 | `Sales Tax 8.25%` (one run) | | | 12.38 | anchor tax |
| 604 | `Total` | | | 172.38 | anchor total |
| 588 | `Amount Paid` | | | 172.38 | anchor tender (payments received, G10) |
| 572 | `Balance Due` | | | 0.00 | anchor balance due |

Worked by hand: 4 × 12.50 = 50.00; 2.5 × 40.00 = 100.00; 50.00 + 100.00 = 150.00; 150.00 + 10.00 + 12.38 = 172.38;
172.38 − 172.38 = 0.00; lines 50.00 + 100.00 + 10.00 + 12.38 = 172.38.
**EXP-INV-TEXT:** a bill, `bill_kind` `general`, `invoice` set; C-items `(Widget A, 5000)` quantity `4` unit price 1250;
`(Install labor, 10000)` quantity `2.5` unit price 4000; `(Shipping, 1000)` `line_kind` `other`; `(Sales Tax, 1238)`
`line_kind` `tax_fee`; invoice total 17238, subtotal 15000, tax 1238, payments received 17238, balance due 0
(`amount_due_minor` 0); checks: lines 17238 = invoice total; 15000 − 0 + 1000 + 1238 = 17238; 17238 − 17238 = 0; goods
lines 5000 + 10000 = 15000 = subtotal; all hold; spending counts 17238; C-auto.
**STUB-INV** (classes right): `BillSummary` with invoice number `INV-2041`, dates, provider; `BillLines` Widget A and
Install labor (`line_kind` `other`, category `household`), plus `Shipping` 10.00 and `Sales Tax` 12.38 citing their lines.
**STUB-INV-WRONG:** STUB-INV with every amount 1.00 too high, quantities 5 and 3, unit prices 13.50 and 41.00, invoice
total 173.38, subtotal 151.00, tax 13.38, paid 173.38.

- **INV-RATE:** INV-TEXT plus a row at y 660 `Printing` 120 (r 330), 0.085 (r 420), 10.20 (r 520); the lines below move
  down 16 pt; `Subtotal 160.20`, `Sales Tax 8.25% 13.22`, `Total 183.42`, `Amount Paid 183.42`, `Balance Due 0.00`.
  Worked by hand: 120 × 0.085 = 10.200 → 10.20; 150.00 + 10.20 = 160.20; 160.20 + 10.00 + 13.22 = 183.42; lines
  5000 + 10000 + 1020 + 1000 + 1322 = 18342; 0.085 $ = 8.5 cents, not whole → half up 9 (half-even would give 8, so this
  discriminates); with the rounded cents the product would fail: 120 × 0.09 = 10.80 ≠ 10.20.
- **INV-DISC (SC-160 c):** INV-TEXT with `Discount` -15.00 at y 644 (between Subtotal and Shipping), the lines below down
  8 pt, `Total 157.38`, `Amount Paid 157.38`. 150.00 − 15.00 + 10.00 + 12.38 = 157.38; lines 5000 + 10000 + 1000 + 1238 −
  1500 = 15738.
- **INV-SUBBAD (SC-160 d):** INV-TEXT with `Subtotal 160.00`. Goods 150.00 ≠ 160.00; 160.00 + 10.00 + 12.38 = 182.38 ≠
  172.38.

### INV-MULTI, INV-MIXED and INV-JOIN (files of several invoices)
Each invoice page is INV-TEXT's layout with its own values:

| Page | Invoice Number | Invoice Date | Due Date | Rows | Subtotal | Shipping | Sales Tax | Total | Amount Paid | Balance Due |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | INV-2041 | 10/01/2026 | 10/31/2026 | INV-TEXT's two | 150.00 | 10.00 | 12.38 | 172.38 | 172.38 | 0.00 |
| 2 | INV-2042 | 10/08/2026 | 11/07/2026 | `Widget A` 2 12.50 25.00 | 25.00 | 5.00 | 2.06 | 32.06 | 0.00 | 32.06 |
| 3 | INV-2043 | 10/15/2026 | 11/14/2026 | `Install labor` 1 40.00 40.00 | 40.00 | (none) | 3.30 | 43.30 | 43.30 | 0.00 |

Re-checked: 2 × 12.50 = 25.00; 25.00 + 5.00 + 2.06 = 32.06; 32.06 − 0.00 = 32.06; 1 × 40.00 = 40.00; 40.00 + 3.30 = 43.30;
43.30 − 43.30 = 0.00; 172.38 + 32.06 + 43.30 = 247.74.
**EXP-INV(2):** lines `(Widget A, 2500)` qty `2` unit 1250, `(Shipping, 500, other)`, `(Sales Tax, 206, tax_fee)`; total
3206, paid 0, balance 3206; no partial reason (balance = total, paid 0); counts 3206. **EXP-INV(3):** `(Install labor,
4000)` qty `1` unit 4000, `(Sales Tax, 330, tax_fee)`; total 4330, paid 4330, balance 0.
- **INV-MULTI:** pages 1 – 3 as above.
- **INV-MIXED:** INV-MULTI with page 3 replaced by bills' MINI-BILL(1) (`tests/bill_engine_fixtures.py` `mini_items(1)`).
- **INV-JOIN (SC-161 c):** INV-MULTI with page 2's `Total`, `Amount Paid` and `Balance Due` lines removed (no amount due
  on page 2).

### GEN: the receipt and invoice layout generator (SC-166)
Seeded (`SEED` fixed in `tests/receipt_engine_generator.py`), at least 100 files, covering every variation FR-174 lists;
each case carries its own expected items (description, line total, quantity, unit price, weight, code, mark), summary
amounts, summary charges, worked-out line totals, invoice lines, split and guesses from its inputs.

## SC-146 — every amount from its printed cell (RC-GROC)
Requirement IDs: FR-151, FR-153, FR-154, FR-155, FR-158, FR-159
Initial state: empty library; RC-GROC in the Inbox; STUB-GROC-WRONG.
Actions/checkpoints:
1. Capture and read -> P-checks pass.
2. Engine level -> one item table on page 1 with one amount column (r 520, role line total, decided by FR-156 b: 4.29 +
   41.90 + 12.99 = 59.18 = the printed subtotal); three rows with amounts 4.29, 41.90, 12.99, codes `071057174`,
   `211180042`, `07200120` in their labels, marks `BF`, `BF`, `T`; the y 716 count line joined to row 2 with count 10 at
   4.19; `Regular Price` joined to row 3 as its reference (no row, no amount); anchors: subtotal 59.18, tax 1.01 (cites
   the `1.01` word, never `$12.99`), tax 1.73, total 61.92, tenders 61.92 and 0.00, information 3.00; no other table; no
   unplaced line; no guess. rows + anchors + joined lines = every label-and-amount line (FR-155).
3. Extract -> EXP-GROC although every amount the stub gave is wrong; codes and tax codes from the print (the stub left
   them empty; `code_beside_price` finds them beside the cited price); C-no-grid; C-no-anchoring-notes; C-money; C-docs;
   C-model-calls.
4. The item-classification request carries the engine's item table as cells (each row's cells with their role) and no
   `table_grid` table.
5. No item for `Regular Price`, `VISA ****4821`, `CHANGE DUE` or `TOTAL SAVINGS`, although a variant stub lists
   `Total Savings` 3.00 as an item citing y 560 (it is left out with a C-note containing `TOTAL SAVINGS` and `printed
   total`, FR-160).
Variants:
- (b) GROC-JOINED -> EXP-GROC (marks never part of the amount, never label text).
- (c) GROC-WEIGHT -> as its fixture says.
- (d) GROC-COUNT-BAD -> as its fixture says.
- (e) GROC-STRAY -> as its fixture says.
- (f) Shuffled content stream (every item drawn in random order) -> EXP-GROC.
Expected final state:
- Database: one `receipts` row (receipt, grocery) with EXP-GROC; three `receipt_items`; two `receipt_tax_lines`;
  `category_splits` per C-shares; C-ledger.
- UI: the document page's item table shows the three items with their codes and Tax column; Tax lists `T · 7.75% on
  $12.99` 1.01 and `B · 7.75% on $46.19` 1.73 (today's display).
Evidence: `pytest tests/test_receipt_engine.py tests/test_receipt_engine_record.py -k sc146`.

## SC-147 — headings are never required
Requirement IDs: FR-152, FR-156
Initial state: (a) RC-ONLINE, (b) ONLINE-ODD, (c) ONLINE-SWAP; STUB-ONLINE-WRONG each.
Actions/checkpoints:
1. Engine level on each -> one item table with the same three columns and roles: quantity (Qty values), unit price (Price
   values), line total (Total values), decided by FR-156 (a); (a) and (b) also name their heading words; no guess.
2. Extract each -> EXP-ONLINE (the same four items and amounts each time; line totals from the Total column; quantity `2`
   and unit price 799 on USB-C Cable); C-auto; C-no-grid.
Evidence: `-k sc147`.

## SC-148 — a "was" price column is other
Requirement IDs: FR-156, FR-175 (guess `item_column`)
Actions/checkpoints:
1. (a) ONLINE-WAS, STUB-ONLINE -> engine level: r 360 role other; Extract -> EXP-ONLINE; no amount, quantity or unit price
   equals a Was value; C-guesses none; C-auto.
2. (b) ONLINE-WAS-EQ -> engine level: r 520 line total, r 360 other, one `item_column` guess; Extract -> EXP-ONLINE;
   C-note contains `Page 1` and the right-most choice; C-guesses(`item_column`: 1); C-no-feature-review; C-auto.
Evidence: `-k sc148`.

## SC-149 — summary charges (RC-ONLINE)
Requirement IDs: FR-154, FR-161, FR-162
Initial state: RC-ONLINE; STUB-ONLINE-WRONG.
Actions/checkpoints:
1. Engine level -> anchors: subtotal 80.96, summary charge 5.99 (`Shipping`), order discount −8.00 (`Discounts`), tax 5.10,
   total 84.05, tender 84.05.
2. Extract -> EXP-ONLINE: Shipping is item 4, 599, its details marking it a summary charge; `discount_minor` 800;
   `tax_minor` 510; `total_minor` 8405; the item-sum check holds on 8096 without Shipping and is counted; the total check
   holds and is counted; C-shares sum 8405; C-auto.
3. A receipt printing no summary charge checks exactly as today: RC-SMALL's checks and record equal EXP-SMALL with
   today's total-check arithmetic (775 + 64 = 839), no summary-charge item.
Expected final state: four `receipt_items`; spending counts 8405 split by category (`category_splits` sum 8405).
Evidence: `-k sc149`.

## SC-150 — side lines, priced side lines, delivery fee, dining rule (RC-DINE)
Requirement IDs: FR-153, FR-159, FR-161, FR-162
Initial state: RC-DINE; STUB-DINE (cites `No onions` as an item).
Actions/checkpoints:
1. Engine level -> rows Burger (joined line `No onions`), Fries, `+ Cheese` (its own row: further right with its own
   amount), anchors subtotal, summary charge (`Delivery Fee`), tax, tip, total.
2. Extract -> EXP-DINE; no item `No onions`; a C-note naming `No onions` (G4); the tip and total come from
   `dining_total.decide` on the printed lines (400, 2738); the dining check with the delivery fee holds; C-auto.
Evidence: `-k sc150`.

## SC-151 — money off
Requirement IDs: FR-157
Initial state: RC-COUPON; stub answers `COUPON` as an item of 0.50 (positive) citing y 732, MILK and BREAD right.
Actions/checkpoints:
1. Extract -> C-items `(Milk, 349)`, `(Coupon, -50)`, `(Bread, 250)`; C-note naming `COUPON` (recorded as money off);
   subtotal 549, tax 0, total 549; item-sum 349 − 50 + 250 = 549 holds; C-auto.
2. A stub giving the coupon as MILK's `discount` 0.50 instead -> Milk 349 with `discount_minor` 50, no Coupon item; total
   check holds; the item-sum check is skipped (an item has its own discount: today's rule); C-auto.
3. COUPON-PAREN, COUPON-LEAD, COUPON-CR, COUPON-WORD (each with the step 1 stub) -> as step 1.
4. A returned item keeps today's rule: RC-SMALL with `RETURN MUFFIN` as Muffin's label and its 3.25 unsigned, `SUBTOTAL
   1.25`, `TAX 0.00`, `TOTAL 1.25` (4.50 − 3.25 = 1.25), stub marking it returned -> Muffin −325 (today's return rule,
   `docs/money.md` "Returns"), no money-off note; checks hold.
Evidence: `-k sc151`.

## SC-152 — matching model lines to engine rows
Requirement IDs: FR-160, FR-175 (guess `unclassified_row`)
Initial state: RC-ONLINE; STUB-ONLINE without Wireless Mouse and with an extra item `Subtotal` 80.96 citing y 668.
Variants: (b) the stub lists Desk Lamp twice citing y 692; (c) the stub adds `Gift wrap` 3.00 citing the `Order #4401304`
line.
Actions/checkpoints:
1. Extract -> EXP-ONLINE items with Wireless Mouse described `Wireless Mouse` (the printed label), `category` null (counts
   under the receipt's), `taxed` null, quantity `1`, unit price 2499; C-note contains `Subtotal` and `printed total`;
   C-note contains `Wireless Mouse`; C-guesses(`unclassified_row`: 1); item-sum holds; C-auto; C-no-feature-review.
2. (b) -> one Desk Lamp item (3999); C-note naming the second citation; C-auto.
3. (c) -> no `Gift wrap` item (3.00 is not printed in the cited line, `amount_supported`); a C-note about it; items as
   EXP-ONLINE.
Evidence: `-k sc152`.

## SC-153 — checks keep today's effect
Requirement IDs: FR-161, FR-162
Actions/checkpoints:
1. (a) ONLINE-BADTOTAL, STUB-ONLINE -> EXP-ONLINE items (four); `total_minor` 8505; C-reason(`Subtotal, charges, tax and
   tip less discounts (84.05 USD) do not equal the total (85.05 USD).`); no other issue; C-no-feature-review.
2. (b) GROC-SUB, STUB-GROC -> EXP-GROC items; `subtotal_minor` 5928; C-reason(`Item line totals (59.18 USD) do not equal
   the subtotal (59.28 USD).`) and C-reason(`Subtotal, tax and tip (62.02 USD) do not equal the total (61.92 USD).`)
   (no summary charge, so today's wording; G5); every item recorded.
3. On every engine page of SC-146 – SC-169, C-no-anchoring-notes (a shared helper).
Evidence: `-k sc153`.

## SC-154 — line totals worked out
Requirement IDs: FR-163, FR-175 (guess `line_total_worked_out`)
Actions/checkpoints:
1. (a) ONLINE-QTY, STUB-ONLINE-WRONG -> engine level: r 420 quantity, r 520 unit price (no column makes the subtotal;
   the products do). Extract -> C-items `(USB-C Cable 2m, 1598)` quantity `2` unit price 799, `(Wireless Mouse, 2499)`
   quantity `1` unit price 2499, `(Desk Lamp, 3999)` quantity `1` unit price 3999, `(Shipping, 599)`; each goods line's
   details mark it worked out; C-note(`Line 1: no line total is printed; worked out as 2 × 7.99 = 15.98, which with the
   other lines makes the subtotal 80.96.`) (amounts as substrings if the plan formats them with the currency); the same
   note for lines 2 and 3 (FR-163's "each row", G2); C-guesses(`line_total_worked_out`: one per worked-out line); item-sum
   holds; C-auto.
2. (b) ONLINE-QTY-BAD -> C-items `(USB-C Cable 2m, 799)`, `(Wireless Mouse, 2499)`, `(Desk Lamp, 3999)`, `(Shipping,
   599)`; no worked-out mark or note; C-reason(`Item line totals (72.97 USD) do not equal the subtotal (81.96 USD).`); no
   total-check issue (85.05 holds); C-guesses none.
3. RC-ONLINE (a line total column printed) -> nothing worked out (EXP-ONLINE).
Evidence: `-k sc154`.

## SC-155 — a unit price with more decimals than the currency (INV-RATE)
Requirement IDs: FR-158, FR-161
Initial state: INV-RATE; STUB-INV-WRONG with a Printing line answered 11.20, quantity 100, unit price 0.10.
Actions/checkpoints:
1. Extract -> Printing: quantity `120`, `unit_price_minor` 9, details `unit_price.text` `0.085` with a locator citing the
   `0.085` word, `line_total_minor` 1020; no issue contains `Amount has more precision than USD allows`; the product
   check computes 120 × 0.085 = 1020 against 1020 and holds (120 × 0.09 = 1080 would fail); Widget A and Install labor as
   EXP-INV-TEXT with whole-cent unit prices and no `unit_price` key in details; invoice total 18342, subtotal 16020, tax
   1322; goods 5000 + 10000 + 1020 = 16020 holds; lines 18342 holds; C-auto.
2. `GET /api/records/receipt/{id}` -> Printing's display unit price is the server-sent text `0.085`; browser (opt-in): the
   document page reads `Unit price: 0.085`, built from the server's value.
3. A receipt row with `3.459` (**RC-SMALL-RATE:** RC-SMALL with no heading, `COFFEE` 4.50 at r 520 and `MUFFIN` printed
   2 (r 330), 3.459 (r 420), 6.92 (r 520); `SUBTOTAL 11.42`, `TAX 0.64`, `TOTAL 12.06`. 2 × 3.459 = 6.918 → 6.92; 4.50 +
   6.92 = 11.42; 11.42 + 0.64 = 12.06; 3.459 $ = 345.9 cents → half up 346) -> Muffin quantity `2`, unit price 346 with
   details text `3.459`, line total 692, product check holds on the printed price, no precision issue; Coffee 450; C-auto.
Evidence: `pytest tests/test_invoice_engine.py -k sc155`; `tests/test_receipt_engine_browser.py -k sc155`.

## SC-156 — pages with no item table
Requirement IDs: FR-164
Initial state: (a) the corpus's two flat-text PDF receipts (`python -m evals.synthetic <tmp>`, the cases from
`evals/synthetic.py:332` and `:333`), stubs from each case's answers; (b) RC-SMALL-2P.
Baseline (a only): before the first implementation commit, the same readings and stubs are recorded at `273005f` and the
items, amounts and issues captured to `tests/receipt_engine_data/flat_baseline.json` (a baseline of today's behaviour,
used only for this "unchanged" assertion; it holds synthetic data only).
Actions/checkpoints:
1. (a) P-check (flat shape). Extract each -> items, amounts, subtotal, tax, total and issues equal the baseline; plus
   C-note(`Page 1: no item table was found in the printed columns, so its amounts are the reading's; check them.`); no
   issue absent from the baseline; C-no-anchoring-notes.
2. (b) Extract -> C-items `(Coffee, 450)`, `(Muffin, 325)` from cells, `(Bottled Water, 100)` from the model (printed in its
   cited line); subtotal 875, tax 64, total 939 from the anchors; C-note(`Page 2: no item table was found in the printed
   columns, so its amounts are the reading's; check them.`); no note for page 1; checks hold; C-auto.
3. A reading saved without layout (`layout_context` absent; the plan names how the test builds it) of RC-GROC with
   STUB-GROC -> read like a photographed receipt: the model's amounts with today's citation checks (EXP-GROC values, all
   printed in their cited lines); no page note; C-no-grid.
Evidence: `-k sc156`.

## SC-157 — engine failure
Requirement IDs: FR-165
Initial state: the engine fault double. (a) RC-GROC with STUB-GROC; (b) RC-ONLINE with STUB-ONLINE; (c) RC-PAIR with
STUB-GROC and RC-SMALL's stub, split stub giving page 2's first line.
Actions/checkpoints:
1. (a) Extract -> run succeeded; C-note(`The item lines couldn't be read from the printed columns, so the reading's amounts
   were used; check them.`); items, codes and summary amounts are the model's (EXP-GROC values, each supported in its cited
   line; the count line gives Little Veg's quantity by today's `count_lines`); `caplog` has one `log_failure` record naming
   `RuntimeError` and no record containing `SYNTH`, `RUFFLES` or `61.92`.
2. (b) -> the model's values; C-no-grid (the printed `Item Qty Price Total` heading makes a `table_grid` table, and it decides
   nothing, OD-1); C-no-anchoring-notes; no Shipping item (no anchors); today's total check gives its reason (80.96 − 8.00
   + 5.10 = 78.06 ≠ 84.05: C-reason(`78.06 USD`, `84.05 USD`)).
3. (c) -> C-segments(2); two receipts, each with the failure note and today's `SPLIT_NOTE` reason; one `log_failure`
   record for the file.
Evidence: `-k sc157`.

## SC-158 — evidence lights the printed words
Requirement IDs: FR-166
Initial state: SC-150 done (RC-DINE recorded); SC-146 done (RC-GROC recorded).
Actions/checkpoints:
1. `GET /api/provenance/receipt_item/{id}` for Burger -> both lines (y 744, y 732) listed, in order; its amount cites the
   word `14.50` (or its cell).
2. RC-GROC's B tax line: its locator cites the y 632 line and its amount evidence is the word `1.73`, not `$46.19`; the T
   line's is `1.01`, not `$12.99`.
3. `provenance_for(db, "receipt", id, "total")` -> cites the `61.92` word of the `TOTAL` line (y 616), not the tender line.
4. Little Veg's locator lists y 728 and y 716; its quantity evidence cites `10` and its unit price `4.19`.
5. Browser (opt-in): Find on Burger lights both lines; Find on the B tax line and the total lights `1.73` and `61.92`.
Evidence: `-k sc158`; `tests/test_receipt_engine_browser.py -k sc158`.

## SC-159 — several receipts in one file
Requirement IDs: FR-167
Initial state: RC-PAIR; STUB-GROC (right) and RC-SMALL's stub; `ReceiptStarts` stub giving page 2's first line.
Actions/checkpoints:
1. Extract -> C-segments(2); receipt 0 EXP-GROC items and amounts (429, 4190, 1299; total 6192); receipt 1 EXP-SMALL (450,
   325; total 839); each has the reason `This receipt was split from a file holding several; confirm the split on the
   document's page.` and no other; each read from its own engine rows, anchors and tables (receipt 1 has no anchor of
   page 1, and the reverse).
2. `POST /api/documents/{id}/segments/confirm` -> the split reason gone from both; both C-auto.
3. Extract again -> the same two ids, items and amounts; still confirmed.
4. A split you change: `PUT …/segments` with a start inside page 1's rows (at `07200120 WATER FILTER`) -> three parts;
   the first holds Ruffles and Little Veg only, the second Water Filter and page 1's anchors; every line in exactly one
   segment (values of the cut parts not asserted, G8).
Evidence: `pytest tests/test_receipt_engine_record.py -k sc159`.

## SC-160 — invoices on the engine (INV-TEXT)
Requirement IDs: FR-168, FR-160
Initial state: INV-TEXT; STUB-INV-WRONG (lists tax and shipping as lines).
Actions/checkpoints:
1. Extract -> EXP-INV-TEXT although every stub amount is wrong; C-model-calls (one `BillSummary`, no `InvoiceBill`
   re-read); C-no-grid; the `8.25%` token is no amount anywhere (not the tax, not a line, not a quantity).
2. Spending (`FinanceTools` category spending) for 2026-10 -> 17238 on the invoice's date, as today's invoices count.
3. (b) A stub that omits Shipping and Sales Tax -> the same four lines (Shipping and Sales Tax from their anchors, kinds
   `other` and `tax_fee`); C-auto.
4. (c) INV-DISC -> lines `(Widget A, 5000)`, `(Install labor, 10000)`, `(Discount, -1500, credit)`, `(Shipping, 1000,
   other)`, `(Sales Tax, 1238, tax_fee)` in printed order; invoice total 15738; lines 15738 holds; goods 15000 = subtotal
   holds; 15000 − 1500 + 1000 + 1238 = 15738 holds; C-auto.
5. (d) INV-SUBBAD -> lines as EXP-INV-TEXT; review: an issue naming the goods lines 150.00 and the subtotal 160.00, and the
   total check's issue (wording G9); no issue about columns.
6. Held corrections keep guarding an invoice's lines (FR-168, bills FR-119): INV-TEXT recorded with the version patched
   to v58 and the engine fault double, its stub listing only Install labor 100.00, Shipping and Sales Tax (line 1 Install
   labor 10000); `correct_line(id, 1, "member", "alex", members=["alex", "blair"])`; Extract again under the new version ->
   line 1 is Widget A 5000; C-reason(`line 1`, `wasn't applied`, `50.00`, `100.00`); Install labor (line 2) has no member.
Evidence: `pytest tests/test_invoice_engine.py -k sc160`.

## SC-161 — files of several invoices are split
Requirement IDs: FR-169
Actions/checkpoints (each a fresh library, stubs one answer per part):
1. INV-MULTI -> C-segments(3); invoices INV-2041 (EXP-INV-TEXT), INV-2042 (EXP-INV(2)), INV-2043 (EXP-INV(3)); totals
   17238, 3206, 4330; each check holds; each carries C-note(`Split from a file holding several bills`) and is C-auto;
   `GET /api/documents/{id}/segments` -> 3 segments, not confirmed; spending counts 17238, 3206 and 4330 (247.74 in all).
2. INV-MIXED -> C-segments(1); one document; C-note(`A part of this file is an invoice, so the file was read as one
   document.`) (the value of that merged document is not asserted, G8).
3. (c) INV-JOIN -> C-segments(2); invoice 1 (pages 1 – 2) goes to review with one reason naming `Page 2` (FR-129 (a); wording
   for invoice keys G8); invoice 2 EXP-INV(3).
4. (d) INV-MULTI with the invoice split-rule fault -> one document with FR-129 (d)'s reason `Where each bill starts
   couldn't be read, so the file was read as one; check whether it holds more than one bill.`; one `log_failure` record
   naming `RuntimeError`, no record containing `ACME` or `172.38`.
5. Unit tests on the split rule's invoice keys: `Invoice Number INV-2041`, `Invoice No. INV-2041`, `Invoice # INV-2041` are
   the same key (invoice number `INV-2041`); `Invoice Date 10/01/2026` is a key read like a statement date.
6. Invoices are never duplicates (bills FR-134): INV-MULTI recorded, then a file holding INV-2042 alone -> both count.
Evidence: `pytest tests/test_invoice_engine.py -k sc161`.

## SC-162 — receipt item corrections after a re-read
Requirement IDs: FR-170, FR-172
### Journey A: RC-ONLINE (one test, ordered checkpoints)
Seed (previous version double): RC-ONLINE captured and read; recorded with the version patched to v58 and the engine fault
double, stub items `USB-C Cable 2m` 15.98 (citing y 724) and `Desk Lamp` 39.99 (citing y 692) only. Positions: 1 USB-C
1598, 2 Desk Lamp 3999. `review_status` `needs_review` (today's checks: lines 55.97 against 80.96, and the total).
1. User: `PATCH /api/receipts/{id}/items/2` with code `LAMP-01` (`correct_item_fields(id, 2, {"product_code": "LAMP-01"})`)
   -> a `record_corrections` row `product_code:2` (value `LAMP-01`); `PUT /api/receipts/{id}/items/2/category` with `home`
   -> Desk Lamp category `home`, `category_source` `user`.
2. Remove the engine fault double; Extract again under the new version (`reused: False`) with STUB-ONLINE -> C-items
   1 `(USB-C Cable 2m, 1598)`, 2 `(Wireless Mouse, 2499)` product code null, 3 `(Desk Lamp, 3999)` category `home` (kept by
   description and line total: the same `receipt_items` id as before), product code null, 4 `(Shipping, 599)`.
3. Held: C-reason(`line 2`, `wasn't applied`, `24.99`, `39.99`) (the held-correction reason of bills FR-119; G3); no other
   issue; Wireless Mouse's code is null (LAMP-01 was not written onto it).
4. Kept: `record_corrections` still holds the `product_code:2` row unchanged; it is still the latest of its field; History
   lists it.
5. Extract again on the unchanged reading -> the same held reason, nothing applied, the same item ids (FR-173).
6. User: the same code on line 3 (`product_code:3` = `LAMP-01`) and line 2's code cleared -> the line 2 reason is gone;
   Extract again -> line 3's code `LAMP-01`, no held reason; C-auto.
### Journey B: nothing shifted
Seed: RC-ONLINE at v58 as above but the stub lists all three goods; user sets `product_code:2` `MOUSE-9`. Extract again ->
EXP-ONLINE with Wireless Mouse code `MOUSE-9` (applied); no held reason; C-auto.
### Journey C: an image receipt (OD-6: every receipt)
Seed: an image receipt whose vision stub transcribes `SYNTH CAFE`, `COFFEE 4.50`, `MUFFIN 3.52`, `SUBTOTAL 7.75`,
`TAX 0.64`, `TOTAL 8.39` (3.52 a misprint read as printed); items 1 Coffee 450, 2 Muffin 352. User: `correct_item(id, 2,
"3.25")` -> line 2 325.
1. Read the file again with the transcription `SYNTH CAFE`, `COFFEE 4.50`, `WATER 1.00`, `MUFFIN 3.25`, `SUBTOTAL 8.75`,
   `TAX 0.64`, `TOTAL 9.39` and a stub adding Water -> items 1 Coffee 450, 2 Water 100, 3 Muffin 325; `price:2` held:
   C-reason(`line 2`, `1.00`, `3.52`); Water's amount is 100 (3.25 not written onto it); the same receipts id.
2. Read again with the first transcription -> line 2 prints 3.52 again: `price:2` applied (325), its reason gone.
### Variants
- **Made before this change:** Journey A with step 1's correction row inserted by SQL in today's shape (`field`, `value`,
  `previous`, no remembered amount) -> the same outcomes as steps 2 – 4 (compared with the amount the v58 reading stored on
  line 2: 3999).
- **Decided receipt:** Journey A with the receipt verified through the review API before step 2 -> its `receipts` and
  `receipt_items` rows are byte-identical after Extract again; nothing held.
- **Member and description:** Journey A with `member:2` (`blair`) and `description:2` (`Lamp`) instead of the code -> both
  held with reasons naming line 2, 24.99 and 39.99.
Expected final state (Journey A after step 4): one `receipts` row, four `receipt_items`, one `record_corrections` row,
`review_status` `needs_review`; C-ledger.
Evidence: `pytest tests/test_receipt_corrections.py`.

## SC-163 — nothing else changes
Requirement IDs: FR-171
Each passes unchanged: `tests/test_receipts.py`, `tests/test_receipt_*.py` (kinds, layouts, layout task, worker, segments,
side lines, item table, tax codes, discounts, counting), `tests/test_dining_receipts.py`, `tests/test_dining_baseline_capture.py`,
`tests/test_vision_indent.py`, `tests/test_splits_by_code.py`, `tests/test_spending_splits.py`, `tests/test_items.py`,
`tests/test_add_missed_line.py`, `tests/test_invoice_ingestion.py` (image invoices), `tests/test_bill_kinds.py`,
`tests/test_bills_ledger.py`, `tests/test_recurring_bills.py`, `tests/test_bill_engine.py`,
`tests/test_bill_engine_generator.py`, `tests/test_bill_printed_total.py`, `tests/test_bill_corrections.py` (except below),
`tests/test_bill_split.py` (except below), `tests/test_bill_engine_record.py` (except below), `tests/test_table_engine*.py`,
`tests/test_statement_*.py`, `tests/test_paystub_*.py`, `tests/test_pdf_layout.py`, `tests/test_vision_tables.py`,
`tests/test_extraction.py`, `tests/test_layout_consumers.py` (including
`test_native_invoice_and_statement_copy_amount_not_unit_price_or_balance` and
`test_invoice_summary_and_holdings_keep_distinct_native_columns`: unit tests of `anchor_rows` / `anchor_summary`, which
stay), and the statement, pay stub and bill generators.
**Tests this change edits** (and only these, each with its requirement):
- `tests/test_bill_engine_record.py::test_invoice_a_text_pdf_invoice_is_read_again_on_todays_path_without_the_engine`
  (FR-168): `BillSummary` is asked once (no re-read); the line request carries the engine's item table; `invoice` set.
- `tests/test_bill_engine_record.py::test_sl11_f3_an_invoice_with_no_engine_charge_table_is_read_again_on_todays_native_path`
  (FR-168, OD-9): the Total column's whole numbers make the total (100 + 200 = 300), so the engine reads them as money:
  Widget 10000, Gadget 20000 from engine cells (quotes `100`, `200`), no `pdf_text` table-grid evidence; `BillSummary`
  once.
- `tests/test_bill_engine_record.py::test_sl11_f3_an_invoice_read_after_the_engine_failed_is_read_again_on_todays_native_path`
  (FR-165): the receipt/invoice engine's fault gives the FR-165 note; the amounts are the model's as today's citation
  checks allow; no `pdf_text` table-grid evidence (OD-1).
- `tests/test_bill_account_holder.py::test_fr136_an_invoice_keeps_todays_path_and_has_no_account_holder` (FR-168): its
  assertions (an invoice, no account holder, every line shared) stand; only its name and the shared `invoice_run`
  helper's stub counts change.
- `tests/test_bill_split.py::test_sc128_a_part_that_reads_as_an_invoice_makes_the_file_one_document_on_todays_path`
  (FR-169): one document with the same note stands (BL-MULTI-INV mixes an invoice with bills); its last assertion flips:
  the whole file is read by the engine (FR-168), not `anchor_rows`. The shared `answer(…, invoice_at=…)` helper stops
  asking an invoice's summary twice.
- `tests/test_bill_corrections.py::test_sc119_variant_a_receipts_price_correction_still_lands_on_its_position_with_no_reason`
  (FR-170): now held: positions `(1, Napkins, 50)`, `(2, Coffee, 300)`, `(3, Bagel, …)`; exactly one issue starting
  `Your change to line 2 (price: 5.00) wasn't applied:` and naming `3.00` and `4.50`; `needs_review`.
- `tests/test_evals.py` tests asserting the corpus has 59 cases
  (`test_a_dry_run_checks_everything_and_writes_nothing`, `test_the_synthetic_corpus_and_the_example_config_are_valid`,
  `test_table_engine_aligned_statements_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_pay_stub_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_bill_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_a_documents_dry_run_with_formats_counts_vision_calls_without_native_pdf_pages`): 59 -> 64, the first 59 ids and
  answers unchanged, vision-call counts unchanged (the five are text PDFs) (FR-175).
- Tests pinning the old version string (FR-172): `tests/test_bill_engine_record.py:249`,
  `tests/test_bill_printed_total.py:367`, `tests/test_bill_account_holder.py:311`, `tests/test_vision_indent.py:444` and
  `tests/test_dining_receipts.py:758` (its `LIKE 'typed-extraction-v58%'`). Only the version string changes, to the new
  `EXTRACTION_VERSION`; every other assertion stands. `tests/test_dining_baseline_capture.py`'s pin runs only in capture
  mode and is not edited.
- Tests touched by keeping every receipt reading's own amounts (FR-170, code review CR5-1/CR5-2, amended 2026-12-01 with
  the human's approval). A receipt now stores the amounts its latest reading printed, per position (an empty reading and a
  line printed with no amount included), so the guard never takes a stored row as printed:
  `tests/test_receipt_kinds.py::test_journey_kind_change_reading_again_and_review_protection`'s exact `details_json` key
  set gains that reading's key; every other assertion stands.
  `tests/test_planned_bugfixes.py::test_item_only_correction_reapplies_and_undo_missing` builds its "reading with no
  amount" through the stored reading instead of only editing `receipt_items`; its asserted values (4000, the held
  `Your change to line 1 (price: 35.00) wasn't applied:` issue, 3500, undo to `None`, splits 5000) stand.
- None other is known at `273005f`. If a receipt test's position correction now holds because its line shifted (FR-170),
  the handoff names it with that requirement before it is edited.
Any other test whose expected value changes is a defect against this contract.
Evidence: the suites above.

## SC-164 — version and existing records
Requirement IDs: FR-172
Initial state, recorded with the version patched to v58 (engine fault double, stubs right): (1) RC-GROC undecided;
(2) RC-GROC in a second library, verified through the review API; (3) INV-TEXT undecided; (4) INV-MULTI recorded as one
undecided invoice (receipts id R0, segment 0).
Actions/checkpoints:
1. `EXTRACTION_VERSION` != `typed-extraction-v58-tenders-every-receipt`.
2. Start, then Extract again on each -> (1) `reused: False`, EXP-GROC with no failure note; (2) `receipts`,
   `receipt_items` and `receipt_tax_lines` rows byte-identical; (3) EXP-INV-TEXT; (4) C-segments(3): segment 0 keeps id R0
   with EXP-INV-TEXT; segments 1 and 2 new ids with EXP-INV(2), EXP-INV(3).
3. No migration file is added (`migrations/` listing unchanged at HEAD's last migration).
Evidence: `-k sc164`.

## SC-165 — determinism
Requirement IDs: FR-173
Initial state: GROC-STRAY (an unplaced line), ONLINE-WAS-EQ (a guess), ONLINE-QTY (worked out), INV-MULTI.
Actions/checkpoints: Extract, then a second run on the same reading (forced through `ExtractionService.enqueue` + `run`)
-> identical `receipts`, `receipt_items`, `receipt_tax_lines` rows (ids included, `updated_at` excepted),
`record_corrections`, `financial_evidence_links`, `document_segments`, notes, guess lists and evidence; engine-level reads
run twice on each reading give equal results; C-model-calls (the second run's requests are the same schemas and count as
the first's; the engine adds none; C-net holds).
Evidence: `-k sc165`.

## SC-166 — the generator
Requirement IDs: FR-174
Actions/checkpoints: every generated file is built with `make_pdf`, read, and recorded with stubs drawn from its inputs ->
every item (line total, quantity, unit price with printed text when not whole cents, weight, code, mark), summary amount,
summary-charge item, worked-out line total, invoice line and split exact; every document's checks hold; the run covers each
FR-174 variation at least once (asserted from the cases' choices: each kind; each heading style; codes before labels;
marks joined and apart; quantity × unit price with and without a line total column; a was column; count and weight lines;
side lines and priced side lines; each money-off style; coded tax lines, one TAX line and none; tip and gratuity; summary
charges; an order discount; tenders and change after the total; subtotal printed and not; two pages with a continuation;
one and two receipts a file; a whole-number currency; invoices with payments and a balance due; files of 1, 2 and 3
invoices). A miss prints seed, index and layout choices, never fails silently.
Evidence: `pytest tests/test_receipt_engine_generator.py`.

## SC-167 — evals
Requirement IDs: FR-175
Uses `tests/test_evals.py`'s pattern (`evals.run.run` on a synthetic corpus with `local_model`).
- `python -m evals.synthetic <tmp>` writes 64 cases: the existing 59 with the same ids and answers, then RC-GROC, RC-ONLINE,
  RC-DINE, INV-TEXT and INV-MULTI drawn by the generator from fixed choices, each `native_pdf`, answers from their
  generator inputs; INV-MULTI's answer has 3 invoices.
- `summary.json` `receipt_tables` has exactly `engine`, with `documents`, `lines`, `exact`, `left_out`, `checkable`,
  `checks_held`, `to_review`, `unplaced`, `failed`, `files_split`, `split_right` and shares; on the five files: every line
  exact, `failed` 0, `files_split` 1, `split_right` 1; `guesses` by kind (`item_column`, `unclassified_row`,
  `line_total_worked_out`) with made == right; image receipts are not counted in `receipt_tables`; `receipt_rows` is
  unchanged in meaning (the existing receipt-row tests pass).
- `summary.json` passes the allowlist (`evals/report.py` `allowed_keys`) and holds no description, amount or date.
Evidence: `pytest tests/test_evals.py -k receipt`.

## SC-168 — the `receipt` diagnose mode
Requirement IDs: FR-177
Initial state: RC-GROC and INV-MULTI written to `tmp_path` as PDFs.
Actions/checkpoints: run `python scripts/statement_diagnose.py <file> receipt` as a subprocess (no model configured) ->
exit 0; RC-GROC output gives per page the item tables, each column's edges and zone as a percentage, role and how decided
(line total by the subtotal), counts of rows (3), joined lines (the count line and the reference line, 2; G14), anchors by kind (subtotal 1, tax 2, total 1, tender 2,
information 1), other tables (0) and unplaced lines (0), guesses (none); INV-MULTI output contains `3 invoices: pages 1, 2,
3`; neither output contains any of: `SYNTH`, `MART`, `RUFFLES`, `LITLE`, `VEGET`, `WATER`, `FILTER`, `Regular`, `VISA`,
`SAVINGS`, `ACME`, `SUPPLY`, `Widget`, `Install`, `labor`, `Example`, `Household`, `Shipping`, `Invoice Number`, any fixture
amount as printed (`4.29`, `41.90`, `12.99`, `4.19`, `15.99`, `59.18`, `1.01`, `1.73`, `61.92`, `3.00`, `12.50`, `50.00`,
`40.00`, `100.00`, `150.00`, `10.00`, `12.38`, `172.38`, `25.00`, `5.00`, `2.06`, `32.06`, `3.30`, `43.30`) or in minor
units, any fixture date in `MM/DD/YYYY` or ISO form, `INV-2041`, `INV-2042`, `INV-2043`, `071057174`, `211180042`,
`07200120`, `4821`; the temporary folder it reported is gone afterwards; no `local_model` request.
Evidence: `pytest tests/test_receipt_engine_generator.py -k diagnose`.

## SC-169 — whole-number currency and long codes (RC-JPY)
Requirement IDs: FR-151, OD-9
Initial state: RC-JPY; stub classes right (currency JPY), amounts wrong (160, 130, subtotal 290, tax 29, total 319).
Actions/checkpoints:
1. Engine level -> one amount column (the right one), its values 150, 120 make the subtotal 270; `4901234567890` and
   `4901234567891` are label text (product codes), never amounts.
2. Extract -> C-items `(Onigiri, 150)` code `4901234567890`, `(Green Tea, 120)` code `4901234567891`; currency JPY
   (exponent 0); subtotal 270, tax 27, total 297; checks hold; C-auto.
3. A USD variant (RC-SMALL printed with whole numbers `4`, `3`, `SUBTOTAL 7`, `TAX 1`, `TOTAL 8`): 4 + 3 = 7 makes the
   subtotal, so the column is money in USD too (400, 300, subtotal 700, tax 100, total 800); C-auto.
Evidence: `-k sc169`.

## Failure, retry and duplicate variants (across scenarios)
- **Retry after a failed run.** INV-MULTI with the `BillSummary` stub failing for part 2 on the first run (a model error)
  -> the run fails and publishes nothing (no `receipts` row, no `document_segments` row); Extract again with working stubs
  -> exactly SC-161 step 1's end state, no duplicate segment. The same for RC-PAIR with the receipt summary stub failing
  for part 2 -> nothing published; Extract again -> SC-159 step 1's end state.
- **Duplicate capture.** RC-GROC dropped into the Inbox twice -> one file (duplicate link, as today) and one receipt;
  INV-MULTI twice -> one file and 3 invoices.
- **Restart.** Extraction stopped after reading and before publishing (as
  `tests/test_paystub_split.py::test_a_run_stopped_after_reading_and_before_publishing_is_recovered_and_read_again`) on
  INV-MULTI -> on restart the end state equals SC-161 step 1.
- **Concurrent Extract.** Two Extract requests for RC-PAIR in a row -> one run (the existing queue's dedupe), 2 receipts.

## Traceability
| FR | Scenarios | Test file / command |
|---|---|---|
| FR-151 | SC-146 (a, b), SC-169 | `tests/test_receipt_engine.py`, `tests/test_receipt_engine_record.py` |
| FR-152 | SC-147 | same |
| FR-153 | SC-146 (count, reference, weight, bad count), SC-150 | same |
| FR-154 | SC-146, SC-149, SC-150 | same |
| FR-155 | SC-146 (step 2, e) | same |
| FR-156 | SC-146, SC-147, SC-148, SC-154 | same |
| FR-157 | SC-151 | same |
| FR-158 | SC-146, SC-155 | same; `tests/test_invoice_engine.py`; browser for SC-155 step 2 |
| FR-159 | SC-146, SC-150 | `tests/test_receipt_engine_record.py` |
| FR-160 | SC-152, SC-146 step 5, SC-160 | same; `tests/test_invoice_engine.py` |
| FR-161 | SC-153, SC-149, SC-155 | same |
| FR-162 | SC-149, SC-150, SC-153 | same |
| FR-163 | SC-154 | same |
| FR-164 | SC-156 | same |
| FR-165 | SC-157, SC-163 | same |
| FR-166 | SC-158 | same; `tests/test_receipt_engine_browser.py` |
| FR-167 | SC-159 | same |
| FR-168 | SC-160, SC-155, SC-163 | `tests/test_invoice_engine.py`; edited bill tests |
| FR-169 | SC-161, SC-163 | `tests/test_invoice_engine.py`; edited `tests/test_bill_split.py` test |
| FR-170 | SC-162, SC-163 | `tests/test_receipt_corrections.py`; edited `tests/test_bill_corrections.py` test |
| FR-171 | SC-163 | existing suites |
| FR-172 | SC-164, SC-162 | `tests/test_receipt_engine_record.py`, `tests/test_receipt_corrections.py` |
| FR-173 | SC-165, SC-162 step 5, SC-159 step 3 | `tests/test_receipt_engine_record.py` |
| FR-174 | SC-166 | `tests/test_receipt_engine_generator.py` |
| FR-175 | SC-167, SC-148, SC-152, SC-154 | `tests/test_evals.py -k receipt` and the record tests' guess lists |
| FR-176 | — | doc diff at review (not a test) |
| FR-177 | SC-168 | `tests/test_receipt_engine_generator.py -k diagnose` |

## Gaps (the spec leaves these open; not invented here)
The contract asserts only what it states for each; the plan's choice may add an assertion but changes no expected value
written here.
- **G1 Which column of a product pair is the quantity without headings.** FR-156 (a) finds the pair, not its order; SC-147
  (c) gives the outcome (quantity `2`, unit price 799) and the contract asserts it; the rule is the plan's.
- **G2 Which rows FR-163 marks.** FR-163 says "each row's line total is that product, marked worked out … with the note";
  the spec's SC-154 row names only USB-C Cable. The contract asserts the FR's text (all three goods rows marked, one note
  each, one guess each). If the user means only rows whose product differs from the printed price, FR-163 must say so.
- **G3 Held-reason wording on a receipt.** FR-170 reuses bills FR-119's reason, whose tail reads "Check the bill's lines
  and make the change again on the right line."; whether a receipt's says "receipt's" is open. SC-162 asserts the facts
  (`line N`, `wasn't applied`, the two amounts) only.
- **G4 The note for a model line citing a joined side line.** SC-150 says "note '… is printed under …'" while FR-160 gives
  "two model lines on one row keep the first, with a note". SC-150 asserts a note naming `No onions`, no wording.
- **G5 A misprinted subtotal fails two checks.** SC-153's spec row names only the item-sum reason for `SUBTOTAL 59.28`; by
  FR-161 the total check fails too (59.28 + 2.74 = 62.02 ≠ 61.92). The spec row now says so (see the changes list);
  the contract asserts both.
- **G6 Where engine notes and guesses are kept on a receipt and an invoice.** C-note and C-guesses name the facts; the plan
  names the fields.
- **G7 Unplaced lines on a page with no item table.** FR-155 covers "every line on the document's text pages", FR-164 reads
  such a page from the model. RC-SMALL-2P's prose amount is inside its label run (label text, FR-151), so the contract
  asserts no unplaced line there and nothing about a page-without-table label-and-amount line.
- **G8 Values of merged or cut documents, and the invoice wording of FR-129's reasons.** As bills G9: INV-MIXED's single
  document, a receipt split cut inside a table, and INV-JOIN's joined invoice print two sets of totals; the contract asserts
  counts, notes and reason facts (`Page 2`), not their values or FR-129 (a)'s due-date wording for invoice keys.
- **G9 The invoice total-check and goods-lines reason wording.** FR-168 changes the check to subtotal − discount + summary
  charges + tax = total and adds goods lines = subtotal, but gives no wording. SC-160 (d) asserts review and the amounts
  named.
- **G10 Which anchor gives an invoice's payments received.** `Amount Paid` is in FR-154's tender list; FR-159 says an
  invoice's payments received come from anchors. The contract expects the tender anchor `Amount Paid` to give payments
  received on an invoice (INV-TEXT, INV-MULTI).
- **G11 The flat corpus receipts' shape.** SC-156 relies on the corpus's flat PDFs having no item table. The P-check
  asserts their amounts are not aligned; if it fails, the spec's SC-156 premise is wrong and the spec, not the expected
  value, must change. The baseline is captured before implementation because "the same as at v58" cannot be written by
  hand.
- **G12 Note wording.** Exact wording is given for the FR-163, FR-164, FR-165 notes, the receipt `SPLIT_NOTE`, the invoice
  split notes and today's check reasons; other notes (unplaced, unclassified, printed total left out, money off, repeated
  summary values, column guess) are checked by the facts they must name.
- **G13 GROC-WEIGHT and GROC-COUNT-BAD outcomes** follow FR-153's text (a weight line gives weight, unit and price per
  weight; a count line that doesn't make the amount is an unplaced line); the weight fields' storage is today's
  `GroceryItem` (`grocery_item`), so the plan names where they are asserted.
- **G14 Where a reference line is counted.** FR-155 lists rows, anchors, other-table rows, joined count or weight lines and
  unplaced lines; FR-153's reference line (`Regular Price 15.99`) is none of them by name, yet SC-146 expects no unplaced
  note. The contract treats it as a line joined to its row (no unplaced note, joined count 2 in SC-168).
