# Table engine, phase 5: text-PDF receipts and invoices read from their printed columns
Feature: pdf-table-engine-receipts

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: `specs/pdf-table-engine/spec.md` FR-42 (makes it concrete; adds summary charges and a worked-out subtotal to its
arithmetic, see "Supersedes"); `specs/pdf-table-engine-bills/spec.md` D5 and FR-120 for invoices (an invoice on a text PDF is
read from the engine, FR-168) and D16 / FR-130's invoice note (a file of several invoices is split, FR-169, OD-5);
`specs/pdf-table-engine-paystubs-cleanup/spec.md` non-goal "`anchor_rows` and `anchor_summary` stay for receipts, bills, …", for
text-PDF receipts and invoices; `docs/money.md` "Reading a statement or receipt again" for receipt item corrections (FR-170, OD-6).
Every other requirement of those specs stands, including pdf-table-engine FR-01 – FR-34, phases 2 – 4 as built, bills FR-100 – FR-135
for non-invoice bills, `specs/bill-total-and-account-holder` FR-136 – FR-150, and the receipt specs as built: `specs/receipt-item-table`,
`specs/receipt-tax-codes`, `specs/dining-receipt-indent`, `specs/document-forms`. Image receipts are `specs/receipt-layout-eval`'s and
stay out. IDs continue after bill-total-and-account-holder (FR-150, SC-145).

## Decisions already made (not to be re-asked)
- **D1 – D2 from phase 1** (user, 2026-10-27) hold: no per-merchant templates; one engine for every text PDF; what proves a table
  was read right is a small arithmetic check per document kind (phase 1 D1, D2).
- **D3 Receipts are this phase** (phase 1 FR-42; `docs/open-work.md` "PDF table engine": "FR-42 text-PDF receipts: item lines from
  the engine; quantity × unit price = line total, lines sum to the subtotal, subtotal + tax (+ tip) = total"). This spec and its
  test contract are approved before anything is built (phase 1 OD-5). Investment statements (FR-43) and replacing
  `pdf_layout.table_grid` for every consumer (FR-44) stay out.
- **D4 Invoices move with receipts** (user, 2026-11-08, bills D5): invoices kept the older `anchor_rows` / `anchor_summary` path and
  "move with text-PDF receipts (FR-42), whose arithmetic they share". Splitting a file of several invoices moved here too (bills D16).
- **D5 Image receipts stay out** (task brief, 2026-11-30): photographed receipts, scanned pages and combined images are covered by
  `specs/receipt-layout-eval` and read as today.
- **D6 Spec approval is delegated** (task brief, 2026-11-30): the user is not available for questions; every open point below
  carries a recommended default and its reason (OD-1 – OD-12), and approval takes the defaults unless the user says otherwise.

## Goal / users / scope / non-goals
**Goal.** Any text-PDF receipt (an e-receipt, an online order, a POS slip saved as PDF) or invoice gives every printed item line's
amount, quantity and unit price from the columns they are printed in, and its subtotal, tax, tip, total and payments from the
lines that print them. The lines must add up to the document's own printed totals, so a misread can't count quietly. The model
names and classifies the lines; it never decides which printed number is a line's amount.

**Users.** The household user recording receipts and invoices (Extract / Record) and reviewing them on the document page; every
total that counts by item category (Transactions Items, category totals, budgets, forecast, family shares).

**In scope.**
- The engine reads item tables: label-and-amount rows with product codes, tax-code marks, count and weight lines, side lines,
  money off, summary lines, tenders and other tables (FR-151 – FR-157).
- Record copies a text-PDF receipt's or invoice's numbers from the engine, with today's checks, plus summary charges and
  worked-out line totals (FR-158 – FR-167).
- Invoices on the engine, and files of several invoices split (FR-168, FR-169).
- Receipt item corrections held after a re-read when their line moved (FR-170).
- Unchanged kinds, version, determinism, generator, evals, docs and a `receipt` diagnose mode (FR-171 – FR-177).

**Non-goals.**
- Photographed and scanned receipts, combined images (D5): no word positions; read as today.
- The item table on the document page (`specs/receipt-item-table`), how tax is shared by code (`specs/receipt-tax-codes`), the
  dining total and tip rule (`documents/dining_total.py`, `specs/dining-receipt-indent`), receipt kinds and their detection, gift
  cards and tenders' effect on what counts (`docs/money.md` "Gift cards"), returns' sign rules: all unchanged apart from where
  their printed numbers come from.
- How a receipt file is split into receipts (the model's `ReceiptStarts` question, `SPLIT_NOTE` review until confirmed): unchanged
  (OD-11). Only the reading of each part changes.
- Non-invoice bills (phase 4 as built), statements, pay stubs, investment documents, tax forms.
- Removing `native_values.anchor_rows` / `anchor_summary` or `pdf_layout.table_grid`: still used by investment documents and
  statement pages with no engine table (FR-44, a later phase).
- Duplicate invoices across files (bills FR-134 excludes invoices; unchanged), decimal-comma amounts (phase 1 OD-3), working out
  tax from a rate.
- Any model or network call added by the engine.

## Existing behavior (verified paths, assumptions, unknowns)
Paths under `src/home_manager/` unless noted. Read at HEAD `273005f`.

**How a text-PDF receipt is read today.**
- `ExtractionService.read` (`documents/extraction.py:5020`) passes a receipt no engine reading: `tables = reported_tables(evidence)`
  (`:5040`), the reader's own printed tables (`pdf_layout.table_grid`, which needs a printed text header). The model answers the
  receipt form (`Item` `:327`; `GroceryItem` `:342` adds weight, weight unit, price per weight) and then, in the generic branch
  `elif tables and header is not None` (`:5100` – `:5112`), `native_values.anchor_summary` and `anchor_rows` copy a value from a
  table cell only when its column heading is one of `ROLES` / `SUMMARY_ROLES` (`documents/native_values.py:5` – `:29`: line total
  `amount`, `total`, `line total`, `extended amount`, `extended price`; quantity `quantity`, `qty`; unit price `unit price`,
  `unit cost`, `price each`). A value the model gave with no such column becomes "… has no unambiguous native source column;
  check the row." (`:128`), and uncited table rows give "N native table row(s) were not accounted for…" (`extraction.py:5137` –
  `:5139`). These notes are review reasons: `publish` runs `issues.extend(notes)` (`:4812`) and a record with issues needs review
  (`:4847`). A page with no `table_grid` table (no printed header: most POS slips) keeps the model's numbers.
- `normalize` (`:2885`, receipt branch `:2940` – `:2989`) builds the items (description, product code, quantity, unit price, line
  total, discount, taxed, locator), signs them by the print and returns, then runs `count_lines` (`:3272`, a `9 @ $4.19 ea` line
  under an item gives its quantity and unit price when count × price makes its line total within a cent), `tax_codes` (`:2759`),
  `order_details` (`:2738`), `receipt_tenders` (`:3366`) and the checks: subtotal + tax + tip (or the dining check with gratuity)
  less an order discount = total (`:2966` – `:2981`), the item lines against the subtotal (`finance/document_checks.py:122`
  `item_sum_check`, skipped when an item has a discount of its own), and `unprinted_amounts` (`:2829`) for a tax or subtotal the
  model didn't read. Every failure is a review reason. Count × unit price uses `document_checks.unit_line` (`:48`, half up,
  within one minor unit). A unit price with more decimals than the currency allows is refused by `money` (`core/money.py`)
  with "Amount has more precision than … allows".
- Side lines: `attach_side_lines` (`extraction.py:2230`, called in `record` `:5184`) joins an unpriced indented line to the item
  above, by the vision reading's `indent`. Embedded-text pages carry no indent (`specs/dining-receipt-indent` FR-17, FR-20), so on
  a text PDF only the model's citation keeps a side line with its item.
- A dining receipt's total and tip are decided from the printed lines by `dining_total.decide` (`documents/dining_total.py:99`,
  called in `record` `:5188`).
- **Summary charges.** The receipt form has no field for a fee or shipping printed between the subtotal and the total; the total
  check is subtotal + tax + tip − discount (`:2972` – `:2981`), so an online order printing `Shipping 5.99` fails it unless the
  model lists the fee as an item, which then fails the item-sum check. Grocery bottle deposits and bag fees printed among the
  items are rows of their own (`KIND_ROWS` `:566`).
- **Several receipts in one file:** `segments` (`:5229`), the model's `ReceiptStarts` question (`:2126`, `receipt_starts` `:5297`),
  `SPLIT_NOTE` (`:2102`) a review reason added to each part (`:5181`).
- **Corrections after a re-read:** `publish_receipt` (`finance/ledger.py:761`) replaces items with `_replace_items` (`:1095`: an
  item keeps its id, your category and member when its description and line total match), then `apply_corrections` (`:3260`)
  re-applies the latest `<name>:<position>` correction. The held-correction guard (`guard_line_corrections` `:3199`, bills FR-119)
  runs only for bills: `stored` is built only `if record.get("document_kind") == "bill"` (`:820` – `:821`); for a receipt every
  correction is re-applied by position, whatever line is now there.

**How an invoice is read today.** An invoice is a `bill` whose summary reads `invoice_marker`, `invoice_number` or `invoice_total`
(`INVOICE_FIELDS` `:1445`, `invoice_header` `:1458`). On a text PDF the bill engine reads it first; when the summary proves it an
invoice, `read_form` raises `InvoiceBill` (`:4452` – `:4453`) and `read` re-reads it with the reader's printed tables and
`anchor_rows` (`:5049` – `:5054`). The row instruction lists "goods and service lines, shipping, tax and discounts once each"
(`:4514`), so an invoice's lines add up to its **invoice total**, which is what it counts (`bill_lines` `:3771` – `:3772`); its checks
(`:3820` – `:3851`) are subtotal + tax = total, total − payments = balance, and partial-payment and paid-status reasons. A file of
several invoices is read as one document with "A part of this file is an invoice, so the file was read as one document." (bills
FR-130).

**The engine today** reads statements (`documents/table_engine.py` `read` `:1072`), pay stubs (`documents/pay_tables.py`,
`finance/paystub_tables.py`) and non-invoice bills (`documents/charge_tables.py` `read` `:696`, `finance/bill_tables.py` `read`
`:393`; split rule `documents/bill_split.py` `bill_parts` `:161`, key labels `charge_tables.KEY_LABELS` `:88`). Neither receipts nor
invoices use it.

**Tests and evals.**
- The synthetic eval corpus has 59 documents (`evals/synthetic.py:1`): 24 receipts, of which two are text PDFs
  (`:332` – `:333`) written one flat line each by `write_pdf`, with no aligned columns; no invoice case (receipt 19, "INVOICE /
  RECEIPT", is a PNG, `:330` – `:331`). No receipt or invoice layout generator exists; the bill and pay stub generators
  (`tests/bill_engine_generator.py`, `tests/paystub_engine_generator.py`, 120 files each) are the pattern.
- `evals/run.py` reports `table_readers`, `pay_readers`, `bill_readers` and `guesses`; `receipt_readers` (`:372`) is a different,
  line-based count (`receipt_rows`: an item's name and price on one transcribed line), for every receipt source
  (`docs/evals.md` "Receipt items on their printed row"). The `summary.json` allowlist is `evals/report.py` `allowed_keys`.
- Text-PDF invoice tests: `tests/test_bill_engine_record.py::test_invoice_a_text_pdf_invoice_is_read_again_on_todays_path_without_the_engine`
  (`:1214`) and the two `test_sl11_f3_an_invoice_…` tests (`:1274`, `:1287`), using `invoice_items()` (`:1239`, whole-number
  amounts); `tests/test_bill_split.py` `test_sc128_…invoice…` (`:818`) and `test_sc131_an_invoice_is_never_a_duplicate…`
  (`:1419`); `tests/test_layout_consumers.py::test_native_invoice_and_statement_copy_amount_not_unit_price_or_balance` (`:66`, a unit
  test of `anchor_rows`). The only text-PDF receipt test is
  `tests/test_vision_indent.py::test_sc12a_an_embedded_text_page_sends_no_indent_to_the_extraction_model` (`:467`), a flat page.
- `scripts/statement_diagnose.py` has statement, `paystub` (`:273`) and `bill` (`:277`) modes; no receipt mode.

**Assumptions**
- A1: A text-PDF receipt prints each item's label and its amount on one visual line, or the label wraps onto the line(s)
  directly below; quantity, unit price, a product code and a tax-code mark may print on the same line; a count or weight line
  may print directly below.
- A2: Receipts and invoices name their summary amounts in words (subtotal, tax, tip, total, shipping, payments, balance due),
  as bills do (bills A2). Column headings are never required.
- A3: Item rows are printed above the receipt's subtotal or total; what follows the total (tenders, change, savings, survey
  text) is never an item.

**Unknowns**
- U1: How many of the user's receipts are text PDFs, and of which shape (online orders, e-receipts, POS slips saved as PDF).
  Unlike bills (bills D4), the user has not said this phase is worth building for their own receipts; it is built because the
  phase plan calls for it (D3) and invoices depend on it (D4). The `receipt` diagnose mode (FR-177) answers it without showing text.
- U2: Whether the user's online-order receipts print a line total beside each unit price (OD-8).

## Functional requirements

### The engine: item tables (text PDFs)
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-151 | **Item rows.** On a receipt or invoice, a row starts at a visual line with text at its left (the label) and an amount token in an amount column; no date or heading is needed (bills FR-100). A run of digits with no decimal point printed before the label (`071057174 RUFFLES`, a UPC or SKU) is label text (the product code), never money (OD-9). A mark of one to three letters printed directly after an amount, as its own run or joined to it (`4.29 BF`, `12.99T`), is the row's **tax-code mark**: never label text, never part of the amount. A percentage (`8.25%`) is never money. A number followed by a unit word (`2.31 lb`, `10.312 GAL`) is a weight or volume, never money (bills FR-100). An amount printed inside the label outside every amount column (`T = GA TAX 7.75000 on $12.99 1.01`: `$12.99`) is label text. | RC-GROC's three item lines give rows with amounts 4.29, 41.90 and 12.99, codes `071057174`, `211180042`, `07200120` in their labels and marks `BF`, `BF`, `T`; the tax line's amount is 1.01, not 12.99 (SC-146). |
| FR-152 | **Columns by alignment** as phase 1 FR-04 (same tolerance). Headings, when printed (one or two lines, or one run over several columns, phase 3 FR-89), label the columns under them; their wording is never required. Other numeric columns (quantity, unit price, a list or "was" price, savings) are found as columns and get roles in FR-156. | RC-ONLINE with headings, unknown headings and none gives the same columns (SC-147). |
| FR-153 | **Lines under an item.** A line directly under a row with no amount in an amount column joins that row's label and citation (a wrapped label, or a side line such as `No onions`), whether or not it is printed further right; it is never an item. A line under a row printing only a count at a price (`10 @ 4.19 ea`, `2 @ 1.50`, `3 x 0.99 EA`) or a weight at a price per weight (`2.31 lb @ 0.59/lb`) gives that row its quantity and unit price (or weight, unit and price per weight) when count × price, rounded half up, makes the row's amount within one minor unit (today's `count_lines` rule); otherwise it is an unplaced line (FR-155). A line printed further right under a row that has its own amount in an amount column (`+ Cheese 1.00`) is its own row (dining-receipt-indent D17). A line naming a reference price (`Regular Price 15.99`, `Reg`, `Was`, `List price`, `Orig`; a fixed list) under a row is that row's printed reference, never money (OD-7). | RC-GROC: `10 @ 4.19 ea` gives Little Veg quantity 10 and unit price 4.19; `Regular Price 15.99` is no row. RC-DINE: `No onions` joins Burger; `+ Cheese 1.00` is a row (SC-146, SC-150). |
| FR-154 | **Summary lines.** A line naming a summary amount is an anchor with its printed amount, never an item, wherever it is printed: **subtotal** (subtotal, sub total, merchandise subtotal, items subtotal); **tax** (tax, sales tax, total tax, VAT, GST, HST, and a coded tax line `X = … TAX …`); **tip**; **gratuity** (gratuity, service charge: a dining receipt's included gratuity, as today's dining form); **order discount** (discount(s), promotion(s), coupon(s) printed between subtotal and total); **summary charge** (shipping, shipping & handling, delivery, delivery fee, service fee, handling, surcharge, fee, bag fee, bottle deposit, CRV printed between the subtotal and the total; OD-4); **total** (total, grand total, order total, total due, amount due, invoice total); **tender** (card names, a masked card number, cash, change, change due, gift card, EBT, SNAP, paid with, amount paid, payment(s), deposit(s)); **balance due** (balance due, remaining balance; invoices); **information** (total savings, you saved, item count, total items). The words are a fixed list, case-insensitive, whole words, kept in one place and documented; the plan may add synonyms the generator finds. A row printed after the document's first total anchor in reading order is never an item (A3). On a dining receipt a line `Total` printed after a tip is still a total anchor: which total counts is `dining_total.decide`'s (FR-159). | RC-GROC's `SUBTOTAL`, two coded tax lines, `TOTAL`, `VISA ****4821`, `CHANGE DUE` and `TOTAL SAVINGS` are anchors and no items; RC-ONLINE's `Shipping` and `Discounts` are a summary charge and an order discount (SC-146, SC-149). |
| FR-155 | **Other tables and nothing dropped silently.** A table with no item column (FR-156: a savings summary, a points table, a delivery schedule) is another table and gives no lines. Every line on the document's text pages that holds a label and an amount is an item row, an anchor, a row of another table, a joined count or weight line, or an **unplaced line**, listed in a note with page and text (a note, not a review reason, OD-2). | rows + anchors + other-table rows + joined lines + unplaced = every label-and-amount line (SC-146). |
| FR-156 | **Roles** per item table, in order: **(a)** quantity and unit price: a pair of columns whose product equals a third column on every row printing all three (the `document_checks.product` rule: half up, within one minor unit) are quantity and unit price, the third the line total; **(b)** the column whose signed amounts (FR-157) add up to the **subtotal**: the printed one (or the printed one plus an order discount the subtotal already has taken off, `discount_parts`), else the subtotal worked out from printed values (total − tax − tip − gratuity − summary charges + order discount) when the total is printed; for an invoice, the invoice subtotal, else invoice total − tax − summary charges + discount; **(c)** headings break a tie, and are the only guide when (a) and (b) decide nothing; **(d)** one amount column is the line total. Every other column (a "was" price, savings, points) is **other** and never money. Two columns that both satisfy (b) with no heading deciding: the right-most is the line total, with the guess note (kind `item_column`, FR-175). | RC-ONLINE's Total column is the line total by (a) and (b); RC-ONLINE-WAS's Was column is other (SC-147, SC-148). |
| FR-157 | **Money off.** A row printed with a minus (leading or trailing, `0.50-`), parentheses or `CR`, or an unsigned row whose label says savings, coupon or discount, is money off: its amount is negative. Where the money off goes is the model's answer as today (a row of its own, or the item's `discount`), with the amount from the print; a row the model calls an item but the print marks money off is recorded money off, with a note. A returned item keeps today's rule (negative when its lines or the receipt say return or refund, `docs/money.md` "Returns"). | RC-COUPON: `COUPON 0.50-` under an item answered as an item of 0.50 is recorded −0.50 with a note; the lines add up to the subtotal (SC-151). |

### Where the engine is used (Record)
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-158 | Record uses the engine's item tables on every `embedded_text` page with layout of a receipt (every kind: general, grocery, dining, fuel) and of an invoice (OD-1: engine only). After classification, the model is shown the engine's item tables (as cells) instead of the reader's printed tables, and classifies each row (description, category, product code, tax code, `taxed`, `returned`, a grocery item's weight unit, a fuel line's grade) citing it. Every line total, quantity, unit price, discount, weight and price per weight is copied from the row's cell in its role column, or from its joined count or weight line (FR-153); a blank cell stays blank. The model's numbers decide nothing there. The description is the model's, cited (bills D7). An item's product code and tax code keep today's rule (`tax_codes`, `code_beside_price`: kept only when printed in a line the item cites), with the row's tax-code mark (FR-151) as the printed mark. **A unit price with more decimals than the currency allows** (`0.085`, `3.459`) follows bills FR-110 / D21 / D25: judged by its value, kept exactly as printed text in the item's details, `unit_price_minor` rounded half up, no precision issue, and the product check uses the printed price. | A receipt whose model stub answers every amount wrong records the printed amounts (SC-146); INV-RATE's `Printing 120 0.085 10.20` has `unit_price_minor` 9, details text `0.085`, no precision issue, and its product check holds (SC-155). |
| FR-159 | **Summary amounts** come from their anchors: subtotal, tax, tip, gratuity, order discount, total; an invoice's invoice subtotal, invoice tax, invoice total, payments received and balance due; each coded tax line's amount (its code, rate and taxable amount keep today's rule: kept when printed in its citation); each tender's amount (its type and last four are the model's, kept only when printed, as today). Else the model's value with today's checks. When one of them prints more than one different value, the first on the document's first page in reading order is used with a note naming the others, and the checks judge it (bills FR-111). On a dining receipt, the total and tip are decided by `dining_total.decide` from the printed lines as today (OD-12); the anchors don't override it. | RC-GROC: subtotal 5918, tax 274 (the two tax lines 101 and 173), total 6192 from the print with a stub that answers them wrong; RC-DINE: tip 400 and total 2738 by today's dining rule (SC-146, SC-150). |
| FR-160 | **Matching** (bills FR-112). A model line citing an engine row takes that row; two model lines on one row keep the first, with a note. A model line citing an anchor or a total is left out with a note ("… is a printed total, not an item"), except an invoice's summary lines that FR-168 keeps as lines. An engine item row no model line cites is still recorded: description its printed label, no category of its own (it counts under the receipt's), `taxed` empty, with a note (guess kind `unclassified_row`); not a review reason. A model line citing no engine row keeps its amount only when that amount is printed in the cited line (`amount_supported`), with a note. | SC-152: a `Subtotal` the model listed as an item is left out; Wireless Mouse, which it missed, is recorded with the printed label and the note; no review reason; the lines add up to the subtotal. |
| FR-161 | **Checks** run on the copied values with today's effect (a failing check sends the document to review with today's reason): count or quantity × unit price = line total (`unit_line`, the printed values); the item lines = subtotal (`item_sum_check`, today's discount rules; summary charges are not item lines, FR-162); subtotal − order discount + summary charges + tax + tip (+ gratuity on a dining receipt) = total; a dining receipt's check is today's with summary charges added; fuel volume × price = fuel amount (today's); an invoice's checks (today's, and FR-168). `unprinted_amounts` keeps working out a tax or subtotal the print doesn't give. On engine pages the anchoring notes ("… has no unambiguous native source column", "N native table row(s) were not accounted for", "A row cites several native table rows") are not raised. Apart from FR-170, the engine adds no review reason of its own. | RC-ONLINE with `Order Total 85.05`: review with today's "Subtotal, tax and tip less discounts … do not equal the total" reason (wording gains "and charges", FR-162); its lines still recorded (SC-153). |
| FR-162 | **Summary charges** (OD-4). A summary charge anchor (FR-154) on a receipt is recorded as an item of its own, its description the printed label, its category the model's answer for it (else the receipt's), marked in its details as a summary charge; it is never part of the item-lines-to-subtotal check, and it is added in the total check of FR-161 (the reason's wording names it: "Subtotal, charges, tax and tip less discounts (…) do not equal the total (…)"). Shares follow today's rules: it is an item like any other. A receipt printing none checks exactly as today. | RC-ONLINE: four items (15.98, 24.99, 39.99, Shipping 5.99); lines check 80.96 = subtotal; 80.96 − 8.00 + 5.99 + 5.10 = 84.05 = total; counts automatically (SC-149). |
| FR-163 | **Line totals worked out** (OD-8). On an engine-read receipt or invoice whose item table prints a quantity and a unit price but no line total column, and where the printed amounts do not add up to the subtotal (FR-156 b) but quantity × unit price, half up, of every row adds up to it exactly, each row's line total is that product, marked worked out in its details, with the note "Line N: no line total is printed; worked out as Q × P = T, which with the other lines makes the subtotal S." Otherwise nothing is worked out: the printed amount is the line total and the item-sum check judges it (today's effect). The amount column taken as unit price is stored as unit price. | RC-ONLINE-QTY: USB-C Cable line total 1598 worked out with the note, unit price 799, counts automatically; RC-ONLINE-QTY-BAD (subtotal 81.96): no line total worked out, lines 72.97, review with today's item-sum reason (SC-154). |
| FR-164 | **Pages with no item table** (and readings saved without layout) are read like a photographed receipt: the model's values with today's citation checks; the reader's printed tables don't decide them (OD-1). A text page with no item table adds the note "Page N: no item table was found in the printed columns, so its amounts are the reading's; check them." (a note). | The corpus's flat-text PDF receipts read the same values as before, with the note and no new review reason (SC-156). |
| FR-165 | **Engine failure** (an exception): the whole receipt or invoice is read like a photographed one with the note "The item lines couldn't be read from the printed columns, so the reading's amounts were used; check them.", logged by `log_failure` without document text. In a file of several receipts or invoices, every part is read that way; the split is unchanged. | SC-157. |
| FR-166 | **Evidence.** Each copied amount cites its printed words (FR-151's tax line cites `1.01`, not `$12.99`); a row with a joined side, wrapped, count or weight line cites every line; Find on an item, on a tax line and on the total lights the printed amount. | `GET /api/provenance` for Burger lists its two lines; RC-GROC's B tax line cites `1.73` (SC-158). |
| FR-167 | **Several receipts in one file** (OD-11). The split is today's (the model's `ReceiptStarts`, page and region breaks, `SPLIT_NOTE` review until confirmed, your own split winning). The engine reads the file once; each part is read on its own lines with the engine rows, anchors and tables that lie in it (a table cut by the split gives each part its own rows), its own checks and kind. | RC-PAIR: two receipts, each with its own items (4.29, 41.90, 12.99 and 4.50, 3.25), totals 6192 and 839, each with the split note (SC-159). |
| FR-168 | **Invoices on the engine** (D4, OD-3). A text-PDF invoice is no longer re-read on today's path (`InvoiceBill` no longer applies to text pages): its item table is read by FR-151 – FR-157 and copied by FR-158, its summary by FR-159. Its tax, summary charges (shipping) and order discount are still recorded as lines of the invoice (tax as `tax_fee`, shipping as `other`, a discount as `credit`, amounts from their anchors), so its lines still add up to the invoice total, which it counts, as today. Its checks are today's (lines = invoice total; subtotal + tax = total, now subtotal − discount + summary charges + tax = total; total − payments = balance; partial and paid-status reasons) plus the goods and service lines (all lines but those from summary anchors) = the invoice subtotal when printed. Bills FR-119's held corrections keep guarding its lines (bills D15). | INV-TEXT records Widget A 5000 (qty 4, unit 1250), Install labor 10000 (qty 2.5, unit 4000), Shipping 1000, Sales Tax 1238; every check holds; counts 17238 automatically (SC-160). |
| FR-169 | **A file of several invoices is split** (OD-5; bills D16 deferred it here). The bill split rule (bills FR-128 – FR-132) runs on invoice files with two more key labels: **invoice number** (invoice number, invoice no., invoice #) and **invoice date** (as a statement date). A part's own amount due is its invoice total or balance due anchor. If every part reads as an invoice, each is recorded as its own invoice (segment 0, 1, …) with the split note of bills FR-131 (no review for a certain split; FR-129's reasons for an uncertain one); a file mixing invoices and other bills is still read as one document with today's note. | INV-MULTI gives 3 invoices, totals 17238, 3206 and 4330, each check holding, none in review for the split; the mixed variant reads as one with the note (SC-161). |
| FR-170 | **Receipt item corrections after a re-read** (OD-6). Bills FR-119's guard applies to every receipt's item corrections too (price, description, code, quantity, unit price, member: each `receipt_item` `<name>:<position>` field), text PDF or not: a kept correction is re-applied only when the line now at its position prints the amount its line printed when the correction was made (or, for a price, exactly the corrected price); otherwise it is held with bills FR-119's review reason, kept in the history, and applied again when a later reading prints the remembered amount there. What `_replace_items` keeps by description and line total (id, your category, your member) is kept as today. A receipt you decided is never rewritten. | SC-162: RC-ONLINE recorded at v58 without Wireless Mouse, a code correction on line 2 (Desk Lamp); after the engine adds the Mouse at line 2, the correction is held with the reason naming 24.99 and 39.99, and Desk Lamp keeps its category. |

### Unchanged kinds, data, measurement
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-171 | **Unchanged.** Photographed and scanned receipts and invoices, combined images, non-invoice bills, statements and pay stubs read exactly as before (apart from FR-170's guard on image receipts); the statement, pay stub and bill generators, the `aligned` eval cases, and the receipt, dining, tax-code, item-table, bill, invoice, statement and pay stub suites pass unchanged, except tests the test contract lists one by one with the requirement that changes them (at least the invoice-on-today's-path tests in `tests/test_bill_engine_record.py`, FR-168, and `tests/test_bill_split.py` `test_sc128_…invoice…`, FR-169). | SC-163. |
| FR-172 | `EXTRACTION_VERSION` changes (from `typed-extraction-v58-tenders-every-receipt`), so older readings aren't reused. No migration rewrites a record; a receipt or invoice you confirmed or rejected is never rewritten; Extract again re-reads an undecided one, items matching as today and position corrections guarded by FR-170. | SC-164. |
| FR-173 | Deterministic: the same reading gives the same items, amounts, anchors, guesses, notes, evidence and split; Extract again on an unchanged reading changes nothing; the engine makes no model or network call. | SC-165. |
| FR-174 | **Receipt and invoice layout generator.** At least 100 synthetic text-PDF receipt and invoice files from a fixed seed, varying: kind (POS slip, online order, dining order, fuel, invoice); headings known, unknown, none, one or two lines; product codes before the label; tax-code marks joined or apart; quantity × unit price columns, with and without a line total column (FR-163); a "was" price column; count and weight lines under items; side lines and priced side lines; money off signed, trailing-minus, in parentheses or by label; coded tax lines, one TAX line or none; tip and gratuity; summary charges; an order discount; tenders and change after the total; a subtotal printed or not; two pages with a continuation; one or two receipts a file; whole-number currencies; invoices with payments and a balance due, and files of 1 to 3 invoices. Each records every item, summary amount and split exactly (expected from the generator's inputs, the model's classification stubbed from them). | The generator test passes with zero misses; failures print seed and layout (SC-166). |
| FR-175 | **Eval.** The synthetic corpus gains five aligned-column text-PDF files (RC-GROC, RC-ONLINE, RC-DINE, INV-TEXT and INV-MULTI as below, drawn by the generator from fixed choices), appended after the existing 59 documents so no id or answer changes. The documents suite reports `receipt_tables: {engine}` for text-PDF receipts and invoices: `documents`, `lines`, `exact`, `left_out`, `checkable`, `checks_held`, `to_review`, `unplaced`, `failed`, `files_split`, `split_right` and shares; guesses (`item_column`, `unclassified_row`, `line_total_worked_out`) add to `guesses` by kind with how many were right. Counts only, so `summary.json` passes the allowlist. The existing line-based `receipt_rows` count is unchanged. The user runs it on the donated corpus in their own terminal (`docs/evals.md`). | `python -m evals.run` on the synthetic corpus shows the counts, exact on the five files, INV-MULTI split right, every guess right (SC-167). |
| FR-176 | **Docs.** `docs/documents.md` gains "Receipt and invoice lines from the printed columns" (rows, marks, side and count lines, anchors with their word lists, roles, money off, pages without a table, failure) and "Several bills in one file" says invoice files split (FR-169); `docs/money.md` "Item categories and splits" adds summary charges (FR-162) and worked-out line totals (FR-163), "Bills and their lines" says how an invoice's lines and checks are read (FR-168), and "Reading a statement or receipt again" says when a receipt item correction is held (FR-170); `docs/evals.md` "The two table readers" covers receipts and invoices; `docs/open-work.md` moves FR-42 and invoices to built and records what is left (U1, real-receipt accuracy unmeasured, and whatever the plan leaves). Headings stay stable. | Doc diff present. |
| FR-177 | **The `receipt` diagnose mode** (OD-10). `python scripts/statement_diagnose.py "<PDF>" receipt` reads the file as a receipt or invoice and prints, per page: the item tables found (each column's edges and zone as a percentage of the page width, its role and how it was decided), counts of rows, joined lines, anchors by kind, other tables and unplaced lines; the guesses by kind; for an invoice file, how many invoices it splits into and the pages of each. Shapes and counts only: no label, heading word, merchant, amount, date, code or card digit. It reads into a temporary folder deleted at the end, and needs no model. | SC-168: on RC-GROC and INV-MULTI the output gives the counts; none of the fixtures' words, amounts, dates, codes or card digits appear in it. |

## Boundary with the receipt specs
- `specs/receipt-item-table`: the table's columns and display rules are unchanged. Its "never calculated by dividing" stands; FR-163
  multiplies printed values only when the result is proved by the printed subtotal, and marks it worked out.
- `specs/receipt-tax-codes`: which items belong to which tax line, the fallback and sharing are unchanged; only the printed values
  (marks, tax line amounts) now come from the engine's cells.
- `specs/dining-receipt-indent`: the dining total and tip rule, the one-category rule and the vision indent are unchanged. On text
  pages the reading's lines still carry no `indent` (its FR-17, FR-20); the engine joins side lines by position (FR-153) instead.
- `specs/receipt-layout-eval`: images only; unaffected.

## Invariants, privacy, security and data retention
- Nothing leaves the machine; no model or network call is added.
- Money stays exact (`core/money.to_minor`, the engine's `Decimal` tokens); no float decides a role, a sign or a line.
- Every recorded amount is a printed number, or a product of printed numbers proved by the printed subtotal and marked worked out
  (FR-163), or a printed unit price rounded half up beside its printed text (FR-158). A guess only chooses which printed column;
  it never makes up an amount, and is written down (FR-175).
- Per-category shares still add up exactly to the amount paid (`finance/splits.py`); a summary charge is an item like any other.
- A kept correction never moves to a line printing another amount (FR-170); nothing the user did is deleted.
- Card numbers stay masked to their last four (tenders, unchanged); the diagnose output never prints text, amounts or digits.
- Synthetic fixtures only. P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read (CLAUDE.md); the donated-corpus
  eval and the diagnose mode are run by the user, who shares only `summary.json` or counts.

## Errors, recovery, duplicates, restart behavior
- Engine exception: FR-165. Roles undecided: a guess with a note (FR-156). Unplaced and unclassified lines: notes (FR-155, FR-160).
  Review from this feature only when today's checks fail after the best choices (FR-161), a correction is held (FR-170), or an
  invoice split is uncertain (bills FR-129 via FR-169).
- Corrections outlive reading again, guarded by FR-170; Extract again is idempotent (FR-173).
- Duplicates: a file captured twice is one file (as today); invoices keep bills FR-134's exclusion from the duplicate rule.
- A run that fails part-way publishes nothing, as today; Extract again then gives exactly the records of a clean run.

## Nondeterministic outputs and how they are verified
- The engine and the invoice split rule are deterministic, verified by exact values hand-written in the test contract, never
  computed by the code under test; generator cases take expected values from the generator's inputs.
- The model's classification, the receipt split answer and the dining reading come from fixed stubs (`tests/model_server.py`
  `by_schema`); no test asserts a live model's output. The donated-corpus eval is run by the user; only `summary.json` is shared.

## Scenarios (expand into test-contract.md with design-tests before approval)
Fixtures are synthetic text PDFs (`tests/test_pdf.py` `make_pdf`, positioned items), amounts right-aligned, currency USD unless
stated. Arithmetic below is hand-checked.

**RC-GROC** (POS slip, no headings): `SYNTH MART`; `071057174 RUFFLES 4.29 BF`; `211180042 LITLE VEGET 41.90 BF` with
`10 @ 4.19 ea` under it; `07200120 WATER FILTER 12.99 T` with `Regular Price 15.99` under it; `SUBTOTAL 59.18`;
`T = GA TAX 7.75000 on $12.99 1.01`; `B = GA TAX 7.75000 on $46.19 1.73`; `TOTAL 61.92`; `VISA ****4821 61.92`;
`CHANGE DUE 0.00`; `TOTAL SAVINGS 3.00`. Check: 10 × 4.19 = 41.90; 4.29 + 41.90 + 12.99 = 59.18; 1.01 + 1.73 = 2.74;
59.18 + 2.74 = 61.92. Shares as `docs/money.md` "Tax codes and tax lines": 445, 4347, 1400 (sum 6192).

**RC-ONLINE** (online order, headed `Item  Qty  Price  Total`): `Order #4401304`; `USB-C Cable 2m 2 7.99 15.98`;
`Wireless Mouse 1 24.99 24.99`; `Desk Lamp 1 39.99 39.99`; `Subtotal 80.96`; `Shipping 5.99`; `Discounts -8.00`; `Tax 5.10`;
`Order Total 84.05`; `Paid with Visa ending 4821 84.05`. Check: 2 × 7.99 = 15.98; 15.98 + 24.99 + 39.99 = 80.96;
80.96 − 8.00 + 5.99 + 5.10 = 84.05. **RC-ONLINE-WAS**: a `Was` column before Price (9.99, 29.99, 49.99): 2 × 9.99 = 19.98 ≠ 15.98,
so Was is other. **RC-ONLINE-QTY**: RC-ONLINE with no Total column (7.99 + 24.99 + 39.99 = 72.97 ≠ 80.96; products
15.98 + 24.99 + 39.99 = 80.96). **RC-ONLINE-QTY-BAD**: the same with `Subtotal 81.96`, `Order Total 85.05`.

**RC-DINE** (dining order): `Burger 14.50` with `No onions` under it (further right, no amount); `Fries 4.25` with `+ Cheese 1.00`
under it (further right, own amount); `Subtotal 19.75`; `Delivery Fee 2.00`; `Tax 1.63`; `Tip 4.00`; `Total 27.38`. Check:
14.50 + 4.25 + 1.00 = 19.75; 19.75 + 2.00 + 1.63 + 4.00 = 27.38.

**RC-COUPON**: `MILK 3.49`, `COUPON 0.50-` under it, `BREAD 2.50`, `SUBTOTAL 5.49`, `TAX 0.00`, `TOTAL 5.49`. Check:
3.49 − 0.50 + 2.50 = 5.49.

**RC-SMALL**: `COFFEE 4.50`, `MUFFIN 3.25`, `SUBTOTAL 7.75`, `TAX 0.64`, `TOTAL 8.39`. Check: 7.75 + 0.64 = 8.39.
**RC-PAIR**: two pages, RC-GROC then RC-SMALL. **RC-JPY** (JPY): `4901234567890 ONIGIRI 150`, `4901234567891 GREEN TEA 120`,
`SUBTOTAL 270`, `TAX 27`, `TOTAL 297`. Check: 150 + 120 = 270; 270 + 27 = 297.

**INV-TEXT** (invoice): `ACME SUPPLY CO`; `Invoice Number INV-2041`; `Invoice Date 10/01/2026`; `Due Date 10/31/2026`;
`Bill To: Example Household`; headed `Description  Qty  Unit Price  Amount`: `Widget A 4 12.50 50.00`,
`Install labor 2.5 40.00 100.00`; `Subtotal 150.00`; `Shipping 10.00`; `Sales Tax 8.25% 12.38`; `Total 172.38`;
`Amount Paid 172.38`; `Balance Due 0.00`. Check: 4 × 12.50 = 50.00; 2.5 × 40.00 = 100.00; 50.00 + 100.00 = 150.00;
150.00 + 10.00 + 12.38 = 172.38; 172.38 − 172.38 = 0.00; lines 50.00 + 100.00 + 10.00 + 12.38 = 172.38.
**INV-RATE**: INV-TEXT with a third row `Printing 120 0.085 10.20` (120 × 0.085 = 10.20), `Subtotal 160.20`, `Sales Tax 13.22`,
`Total 183.42`, `Amount Paid 183.42`. Check: 150.00 + 10.20 = 160.20; 160.20 + 10.00 + 13.22 = 183.42.

**INV-MULTI**: three pages: INV-TEXT; INV-2042 (`Invoice Date 10/08/2026`, `Due Date 11/07/2026`, `Widget A 2 12.50 25.00`,
`Subtotal 25.00`, `Shipping 5.00`, `Sales Tax 2.06`, `Total 32.06`, `Amount Paid 0.00`, `Balance Due 32.06`); INV-2043
(`Invoice Date 10/15/2026`, `Due Date 11/14/2026`, `Install labor 1 40.00 40.00`, `Subtotal 40.00`, `Sales Tax 3.30`,
`Total 43.30`, `Amount Paid 43.30`, `Balance Due 0.00`). Check: 25.00 + 5.00 + 2.06 = 32.06; 40.00 + 3.30 = 43.30;
totals 172.38 + 32.06 + 43.30 = 247.74. **INV-MIXED**: INV-MULTI with page 3 replaced by bills' MINI-BILL(1).

| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-146 | FR-151, FR-153 – FR-155, FR-158, FR-159 | RC-GROC; stub classifies the three items (codes and `taxed` empty) with every amount wrong, and answers subtotal, tax and total wrong | Extract; open the page | Three items: line totals 429, 4190, 1299; Little Veg quantity 10, unit price 419, citing its count line; product codes as printed; tax codes BF, BF, T; no item for Regular Price, VISA, CHANGE DUE or TOTAL SAVINGS; subtotal 5918, tax 274, total 6192; tax lines T 101 and B 173, each citing its amount (not `$12.99`/`$46.19`); tender card 6192 last four 4821; shares 445, 4347, 1400; no unplaced note; counts automatically; no `table_grid` table in any request after classification |
| SC-147 | FR-152, FR-156 | RC-ONLINE headed; with unknown heading words; with none and the Qty and Price columns swapped | Extract each | The same four items and amounts each time; line total from the Total column; quantity 2 and unit price 799 on USB-C Cable |
| SC-148 | FR-156 | RC-ONLINE-WAS; and a variant whose Was and Total columns both add up to 80.96 (Was printed equal to Total) with no headings | Extract | Was is other, no amount from it; variant: the right-most column used, guess note kind `item_column` |
| SC-149 | FR-154, FR-161, FR-162 | RC-ONLINE | Extract; open the page | Items 1598, 2499, 3999 and Shipping 599 (details: summary charge); order discount 800; tax 510; total 8405; item-sum check 8096 holds without Shipping; total check holds; counts automatically; shares sum to 8405 |
| SC-150 | FR-153, FR-159, FR-161, FR-162 | RC-DINE read as dining; stub cites `No onions` as an item | Extract | Items Burger 1450 (citing both lines), Fries 425, `+ Cheese` 100, Delivery Fee 200; `No onions` no item (note "… is printed under …"); tip 400, total 2738 by today's dining rule; dining check with the delivery fee holds; every item under the receipt's category |
| SC-151 | FR-157 | RC-COUPON; stub answers `COUPON` as an item of 0.50 | Extract | Coupon recorded −50 with a note; lines add up to 549; counts automatically |
| SC-152 | FR-160 | RC-ONLINE; stub lists `Subtotal` as an item and omits Wireless Mouse | Extract | Subtotal left out with a note; Wireless Mouse 2499 recorded with its printed label, no category of its own, `taxed` empty, note, guess `unclassified_row`; no review reason; item-sum check holds |
| SC-153 | FR-161 | RC-ONLINE with `Order Total 85.05`; RC-GROC with `SUBTOTAL 59.28` | Extract each | Review with today's total-check reason naming 84.05 and 85.05 (worded with charges); second: review with today's item-sum reason naming 59.18 and 59.28, and today's total-check reason naming 62.02 and 61.92 (59.28 + 2.74); every item recorded |
| SC-154 | FR-163 | RC-ONLINE-QTY; RC-ONLINE-QTY-BAD | Extract each | First: USB-C Cable line total 1598 (worked out, marked, note), unit price 799, quantity 2; counts automatically. Second: line totals 799, 2499, 3999, no worked-out line, review with today's item-sum reason |
| SC-155 | FR-158 | INV-RATE | Extract; open the page | Printing: quantity 120, `unit_price_minor` 9, details unit price text `0.085` citing its words, line total 1020; no precision issue; product check holds; the page shows unit price 0.085 |
| SC-156 | FR-164 | The corpus's two flat-text PDF receipts (`evals/synthetic.py:332`, `:333`) recorded at v58, and a two-page receipt (page 1 RC-SMALL as a table, page 2 prose with a stubbed item line) | Extract | Flat receipts: the same items and amounts as at v58, the "no item table" note, no new review reason. Two-page: page 1 from cells, page 2's line from the model with the note |
| SC-157 | FR-165 | RC-GROC with the engine made to raise; RC-PAIR the same | Extract | Read like a photographed receipt with the failure note, logged without text; RC-PAIR still two receipts, each read that way |
| SC-158 | FR-166 | SC-150 and SC-146 done | `GET /api/provenance` for Burger, the B tax line and the total | Burger lists both lines; the B tax line cites `1.73`; the total cites `61.92` |
| SC-159 | FR-167 | RC-PAIR; split stub gives page 2's first line | Extract; Confirm split | Two receipts, items (429, 4190, 1299) and (450, 325), totals 6192 and 839, each with `SPLIT_NOTE` until confirmed; every line in one segment |
| SC-160 | FR-168 | INV-TEXT; stub answers amounts wrong and lists tax and shipping as lines | Extract | Bill (general) with lines Widget A 5000 (4 × 1250), Install labor 10000 (2.5 × 4000), Shipping 1000 (`other`), Sales Tax 1238 (`tax_fee`); invoice total 17238, subtotal 15000, tax 1238, paid 17238, balance 0; every check holds; counts 17238 automatically; no `InvoiceBill` re-read; `8.25%` no amount |
| SC-161 | FR-169 | INV-MULTI; INV-MIXED | Extract each; `GET …/segments` | INV-MULTI: 3 invoices (segments 0 – 2), totals 17238, 3206, 4330, each with the split note and no review for it; INV-2042 counts 3206 (balance = total, no partial reason). INV-MIXED: one document with "A part of this file is an invoice, so the file was read as one document." |
| SC-162 | FR-170 | RC-ONLINE recorded at v58 with a stub that missed Wireless Mouse (1 USB-C 15.98, 2 Desk Lamp 39.99), undecided; you corrected line 2's product code to `LAMP-01` and set its category to Home; an image receipt recorded with a price correction on line 2, re-read with a stub adding a line above it | Extract again under the new version | RC-ONLINE: line 2 is Wireless Mouse 2499 with no code, line 3 Desk Lamp 3999 keeping category Home (by description and line total); `product_code:2` held with the review reason naming 24.99 and 39.99; correction still in history. Image receipt: `price:2` held the same way. Unshifted corrections apply as today |
| SC-163 | FR-171 | Existing suites and generators | Run | Pass, except the tests the contract lists |
| SC-164 | FR-172 | RC-GROC recorded at v58 undecided; a confirmed copy in a second library | Start; Extract again | Undecided one re-read by the engine; confirmed one unchanged |
| SC-165 | FR-173 | Any fixture, and INV-MULTI | Extract, then Extract again | Identical values, notes, guesses, evidence and split; zero engine model calls |
| SC-166 | FR-174 | 100+ seeded generated files | Generator test | Every item, summary amount and split exact |
| SC-167 | FR-175 | Synthetic corpus with the five aligned files | `python -m evals.run` | `receipt_tables` counts; the five files exact; INV-MULTI split right; guesses right; allowlist passes; the first 59 ids and answers unchanged |
| SC-168 | FR-177 | RC-GROC and INV-MULTI as files | Run the script with `receipt` | Per-page counts and roles; "3 invoices: pages 1, 2, 3"; no fixture word, amount, date, code or card digit; the temporary folder is gone |
| SC-169 | FR-151, OD-9 | RC-JPY | Extract | Items 150 and 120 (JPY, exponent 0) from the right column; the 13-digit codes are label text and product codes, never amounts; subtotal 270, tax 27, total 297; checks hold |

## Supersedes
- pdf-table-engine FR-42 "lines sum to subtotal; subtotal + tax (+ tip) = total" → FR-161 with summary charges (FR-162) in the
  total check and out of the lines check, and line totals worked out only when proved (FR-163).
- pdf-table-engine-bills D5 / FR-120 "invoices keep today's path" → FR-168 for text-PDF invoices; D16 / FR-130 "a file of several
  invoices is not split" → FR-169 when every part is an invoice.
- pdf-table-engine-paystubs-cleanup non-goal "`anchor_rows` and `anchor_summary` stay for receipts, bills …" → not for text-PDF
  receipts and invoices (FR-158, FR-168).
- docs/money.md "Reading a statement or receipt again" / `apply_corrections` re-applying a receipt item's position correction to
  whatever line is there → FR-170.
- The receipt total check's wording and arithmetic (`extraction.py:2972` – `:2981`) → FR-161, FR-162 (unchanged when no summary
  charge is printed).

## Out of scope / product decisions requiring approval
**Open decisions (recommended defaults; approval takes them, D6)**
- **OD-1 Engine only, no old path.** *Default:* a text-PDF receipt's and invoice's numbers come from the engine; a page without an
  item table, a reading without layout, or an engine fault is read like a photographed receipt; the reader's printed tables never
  decide (FR-158, FR-164, FR-165). *Why:* bills (D6) and pay stubs (phase 3) did the same; `anchor_rows` needs a printed heading most
  receipts lack, so it reads little today, and two paths double the tests. Alternative: keep `anchor_rows` until an eval shows parity.
- **OD-2 Guess, don't review.** *Default:* unplaced lines, unclassified rows, column guesses and worked-out line totals are notes;
  review only when today's checks fail, a correction is held, or an invoice split is uncertain. *Why:* bills D7; today's anchoring
  notes send receipts to review for reasons the user can't act on.
- **OD-3 An invoice's tax, shipping and summary discount stay lines.** *Default:* recorded as lines (`tax_fee`, `other`, `credit`)
  so what an invoice counts and how its lines split by category don't change; the new check compares the goods and service lines
  with the printed subtotal (FR-168). *Why:* invoices count their total today, and bills have no tax sharing to move tax into.
  Alternative: read invoices into the receipt shape (tax as a field, shared by item).
- **OD-4 Summary charges** (domain risk: fees and shipping printed between subtotal and total). Consequence if unhandled: online
  orders and delivery receipts never pass the total check and always wait in review, or a fee is dropped from what counts.
  *Default:* FR-162 (an item of its own, out of the lines check, in the total check). *Why:* the fee is money paid that needs a
  category share; it is printed outside the subtotal.
- **OD-5 Files of several invoices split.** *Default:* FR-169, the bill rule with invoice number and invoice date as keys. *Why:*
  bills D16 deferred it here; the rule exists and invoices print their keys. Alternative: keep reading such a file as one with a note.
- **OD-6 Held corrections on receipts** (domain risk: the engine finds an item the model missed, so later positions shift).
  Consequence: a price, code or member correction lands silently on another item. *Default:* FR-170 for every receipt. *Why:* bills
  D15 did this for every bill for the same reason; a model re-read of an image can shift lines too. Alternative: text-PDF receipts only.
- **OD-7 Reference prices and savings** (domain risk: `Regular Price`, `Was`, `You saved` printed in the amount column).
  Consequence: a reference price counted as an item, or a column of list prices taken as line totals. *Default:* FR-153's word list
  makes a labelled reference line no money; FR-156's arithmetic makes an unlabelled was-price column other.
- **OD-8 Line totals worked out** (domain risk: online orders printing `2 of: Item $7.99` with no line total). Consequence: every
  such order fails the item-sum check. *Default:* FR-163 (worked out only when every product together makes the printed subtotal
  exactly, marked and noted). *Why:* the printed subtotal proves it; otherwise nothing is invented. Alternative: never work out;
  such receipts go to review.
- **OD-9 Whole numbers.** (domain risk: product codes and whole-number currencies such as JPY). Consequence: a UPC read as a price,
  or a ¥150 item read as no amount. *Default:* digits before the label are a code (FR-151); a whole number in an amount column is
  money in a currency with no minor unit, and in any currency when the column holds decimals elsewhere or makes the subtotal
  (phase 3 FR-90).
- **OD-10 Diagnose mode.** *Default:* FR-177. *Why:* answers U1 without showing text, as the `bill` mode did (bills D8).
- **OD-11 Receipt split unchanged.** *Default:* the model-driven split stays (FR-167); no rule split for text-PDF receipts. *Why:*
  receipts print no keys (due date, account) for a rule; a multi-receipt text PDF is rare. Revisit with U1's answer.
- **OD-12 Dining total and tip stay `dining_total.decide`'s.** *Default:* FR-159. *Why:* that rule already reads the printed lines,
  and suggested-tip tables print amounts in the same column a total uses.

**Out of scope:** photographed and scanned receipts (D5); the receipt split rule; the item table's display; tax sharing; non-invoice
bills; duplicate invoices; removing `anchor_rows` / `table_grid` (FR-44); decimal commas; per-merchant templates; working out tax
from a printed rate.
