# Table engine, phase 5: text-PDF receipts and invoices read from their printed columns — implementation plan
Spec: specs/pdf-table-engine-receipts/spec.md (with specs/pdf-table-engine-receipts/test-contract.md)
Spec sha256: 2d34e34c39cee8b7b39274d34865d482c83f0b3df66abf44533cd39c63936eed
Review-Risk: HIGH
Review-Risk-Rationale: It changes which printed number becomes every text-PDF receipt's and invoice's item amounts, subtotal, tax,
total and counted spending (money out, category shares, budgets), adds summary charges and worked-out line totals to what counts,
turns one invoice file into several records, and changes when a kept user correction on any receipt is re-applied after a reading again.

<!-- Approval lives in approvals/pdf-table-engine-receipts.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/pdf-table-engine-receipts/progress.yaml, never in this file. -->

**Scope.** FR-151 – FR-177 and SC-146 – SC-169 of the approved spec and test contract (27 FRs). That is more than plan-feature's
guide of about 10 FRs. The user approved the spec as one feature, so it is planned as one feature in eleven vertical slices
grouped in milestones, each verified on its own:
- **M1, the item engine** (no visible change): SL-01 (reading), SL-02 (roles, money off, worked-out totals, adapter).
- **M2, Record uses it for a receipt**: SL-03 (cells, anchors, matching, checks, fallbacks, version), SL-04 (summary
  charges, worked-out line totals, money off, rates, dining, evidence), SL-05 (several receipts in one file).
- **M3, invoices**: SL-06 (one invoice on the engine), SL-07 (files of several invoices split).
- **M4, corrections**: SL-08 (held receipt item corrections, every receipt).
- **M5, the page, proof and measurement**: SL-09 (page), SL-10 (generator and `receipt` probe), SL-11 (evals and docs).

**Split recommendation (recorded, not acted on).** If the user wants smaller approvals later, the natural cut is
M1 + M2 + M4 (receipts, FR-151 – FR-167, FR-170 – FR-177) and M3 (invoices, FR-168, FR-169). M3 depends on M1 and on SL-03's
Record wiring, and has its own fixtures and tests (`tests/test_invoice_engine.py`), so it could be approved and built
second without rework. The plan keeps one feature because the spec bundle is approved as one (D4: invoices move with receipts).

**Base.** Line numbers are from HEAD `273005f`. Paths are under `src/home_manager/` unless they start with `tests/`, `evals/`,
`scripts/` or `docs/`. On 2026-11-30 the tracked tree is clean (`git status --porcelain --untracked-files=no` prints nothing);
the only untracked files are this feature's `specs/` and `approvals/` entries. **Precondition of SL-01:** before START_HEAD is
recorded, the tracked tree must again be clean and no untracked file may sit under `src/` or `tests/`; another session may commit
in this checkout, so the orchestrator re-checks every citation below against START_HEAD, always, and takes the baseline
failures (Final verification) and the SC-156 baseline (SL-01) on START_HEAD.

## Verified repository integration points

| Area | Where (HEAD `273005f`) | What this plan uses |
|---|---|---|
| Engine primitives | `documents/table_engine.py` (`ALIGN`, `tokenize_page`, `choose_alignments`, `zones_between`, `edge_of`, `in_zone`, `PageView`, `Token`, `value_of`, `CODES`); `documents/pay_tables.py` (`split_tails`, `heading_runs`, `heads_above`, `column_sets`, `MAX_OFFSET`, `text_only`, `line_text`, `readable`, `words_of`) | Imported unchanged by the new item reader, as `documents/charge_tables.py:21–51` does |
| Bill engine (pattern and reuse) | `documents/charge_tables.py`: `read` `:696`, `classify` `:391`, `read_page` `:527`, `Builder` `:424`, `offset_of` `:489`, `KEY_LABELS` `:88`, `ANCHOR_WORDS` `:58`; `finance/bill_tables.py`: `printed_rate` `:85`, `product_roles` `:151`, `decide` `:245`, `adapt_row` `:285`, `adapt` `:313`, `read` `:393`, `for_lines` `:416`, `split_anchors` `:442`, `Guess` `:57`, `UNCLASSIFIED_ROW` `:36`; `finance/paystub_tables.py` `PageMap`, `cell_of`, `spans_of`, `evidence_index`, `multiplies`, `adapt_header` | The item reader copies the bill reader's structure; `printed_rate`, `multiplies`, `PageMap`, `cell_of`, `adapt_header`, `spans_of`, `evidence_index` are imported, not copied. `charge_tables`/`bill_tables` stay unchanged except `bill_split`'s invoice keys (P8) |
| Run | `documents/extraction.py` `run` `:4883`: `Classification` `:4905`; pay engine `:4907–4912`; bill engine for text bills `:4913–4921`; parts: receipts `segments` `:4924–4925`, bills `bill_parts` `:4928–4929`; per-part classification `:4932–4939`; `read` per part `:4942–4945`; the D16 invoice re-read `:4946–4951`; `record` in one transaction `:4969–4987` | Receipts and bills with a text page get the item engine once per file (P6.1); the D16 branch becomes FR-169 (P8.3) |
| Read | `read` `:5020` (`pay=`, `bill=` keywords); `bill_tables.for_lines` `:5034`; `pay_layout_notes` `:1420`; `suppressed` `:5041`; `bill_tables_of` `:1452`; `extract` … `except InvoiceBill` `:5049–5054`; `anchor_bill` branch `:5095–5099`; `anchor_summary`/`anchor_rows` branch `:5100–5112`; the "Several extracted records cite the same native table row" and "native table row(s) were not accounted for" notes `:5119–5139` (`pdf_text` tables only); `describe_purchase` `:5141–5144`; record notes and guesses `:5160–5169`; reading dict `:5170–5175` | A keyword `items=` beside `pay=`/`bill=`; an `anchor_items` branch; invoices switch tables instead of raising (P6, P7) |
| Questions | `extract` `:4407`; `read_form` `:4434` (`InvoiceBill` raised `:4452–4453`; `engine_tables` `:4451`; the receipt row direction `:4502–4515`; the invoice row direction `:4514–4517`; `copied_cells` `:4523`; `amount_field` `None` when copied `:4531`); `paystub_table_context` `:1229` (maps `pay_engine`, `bill_engine` to `pdf_text`, roles for `bill_engine` `:1242`); `paystub_chunks` `:1247`; `table_summary` `:1270` | `item_engine` joins both maps; `read_form` gets an `on_invoice` hook (P7.1) |
| Receipt normalization | `normalize` `:2885`, receipt branch `:2940–2989` (items `:2949–2965`, `count_lines` `:2966`, `tax_codes` `:2967`, `order_details` `:2968`, `receipt_tenders` `:2971`, dining check `:2972–2973`, total check `:2974–2981`, `item_sum_check` `:2982`, `unprinted_amounts` `:2987`); `grocery_item` `:3249`; `COUNT_LINE` `:3269`; `count_lines` `:3272`; `tax_codes` `:2759`; `code_beside_price` `:2696`; `CODE_AFTER_PRICE`/`NOT_CODES` `:2692–2693`; `receipt_checks` `:2589` (return-sign trial `:2650`); `unprinted_amounts` `:2829` (its own `item_sum_check` `:2859`); `amount_supported` `:2261`; `attach_side_lines` `:2230` (its note wording) | Engine items carry details markers; checks add summary charges and drop them from the item sum (P7.4) |
| Invoice normalization | `bill_lines` `:3650`: `invoice` test `:3666`; lines vs invoice total `:3771–3784`; invoice checks `:3820–3851` ("Invoice subtotal plus tax does not equal its full total…" `:3831–3832`); engine unit-price text into details `:3712` | Invoice check arithmetic and the goods-lines check (P7.3) |
| Publish | `publish` `:4725`: `issues.extend(notes)` `:4813`; `record_notes` → `details["notes"]` only for statements and pay stubs `:4840–4843`; guesses stored for pay stubs and bills `:4844–4845`; bill VOID/twin `:4827–4839` | Receipt engine notes and guesses stored in the receipt's kind details (P6.5, G6) |
| Record | `record` `:5177`: `SPLIT_NOTE` for receipts `:5181`; `attach_side_lines` `:5184`; `decide_dining` `:5188`; `engine_notes` `:5194` | Unchanged apart from side-line handling on engine parts (P7.2) |
| Splits | `segments` `:5229`; `receipt_starts` `:5297`; `bill_parts` `:5278`; `user_split` `:5271`; `split` `:5313`; `confirm_split` `:5359`; `set_split` `:5388`; `save_segments` `:5429`; `SPLIT_NOTE` `:2102`, `BILL_SPLIT_NOTE` `:2109`, `BILL_SPLIT_FAILED` `:2110` | Receipt split unchanged (OD-11); invoices reuse the bill split (P8) |
| Split rule | `documents/bill_split.py`: `KEYS` `:20`, `NAMES` `:21`, `LABEL` `:22`, `key_of` `:80`, `bill_parts` `:161`, `has_due` `:199` | Invoice keys and invoice amount-due anchors when the file prints an invoice key (P8.1) |
| Dining | `documents/dining_total.py` `decide` `:99`; `document_checks.dining` `:53` | Called as today; the dining check gains summary charges (P7.4) |
| Checks | `finance/document_checks.py`: `product` `:30`, `unit_line` `:48`, `discount_parts` `:111`, `item_sum_check` `:122`, `ITEM_SUM` `:118`; `finance/document_traces.py` `receipt_checks` `:155` (dining `:174–187`, grocery unit lines `:188–200`), `bill_checks` `:88` | Item sum skips summary-charge items in both callers; a `receipt.charges` term in the dining and total traces (P7.4, P7.6) |
| Ledger | `finance/ledger.py`: `publish_receipt` `:761` (`stored` built only for bills `:820–821`; `_replace_items` call `:823`; `apply_corrections` call `:829`); `merged_details` `:859`; `_replace_items` `:1095`; `refresh_item_sum` `:1322` (reads items without details `:1335`); `item_table` `:294`; record display `:2266–2290`, `printed_rates` only for bills `:2315–2317`, `:2448–2449`; `LINE_CORRECTIONS` `:233`, `HELD_WORDS` `:235`; `line_state` `:3118`; `held_prefix` `:3138`; `remember_line_amount` `:3168` (bill-only `r.document_kind='bill'` `:3173`); `guard_line_corrections` `:3199` (reason tail "Check the bill's lines…" `:3234`); `apply_corrections` `:3260`; `correct_item_fields` `:3418`; `_correct_item_field` `:3460`; `correct_line` `:3475` (bill only `:3490`); `_correct_item` `:3538` | FR-170 guard for every receipt (P9); summary-charge-aware item sum; unit-price text display for receipts (P7.5) |
| Page | `app/static/document_v2.js:701–709` (notes shown for bills, statements, income only); `app/static/receipt.js:264–265` (`display.unit_price_minor`), `:336–344` (`row.table.unit_price`) | Receipt notes shown (SL-09); unit price text comes from the server, no JS money work |
| Diagnose | `scripts/statement_diagnose.py`: argv `:262`, temporary folder `:264`, `paystub` `:273`, `bill` `:277`, `bill_section` `:168` | A `receipt` mode (P11) |
| Evals | `evals/run.py`: `bill_readers` `:339`, `receipt_readers` `:372`, `pipeline` `:412` (`:456–461`), `grade_case` `:399`; `evals/graders.py` `GUESS_KINDS` `:17`, `BILL_GUESS_KINDS` `:20`, `bill_reader` `:322`, `guess_counts` `:425`; `evals/report.py` `BILL_READERS` `:37`, `RECEIPT_COUNTS` `:43`, `aggregate` `:79`, `bill_reader_summary` `:252`, `guess_kinds` `:276`, `guess_summary` `:281`, `allowed_keys` `:367`; `evals/synthetic.py` 59 documents, text-PDF receipts `:332–333`, `BILL_SEED` `:42`, `aligned_bill` `:293`; `evals/bill_layouts.py`; `evals/receipt_layouts.py` (image receipts, receipt-layout-eval: not touched) | `receipt_tables` comparison and five aligned files (P12) |
| Tests reused | `tests/test_pdf.py` `make_pdf` `:19`, `pdf_store` `:104`; `tests/test_paystub_engine_record.py` `no_network` `:49`, `Run` `:92`, `started` `:170`; `tests/bill_engine_fixtures.py` `left` `:29`, `amounts_at` `:33`, `heading` `:38`, `mini_items` `:301`; `tests/test_bill_engine_record.py` (`notes` helper `:121`, `started_scanned` `:1148`); `tests/model_server.py` `by_schema` `:123`; `tests/conftest.py` `assert_ledger_healthy`, `local_model`, `--browser` `:12–18`; `tests/test_receipt_tax_codes.py` `shares_of` | New test modules reuse them |
| Tests edited (contract SC-163) | `tests/test_bill_engine_record.py:1214`, `:1274`, `:1287`; `tests/test_bill_account_holder.py:129` (`invoice_run`); `tests/test_bill_split.py:818` (`answer(…, invoice_at=…)` `:77`); `tests/test_bill_corrections.py:319`; `tests/test_evals.py` 59-case assertions `:431`, `:435`, `:475`, `:514`, `:528`, `:541`, `:556`, `:569`, `:1159`, `:1162` | Edited only in the slice that changes them, each with its FR |
| Version pins (contract SC-163, FR-172 bullet) | `tests/test_bill_engine_record.py:249` (`test_sc110_…`), `tests/test_bill_printed_total.py:367` (`test_sc143_…due_now…`), `tests/test_bill_account_holder.py:311` (`test_sc143_…account_holder…`), `tests/test_vision_indent.py:444` (`test_sc12_step3_and_e_…`), `tests/test_dining_receipts.py:758` (`test_sc05_…`, `LIKE 'typed-extraction-v58%'`) each assert the version is v58; `tests/test_dining_baseline_capture.py:237` does too but is `capture_only` (skipped unless `CAPTURE_DINING_BASELINE=1`) and is not edited | FR-172 forces the bump, so each pin moves to the v59 string (`test_dining_receipts.py:758`'s pattern to `LIKE 'typed-extraction-v59%'`) and nothing else in those tests changes, as the contract's SC-163 list says. SL-03 makes these five edits; `test_dining_baseline_capture.py` is not edited |
| Version | `extraction.py:65` `EXTRACTION_VERSION = "typed-extraction-v58-tenders-every-receipt"` | → `typed-extraction-v59-receipt-engine` (SL-03) |
| Docs | `docs/documents.md` "Several receipts in one file" `:437`, "Receipt kinds" `:567`, "Tax codes on receipts" `:688`, "Bill lines from the printed columns" `:1080`, "Several bills in one file" `:1260`; `docs/money.md` "Bills and their lines" `:87`, "Reading a statement or receipt again" `:643`, "Item categories and splits" `:782`; `docs/evals.md` "The two table readers" `:173`, "Receipt items on their printed row" `:410`; `docs/open-work.md` "PDF table engine" `:212` (FR-42 `:236`, invoices `:265`) | SL-11 |

## Architecture, contracts, data flow and decisions

### P1 Modules
- **`documents/item_tables.py` (new): item tables from a saved reading** (FR-151 – FR-155). Pure like `charge_tables`: no
  store, model, network, clock or randomness. Imports `table_engine` and `pay_tables` helpers, `charge_tables.PHONE` and
  `charge_tables.clean_label`-style helpers where they apply unchanged, and nothing from `finance/`. Holds the fixed word lists
  (`ANCHOR_WORDS`, `REFERENCE_WORDS`, `MONEY_OFF_WORDS`, `UNIT_WORDS`) and the count/weight/volume line forms. `COUNT_LINE`
  (`extraction.py:3269`) and `NOT_CODES` (`:2693`) move here unchanged and `extraction` imports them back under the same
  names: `extraction` imports `finance.receipt_tables` at module top (as `bill_tables`, `:42`), which imports `item_tables`, so
  `item_tables` must never import `extraction` (no import cycle).
- **`finance/receipt_tables.py` (new): what the columns mean** (FR-156, FR-157, FR-163's proof). Roles, money off, the
  worked-out decision, guesses, the adapter, `for_lines`, `split_anchors`. Imports `item_tables`, `bill_tables.printed_rate`,
  `paystub_tables` (`PageMap`, `cell_of`, `spans_of`, `evidence_index`, `multiplies`, `adapt_header`), `document_checks`,
  `core/money`. Its `read(evidence)` is the "receipt/invoice engine's entry point" the contract's fault double patches.
- Changed: `documents/extraction.py`, `documents/bill_split.py` (invoice keys only), `finance/ledger.py`,
  `finance/document_checks.py`, `finance/document_traces.py`, `app/static/document_v2.js`, `scripts/statement_diagnose.py`,
  `evals/*`, docs. **Not changed:** `table_engine.py`, `pay_tables.py`, `paystub_tables.py`, `charge_tables.py`,
  `bill_tables.py`, `native_values.py` (still used by investment documents and statement pages, FR-44), `pdf_layout.py`,
  `dining_total.py`.

### P2 Contracts
```
ItemColumn(id, align, edge, extent, zone, labels: [heading words], label_words: [[word ids]], kind: "amount"|"integer")
Joined(kind: "wrap"|"side"|"count"|"weight"|"volume"|"reference", line_id, word_ids, text,
       count|weight: Decimal|None, unit: str|None, price: Token|None)       # count/weight lines: the printed numbers
ItemRow(page, table_id, row, line_ids, word_ids, label, code: str|None, code_word_ids, mark: str|None, mark_word_ids,
        amounts: {column_id: Token}, joined: [Joined], stray: [Token], indent: float)
ItemAnchor(page, line_id, word_ids, kind, token: Token, order: int, label: str, code: str|None)
    # kind: subtotal|tax|tip|gratuity|order_discount|summary_charge|total|tender|balance_due|information
ItemTable(id "page-<p>-items-<n>", pages, label_column, columns, rows, headings)
Unplaced(page, line_id, text)
ItemReading(tables, other_tables, anchors, unplaced, after_total: [line ids], pages_without_tables: [int], line_pages)

Roles(table_id, roles: {column_id: "line_total"|"quantity"|"unit_price"|"other"},
      decided_by: "product"|"sum"|"heading"|"single"|"guess"|"worked_out")
Guess(kind: "item_column"|"unclassified_row"|"line_total_worked_out", page, table_id|None, text)
ItemTables(reading, roles, adapted, guesses, notes, engine_pages: set, line_pages, lines_of, worked: {row id: Worked})
Worked(quantity_text, unit_price_text, product: Decimal)   # FR-163, proved by the printed subtotal
```
Serialization for determinism: `json.dumps(dataclasses.asdict(x), sort_keys=True)`. Money stays `Decimal` tokens until
`core/money.to_minor`; positions are floats, money never is.

### P3 The item reader (FR-151 – FR-155), `item_tables.read(result) -> ItemReading`
Only `embedded_text` pages with a saved layout are read. Per page: `PageView`, `tokenize_page`, `split_tails`; phone and masked
card numbers (`charge_tables.PHONE`, plus `\*{2,}\d{4}`) become text tokens so `VISA ****4821` is text, not an amount.

**Token rules (FR-151, OD-9).**
- **Mark.** A token of 1–3 capital letters directly after an amount on the same line, as its own run within `ALIGN` + one
  character width of the amount's right edge, or joined to it (`12.99T` → amount `12.99` + mark `T`, split by
  `^(?P<amount>[-(]?\$?[\d,]*\.\d+\)?-?)(?P<mark>[A-Z]{1,3})$`), is the row's mark. Never a mark: `CR`, `DR` (money off,
  FR-157), the unit words (`UNIT_WORDS`: `LB LBS KG G OZ EA GAL L ML PC PCS QTY`, the same set as `NOT_CODES` plus
  `GAL`), an ISO currency code (`table_engine.CODES`).
- **Code.** The line's first word when it is a run of digits with no decimal point and the label text follows it on the same
  line is label text. It becomes the row's `code` when it has **at least four digits** (UPC, EAN, SKU, PLU); a 1–3 digit
  leading number (`1 Burger 14.50`, a dining quantity) stays label text with no code (decision D-P1).
- **Percent and units.** A token ending in `%` is never money. A number followed in its own run by a unit word (`2.31 lb`,
  `10.312 GAL`) is a weight or volume, label text (as `charge_tables.merge_usage`).
- **Amounts inside the label.** An amount token outside every amount column of the page (`$12.99` in the coded tax line) is
  label text when it is not the line's last amount; the line's last amount is its value (P3 anchors, below).

**Line classes**, in this order (first match wins; every label-and-amount line ends in exactly one, FR-155):
1. **Count or weight line under a row** (FR-153). The whole text matches `COUNT_LINE`, `3 x 0.99 EA`, or the weight
   form `(?P<weight>\d+(?:\.\d+)?)\s*(?P<unit>lb|lbs|kg|g|oz)\s*@\s*\$?(?P<price>\d[\d,]*\.\d+)\s*/\s*(?P=unit)`
   (case-insensitive), and it is directly under an item row (the next line in reading order on the page). Joined to that row
   when count × price (or weight × price per weight), rounded half up (`document_checks.product`), makes the row's amount within
   one minor unit; else an **unplaced** line (GROC-COUNT-BAD). Kept as `Joined(kind="count"|"weight")`. A fuel volume line
   (`10.312 GAL @ 3.459/GAL`: the weight form with `gal|gallons?|l|ltr|litres?|liters?`) under a row joins it as
   `Joined(kind="volume")` with no check and no copied value: a fuel receipt's `volume`, `volume_unit`, `price_per_unit` and
   `fuel_grade` stay the summary's printed-text fields under today's rule (`extraction.py:3334–3344`), and the fuel item's line
   total comes from its row's cell (decision D-P8).
2. **Reference line** (FR-153, OD-7). The label's first words are in `REFERENCE_WORDS` (`regular price`, `reg price`, `reg`,
   `was`, `list price`, `orig`, `original price`, `compare at`) and the line is directly under an item row: `Joined(kind=
   "reference")`, its amount no money. Counted with the joined lines (G14: SC-168 counts 2 joined lines on RC-GROC).
3. **Anchor** (FR-154). The label is the text before the line's last amount token, cleaned: lower case; percent tokens,
   amounts, masked numbers, `$`, `:`, dot leaders and a `#` with its number removed; whitespace collapsed. Kinds and words
   (one constant `ANCHOR_WORDS`, documented in `docs/documents.md`):
   - **information** (prefix match): `total savings`, `you saved`, `your savings`, `savings`, `item count`, `total items`,
     `items sold`, `number of items`.
   - **balance_due** (full): `balance due`, `remaining balance`, `balance remaining`.
   - **tender** (prefix match, or the line holds a masked card number): `visa`, `mastercard`, `master card`, `amex`,
     `american express`, `discover`, `debit`, `credit`, `credit card`, `cash`, `change`, `change due`, `gift card`, `ebt`,
     `snap`, `paid with`, `amount paid`, `paid`, `payment`, `payments`, `deposit`, `deposits`, `tendered`.
   - **tip** (full): `tip`, `tips`, `tip amount`.
   - **gratuity** (full): `gratuity`, `service charge`, `auto gratuity`, `included gratuity`.
   - **subtotal** (full): `subtotal`, `sub total`, `sub-total`, `merchandise subtotal`, `items subtotal`, `item subtotal`,
     `order subtotal`.
   - **tax** (full, or the coded form `^[a-z0-9]{1,3}\s*=\s*.*\btax\b`, whose code is the text before `=`, upper case):
     `tax`, `taxes`, `sales tax`, `total tax`, `tax total`, `estimated tax`, `vat`, `gst`, `hst`, `pst`.
   - **order_discount** (full; only when printed after the first subtotal anchor and before the first total anchor in
     reading order): `discount`, `discounts`, `promotion`, `promotions`, `coupon`, `coupons`, `promo`, `order discount`.
   - **summary_charge** (full; only between the first subtotal and the first total, OD-4): `shipping`, `shipping & handling`,
     `shipping and handling`, `delivery`, `delivery fee`, `service fee`, `handling`, `surcharge`, `fee`, `fees`, `bag fee`,
     `bottle deposit`, `crv`, `estimated shipping`.
   - **total** (full): `total`, `grand total`, `order total`, `total due`, `amount due`, `invoice total`, `total amount`.
   The value is the line's last amount token, so `T = GA TAX 7.75000 on $12.99 1.01` is a tax anchor of 1.01 coded `T` and
   cites the `1.01` word. Position-dependent kinds are settled after the page pass: an order_discount or summary_charge word
   printed above the first subtotal (or with no subtotal, above the first total) is not an anchor and the line is read as a row
   candidate (a bag fee among the items stays an item row, as `KIND_ROWS` asks today; a `COUPON 0.50-` under an item is money
   off, FR-157). With no subtotal printed, "between" means before the first total and after the last item row.
4. **After the total** (A3). Any other line with an amount printed after the document's first total anchor in reading order is
   listed in `after_total` (an other table with no item column, FR-155): no row, no note (decision D-P2). A second `Total`
   line after a tip stays a total anchor (FR-154); which total counts on a dining receipt is `dining_total.decide`'s.
5. **Row candidate** (FR-151): the first run starts with text (after an optional code) and the line holds an amount token
   after the label.
6. Everything else is text: headings, header lines, prose, wrapped label lines, side lines.

**Columns and tables (FR-152).** As `charge_tables.read_page`: amount tokens of the candidates group by `choose_alignments`
with `ALIGN` and the support rule (two rows, or one under a heading label); whole-number columns are `kind="integer"`.
Headings (one or two text-only lines directly above the first row, or one run over several zones, `heading_runs` /
`heads_above`) label the columns; their wording is never required. A table is a run of rows sharing its column set; a next
page whose rows fit the same columns at an offset (`MAX_OFFSET`) continues it.

**Lines under a row (FR-153).** A text-only line directly under a row (the next line on the page, above the next row) joins
that row as `Joined(kind="wrap")` when its left edge is within `ALIGN` of the label column and as `kind="side"` when further
right; it is never an item (`No onions`). A line further right under a row **with its own amount in an amount column** is its
own row (`+ Cheese 1.00`, dining-receipt-indent D17). A row's `line_ids` lists its own line, then every joined line in order.

**Unplaced (FR-155).** On a page holding an item table, a row candidate or count line not taken by a table, or a line whose
amount sits outside every column of the page and is not an anchor (`Bottle return slip … 0.10` at r 590), is `Unplaced(page,
line_id, text)`. A page with a layout and no item table goes to `pages_without_tables`; its lines are not listed as unplaced
(G7). Pages with no layout are not read and get no note (SC-156 step 3).

**Accounting (FR-155).** `rows + anchors + other-table rows + after_total + joined (count, weight, volume, reference) + unplaced` equals
the page's label-and-amount lines. SL-01 asserts it on every engine fixture with a helper that recounts from the saved words.

### P4 Roles, money off and worked-out totals: `finance/receipt_tables.py`
**Targets (FR-156 b).** From the reading's anchors of the part (`for_lines`): the printed subtotal; the printed subtotal plus
an order discount the subtotal already took off (`document_checks.discount_parts` on the printed values, with the part's
summary-charge anchors as `charges`, P7.8); else, when the
total is printed, the worked-out subtotal `total − tax − tip − gratuity − summary charges + order discount` (tax: one plain
tax anchor, else the sum of coded tax anchors). For an invoice part the same with balance-due ignored: invoice subtotal, else
invoice total − tax − summary charges + order discount.

**Roles per item table, in order (FR-156).**
- **(a) product.** Columns q, p, t where `multiplies(q, p, t)` holds on every row printing all three, and at least one row
  does. **G1 (which of the pair is the quantity):** the column whose values are all whole numbers, else the column printing
  fewer decimal places on the rows printing both; on a tie, a heading that reads `qty`, `quantity`, `count`, `#`, `units`
  decides; else the left one. q is `quantity`, p `unit_price`, t `line_total`.
- **(b) sum.** An amount column whose signed values (FR-157) add up exactly to a target. Integer columns count here only
  under OD-9 (P4 "Whole numbers").
- **(c) heading.** Headings break a tie between (b) columns, and are the only guide when (a) and (b) decide nothing:
  `LINE_TOTAL_HEADS` (`total`, `amount`, `ext`, `extended`, `line total`, `sum`, `price` when it is the only money heading)
  and `OTHER_HEADS` (`was`, `reg`, `regular`, `list`, `orig`, `savings`, `you save`, `points`, `msrp`).
- **(d) single.** One amount column is the line total.
- Two (b) columns and no heading deciding: the right-most is the line total, with a `Guess("item_column", …)` and the note
  `Page N: two printed columns add up to the subtotal; the right-most was taken as the line total.` (ONLINE-WAS-EQ).
- Every other column is `other` (never money). A table with no line-total column is another table (FR-155).

**Worked-out line totals (FR-163, OD-8).** Only when (a) found no triple, no column satisfies (b), the table has a pair of
columns q, p (G1's order) printing on every row, and `Σ round_half_up(q × p)` over **every** row equals a target exactly. Then
roles are q `quantity`, p `unit_price`, `decided_by="worked_out"`, and each row gets `Worked(q, p, product)`. **G2:** every row
of the table is marked worked out, gets one note and one `line_total_worked_out` guess, as FR-163's text says ("each row's line
total is that product"), including rows whose product equals the printed price. Otherwise nothing is worked out and the
column decided by (c)/(d) is the line total (ONLINE-QTY-BAD: Price r 520 by (d); the `Qty` integer column under a quantity
heading is `quantity`, copied as printed text, never money).

**Whole numbers (OD-9).** An integer column is an amount column for (b) and (d) when the currency's exponent is 0, or the
column prints a decimal on another row, or its values make a target. The currency is not known in the pure reader, so
`receipt_tables.read(evidence, currency=None)` decides it per part in Record (`for_lines(…, currency)`), and the engine-level
tests pass the currency the fixture prints (RC-JPY: JPY).

**Money off (FR-157).** A row is money off when its line-total token is printed with a leading or trailing minus, in
parentheses or with `CR`, or when its label (with the code removed) starts with a `MONEY_OFF_WORDS` word (`coupon`,
`discount`, `savings`, `you saved`, `instant savings`, `promo`, `markdown`) and the amount is unsigned. Its signed amount is
negative. A returned item keeps today's rule in `normalize` (`row.returned`, `says_return`), never this one.

**Adapter.** As `bill_tables.adapt`: each table → `SimpleNamespace(id, page, pages, source="item_engine", header_rows, rows,
roles, spans)`; each row → `(id "<table>-row-<r>", line_id, line_ids, cells, label, code, mark, money_off, worked, joined,
page)`; cell 0 is the label (code and mark words excluded), then one cell per column; `roles` maps cell index → role. Only
rows on pages Record reads as native text are kept.

**`for_lines(items, line_ids, currency)`** keeps one part's rows, anchors, other tables, unplaced lines, guesses and pages
without tables, as `bill_tables.for_lines`, and decides roles and worked-out totals for the part (targets are per part, so a
file of two receipts judges each on its own anchors; a table cut by a split gives each part its own rows, FR-167).

### P5 Matching, copying and summary amounts in Record: `extraction.anchor_items(header, rows, part, evidence, lines, kind)`
Mirrors `anchor_bill` (`:1497`). Returns `(header, rows, cell_references, summary_references, item_lines, notes, guesses,
summary_items)`.
- **Copy (FR-158).** For each engine row the model line cites (any of its `line_ids`): `line_total` from the line-total cell
  (signed by FR-157), else the `Worked` product; `quantity` and `unit_price` from their cells, else from a joined count line;
  `weight`, `weight_unit`, `price_per_weight` from a joined weight line (grocery form); `discount` stays the model's field only
  where the model put the money off as the item's discount and the money-off row is the next row (SC-151 step 2), its amount
  from that row's cell; `evidence` every line of the row (row line, joined lines) — FR-166. `product_code`: the row's code
  when printed, else the model's under today's rule. `tax_code`: the row's mark when printed, else today's `tax_codes` /
  `code_beside_price`. A blank cell stays blank. Description, `taxed`, `returned`, category, fuel grade: the model's.
- **Matching (FR-160).** A model line takes the first engine row among its citations. A second model line on the same row:
  when it cites only a joined line of that row, note `"<desc>" is printed under "<row label>", so it was kept with that item,
  not as an item.` (G4, the `attach_side_lines` wording as a record note); otherwise `Two items were read from the printed
  line "<label>"; the first was kept.` A model line citing an anchor: left out with `"<desc>" is a printed total, not an item;
  it was left out.` (every anchor kind; invoices keep tax, summary-charge and discount anchor lines, P7.3). A model line citing
  no engine row: kept only when `amount_supported`, with `"<desc>" isn't in the printed item columns, so its amount is the
  reading's.`; else left out with `The item "<desc>" isn't printed with its amount in the line it cites, so it was left out.`
  An engine row no model line took is added in printed order: description its label, `category` None, `taxed` None, the
  note `Page N: the printed item line "<label>" wasn't classified, so it was recorded with its printed name.` and a
  `Guess("unclassified_row")`. After `describe_purchase` (which runs on the final rows) the category of such a row is set to
  None, so it counts under the receipt's category (FR-160).
- **Money off on a model item (FR-157).** A row the model called an item but the print marks money off is recorded negative
  with `"<desc>" is printed as money off, so it was recorded as money off.`
- **Summary amounts (FR-159).** One value per kind from its anchors in the part: subtotal, tax (plain tax anchor, else the sum
  of coded tax anchors), tip, gratuity (into the dining form's `gratuity` detail), order discount (into `order_discount`),
  total; for an invoice `invoice_subtotal`, `invoice_tax`, `invoice_total`, `payments_received` (the tender anchors whose label
  starts with `amount paid`, `paid`, `payment(s)`, `deposit(s)`: G10; their sum when several distinct ones print),
  `balance_due`. A kind printing different values uses the first on the part's first page in reading order with the note
  `The <subtotal|tax|total|…> is printed as A and B; A, the first on page N, was used.` Each value cites its amount word and
  its cell reference (Find lights `61.92`, not the tender). **Dining receipts (OD-12):** tip and total are not set from
  anchors; `dining_total.decide` decides them in `record` as today.
- **Tax lines.** The model's `tax_lines` are matched to coded tax anchors by cited line; each matched line's `amount` is the
  anchor's printed text, citing its amount word; a coded tax anchor no tax line cites is added (code from the anchor, rate and
  taxable amount None). Code, rate and taxable amount keep today's rule (`tax_codes`, kept when printed in the citation).
- **Tenders.** Each model tender citing a tender anchor takes its amount (and cites it); type and last four are the model's,
  kept only when printed (today's `receipt_tenders`).
- **Summary charges (FR-162).** Each summary-charge anchor of a receipt becomes a summary item: description the printed label
  (`Shipping`, `Delivery Fee`), `line_total` the anchor's amount, evidence its line, category the model's answer when a model
  line cites the anchor (that line is then consumed, not "a printed total"), else None (counts under the receipt's), details
  `{"summary_charge": {"label": …, "locator": …}}`. Placed after the goods rows in printed order. Not for invoices (P7.3).

### P6 Run, read and storage for receipts
- **P6.1 Run.** For `document_type == "receipt"` or `"bill"` with at least one `embedded_text` page with layout, `run` calls
  `items = receipt_tables.read(evidence)` once, inside `try`; on any exception `log_failure(log, "item table read", exc,
  run=run_id)` (no document text) and `items = ITEMS_FAILED`. Receipts are split as today (`segments`, OD-11); `read(…,
  items=items)` per part. A non-invoice bill never uses `items` (FR-171).
- **P6.2 Read, receipt part.** `item_part = receipt_tables.for_lines(items, ids, currency_hint)` when the part has a text page
  (the currency hint: the classification's or a `Currency` line's ISO code if printed, else the home currency; the final
  record's currency still comes from `currency_for`). `from_columns = bool(item_part.engine_pages)`. Then:
  - `tables = items_tables_of(tables, item_part, ids)` (= `pay_tables_of(tables, None, item_part, ids)`): every `pdf_text`
    table is dropped on every page (OD-1, C-no-grid); vision tables of scanned pages keep the part's rows.
  - `layout_notes = pay_layout_notes(evidence, item_part, lines, None)`: `unresolved_columns` is waived only on pages holding an
    item table; other pages keep today's `pdf_layout_review` messages (so SC-156's flat receipts keep their baseline issues).
  - `extract` with `suppressed=True`; `read_form`'s `copied_cells` recognises `item_engine` tables (`engine_tables` holds
    `bill_engine` and `item_engine` ids), so the row question says the application copies amounts from the cited cells and
    passes `amount_field=None`; `paystub_table_context` maps `item_engine` to `pdf_text` and sends its `roles`.
  - The `anchor_items` branch replaces the `anchor_summary`/`anchor_rows` branch for engine parts; the
    "Several extracted records cite…" and "native table row(s)…" checks only look at `pdf_text` tables, which are gone.
  - Parts whose text pages hold no item table, and readings without layout, take the photographed path: the model's values,
    today's citation checks, no `pdf_text` table (OD-1), plus `NO_ITEM_TABLE = "Page {page}: no item table was found in the
    printed columns, so its amounts are the reading's; check them."` per text page without a table (a record note). Pages
    without layout get no note.
  - `items is ITEMS_FAILED`: the whole receipt (every part) is read like a photographed one with `ITEMS_FAILED_NOTE = "The
    item lines couldn't be read from the printed columns, so the reading's amounts were used; check them."` and no `pdf_text`
    table.
- **P6.3 Engine notes are record notes (OD-2).** `item_part.notes` (column guesses, worked-out lines), the unplaced notes
  (`Page N: a printed line wasn't placed in any column, so it wasn't recorded: "<text>"`), `NO_ITEM_TABLE`,
  `ITEMS_FAILED_NOTE`, and `anchor_items`' notes go to `reading["record_notes"]`, never `notes` (review reasons).
- **P6.4 Guesses** (`item_column`, `unclassified_row`, `line_total_worked_out`) go to `reading["guesses"]` as dicts.
- **P6.5 Storage (G6).** `publish` stores, for a receipt read with a kind **whose part has a text page read by this feature**
  (an item-engine page, a `NO_ITEM_TABLE` page or `ITEMS_FAILED`; the reading carries `item_engine: True`),
  `record["details"]["notes"] = record_notes` and `record["details"]["guesses"] = guesses`. A photographed or scanned receipt
  stores no notes field, as today (FR-171; decision D-P7) (beside today's statement, pay stub and bill branches). They land in
  `receipts.details_json[<receipt_kind>]`, which `Ledger.record` returns as `record["details"]`. An invoice is a bill: its
  notes and guesses go to `details_json["general"]` as bills' do. C-note reads `record["details"]["notes"]`, C-guesses
  `record["details"]["guesses"]`.

### P7 Normalization, checks, display
- **P7.1 Invoices switch tables, no re-read (FR-168).** `read_form` gains `on_invoice=None`: when `kind == "bill"`,
  `suppressed` and `invoice_header(header)`, instead of `raise InvoiceBill()` it calls `tables = on_invoice()` and goes on to
  the rows with those tables (the summary is asked once, C-model-calls). `read` passes `on_invoice` returning the part's item
  tables (`items_tables_of`), or `without_printed_tables(tables)` when the part has no item table or `items is ITEMS_FAILED`,
  and flags the reading as an invoice read by the item engine so the bill engine's notes (`BILL_FAILED_NOTE`, `NO_BILL_TABLE`,
  unplaced charge lines, its guesses) are dropped as the `InvoiceBill` branch does today and the item engine's are kept. As
  that branch does (`:5050`), the part's `bill_part` and `from_columns` are reset, so the `anchor_bill` branch (`:5095`) is
  skipped and the part goes to `anchor_items`. The layout notes are recomputed for the item engine's part as P6.2 does
  (`pay_layout_notes(evidence, item_part, lines, None)`): the bill engine's waiver is dropped and `pdf_layout_review` messages
  come back on every page with no item table, as today's `InvoiceBill` branch re-adds them (`:5053`).
  `InvoiceBill` and its `except` stay only for a bill part with no text page (unreachable there: `suppressed` is False).
- **P7.2 Side lines.** `attach_side_lines` (vision indent) still runs; on engine pages lines carry no indent so it changes
  nothing; side lines are joined by the engine (FR-153, dining-receipt-indent FR-17/FR-20 unchanged).
- **P7.3 Invoice lines and checks (FR-168, OD-3, G9).** `anchor_items` for an invoice: goods/service rows as P5; then each
  summary-charge anchor as a line `line_kind="other"`, each order-discount anchor as `line_kind="credit"` (negative), each tax
  anchor as `line_kind="tax_fee"`, amounts from the anchors, description the printed label, in printed order (a model line
  citing one of them takes it, keeping its category). `normalize` gets `engine_lines` flags so `bill_lines` knows which lines
  are goods. `bill_lines`' invoice block: the check becomes `subtotal − discount + summary charges + tax = total` (discount and
  charges from the anchor lines), message `Invoice subtotal less discounts plus charges and tax (X) does not equal its total
  (Y).`; a new check `goods lines = invoice subtotal` when the subtotal is printed, message `Invoice goods and service lines
  add up to X, but its subtotal is Y.` (G9: wording chosen here; SC-160 d asserts amounts only). Lines = invoice total,
  total − payments = balance, partial and paid-status reasons stay today's. Bills FR-119's guard keeps working on invoice lines
  (bills D15; `publish_receipt`'s `stored` already covers bills).
- **P7.4 Receipt checks (FR-161, FR-162).** In `normalize`'s receipt branch, `charges = Σ line_total of items whose details
  hold summary_charge`. Total check: `subtotal − off + charges + tax + tip = total`; wording with charges `Subtotal, charges,
  tax and tip less discounts (X) do not equal the total (Y).` (the spec's wording; `less discounts` only when `off`), and
  today's exact wording when charges are 0. Dining: `document_checks.dining(subtotal + charges, …)` and wording
  `Subtotal, charges, tax, tip and gratuity …` when charges ≠ 0. `document_checks.item_sum_check` skips items whose
  `details` mark `summary_charge` (the helper takes `item.get("details")`), and `ledger.refresh_item_sum` selects
  `details_json` so the stored warning is worked out the same way. `receipt_checks` (return-sign trial) and
  `unprinted_amounts` use the same goods-only item list, and every amounts dict these checks read carries `charges` (P7.8).
  `count_lines` skips items whose quantity the engine set.
- **P7.5 Unit prices with more decimals (FR-158, D21/D25 of bills).** A copied unit price goes through `bill_tables.printed_rate`:
  `unit_price_minor` rounded half up; when not whole minor units the item's details get `{"unit_price": {"text": "0.085",
  "locator": …}}` and no precision issue is raised. The product check (`document_checks.unit_line` in `normalize` and in
  `document_traces.receipt_checks`) uses the printed text. `Ledger.record` puts the printed text into
  `display.unit_price_minor` for receipts too (drop `if bill` at `:2315`), and `item_table` shows it as the row's unit price.
- **P7.6 Worked-out line totals (FR-163).** Each worked row's item: `line_total` the product, details
  `{"line_total_worked_out": {"quantity": q, "unit_price": p, "locator": …}}`, record note `Line N: no line total is printed;
  worked out as 2 × 7.99 = 15.98, which with the other lines makes the subtotal 80.96.` (N the item's printed position, amounts
  as decimal text without currency), and one guess per row. A `receipt.worked_line` trace in `document_traces` shows q × p.
- **P7.8 Shares and discounts with summary charges (FR-162 "an item like any other", invariant "shares add up to the amount
  paid"; decision D-P6).** A summary charge is printed outside the subtotal, so everything that compares the subtotal with the
  items or the total adds `charges` (Σ line totals of non-rejected items whose `details_json` marks `summary_charge`; 0 when
  none, which leaves every receipt without one exactly as today):
  - `splits.discount_off(subtotal, discount, tax, tip, total, charges=0)`: the subtotal already has the discount taken off
    when `subtotal + charges + tax + tip == total`. `document_checks.discount_parts(amounts)` passes `amounts.get("charges")`.
  - `Ledger.split_inputs` selects each item's `details_json` and puts `charges` on the receipt dict it returns.
    `Ledger.net_subtotal(receipt, charges=0)` takes the charges as an **explicit argument** (never read from `receipt`, which
    is a `receipts` row at `:2339` and a dict elsewhere) and returns `subtotal + charges − discount_off(…, charges)`; every
    caller passes them: the split path passes `split_inputs`' `charges`, so `splits.allocate`'s first spread
    (`subtotal − Σ items`) is only the real order discount and never takes a charge's amount off the other items. The order
    discount and tax then reach the charge item by amount like any item (`tax_basis`, today's rule). `allocate` is unchanged.
  - The `totals_mismatch` display check (`ledger.py:2338–2339`) passes `found[0]["charges"]` (`split_inputs` already runs for
    every non-bill receipt at `:2292`; 0 for a bill, whose invoice charges are lines, P7.3). Without it RC-ONLINE (subtotal
    80.96, discount 8.00, Shipping 5.99, tax 5.10, total 84.05) would show "Doesn't add up" while its checks hold.
  - The other amounts dicts carry `charges` too (Σ line totals of the items marked `summary_charge`): `normalize` passes
    `{**record, "charges": charges}` to `discount_parts`, `item_sum_check` and the dining/total check (P7.4), never storing
    the key on the record; `receipt_checks` (`extraction.py:2589`, the return-sign trial) works charges out from its items'
    details and adds them to its total check (`subtotal − off + charges + tax + tip = total`); `refresh_item_sum`
    (`ledger.py:1335`) selects `details_json` and puts `charges` in its `amounts`.
  - Plan-level unit assertions (hand-worked, in `tests/test_receipt_engine_record.py -k shares_charge`): items 10.00 and a
    summary charge 5.00, subtotal 10.00, no tax, total 15.00 → shares exactly `[1000, 500]`; the same with `Discounts 3.00`,
    total 12.00 → `[800, 400]`; with `Discounts 3.00` already inside a printed subtotal 7.00 (item 10.00) and total 12.00 → also
    `[800, 400]` (`discount_off` 0). Each of the three also asserts no review reason and no item-sum warning on the record,
    `Ledger.record(...)["totals_mismatch"] is False`, and the same after an edit that triggers `refresh_item_sum`; RC-ONLINE's
    record asserts `totals_mismatch is False`. These add assertions; no contract value changes.
- **P7.7 Evidence (FR-166).** Item locators list every line of the row; cell references (`native_values.reference`) for line
  total, quantity and unit price; `summary_cell_evidence` for summary anchors; tax line locators cite the amount word.

### P8 Files of several invoices (FR-169, OD-5)
- **P8.1 Split rule.** `bill_split.bill_parts(lines, anchors=None, invoice=False)`. With `invoice=True` two more key kinds
  join `KEYS` after `account`: `invoice_number` (labels `invoice number`, `invoice no.`, `invoice no`, `invoice #`; value the
  first token, compared case-insensitively, named `invoice number`) and `invoice_date` (`invoice date`, read like a statement
  date, named `invoice date`). The labels live in `bill_split.INVOICE_KEY_LABELS`, not in `charge_tables.KEY_LABELS`, so a
  non-invoice bill's split never sees them (FR-171).
- **P8.2 When invoice keys apply.** `run` passes `invoice=True` when some line of the file is an invoice-number key line
  (`bill_split.key_of(line, invoice=True).kind == "invoice_number"`) — decided from the text before any part is read, so each
  part's summary is asked once (decision D-P3). Only when `invoice=True`, the amount-due test (`has_due`) also takes the
  item engine's `total` and `balance_due` anchors as an amount due (`receipt_tables.split_anchors(items)`), so a page
  printing `Total` or `Balance Due` is its own invoice and INV-JOIN's page 2 (no total, no balance due) joins page 1 with
  FR-129's reason naming `Page 2`. With `invoice=False`, `bill_parts` is called exactly as today (no invoice keys, no item
  anchors).
  A rule that raises gives `BILL_SPLIT_FAILED` (FR-129 d) as today.
- **P8.3 Keeping the split.** In `run`'s branch at `:4946`: when `len(readings) > 1` and **every** reading is an invoice,
  the split stands: each part is recorded as its own bill (segment 0, 1, …) with `BILL_SPLIT_NOTE` as a record note and no
  review for a certain split (FR-129's reasons only for an uncertain one). When some but not all are invoices: today's
  one-document re-read with "A part of this file is an invoice, so the file was read as one document." (the whole file read
  by the engine, FR-168). When invoice keys were used and **no** part reads as an invoice, and the invoice-key parts differ
  from `bill_parts(lines, anchors)` without them, the file is split again by today's rule and read again (today's parts, so a
  non-invoice bill that prints an `Invoice Number` line ends as today; FR-171; decision D-P9). The extra summary calls occur
  only on that path, which no invoice scenario takes.
- **P8.4 Duplicates.** Invoices stay excluded from bill twins (bills FR-134); nothing changes in `bill_twin`.

### P9 Held receipt item corrections (FR-170, OD-6)
- `remember_line_amount`: drop `AND r.document_kind='bill'` so every receipt remembers the amount its line printed when a
  correction is made (same `line_corrections` state in `receipts.details_json`).
- `publish_receipt`: build `stored` for every receipt (`:820–821`), so `apply_corrections` runs `guard_line_corrections` for
  receipts too. `guard_line_corrections` is unchanged apart from the reason tail (**G3**): `Check the receipt's items and
  make the change again on the right line.` for a receipt, `Check the bill's lines …` for a bill (`document_kind`), and
  `rent` is False for a receipt.
- The guarded fields are every `receipt_item` `<name>:<position>` field: `price`, `description`, `product_code`, `quantity`,
  `unit_price`, `member`. Receipts have no API to set `member:<n>` (`correct_line` is bill-only, `:3490`); the contract's
  member variant inserts that correction row by SQL and the guard handles it like any (decision D-P4).
- What `_replace_items` keeps by description and line total (id, your category, your member) is unchanged. A receipt you
  decided is never rewritten (`_upsert`'s `kept_reviewed`, unchanged). Corrections made before this change have no remembered
  amount: `stored` (the line as stored before this reading) stands in, as bills G4.

### P10 The page (SL-09)
- `document_v2.js:704`: notes shown for receipts too (`record.document_kind === "receipt"` reads `record.details?.notes`), in
  the existing `doc2-notes` list; no new component, no money work. Run the `ui-ux-pro-max` skill check before the edit
  (CLAUDE.md); `docs/ui.md` "Screen rules" win.
- No JS change for unit prices: the server's `display.unit_price_minor` and `item_table` carry `0.085`.

### P11 The `receipt` diagnose mode (FR-177)
`scripts/statement_diagnose.py <file> receipt` → `receipt_section(result)`: per page the item tables (each column's edges and
zone as % of page width, role, `decided_by`), counts of rows, joined lines (count, weight, reference, wrap, side), anchors by
kind, other tables, after-total lines, unplaced lines, guesses by kind; for a file with invoice keys, `N invoices: pages …`
from `bill_split.bill_parts(lines, receipt_tables.split_anchors(items), invoice=True)`. Shapes and counts only, printed through
the same `masked`/`shape` helpers as `bill_section`; never a label, heading word, amount, date, code or card digit. The
temporary folder is the script's existing `tempfile.TemporaryDirectory` (`:264`); the script prints no path today, so the
`receipt` mode adds one line naming that folder (SC-168's "the temporary folder it reported") and the test asserts it is gone. The test runs the subprocess with `TMPDIR` set to a fresh `tmp_path` folder and removes the printed folder path
from the output before scanning it for forbidden strings (a random folder name can hold digits such as `101`). No model.

### P12 Generator and evals (FR-174, FR-175)
- **`evals/receipt_pdf_layouts.py`** (new; `evals/receipt_layouts.py` is the image generator and stays): `make(seed, index,
  **choices)` → a layout with positioned items and its expected answer, from a fixed seed, covering every FR-174 variation;
  `tests/receipt_engine_generator.py` re-exports it with `SEED`; byte-identical PDFs on regeneration.
- **`evals/synthetic.py`**: `RECEIPT_SEED = SEED + 4`; five aligned files appended after the 59 (RC-GROC, RC-ONLINE, RC-DINE,
  INV-TEXT, INV-MULTI drawn with fixed choices); INV-MULTI's answer lists three invoices.
- **`evals/run.py`** `receipt_tables(case, answers, evidence)`: for a `native_pdf` receipt or invoice with a text page whose
  rows the donor confirmed complete, runs `receipt_tables.read` (and the invoice split for invoice files) with no model;
  counts `documents`, `lines`, `exact`, `left_out`, `checkable`, `checks_held`, `to_review`, `unplaced`, `failed`,
  `files_split`, `split_right` and shares. `evals/graders.py` `RECEIPT_GUESS_KINDS = ("item_column", "unclassified_row",
  "line_total_worked_out")`; `evals/report.py` `RECEIPT_TABLE_READERS = ("engine",)`, `receipt_table_summary`, `guess_kinds`
  includes the receipt kinds when receipt documents were read, `allowed_keys` gains `receipt_tables` and nothing else new
  (`unclassified_row` is already allowed). `receipt_rows` is unchanged. Image receipts are not counted.

### Decisions taken in this plan (contract gaps; none changes an expected value of the contract)
- **G1** quantity vs unit price of a product pair: whole numbers / fewer decimals is quantity; heading; else the left (P4).
- **G2** every row of a worked-out table is marked, noted and guessed (P4, P7.6).
- **G3** a receipt's held reason ends `Check the receipt's items and make the change again on the right line.` (P9).
- **G4** a model line citing a joined side line: the `attach_side_lines` wording as a record note (P5).
- **G5** both check reasons on GROC-SUB: follows FR-161, nothing to decide.
- **G6** notes and guesses in `details["notes"]` / `details["guesses"]` of the receipt's kind entry; invoices as bills (P6.5).
- **G7** lines of a page with no item table are never unplaced (P3).
- **G8** values of merged or cut documents not asserted; FR-129 (b)'s wording names `invoice number` / `invoice date` via
  `NAMES` (P8.1).
- **G9** invoice check wordings as P7.3.
- **G10** payments received from tender anchors labelled `amount paid`, `paid`, `payment(s)`, `deposit(s)` (P5).
- **G11** the SC-156 P-check and baseline are taken in SL-01 on START_HEAD; if the P-check fails, implementation stops and
  routes back to the spec (the contract says the spec, not the expected value, changes).
- **G12** note wordings as written in P5 – P7; tests check the facts the contract names.
- **G13** GROC-WEIGHT's weight fields are asserted on `receipt_items.details_json` through `grocery_item`'s keys (`weight`,
  `price_per_weight`) in `tests/test_receipt_engine_record.py`.
- **G14** a reference line is a joined line (P3).
- **D-P1** a leading digit run is a product code only with ≥ 4 digits (dining quantities stay label text).
- **D-P2** non-anchor amount lines after the first total form an "after the total" other table: no row, no note.
- **D-P3** invoice keys apply to a bill file when it prints an invoice-number key line, decided before any part is read.
- **D-P4** receipts' `member:<n>` corrections come only from SQL or a family copy; the guard treats them like any.
- **D-P5** the item engine's currency-dependent decisions (OD-9) are made per part in `for_lines` with a currency hint.
- **D-P6** summary charges join the item base for shares and discounts: `charges` in `discount_off`, `discount_parts`, the
  checks' amounts dicts and `net_subtotal`'s explicit `charges` argument, passed by every caller including `totals_mismatch`
  (P7.8).
- **D-P7** engine notes and guesses are stored and shown only on receipts with a text page read by this feature (P6.5).
- **D-P8** a fuel volume line is a joined line with no copied value; fuel fields stay today's (P3).
- **D-P9** invoice keys never change a file in which no part reads as an invoice (P8.3).

## Error handling, idempotency and recovery
- Item engine exception: `ITEMS_FAILED` for the whole file (FR-165), logged by `log_failure` with the run id only; every part
  read like a photographed one; the split unchanged (`segments` doesn't use the engine).
- Roles undecided: guess + note (FR-156). Unplaced and unclassified lines: notes (FR-155, FR-160). Engine adds no review reason;
  review comes only from today's checks after the best choices (FR-161), a held correction (FR-170) or an uncertain invoice
  split (bills FR-129 via FR-169).
- A failing summary or row question publishes nothing (one transaction per run, `:4969`); Extract again gives exactly a clean
  run's records (contract retry variants for INV-MULTI and RC-PAIR). Restart after reading and before publishing re-reads
  (`recover`, unchanged). Duplicate capture is one file; two Extract requests are one run (queue dedupe, unchanged).
- Determinism (FR-173): the engine sorts by page, y, x and ids; no sets are iterated into output without sorting; guesses and
  notes in reading order.

## Privacy/security and migration impact
- No model or network call is added; `no_network` stays autouse in every new test module.
- `log_failure` carries the exception type and run id only; the diagnose output prints shapes and counts only (SC-168 lists the
  forbidden strings and the test asserts each).
- **No migration.** Notes, guesses, item markers and remembered amounts live in existing JSON columns
  (`receipts.details_json`, `receipt_items.details_json`); SC-164 step 3 asserts the `migrations/` listing equals START_HEAD's.
  `EXTRACTION_VERSION` → `typed-extraction-v59-receipt-engine`, so older readings are not reused; confirmed or rejected
  records are never rewritten.
- Synthetic fixtures only. P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read; the donated-corpus eval
  and the probe are run by the user (docs/evals.md).

## Vertical slices
| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-151 – FR-155 engine side (marks, codes, percent, units, label amounts, count/weight/reference/wrap/side lines, anchors and word lists, after-total, other tables, unplaced, accounting), FR-152 columns and headings; SC-146 step 2 and engine variants (b)–(f), SC-147 step 1 columns, SC-149 step 1, SC-150 step 1, SC-169 step 1 columns; SC-156 P-check and **baseline capture** | none (START_HEAD, clean tree) | First, before any `src/` change: `tests/receipt_engine_baseline.py` (runs SC-156 (a)'s two flat receipts through today's Record with their stubs and writes `tests/receipt_engine_data/flat_baseline.json`: items, amounts, issues; synthetic only); then `documents/item_tables.py` (P3); `tests/receipt_engine_fixtures.py` (every contract fixture, stub and EXP literal, Helvetica widths via `tests/bill_engine_fixtures.py` helpers, the P-checks, the FR-155 accounting helper); `tests/test_receipt_engine.py` | `.venv/bin/python -I tests/receipt_engine_baseline.py` (on START_HEAD, once; the JSON is committed with SL-01); `.venv/bin/python -m pytest tests/test_receipt_engine.py -q`; `.venv/bin/python -m pytest tests/test_bill_engine.py tests/test_paystub_engine.py tests/test_table_engine.py -q` (unchanged) |
| SL-02 | FR-156 (a)–(d) with G1, FR-157 signs, FR-163's proof (engine side), OD-9 whole numbers, guesses `item_column` / `line_total_worked_out`, adapter, `for_lines`, `split_anchors`; SC-146 step 2 roles, SC-147 step 1 roles, SC-148 engine steps, SC-151 signs (all four variants), SC-154 step 1 engine, SC-169 step 1 | SL-01 | `finance/receipt_tables.py` (P4); `tests/test_receipt_engine.py` (roles, signs, worked-out decision, adapter shape: ids, line ids, joined lines, roles by cell index, part cuts) | `.venv/bin/python -m pytest tests/test_receipt_engine.py -q` |
| SL-03 | FR-158 (copy, codes, marks; not rates), FR-159 (single and repeated values, tax lines, tenders; dining keeps `decide`), FR-160, FR-161 without charges, FR-164, FR-165 (one receipt), FR-172 version; edits the five version pins per SC-163 (`tests/test_bill_engine_record.py:249`, `tests/test_bill_printed_total.py:367`, `tests/test_bill_account_holder.py:311`, `tests/test_vision_indent.py:444`, `tests/test_dining_receipts.py:758`: the version string only), G6 storage, FR-171 for receipts; SC-146 (a)–(f) record steps, SC-147 step 2, SC-148 record steps, SC-152, SC-153 (b) and step 3's helper, SC-156, SC-157 (a)(b), SC-164 (1)(2), SC-165 (GROC-STRAY, ONLINE-WAS-EQ), SC-169, the contract's duplicate-capture variant for RC-GROC | SL-02 | `documents/extraction.py` (P5 `anchor_items` without summary items, P6, `ITEMS_FAILED`, `NO_ITEM_TABLE`, `items_tables_of`, `item_engine` in `paystub_table_context` and `read_form`, version); `tests/test_receipt_engine_record.py` | `.venv/bin/python -m pytest tests/test_receipt_engine_record.py -k "sc146 or sc147 or sc148 or sc152 or sc153_b or sc156 or sc157_a or sc157_b or sc164 or sc165_receipt or sc169 or duplicate" -q`; `.venv/bin/python -m pytest tests/test_receipts.py tests/test_receipt_kinds.py tests/test_receipt_layouts.py tests/test_receipt_tax_codes.py tests/test_receipt_item_table.py tests/test_receipt_discounts.py tests/test_receipt_counting.py tests/test_receipt_side_lines.py tests/test_vision_indent.py tests/test_extraction.py tests/test_layout_consumers.py tests/test_bill_engine_record.py tests/test_bill_printed_total.py tests/test_bill_account_holder.py tests/test_dining_receipts.py tests/test_paystub_engine_record.py tests/test_table_engine_record.py -q` (unchanged apart from the five version pins; the three invoice tests of `test_bill_engine_record.py` still pass here because invoices change in SL-06) |
| SL-04 | FR-157 record side, FR-161 with charges and dining, FR-162, FR-163 record side, FR-158 rates for receipts, FR-166; SC-149, SC-150, SC-151, SC-153 (a), SC-154, SC-155 step 3, SC-158 steps 1–4, SC-165 (ONLINE-QTY) | SL-03 | `documents/extraction.py` (P5 summary items, P7.4 – P7.7); `finance/document_checks.py` (`item_sum_check` skips summary charges; `discount_parts` passes charges); `finance/splits.py` (`discount_off(…, charges=0)`, P7.8); `finance/ledger.py` (`refresh_item_sum` reads details and passes charges; `split_inputs` charges, `net_subtotal(…, charges)` and the `totals_mismatch` call, P7.8; receipt `printed_rates`, `item_table` text); `finance/document_traces.py` (charges in total and dining traces, `receipt.worked_line`); `tests/test_receipt_engine_record.py` | `.venv/bin/python -m pytest tests/test_receipt_engine_record.py -k "sc149 or sc150 or sc151 or sc153_a or sc154 or sc155 or sc158 or sc165_worked or shares_charge" -q`; `.venv/bin/python -m pytest tests/test_dining_receipts.py tests/test_dining_baseline_capture.py tests/test_receipt_discounts.py tests/test_receipt_item_table.py tests/test_items.py tests/test_add_missed_line.py tests/test_splits_by_code.py tests/test_spending_splits.py tests/test_receipt_tax_codes.py tests/test_family_ledger.py tests/test_provenance.py tests/test_planned_bugfixes.py tests/test_bill_engine_record.py -q` (unchanged) |
| SL-05 | FR-167, FR-165 for a split file, FR-173 for receipts; SC-159, SC-157 (c), the contract's RC-PAIR retry and concurrent-Extract variants | SL-04 | `documents/extraction.py` (per-part `for_lines`; nothing else expected); `tests/test_receipt_engine_record.py` | `.venv/bin/python -m pytest tests/test_receipt_engine_record.py -k "sc159 or sc157_c or pair_retry or pair_concurrent" -q`; `.venv/bin/python -m pytest tests/test_receipt_segments.py tests/test_receipt_worker.py -q` (unchanged) |
| SL-06 | FR-168 (one invoice), FR-158 rates on invoices, FR-160 for invoices, FR-165 for invoices, FR-172 for invoices; SC-160 (a)–(d) and step 6, SC-155 steps 1–2 (API), SC-164 (3); edits `tests/test_bill_engine_record.py` `:1214`, `:1274`, `:1287` and `tests/test_bill_account_holder.py:129` per SC-163 | SL-04 | `documents/extraction.py` (P7.1 `on_invoice`, P7.3 invoice lines in `anchor_items`, `bill_lines` invoice checks); `tests/invoice_engine_fixtures.py` (or the invoice part of `tests/receipt_engine_fixtures.py`); `tests/test_invoice_engine.py` | `.venv/bin/python -m pytest tests/test_invoice_engine.py -k "sc155 or sc160 or sc164" -q`; `.venv/bin/python -m pytest tests/test_bill_engine_record.py tests/test_bill_account_holder.py tests/test_bill_kinds.py tests/test_bills_ledger.py tests/test_invoice_ingestion.py tests/test_bill_printed_total.py tests/test_bill_corrections.py tests/test_layout_consumers.py tests/test_recurring_bills.py -q` |
| SL-07 | FR-169, FR-172 (one invoice becomes three), FR-173 for INV-MULTI; SC-161 (all steps incl. the split-rule fault and duplicates), SC-164 (4), SC-165 (INV-MULTI), the contract's INV-MULTI retry, duplicate-capture and restart variants; plan-level regression (D-P9): a two-page non-invoice bill printing different `Invoice Number` lines on its pages is read with today's parts; edits `tests/test_bill_split.py:818` and its `answer(…, invoice_at=…)` helper per SC-163 | SL-06 | `documents/bill_split.py` (P8.1); `documents/extraction.py` (P8.2, P8.3); `tests/test_invoice_engine.py` | `.venv/bin/python -m pytest tests/test_invoice_engine.py -k "sc161 or sc164 or sc165 or multi or not_invoice" -q`; `.venv/bin/python -m pytest tests/test_bill_split.py tests/test_bill_engine.py tests/test_bill_engine_record.py tests/test_paystub_split.py tests/test_receipt_segments.py tests/test_library.py -q` |
| SL-08 | FR-170, FR-172 for corrections, FR-173 (held stays held); SC-162 Journeys A – C and variants; edits `tests/test_bill_corrections.py:319` per SC-163 | SL-04 | `finance/ledger.py` (P9); `tests/test_receipt_corrections.py` | `.venv/bin/python -m pytest tests/test_receipt_corrections.py -q`; `.venv/bin/python -m pytest tests/test_bill_corrections.py tests/test_receipt_item_table.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_items.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_family_ledger.py tests/test_bills_ledger.py -q` |
| SL-09 | FR-155/FR-160/FR-163 notes visible on the page, FR-158 page step, FR-166 page step; SC-155 step 2 (browser), SC-158 step 5 | SL-06, SL-08 | `app/static/document_v2.js` (P10); `tests/test_receipt_engine_browser.py`; `docs/ui.md` if the notes block's description there changes | `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_receipt_engine_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py -q` |
| SL-10 | FR-174, FR-177; SC-166, SC-168 | SL-05, SL-07, SL-08 | `evals/receipt_pdf_layouts.py`; `tests/receipt_engine_generator.py`; `tests/test_receipt_engine_generator.py` (≥ 100 files through the real reader and Record with stubs from inputs; each variation at least once asserted from the cases' choices; misses print seed, index and choices; byte-identical regeneration; `-k diagnose` runs the probe as a subprocess with `-I`); `scripts/statement_diagnose.py` (P11) | `.venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q`; `.venv/bin/python -m pytest tests/test_bill_engine_generator.py -q` (unchanged) |
| SL-11 | FR-175, FR-176; SC-167; edits the `tests/test_evals.py` 59-case assertions per SC-163 | SL-07, SL-10 | `evals/synthetic.py`, `evals/run.py`, `evals/graders.py`, `evals/report.py`, `evals/README.md` (P12); `tests/test_evals.py`; docs: `docs/documents.md` (new "Receipt and invoice lines from the printed columns" with every word list; "Several bills in one file" says invoice files split), `docs/money.md` ("Item categories and splits": summary charges, worked-out line totals; "Bills and their lines": invoice lines and checks; "Reading a statement or receipt again": held receipt corrections), `docs/evals.md` ("The two table readers"), `docs/open-work.md` (FR-42 and invoices built; U1, real-receipt accuracy unmeasured, D-P1's short codes, D-P2, receipts' member corrections API) | `.venv/bin/python -m pytest tests/test_evals.py -q`; `.venv/bin/python -m evals.synthetic "$(mktemp -d)"` writes 64 cases |

## Final verification
After SL-11, once, on the final tree:
```
.venv/bin/python -m pytest -q
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_receipt_engine_browser.py tests/test_bill_engine_browser.py \
  tests/test_document_v2_browser.py tests/test_receipt_items_browser.py -q
```
Before SL-01, the implement orchestrator runs the same two commands on START_HEAD (clean tracked tree) and records the failing
test ids in `progress.yaml` (`baseline_failures`). Those are the only accepted failures. Any other failure outside the
contract's "Tests this change edits" list (SC-163) is a defect to fix, not an expected value to edit.

## Requirements & scenarios coverage matrix
| FR | Scenarios | Slice(s) | Test file |
|---|---|---|---|
| FR-151 | SC-146 (a, b), SC-169 | SL-01, SL-02, SL-03 | `tests/test_receipt_engine.py`, `tests/test_receipt_engine_record.py` |
| FR-152 | SC-147 | SL-01, SL-02, SL-03 | same |
| FR-153 | SC-146 (count, reference, c weight, d bad count), SC-150 | SL-01, SL-03, SL-04 | same |
| FR-154 | SC-146, SC-149, SC-150 | SL-01, SL-03, SL-04 | same |
| FR-155 | SC-146 step 2, (e) | SL-01, SL-03 | same |
| FR-156 | SC-146, SC-147, SC-148, SC-154 | SL-02, SL-03 | same |
| FR-157 | SC-151 | SL-02, SL-04 | same |
| FR-158 | SC-146, SC-155 | SL-03, SL-04, SL-06, SL-09 | same; `tests/test_invoice_engine.py`; `tests/test_receipt_engine_browser.py` |
| FR-159 | SC-146, SC-150 | SL-03, SL-04 | `tests/test_receipt_engine_record.py` |
| FR-160 | SC-152, SC-146 step 5, SC-160 | SL-03, SL-06 | same; `tests/test_invoice_engine.py` |
| FR-161 | SC-153, SC-149, SC-155 | SL-03, SL-04, SL-06 | same |
| FR-162 | SC-149, SC-150, SC-153 (a) | SL-04 | `tests/test_receipt_engine_record.py` |
| FR-163 | SC-154 | SL-02, SL-04 | same |
| FR-164 | SC-156 | SL-01 (baseline), SL-03 | same |
| FR-165 | SC-157, SC-163 (edited test) | SL-03, SL-05, SL-06 | same; `tests/test_bill_engine_record.py` |
| FR-166 | SC-158 | SL-04, SL-09 | same; browser |
| FR-167 | SC-159 | SL-05 | `tests/test_receipt_engine_record.py` |
| FR-168 | SC-160, SC-155, SC-163 | SL-06 | `tests/test_invoice_engine.py`; edited bill tests |
| FR-169 | SC-161, SC-163 | SL-07 | `tests/test_invoice_engine.py`; edited `tests/test_bill_split.py` test |
| FR-170 | SC-162, SC-163 | SL-08 | `tests/test_receipt_corrections.py`; edited `tests/test_bill_corrections.py` test |
| FR-171 | SC-163 | every slice's regression command; Final verification | existing suites |
| FR-172 | SC-164, SC-162, SC-163 (five version pins) | SL-03, SL-06, SL-07, SL-08 | `tests/test_receipt_engine_record.py`, `tests/test_invoice_engine.py`, `tests/test_receipt_corrections.py`; the five edited pin tests |
| FR-173 | SC-165, SC-162 step 5, SC-159 step 3 | SL-03, SL-04, SL-05, SL-07, SL-08 | same |
| FR-174 | SC-166 | SL-10 | `tests/test_receipt_engine_generator.py` |
| FR-175 | SC-167, SC-148, SC-152, SC-154 | SL-02 – SL-04 (guesses), SL-11 | `tests/test_evals.py -k receipt`, record tests' guess lists |
| FR-176 | — (doc diff at review) | SL-11 | — |
| FR-177 | SC-168 | SL-10 | `tests/test_receipt_engine_generator.py -k diagnose` |

Test names carry their scenario and variant (`test_sc146_e_…`, `test_sc157_c_…`, `test_sc165_receipt_…`,
`test_sc165_worked_…`) so each slice's `-k` expression selects only what that slice builds. The contract's traceability moves
with one change: SC-155 steps 1–2 and SC-160 live in `tests/test_invoice_engine.py` (as the contract says), SC-155 step 3
(a receipt) in `tests/test_receipt_engine_record.py`.

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Isolation.** `tmp_path` libraries only. Every new module imports `no_network` (autouse) from
  `tests/test_paystub_engine_record.py`. P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read.
- **Levels.** Engine and role tests (`tests/test_receipt_engine.py`) are integration tests on real readings of synthetic PDFs,
  no store or model, each independent. Record tests (`tests/test_receipt_engine_record.py`, `tests/test_invoice_engine.py`,
  `tests/test_receipt_corrections.py`) go through `ReceiptService` and `ExtractionService.enqueue` + `run` with
  `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")` and `HouseholdConfig(home_currency="USD")`, reusing
  `pdf_store`, `started`, `Run`. SC-159 and SC-162 Journey A are single tests with ordered checkpoints. API steps use
  `create_app` and `TestClient`. Browser tests are opt-in (`RUN_BROWSER_TESTS=1`, `served()`).
- **Stubs.** `local_model` `by_schema`, one answer per part for split files, as the contract's doubles table. The engine fault
  is a `monkeypatch` of `finance.receipt_tables.read` raising `RuntimeError("injected engine fault")`; the invoice split-rule
  fault patches `documents.bill_split.bill_parts`. The previous version is `monkeypatch.setattr(extraction,
  "EXTRACTION_VERSION", "typed-extraction-v58-tenders-every-receipt")` plus the engine fault while seeding, then SQL as the
  scenario says. SC-164 seed (4) (INV-MULTI as one undecided invoice R0): recorded at the patched v58 with both the engine fault and the
  invoice split-rule fault (`documents.bill_split.bill_parts` raising), which reads the file as one document; the test asserts
  that seed (one `receipts` row, segment 0, no `document_segments` row) before Extract again with no faults. SC-156 step 3's
  "reading saved without layout": the `PDFResult` with every page's `layout` set to `None`,
  saved as the parse run's result before `ExtractionService.run` (as bills SC-114 step 3). SC-162 Journey C's image receipt uses
  `tests/test_extraction.py` `transcribe`.
- **Oracle.** Expected values are the contract's hand-written literals in `tests/receipt_engine_fixtures.py`, the SC-156
  baseline captured on START_HEAD, and the generator's inputs; never the code under test. Final state is read back through
  `Ledger.record("receipt", id)`, `run["publication"]["segments"]`, `GET /api/records/receipt/{id}`,
  `GET /api/documents/{id}/segments`, `GET /api/provenance/receipt_item/{id}`, `provenance_for`, `FinanceTools` spending, and SQL
  snapshots of `receipts`, `receipt_items`, `receipt_tax_lines`, `record_corrections`, `financial_evidence_links`,
  `category_splits`, `document_segments`. The shared checks (C-money, C-docs, C-items, C-tax-lines, C-shares, C-note,
  C-reason, C-auto, C-no-feature-review, C-no-anchoring-notes, C-no-grid, C-guesses, C-model-calls, C-segments, C-ledger) are
  helpers in `tests/receipt_engine_fixtures.py`; C-no-anchoring-notes runs in every record test (SC-153 step 3).

## Risks, unresolved decisions, alternatives
- **R1 Word-list reach.** Real receipts print summary words the lists miss (U1). A missed anchor becomes an item row or an
  unplaced line; the checks then fail and the receipt goes to review (today's effect), never counts quietly. The probe and the
  donated-corpus eval measure it; the generator prints synonyms.
- **R2 Position-dependent kinds.** A fee or discount printed above the subtotal is an item (by design); one printed between
  subtotal and total with no subtotal printed relies on "after the last item row". Covered by generator variations.
- **R3 D-P1 short codes.** A three-digit SKU printed before the label is no product code (label text). Recorded in open work.
- **R4 D-P2 after-total table.** A misread total that comes too early would hide later rows from the item table; the item-sum
  check then fails (review), so it is not silent.
- **R5 D-P3 invoice keys** are taken from text before reading; a non-invoice bill that prints an `Invoice Number` line gets the
  invoice keys too. A mix reads as one document with today's note; with no invoice part, today's split is used again (D-P9),
  so such a bill reads as today at the cost of a second reading on that rare path.
- **R6 Held corrections on image receipts (OD-6)** may hold more often after a model re-read moves lines; that is the spec's
  intent (bills D15), and the reason says what to do.
- **R7 Scope.** 27 FRs in one plan; mitigated by milestones and the recorded split recommendation above.
- **Alternatives considered.** Extending `charge_tables`/`bill_tables` for receipts (rejected: bills' anchor kinds, sections,
  holders and usage columns differ, and phase 4 must not move, FR-171); keeping `anchor_rows` for headed receipts (rejected by
  OD-1); asking the invoice summary twice (rejected: C-model-calls).
- **Route-back R-B1 (resolved).** FR-172's version bump breaks five run-time version pins; the test contract's SC-163
  list now names them (FR-172 bullet), and the spec bundle was re-approved (hash `2d34e34c…`). SL-03 edits them. No other
  human decision is needed: every other gap is decided above within the spec, and none changes an expected value.
