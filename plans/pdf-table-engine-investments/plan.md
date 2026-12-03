# Table engine, phase 6: text-PDF investment statements read from their printed columns — implementation plan
Spec: specs/pdf-table-engine-investments/spec.md (with specs/pdf-table-engine-investments/test-contract.md)
Spec sha256: 67ead50bd4c3935b32130869f55736f9b7885fec44250262a7efbf23ba80ad10
Review-Risk: HIGH
Review-Risk-Rationale: It changes which printed number becomes every text-PDF investment statement's holding values, prices, cost bases
and ending value (net worth, the forecast, gains, RMD bases), adds a schema migration (a stored printed price), turns one file into
several investment accounts, and changes how a person's holding corrections move or are held when a statement is read again.

<!-- Approval lives in approvals/pdf-table-engine-investments.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/pdf-table-engine-investments/progress.yaml, never in this file. -->

**Scope.** FR-178 – FR-201 and SC-170 – SC-189 of the approved spec and test contract (24 FRs). That is more than plan-feature's
guide of about 10 FRs. The spec bundle is approved as one feature, so it is planned as one feature in nine vertical slices grouped in
milestones, each verified on its own:
- **M1, the holding engine** (no visible change): SL-01 (reading, anchors, account keys), SL-02 (roles, tables, summary block,
  cash apart, parts, adapter).
- **M2, data rules for every reading**: SL-03 (FR-188 printed price with its migration; FR-194 key moves and held corrections),
  built and unit-tested before Record changes, because the receipts phase's review rounds found most defects there.
- **M3, Record on one account**: SL-04 (engine path, checks, fallbacks, version), SL-05 (SC-183's correction journeys end to end).
- **M4, several accounts in one file**: SL-06 (FR-193 split, per-part reading).
- **M5, evidence, page, proof and measurement**: SL-07 (provenance, Find, notes, printed price on the page), SL-08 (generator,
  `investment` diagnose mode), SL-09 (evals, docs).

**Split recommendation (recorded, not acted on).** If the user wants smaller approvals later, the natural cut is M1 – M3 + M5
without the split (one account per file) and M4 (FR-193) second: M4 depends only on SL-02's `account_parts` and SL-04's Record
path and has its own tests. The plan keeps one feature because the bundle is approved as one.

**Base.** Line numbers are from HEAD `1f72532`. Paths are under `src/home_manager/` unless they start with `tests/`, `evals/`,
`scripts/`, `plans/` or `docs/`. The tracked tree is clean at `1f72532`. **Precondition of SL-01:** the tracked tree is clean and no
untracked file sits under `src/` or `tests/`; another session may commit in this checkout, so the orchestrator re-checks every
citation below against START_HEAD and takes the baseline failures (Final verification) on START_HEAD.

**Route-back R-B1 (resolved: the human amended the contract; bundle re-approved, hash on line 3).** OD-4's migration (SC-185
step 3 allows exactly one new file, `085_investment_printed_price.sql`) breaks two existing tests that pin the migration listing:
`tests/test_receipt_engine_record.py:732` `test_sc164_step3_no_migration_file_was_added` (asserts 84 files ending
`084_donation_screenshot.sql`) and `tests/test_bill_engine_record.py:869` `test_sc121_no_migration_is_added_by_this_feature` (asserts
`len(names) == 84` and `list(range(1, 85))`). The amended SC-184 lists both under "Tests this change edits" (FR-195, OD-4, R-B1):
each keeps asserting the listing 001 to 084 exactly as today (names and order) and accepts exactly one later file,
`085_investment_printed_price.sql`, and nothing else after it; every other assertion stands. SL-03 makes that edit and nothing more.

## Verified repository integration points

| Area | Where (HEAD `1f72532`) | What this plan uses |
|---|---|---|
| Engine primitives | `documents/item_tables.py` imports from `pay_tables` `:29–42` and `table_engine` `:44–59` (`Line`, `PageView`, `Token`, `amount_of`, `tokenize_page`, `choose_alignments`, `zones_between`, `heading_runs`, `heads_above`, `split_tails`, `MAX_OFFSET`, `ALIGN`); `item_tables.prepare` `:709`, `read(result, keep=None, prepared_pages=None)` `:728` | The holding reader imports the same helpers, unchanged, and follows `item_tables`' structure (prepared pages, `keep` predicate for a part) |
| Item engine pattern | `finance/receipt_tables.py`: `Guess` `:60`, `ItemTables` `:76`, `adapt_row` `:351`, `adapt_base` `:375`, `adapted_table` `:388`, `build` `:407`, `read` `:436`, `for_lines` `:447` (re-reads the part on its own lines, `:452–455`), `split_anchors` `:474`; imports `paystub_tables` `PageMap, adapt_header, cell_of, evidence_index, multiplies, page_number, spans_of` `:33` | `finance/investment_tables.py` mirrors it; `for_lines` re-reads each part on its own lines from the start (the receipts phase's CR1-4 / CR2-2 defects came from whole-file anchors crossing parts) |
| Rate rule | `finance/bill_tables.py:85` `printed_rate(text, currency) -> PrintedRate(minor, text|None)` (half up; text kept only when not whole minor units; never a precision issue) | FR-188 for every investment reading |
| Product rule | `finance/document_checks.py:30` `product(first_text, second_text, compared_minor, currency, label, recorder)` | Not used for C1 (C1 is a range, P4); kept for nothing new |
| Run | `documents/extraction.py` `run` `:5278`: `Classification` `:5297–5299`; pay engine `:5300–5306`; bill engine `:5307–5315`; item engine `:5316–5323` (try / `log_failure` / `ITEMS_FAILED`); parts `:5325–5331`; per-part `Classification` `:5334–5341`; per-part `read` `:5345–5350`; one transaction `:5387–5408` (`record(…, segment, split)` `:5388`, `save_segments` / `retire_segments` `:5404–5405`); `user_split` `:5748`; `bill_parts` `:5755`; `set_split` `:5876`; `save_segments` `:5917` | The holding engine runs once per file for `investment_statement` with a text page; parts from `investment_parts`; no per-part classification for this kind |
| Read | `read` `:5436` (`pay=`, `bill=`, `items=`); `suppressed` `:5474`; tables `:5475–5480` (`without_printed_tables` `:1361`, `items_tables_of` `:1741`); `anchor_items` branch `:5566–5571`; generic `anchor_summary` / `anchor_rows` branch `:5572–5585`; "Several extracted records cite…" / "native table row(s)…" `:5596–5615` (`pdf_text` tables only); engine notes and guesses `:5627–5640`; returned dict `:5641–5648` | A `holdings=` keyword; an `anchor_holdings` branch before the generic one; `investment_statement` never reaches the generic branch |
| Questions | `extract` `:4790`, `read_form` `:4818`, `engine_tables` `:4843`, `copied_cells` / `unchecked` `:4897–4913`; `paystub_table_context` `:1230` (source map `:1237`, roles `:1244`); `InvestmentLine` `:456–470`; `ROWS["investment_statement"]` `:618`; row direction `:4856–4862` | `holding_engine` joins the source map, the roles and `engine_tables` |
| Normalize | `normalize` `:3215`: `money` `:3232–3240` (`MoneyError` → `"{what}: Amount has more precision than USD allows."`, `core/money.py:67`); investment branch `:3467–3474`; `investment_rows` `:4259–4298` (identifier `:4266–4267`, quantity `:4268–4270`, negative `:4273–4275`, price `:4278`, sum check `:4290–4296`); `printed_in` `:4253`; `locator` `:2895` | Price by `printed_rate`; engine holdings and C1 – C4 |
| Publish / record | `publish` `:5114`: `normalize` call `:5156`; `record_notes` `:5159–5160`; notes stored in `details` `:5234–5238`; guesses `:5239–5240`; investment statement `:5256–5263`. `record` `:5653`: `SPLIT_NOTE` into review notes for every non-pay-stub, non-bill split `:5657`; `engine_notes` `:5671` | The split note is a record note for this kind; notes and guesses kept in `details` (G14) |
| Investments | `finance/investments.py`: `holding_key` `:112`; `get` `:584`; `holdings` `:616`; `holding_view` `:650` (`price` `:669`); `valuation_view` `:515`; `valuation` `:723`; `correct_holding` `:963`; `reapply_holding` `:1002`; `latest_corrections` `:1020`; `review` `:1077`; `account_key` `:1096`; `account_for` `:1100`; `publish_statement` `:1114` (`validation_json` `:1119`, `kept_reviewed` `:1126–1128`); `write_holdings` `:1149` (delete `:1152`, key match `:1158`, insert `:1160`, terms only when `current` `:1163–1165`, value row `:1169`, `reapply_holding` `:1173`); `write_events` `:1177` | FR-188 storage, FR-194 (P7) |
| Schema | `investment_valuations` latest definition `library/migrations/056_investment_kinds_v2.sql:27–45` (STRICT; `price_minor INTEGER`); `holdings` `050_strict_tables.sql:370–385` (`UNIQUE(account_id, holding_key)`); `financial_evidence_links` `050:346–356` (`record_type` CHECK has no investment type); last migration `084_donation_screenshot.sql` | `085_investment_printed_price.sql` adds `price_text TEXT` only (OD-4, SC-185); no evidence-link rows for investments (P8) |
| Provenance / API | `finance/provenance.py`: `TABLES` `:17`, `_extraction` `:49` (field alias map `:76`), `provenance_for` `:87`; `app/api.py`: `RecordType` `:63`, holding correction `:1644`, provenance `:1617`, valuation `:1680`, review `:1688`, account `:1743` | Holding and ending-value citations from the run's result (P8) |
| Pages | `app/static/investments.js` `investmentHoldings` `:149` (price `:166`); `app/static/receipt.js` `renderInvestmentRecord` `:496`; `app/static/document_v2.js` `doc2Other` call `:380`, investment path `:1039–1048`, Find pattern `:641–650` | Printed price; notes; Find on a holding and the ending value (SL-07) |
| Segments | `extraction.split` `:5801` (kinds `receipt`, `paystub`, `bill` only, `:5816–5817`); `ledger.retire_segments` `finance/ledger.py:1061` (receipts and income records only) | Segments of an investment file report kind `investment_statement`; values are never retired (accounts keep their dates) |
| Diagnose | `scripts/statement_diagnose.py`: temp folder `:341–345`; modes `paystub` `:350`, `bill` `:354`, `receipt` `:358–361` (prints the folder after it is gone); `shape` `:79`, `form` `:90`, `masked` `:105` | An `investment` mode that names the folder inside the `with` block |
| Evals | `evals/synthetic.py` 64 documents, `SEED` `:42`, `RECEIPT_SEED = SEED + 4` `:46`, appended files `:413–425`; `evals/run.py` `receipt_table_readers` `:398`, hook `:523–525`; `evals/graders.py` `RECEIPT_GUESS_KINDS` `:22`; `evals/report.py` `RECEIPT_TABLE_READERS` `:41`, `receipt_table_summary` `:279`, `guess_summary` `:314`, `allowed_keys` `:402–418`; `core/answers.py` `ANSWERS_FORMAT` `:17`, `DOCUMENT_TYPES` `:20`, `CRITICAL` `:28–36`, `ROWS` `:39–44`; `documents/donations.py` `RECORD_DOCUMENT_TYPES` `:37` | P12 |
| Tests reused | `tests/test_pdf.py` `make_pdf` `:19`, `pdf_store` `:104`; `tests/test_paystub_engine_record.py` `no_network` `:49`, `Run` `:92`, `started` `:170`; `tests/bill_engine_fixtures.py` `left` `:29`, `amounts_at` `:33`, `heading` `:38`; `tests/receipt_engine_fixtures.py` (helpers `:29–132`); `tests/test_receipt_engine_record.py` fault double `:636–639`, reading without layout `:603–613`; `tests/test_extraction.py` `transcribe`; `tests/test_investments.py` `statement` `:42`, `row` `:157`; `tests/model_server.py` `by_schema`; `tests/conftest.py` `assert_ledger_healthy`, `local_model` | New modules reuse them |
| Tests edited (contract SC-184) | Version pins: `tests/test_receipt_engine_record.py:330`, `tests/test_bill_engine_record.py:249`, `tests/test_bill_printed_total.py:367`, `tests/test_bill_account_holder.py:311`, `tests/test_vision_indent.py:444`, `tests/test_dining_receipts.py:758` (`LIKE 'typed-extraction-v59%'`); `tests/test_evals.py` 64-case assertions `:455`, `:459`, `:499`, `:539`, `:553`, `:566`, `:581`, `:594`, `:969`, `:983`, `:1098`, `:1334–1341` | Edited only in the slice that changes them, each with its FR. `tests/test_layout_consumers.py:536` is **not** edited: `anchor_rows` keeps its investment-statement branch (G17) |
| Tests edited (contract SC-184, R-B1) | Migration-listing pins: `tests/test_receipt_engine_record.py:732–736`, `tests/test_bill_engine_record.py:869–875` | SL-03 only: 001 – 084 still asserted exactly; exactly one later file, `085_investment_printed_price.sql`, accepted; every other assertion stands |
| Tests edited (contract SC-184, R-B2) | Library rewinds that re-run later migration steps: `tests/test_document_split.py::merged_library` (`:326–338`, the rewind to `SPLIT_STEP - 1`), `tests/test_paystub_split.py::library_at_076` (`:88–94`) | A fix worker after SL-06: each also drops `investment_valuations.price_text` (085's only addition) exactly as it drops 081's and 083's columns; `tests/test_document_split.py::without_081_columns` (`:756–765`) also strips `CREATE TABLE "investment_valuations"` and, for the upgraded dump only, 085's trailing `NULL` on `INSERT INTO "investment_valuations"` lines, as the contract states; no other line changes; every assertion stands |
| Tests edited (contract SC-184, R-B3) | The last library rewind that re-runs later migration steps: `tests/test_statement_accounts.py::Old.take_back` (`:318–344`, the rewind to version 72 under `test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing`) | A fix worker after the final full suite: it also drops `investment_valuations.price_text` (085's only addition) exactly as it drops 081's and 083's columns; no other line changes; every assertion stands (its `snapshot()` compares two post-085 libraries, so nothing is stripped) |
| Docs | `docs/documents.md` "Receipt and invoice lines from the printed columns" `:1343` (the new section follows it); `docs/planning.md` "Reading statements" `:338`; `docs/money.md` "Corrections" `:419` (Holdings bullet `:512–514`); `docs/evals.md` "The two table readers" `:174`; `docs/open-work.md` "PDF table engine" `:212` (FR-43 `:241–242`) | SL-09 |

## Architecture, contracts, data flow and decisions

### P1 Modules
- **`documents/holding_tables.py` (new): holding tables from a saved reading** (FR-178 – FR-181, FR-184's lines, FR-185, FR-193's
  key lines). Pure: no store, model, network, clock or randomness. Imports `table_engine` and `pay_tables` helpers as `item_tables`
  does (`:29–59`), and from `bill_split` only `ACCOUNT_GROUP` / `GAP` for key values (`item_tables` also takes `charge_tables` `:27`;
  this module needs none of it), and nothing from `finance/` or `extraction` (no import cycle: `extraction` imports `finance.investment_tables`, which imports
  this module). Holds the fixed word lists (`ANCHOR_WORDS` by kind, `KEY_WORDS`, `OTHER_TABLE_TITLES`, `QUANTITY_HEADS`,
  `PRICE_HEADS`, `VALUE_HEADS`, `COST_HEADS`, `GAIN_HEADS`, `THIS_PERIOD_HEADS`).
- **`finance/investment_tables.py` (new): what the columns mean** (FR-182 – FR-184, FR-187's decision, FR-193's parts). Roles,
  per-row per-100, table choice, the summary block's column, cash printed apart, guesses, adapter, `for_lines`, `account_parts`,
  `household_matches`. Its `read(evidence)` is the "investment engine's entry point" the contract's fault double patches
  (`monkeypatch.setattr(investment_tables, "read", raising)`).
- Changed: `documents/extraction.py`, `finance/investments.py`, `finance/provenance.py`, `app/static/investments.js`,
  `app/static/receipt.js`, `app/static/document_v2.js` (only the call that passes a Find helper), `scripts/statement_diagnose.py`,
  `core/answers.py`, `evals/*`, docs; new migration `library/migrations/085_investment_printed_price.sql`. **Not changed:**
  `table_engine.py`, `pay_tables.py`, `paystub_tables.py`, `charge_tables.py`, `bill_tables.py`, `item_tables.py`,
  `receipt_tables.py`, `bill_split.py`, `native_values.py` (its `anchor_rows` investment branch stays for unit use; Record never
  calls it for this kind), `pdf_layout.py`, `documents/donations.py`.

### P2 Contracts
```
HoldingColumn(id, align, edge, extent, zone, labels: [heading words], label_words: [[word ids]], kind: "amount"|"integer"|"text")
Joined(line_id, word_ids, text)                                    # a wrapped name, CUSIP line, "Dividends reinvested" (FR-180)
HoldingRow(page, table_id, row, line_ids, word_ids, label, label_word_ids, symbol: str|None, symbol_word_ids,
           cells: {column_id: Token}, joined: [Joined], section: str|None)
Section(table_id, title_line_id, title, total: Anchor|None, row_ids)
Anchor(page, line_id, word_ids, kind, tokens: {column_id|None: Token}, order: int, label: str)
    # kind: ending_value | holdings_total | cash | accrued_interest | beginning_value | flow | change_in_value | information
    #       | section_total | other_total ; flow carries direction "in"|"out" from its word (FR-184)
HoldingTable(id "page-<p>-holdings-<n>", pages, label_column, symbol_column|None, columns, rows, headings, sections, total: Anchor|None)
OtherTable(id, kind: "activity"|"balance_by_source"|"allocation"|"income"|"realized_gain"|"household"|"other", pages, line_ids, rows)
SummaryBlock(line_ids, anchors, columns: [column ids], heads: {column_id: [words]})
KeyLine(page, line_id, last_four)                                  # FR-193: "account number|no.|#" + masked digits
Unplaced(page, line_id, text)
HoldingReading(tables, other_tables, anchors, blocks, keys, unplaced, pages_without_tables, line_pages, preamble_pages)

Roles(table_id, roles: {column_id: "quantity"|"price"|"value"|"cost_basis"|"gain"|"other"},
      decided_by: {column_id: "product"|"sum"|"arithmetic"|"heading"|"single"|"guess"}, per_100: {row id: bool})
Guess(kind: "value_column"|"cost_column"|"holdings_table"|"unclassified_row", page, table_id|None, text)
Holdings(reading, roles, candidates, adapted, guesses, notes, engine_pages, line_pages, lines_of, summary: Summary,
         cash_apart: Anchor|None, raw, base, evidence, maps, prepared)
Summary(ending: Anchor|None, ending_others: [Anchor], holdings_total, accrued, cash_anchors, block: SummaryBlock|None,
        this_period: column_id|None, sections: [Section])
AccountParts(parts: [(first_line_id, last_line_id, last_four, pages)], certain: bool, reason: str|None, household: OtherTable|None)
```
Money stays `Decimal` tokens until `core/money.to_minor`; positions are floats, money never is. Serialization for determinism:
`json.dumps(dataclasses.asdict(x), sort_keys=True)`; every list is sorted by page, y, x, ids.

### P3 The holding reader (FR-178 – FR-181, FR-185), `holding_tables.read(result, keep=None, prepared_pages=None)`
Only `embedded_text` pages with a saved layout are read. Per page: `PageView`, `tokenize_page`, `split_tails`.

**Token rules (FR-178).** A token ending in `%` is never money. A date token (`08/15/2030`, `10/15/2026`) is never money. A number
followed in its own run by `shares`, `sh`, `units` is a quantity (label text when in the label). Inside the label, a ticker, a
CUSIP (9 characters, letters and digits), a rate (`4.25%`) and a maturity date are label text (they sit left of every amount
column, or inside the label run). A footnote mark joined to an amount (`1,423.94*`, `†`, `‡`, a trailing letter `a`–`e` after a
digit only when the column's other values carry no letter) is stripped from the amount and kept as label text of the row.

**Anchors (FR-181).** The label is the text before the line's first amount token in an amount column, cleaned: lower case; `&` →
`and`; `$`, `:`, dot leaders and percent tokens removed; whitespace collapsed. It is an anchor when it **fully** matches one phrase
of `ANCHOR_WORDS`, or two or more joined by `and` / `,` / `/` (`Dividends & Interest`, `Gain/Loss`), longest phrase first
(`accrued interest` before `interest`, `total account value` before `account value`, `change in value` before `value`). Kinds and
words are the spec's FR-181 lists verbatim; `total` alone and the holdings-total phrases are `holdings_total` only when printed
directly under a holding table's last row or section total (else `other_total`); a `Total <words>` line whose words equal the open
section's title is `section_total` (FR-180). Flow direction: `withdrawals`, `distributions`, `transfers out`, `fees`, `charges` are
out; the rest in. A `cash` anchor exists only outside every holding table (P3 "Tables" below). The plan may add synonyms the
generator finds; every word list is documented in `docs/documents.md`.

**Account key lines (FR-193, G10).** `KEY_WORDS = ("account number", "account no.", "account no", "account #")`, whole words,
anywhere on the line (so `Linked Account Number XXXX-1111` is a key line), followed by an optional gap (`:`, `#`, dot leaders)
and an account value read as `bill_split.key_of` reads an account (digits, hyphens, masking characters; at least four digits; last
four). A bare `Account XXXX-1111` is **not** a key line (SC-182 step 5).

**Line classes**, first match wins (FR-185: every label-and-amount line on a text page ends in exactly one):
1. **Activity line** (A3): the line's first token is a date → a row of an `activity` other table (FR-185, OD-3).
2. **Anchor** (above), including summary-block lines with two amounts (each amount kept with its column).
3. **Row candidate** (FR-178): text at its left and an amount token after the label, no date at its start.
4. Everything else with no amount is text: headings, header lines, prose, section titles, wrapped label lines, other-table titles.

**Columns (FR-179).** Amount tokens of the candidates and anchors group by `choose_alignments` with `ALIGN` (phase 1 FR-04) and the
support rule (two tokens in the column, or one under a heading label). **G11:** an anchor's amount in the same column directly
under a one-row table also supports the column (IN-MULTI page 3: `SYSP` and `Total Account Value 5,250.00` at r 400, plus its
heading). Whole-number columns are `kind="integer"`. A text column right of the label whose cells are all 1 – 6 capital letters
or a CUSIP is the **symbol column** (`Symbol`, `Ticker` heading or none). Headings (one or two text-only lines directly above the
first row, or one run over several zones; `heading_runs` / `heads_above`) label the columns; their wording is never required. A
next page whose rows fit the same column edges within `MAX_OFFSET` continues the table, with or without a repeated heading
(IN-BROK-2P).

**Tables, sections and joined lines (FR-180, FR-183, FR-185).** A holding table is a run of row candidates sharing its column set,
from its first row to the first `holdings_total` or `ending_value` anchor in its value-bearing columns (that anchor closes it; a
`section_total` does not). A text-only line directly above a group of rows inside the table (or directly above its first row) is
a **section title**; the next `Total <title>` closes the section. A text-only line directly under a row (12 pt, above the next
row or total) joins that row (`ADMIRAL SHARES`, a CUSIP line); a cash-word line **between** a table's first row and its closing
anchor, with an amount in the value-bearing column, is a row (`Cash & Sweep`, `Money Market Sweep`), never a cash anchor. A run of
rows under a text-only title whose words are in `OTHER_TABLE_TITLES` (`balance by source`, `by source`, `source`, `asset
allocation`, `allocation`, `by asset class`, `income summary`, `realized gain`, `realized gains`, `activity`, `transactions`) is a
**titled run** of that kind (its `Total` line closes it like a holdings total). An `activity` run (dated rows) is always an other
table. Every other run of rows, titled or not, is a **candidate** table: titled runs still compete in P4 (FR-183, SC-174 d needs
Balance by Source to compete); the title only gives the kind of a candidate that loses.

**Preamble (FR-193).** When the file prints two or more account key lines, the pages before the first key line are the
preamble: their row runs are one `household` other table, never holdings (IN-MULTI page 1).

**Unplaced (FR-185, G13).** On a page holding a holding table, a line with an amount token outside every column (a lone stray at
r 605) and not an anchor is `Unplaced(page, line_id, text)`. A page with layout and no candidate table goes to
`pages_without_tables`; its lines are never unplaced. **Accounting:** `rows + joined + anchors + other-table rows + unplaced` equals
the page's label-and-amount lines; SL-01 asserts it on every engine fixture with a helper that recounts from the saved words.

### P4 Roles, tables and summary amounts: `finance/investment_tables.py`
**Targets (FR-182 b).** From the part's anchors: the printed holdings total; the ending value less accrued interest; and, per cash
anchor outside every table, the ending value less accrued interest less that cash amount.

**Roles per candidate table, in order (FR-182).**
- **(a) product.** Columns q, p, v where, on every row printing all three, `q × (p − ½·up) − ½·minor ≤ v ≤ q × (p + ½·up) +
  ½·minor` (q exact, `up` one unit in the price's last printed place, `minor` the currency's minor unit), or the same with
  `q × p / 100`, decided **per row** (per share first; per 100 only when per share fails), and at least one row prints all three.
  `Decimal` only. **G1** (which of the pair is q): a heading in `QUANTITY_HEADS` (`quantity`, `qty`, `shares`, `units`, `par`,
  `face`; whole words, so `Unit Price` is not one) or `PRICE_HEADS` (`price`, `unit price`, `share price`, `nav`) decides; else the
  column whose every value prints two or more decimals is p when the other has a value with fewer than two (IN-BROK-NOHEAD: `40`,
  `25` → that column is q); else the left one is q. **G18:** when several triples hold, the triple whose v also satisfies (b) wins;
  else the one whose v is the minuend of a (c) relation; the other triple's middle column is a unit cost (`other`) and its third
  column is left to (c).
- **(b) sum.** A column whose amounts add up exactly to a target.
- **(c) cost and gain.** Two other amount columns c, g with `v − c = g` exactly on every row printing all three: the column holding
  a negative amount is the gain; else `COST_HEADS` / `GAIN_HEADS` headings; else the left one is the cost basis with
  `Guess("cost_column")` and the note `Page N: the cost basis column was taken as the left of the two that make the gain.`. With no
  gain column, a column is cost basis only under a `COST_HEADS` heading (`cost basis`, `cost`, `total cost`, `basis`, `adjusted
  cost`). A column where q × it = the cost basis (product rule as (a)) is a unit cost: `other`.
- **(d) heading.** Headings break a tie and are the only guide when (a) – (c) decide nothing (IN-BROK-C1, G19: quantity and price
  by `QUANTITY_HEADS` / `PRICE_HEADS`, value by `VALUE_HEADS` = `market value`, `value`, `current value`, `ending value`,
  `balance`, `total value`, `amount`; G21).
- **(e) single.** One amount column is the value.
- Two columns satisfying (b), no heading deciding: the right-most is the value, `Guess("value_column")`, note `Page N: two printed
  columns add up to the account total; the right-most was taken as the value.` (IN-TWIN).
- Every other column (prior value, `% of account`, yield, estimated income, unit cost) is `other` and never money. A candidate
  with no value column is an other table.

**The holdings table among candidates (FR-183).** Candidates whose value column satisfies (b) — and any candidate when only one
exists — compete: the one with an (a) triple wins; else the one the model's holding rows cite (decided in Record per part,
`choose(holdings, cited_line_ids)`); else the first in reading order with `Guess("holdings_table")` and the note `Page N: more than
one printed table adds up to the account total; the first was taken as the holdings.`. Losers become other tables (their kind
from their title, else `other`). A part may hold several holding tables (sections over pages, IN-BROK-2P continuations count as
one); tables not competing for the same target are all holdings.

**The summary block (FR-184).** Consecutive anchor lines of kinds beginning, flow, change and ending form a block. With two
amount columns, the this-period column is the one headed `this period`, `current period`, `this statement`, `month` or
`quarter`; else the left-most (IN-BROK-ODD, IN-BROK-ONECOL); the other column is `other` (no value comes from it). Each block
anchor's value is its token in that column. Signs: printed minus or parentheses; an unsigned out-flow is money out.

**Summary amounts (FR-187).** Ending value: the ending-value anchors of the part in reading order, the first on the part's first
page, else (a first page with none, as IN-MULTI's preamble) the first in reading order (block anchors taken in the this-period
column); others with a different value go to `ending_others` and the note `The
ending value is printed as A and B; A, the first on page N, was used.`. **Cash printed apart (OD-9):** the first cash anchor
outside every holding table such that `Σ table holdings ≠ ending − accrued` and `Σ table holdings + cash = ending − accrued`;
recorded as a holding (P5); otherwise every cash anchor is information.

**Guesses** carry `kind`, page, table id and the note text; notes are record notes, never issues (OD-8).

**Adapter.** As `receipt_tables.adapt_base` / `adapted_table`: each holding table → `SimpleNamespace(id, page, pages,
source="holding_engine", header_rows, rows, roles, spans)`; each row → `(id "<table>-row-<r>", line_id, line_ids, cells, label,
symbol, per_100, page)`; cell 0 the label (symbol words excluded), then one cell per column; `roles` maps cell index → role.

**`read(evidence)`** = `holding_tables.prepare` + `holding_tables.read` + roles on the whole file + `account_parts`.
**`for_lines(holdings, line_ids, preamble_pages)`** re-reads the part **on its own lines only** (`holding_tables.read(evidence,
keep, prepared)`) and decides tables, roles, summary, cash apart and guesses from the part's own rows and anchors, exactly as
`receipt_tables.for_lines` does after its CR fixes; pages of the part with no table of its own go to `pages_without_tables`.
**`account_parts(holdings, lines)`** (FR-193, P9) and **`household_matches(holdings, part, ending)`** (the preamble's per-account
values) are pure.

### P5 Record: `extraction.anchor_holdings(header, rows, part, evidence, lines)`
Mirrors `anchor_items`. Returns `(header, rows, cell_references, summary_references, holding_flags, notes, guesses)`.
- **Copy (FR-186).** For each engine row a model holding cites (any of its `line_ids`): `amount` (value), `quantity`, `price`,
  `cost_basis` from the cells of their role columns (a blank cell stays blank; quantity as printed text). Description, identifier,
  instrument class, rate and maturity are the model's, cited; identifier, rate and maturity keep today's rule (printed in the cited
  lines, which now include the joined lines). Evidence: every line of the row (row line, joined lines), FR-192.
- **Matching (FR-186).** A model holding takes the first engine row among its citations. A second model holding on the same row:
  left out with `"<desc>" is printed under "<row label>", so it was kept with that holding, not as a holding.` when it cites only a
  joined line, else `Two holdings were read from the printed line "<label>"; the first was kept.` (G15). A model holding citing an
  anchor or total: left out, `"<desc>" is a printed total, not a holding; it was left out.`, except a cash anchor recorded as cash
  printed apart, which it names (class kept as `cash`). A model holding citing no engine row: kept only when its value is printed
  in its cited line (`printed_in`), with `"<desc>" isn't in the printed holding columns, so its amounts are the reading's.`, and the
  unplaced note of the line it cites is dropped (SC-175 d: no unplaced note for y 456); else
  left out with `The holding "<desc>" isn't printed with its value in the line it cites, so it was left out.` (**G23:** no valueless
  holding is created). An engine row no model holding took is added in printed order: description its printed label (label column
  only, wrapped lines joined), identifier the symbol column's cell when the table has one (**G9**: printed, so it keys `id:SYGC`),
  class `other`, note `Page N: the printed holding line "<label>" wasn't classified, so it was recorded with its printed name.`,
  `Guess("unclassified_row")`. A cash anchor recorded as cash printed apart is added last: description its printed label, class
  `cash`, value its amount, evidence its line, flag `cash_apart`.
- **Activity (OD-3).** Activity rows keep the model's values with today's citation checks (they cite activity lines, which are in
  no engine table, so `read_form`'s `unchecked` never skips them).
- **Summary (FR-187).** `header.ending_value` is replaced by the part's ending anchor's printed amount citing its line, and
  `summary_references["ending_value"]` is its cell reference (the word in the this-period column). With no ending anchor the
  model's stays with today's checks. Notes for repeated values as P4.
- **Flags for normalize** (`holding_flags`): per kept holding its `per_100`, `cash_apart`, `engine` (copied), its section id; and
  per part `holdings_total`, `accrued_interest`, `block` (beginning, signed flows, change, ending in the this-period column),
  `sections` (title, total text and value), `household` (matching preamble values).

### P6 Run, read and storage
- **P6.1 Run.** For `document_type == "investment_statement"` with at least one `embedded_text` page with layout, `run` calls
  `holdings = investment_tables.read(evidence)` once inside `try`; on any exception `log_failure(log, "holding table read", exc,
  run=run_id)` (no document text) and `holdings = HOLDINGS_FAILED`. Parts: `self.investment_parts(run, parse, lines,
  split_notes, holdings)` (P9). **No per-part `Classification` for this kind** (C-model-calls): `kinds` is the file's
  classification repeated per part.
- **P6.2 Read.** A `holdings=` keyword beside `items=`. For an investment part with a text page:
  `part = investment_tables.for_lines(holdings, ids, preamble)`; `from_holdings = bool(part.engine_pages)`; `suppressed = True`;
  `tables = holdings_tables_of(tables, part, ids)` (every `pdf_text` table dropped on every page, OD-1, C-no-grid; vision tables of
  scanned pages kept); `layout_notes = pay_layout_notes(evidence, part, lines, layout_pages)`; `extract(…, suppressed=True)` with
  `holding_engine` tables in `engine_tables` and in `paystub_table_context`'s source map and roles, so the row question says the
  application copies the amounts from the cited cells. The `anchor_holdings` branch runs before the generic branch; the generic
  `anchor_summary` / `anchor_rows` branch is skipped for `investment_statement` on **every** path (engine, no table, failure, no
  layout, scan): `tables` there are only vision tables, and the branch condition gains `classification.document_type !=
  "investment_statement"` (OD-1, FR-190, C-no-anchor-rows). **D-P6:** this includes a scan's vision tables, and changes
  nothing there: `anchor_summary` and `anchor_rows` index only tables whose `source == "pdf_text"` (`native_values.py:34`, `:86`)
  and a `VisionTable` has no `source` (`receipt_schema.py:54–57`), so on a scan today both return the model's values unchanged.
  Skipping the branch keeps scans exactly as before (FR-195) and meets FR-190 "on any page" and OD-1.
- **P6.3 Fallbacks.** A text page of the part with no holding table: the model's values with today's citation checks plus
  `NO_HOLDING_TABLE = "Page {page}: no holdings table was found in the printed columns, so its amounts are the reading's; check
  them."` (a record note). `HOLDINGS_FAILED`: every part read like a scan with `HOLDINGS_FAILED_NOTE = "The holdings couldn't be
  read from the printed columns, so the reading's amounts were used; check them."`, the file not split; as the other engines do on
  failure (`extraction.py:5474–5479`), `suppressed = True` and `tables = without_printed_tables(tables)`, so no reader table reaches
  the model or the "native table row(s)…" check (`:5603–5607`). The same holds for a text part with no holding table. A reading without layout:
  read like a scan, no page note (SC-179 step 3).
- **P6.4 Notes, guesses, checks (G14).** `part.notes`, unplaced notes (`Page N: a printed line wasn't placed in any column, so it
  wasn't recorded: "<text>"`), C4 notes, `NO_HOLDING_TABLE`, `HOLDINGS_FAILED_NOTE`, the split note and `anchor_holdings`' notes
  go to `reading["record_notes"]`, never `notes` (review issues). `publish` stores, for `investment_statement`,
  `record["details"]["notes"] = record_notes` and `record["details"]["guesses"] = guesses` beside `record["notes"]`; they live in
  the run's `result_json` (`normalized`, or `segments[i].normalized` for a split file) with `cross_checks`. C-note reads
  `normalized["notes"]`, C-guesses `normalized["details"]["guesses"]`, C-checks `normalized["cross_checks"]`. SL-07 also returns
  them on `Investments.valuation(id)["notes"]` for the page.
- **P6.5 Version.** `EXTRACTION_VERSION = "typed-extraction-v60-investment-engine"` (SL-04), so older readings aren't reused.

### P7 Normalize, checks and the holdings store
- **P7.1 Price (FR-188, every reading).** In `investment_rows` the price goes through `bill_tables.printed_rate(text.replace("$",
  ""), currency)` (magnitude): `price_minor` half up; `price_text` the printed text when not whole minor units; never the "more
  precision" issue. A text that is no number keeps today's `money` path (its issue). C1 uses the printed text.
- **P7.2 Checks (FR-189)** on the copied values, in `investment_rows` with `holding_flags` (absent on scans: today's sum check only,
  counted once):
  - **C1** per engine holding printing quantity, price and value: the FR-182 (a) range per share, or per 100 when `per_100` or the
    class is in `TERM_CLASSES` (bond, Treasury, CD). Holds → `cross_checks += 1`; else the issue `Holding N (name): quantity ×
    price makes X – Y, but its value is V.` with X, Y the range bounds rounded outward to the minor unit (**G16**: SYGC in
    IN-BROK-C1 gives `3,002.37 – 3,002.63`), formatted with `format_minor`.
  - **C2** (a) when a holdings total is printed: Σ holdings without `cash_apart` = total (+1), else `Holdings add up to X, but the
    printed holdings total is Y; a holding may be missing or misread.`; (b) Σ all holdings (+ accrued interest when printed) =
    ending value (+1), else today's wording `Holdings add up to X, but the ending value is Y; a holding may be missing or
    misread.`, naming what was added when cash apart or accrued interest is in X: `Holdings, cash and accrued interest add up to X,
    …` (only the terms present). (b) is today's check, so it never counts twice.
  - **C3** when the block prints beginning, ending and a change: beginning + Σ signed flows + change = ending (+1), else `The
    account summary doesn't add up: beginning value B, money in and out F and change in value C make X, but the ending value is
    Y.`.
  - **C4** per section with a total: Σ section holdings = total (+1), else a record note `Total <title> is printed as T, but its
    holdings add up to S.` (a note, never an issue).
  - **Household** per FR-193 match: +1.
  - On engine parts no anchoring notes are raised (the generic branch never runs, P6.2).
- **P7.3 Storage (FR-188, OD-4).** `085_investment_printed_price.sql`: `ALTER TABLE investment_valuations ADD COLUMN price_text
  TEXT;` and `PRAGMA user_version=85;` (every step must record its number, `library/storage.py:149–152`), nothing else (no `UPDATE`,
  `INSERT`, `DELETE`; the SC-185 step 3 test allows the `PRAGMA` line). `write_holdings` writes `holding.get("price_text")`.
  `Investments.holdings` (`:621`) selects `v.price_text` beside its other valuation columns, and `holding_view` returns it;
  `Investments.get` returns it with each holding (SC-176 step 5: "the price as the server sends it"). `investment_rows` takes
  `holding_flags=None`, so `tests/test_investments.py`'s direct calls run unchanged.
- **P7.4 FR-194 and stable rows in `write_holdings`.** Order per reading (one transaction, deterministic, candidates by id):
  1. Exact matches: each reading holding whose `holding_key` exists in the account (today's rule, any source).
  2. **Key moves** for the rest. Candidates are the account's holdings with `source='statement'`, `archived_at IS NULL`, a key
     starting `id:` or `name:`, and `normalize_name(name)` equal to the reading's; a reading with an identifier takes candidates with
     `identifier IS NULL`, one without takes candidates with an identifier (**G5**). Holdings matched in step 1 or by an earlier move
     of this reading are excluded. Hand-entered (`manual:` keys, `source='manual'`) and confirmation holdings are never candidates
     (they change only by editing or by their own documents, `:969`, `:1305`). Exactly one candidate → it is that holding (id,
     corrections, lots and history kept) and its `holding_key` and `identifier` become the reading's (FR-194 a, on every reading
     date). Zero, or two or more → a new holding (today's insert).
  3. **Values in place (FR-197, SC-186).** For each listed holding, the `(account_id, holding_id, as_of)` value row
     (`investment_valuations_point`) is updated in place when it exists (value, quantity, price, `price_text`, cost basis,
     `source='statement'`, document, blob, run, `review_status='proposed'`, `updated_at`), else inserted; then the date's statement
     or quote value rows of every holding this reading didn't write **with a value** are deleted (a holding listed without a value
     loses its old row for that date, as today, `investments.py:1152`, `:1167`). So Extract again keeps every row id and `created_at`
     (today's delete-and-reinsert gives new ids, which SC-186 forbids). `reapply_holding` on every holding written (today).
  4. **Held:** every non-manual holding of the account not written by this reading whose `latest_corrections` has `value
     <period_end>` gets the issue `Your change to NAME (value on YYYY-MM-DD) wasn't applied: this reading doesn't list that holding.
     Check the holdings and make the change again.` (NAME the stored name). `write_holdings` returns these; `publish_statement`
     writes `validation_json = issues + held` and returns `held`; `publish` appends them to `record["issues"]` for the saved result.
     The correction row stays (history); it applies again and the issue goes when a later reading of that date lists the holding
     (steps 1 – 3 run again on every reading). A correction is applied only by holding id, never to another holding.
  5. `publish_statement` writes each listed holding's id into its entry of `record["holdings"]` (`holding_id`), so the saved
     normalized result names the holding it wrote (P8).
  6. `kept_reviewed` returns before any of this (today), so a decided statement is never rewritten.

### P8 Evidence and Find (FR-192)
No evidence-link rows for investments (the `financial_evidence_links` CHECK has no investment type, and SC-185 allows one additive
column only). Instead:
- Each engine holding's `locator` (in the normalized result) is `{"line_ids": [row line, joined lines…], "quotes": […],
  "cells": {"value": ref, "quantity": ref, "price": ref, "cost_basis": ref}}` (`native_values.reference` shapes,
  `source="pdf_text"`); `result["rows"][i]["cell_evidence"]` carries the same references (as receipts).
- `provenance._extraction`, for `investment_valuation` rows, first picks the run result part the value came from: for a split
  file, the segment whose `publication_json` entry has this value's id (`run["publication"]["segments"][i]["id"]`), its
  `result["segments"][i]`; else the top level. Field `value` aliases that part's header `ending_value` (beside `total` →
  `invoice_total`), so `?field=value` returns the part's ending anchor's lines and `summary_cell_evidence` cell (account 2222 cites
  `5,250.00`, never part 0's `18,000.00`). For a holding's value row (`holding_id` not null) and for `holding` records (via the
  holding's newest statement value row's run), the part is the segment whose publication `account_id` equals the row's
  (`investments.py:1146`); its normalized holdings are searched for the entry whose `holding_id`
  equals the holding's (P7.4 step 5; never by key, which a later reading may move); its locator gives `lines` and, by `field`
  (`value`, `quantity`, `price`, `cost_basis`; default `value`), `cells`. `Investments.valuation(id)["notes"]` takes the same part.
- SL-07's page: the document page's investment record lists the statement's holdings with a Find button each and Find on the
  value, through the existing provenance-to-highlight path (`document_v2.js:641–650`, passed into `renderInvestmentRecord` as a
  helper). `Investments.valuation(id)` adds `holdings` (`[{holding_id, value_id, name, value, price_text}]` for that date) and
  `notes` (P6.4).

### P9 Several accounts in one file (FR-193, OD-2)
- **Rule (`account_parts`)**, on text pages in order, only when the file prints two or more key lines:
  - Pages before the first key line are the preamble (P3).
  - A page printing two different last fours → **uncertain**.
  - A key line opens a block at its page; a page without a key line continues the open block.
  - Consecutive blocks with the same last four merge when at most one has an ending-value anchor or their ending values are equal
    (a continuation page that reprints the account number is one account); otherwise **uncertain** (IN-MULTI (ii)).
  - Non-adjacent blocks with the same last four, or a block with no holding table or no ending value → **uncertain**.
  - Two or more blocks remaining, none uncertain → a certain split.
- **Parts and segments.** Part 0 starts at the file's first line (it holds the preamble's lines: G10, part 0's summary may cite a
  page 1 header; part k ≥ 1 cannot); part k starts at the first line of its first page. Each part's account is the last four of
  the part's **first** key line (`record["last_four"]` is that printed value; the model's reference is not used for a split part;
  a user's split of IN-MULTI-UNSURE gives page 3's part `2222`, not the `Linked … 1111` printed below it). Segments are saved
  by `save_segments` as for bills (n ≥ 2 rows; none for one part).
- **`investment_parts(run, parse, lines, split_notes, holdings)`**: the user's split (`user_split`) wins and raises no issue
  (bills FR-130); a stale one adds today's "How you split this file no longer matches…" note. Else a certain split gives its parts;
  an uncertain one gives one part and the review issue `This statement may hold more than one account (accounts ending A and B on
  pages P); its holdings were read as one account. Check them.` (in that reading's `notes`). `HOLDINGS_FAILED` or no text page →
  one part, no issue.
- **Notes.** In `record`, `:5657` today adds `SPLIT_NOTE` to the review notes of every split that is no pay stub or bill; it changes to
  exclude `investment_statement` too, so a split investment part never gets it; it gets
  `INVESTMENT_SPLIT_NOTE = "This file holds N accounts, so each was read as its own statement."` as a record note (C-note facts:
  split, two accounts). A split the user made or confirmed gets none.
- **Household cross-checks.** Per part, a preamble row whose label prints the part's last four and whose value equals the part's
  ending value adds one to the part's `cross_checks` (P7.2).
- **Segments view.** `extraction.split` labels segments of an investment file (the document's latest succeeded extraction run's
  `document_type` is `investment_statement`) `kind: "investment_statement"` with no record join
  (the API shows 2 segments, not confirmed). `retire_segments` is unchanged: investment values are never retired, so a split later
  read as one keeps each account's value by account and date (contract "Split, then read as one").

### P10 The page (SL-07)
- `investments.js` `investmentHoldings`: the price cell shows `holding.price_text` as sent when present, else today's money cell.
- `receipt.js` `renderInvestmentRecord`: the valuation's notes (muted list, as `doc2-notes`), its holdings with Find, Find on the
  value. No money work in JS. Run the `ui-ux-pro-max` check before the edit; `docs/ui.md` "Screen rules" win.

### P11 The `investment` diagnose mode (FR-201)
`scripts/statement_diagnose.py <file> investment` → `investment_section(result)`; prints `temporary folder: <path>` **inside** the
`with` block (the `receipt` mode prints it after; not changed here), then per page: holding tables (each column's edges and zone as
whole percents of page width, `NN%`, so no fixture amount such as `7.9%` can print; role, `decided_by`), counts of rows, joined lines, sections, anchors by kind, other tables by kind, unplaced lines;
C1 – C3 `yes` / `no` / `not printed` worked out from the engine's values; guesses by kind; `N accounts: pages …`. Shapes and counts
only, through `shape` / `masked`. No model. The test sets `TMPDIR` to a fresh `tmp_path` folder, strips the folder line before
scanning for forbidden strings, and asserts the folder is gone.

### P12 Generator and evals (FR-198, FR-199)
- **`evals/investment_pdf_layouts.py`** (new): `make(seed, index, **choices)` → positioned items and the expected answer from the
  inputs (holdings with description, quantity text, price minor and text, value, cost basis, class; ending value; cash apart;
  accrued interest; parts with pages; expected guesses), covering every FR-198 variation. A headless table never prints price left
  of quantity with every quantity at two decimals (G1's rule can't tell them apart; R2). `tests/investment_engine_generator.py`
  re-exports it with `SEED`.
- **`core/answers.py`**: `DOCUMENT_TYPES` gains `investment_statement`; `CRITICAL["investment_statement"] = ("institution",
  "period_end", "currency", "ending_value_minor")`; `ROWS["investment_statement"] = ("holdings", ("description", "quantity",
  "value_minor"))` — the normalized record's own names (`extraction.py:3469`, `:4279`), so `kind_of` treats the two amounts as money
  (`answers.py:61–69`) and `consistent`'s required `description` column holds (`:147`). The normalized holding keeps its `name`
  key; `evals/graders.py` `grade` (`:533`) reads a row column through `ROW_ALIASES = {"investment_statement": {"description":
  "name"}}`, so no record shape changes. `ANSWERS_FORMAT` stays `home-manager-answers/2` (**G22**: additive; /1 and /2 files read
  as before). `Answers.document_type`'s `Literal` (`answers.py:119`), which doesn't read `DOCUMENT_TYPES`, gains
  `investment_statement`; `LABELS` gains `ending_value_minor` ("Ending value"), `quantity` ("Quantity") and `value_minor`
  ("Value"). Donation unchanged.
- **`evals/synthetic.py`**: `INVESTMENT_SEED = SEED + 5`; IN-BROK, IN-401K, IN-BOND, IN-MULTI shapes appended after the 64 (68),
  `native_pdf`, tag `aligned`; IN-MULTI's answer lists one answer per account as split cases do (G20: one `documents` entry).
- **`evals/run.py`** `investment_table_readers(case, answers, evidence)`: runs `investment_tables.read` and `account_parts` with no
  model for text-PDF investment statements; counts `documents`, `holdings`, `exact`, `left_out`, `checkable`, `checks_held`,
  `products_held`, `with_issues`, `unplaced`, `failed`, `files_split`, `split_right` and shares; a raising engine counts `failed`.
  `evals/graders.py` `INVESTMENT_GUESS_KINDS = investment_tables.GUESS_KINDS`; `evals/report.py` `INVESTMENT_TABLE_READERS =
  ("engine",)`, `investment_table_summary`, guesses by kind, `allowed_keys` gains `investment_tables`, the new count keys and `set(INVESTMENT_GUESS_KINDS)` (as the bill and receipt kinds,
  `evals/report.py:415`).

### Decisions taken in this plan (contract gaps; none changes an expected value of the contract)
- **G1** quantity vs price of a product pair: headings; else the all-two-decimals column is the price when the other isn't; else the
  left is the quantity (P4).
- **G3** `cross_checks` counts as the contract's C-checks: one per C1 row, one per C2 comparison, one for C3, one per C4 section,
  one per household match (P7.2).
- **G5** the reverse move matches a stored identified holding by normalized name (P7.4).
- **G9** an unclassified row's name is its label column text; its identifier is the symbol column's cell when printed (P5).
- **G10** key words exclude a bare `Account`; part 0 holds the preamble's lines and may cite them (P3, P9).
- **G11** a one-row table's column is supported by its heading or the anchor amount under it in the same column (P3).
- **G12** an unsplit multi-account file's values are whatever P4 gives; not asserted (contract).
- **G13** a lone stray amount is an unplaced line with a note (P3).
- **G14** notes, guesses and `cross_checks` live in the run's normalized record (`notes`, `details.notes`, `details.guesses`,
  `cross_checks`), and the valuation API returns the notes (P6.4).
- **G15** note wordings as written in P4 – P9; tests check the facts the contract names.
- **G16** C1 range bounds are rounded outward to the minor unit (P7.2).
- **G17** `anchor_rows` keeps its investment branch; `tests/test_layout_consumers.py` unchanged (P1).
- **G18** with two triples, the one whose value column adds up wins; the other's middle column is a unit cost (P4).
- **G19** when (a) fails on a row, quantity and price come from headings; without headings they are `other` (P4).
- **G20** IN-MULTI is one eval document with `files_split` / `split_right` (P12).
- **G21** value heading words are `VALUE_HEADS` (P4).
- **G22** the answers format stays `/2` (P12).
- **G23** a model holding citing no engine row and no printed value is left out with a note, no holding created (P5).
- **D-P1** no per-part `Classification` for investment parts (C-model-calls) (P6.1).
- **D-P2** a split part's account is its printed key's last four, not the model's reference (P9).
- **D-P3** same-key blocks merge when their ending values agree or only one prints one (P9).
- **D-P4** key-move candidates are only statement holdings that aren't archived; hand-entered and confirmation holdings never move
  (P7.4).
- **D-P5** holding provenance comes from the run's normalized result part, matched by the holding id written into it (P7.4, P8).
- **D-P6** the generic `anchor_summary` / `anchor_rows` branch never runs for this kind, scans included; a no-op on scans (P6.2).
- **D-P7** holding value rows are updated in place, so ids and `created_at` survive Extract again (P7.4, SC-186).

## Error handling, idempotency and recovery
- Holding engine exception: `HOLDINGS_FAILED` for the whole file (FR-191), `log_failure` with the run id only; every part read like a
  scan; no split.
- Roles undecided: a guess and a note (FR-182, FR-183). Unplaced and unclassified rows: notes (FR-185, FR-186). Issues from this
  feature: C1 – C3 failures (FR-189), an uncertain split (FR-193), a held correction (FR-194); nothing else (OD-8).
- A failing summary or rows question publishes nothing (one transaction per run, `:5387`); Extract again gives exactly a clean
  run's records. Restart after reading and before publishing re-reads (`recover`, unchanged). Duplicate capture is one file; two
  Extract requests are one run (queue dedupe, unchanged).
- Determinism (FR-197): sorted by page, y, x and ids; no set iterated into output unsorted; guesses and notes in reading order; FR-194
  candidates by holding id.

## Privacy/security and migration impact
- No model or network call is added; `no_network` stays autouse in every new test module.
- `log_failure` carries the exception type and run id only; the diagnose output prints shapes and counts only (SC-189's list).
- **One migration** `085_investment_printed_price.sql`: one nullable `TEXT` column on `investment_valuations` and its
  `PRAGMA user_version=85`, no data change;
  existing rows keep it NULL (SC-185 step 3). It breaks two migration-listing pins (R-B1).
- Synthetic fixtures only. P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read; the diagnose mode and the
  donated-corpus eval are run by the user.

## Vertical slices
| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-178, FR-179 columns, FR-180, FR-181 word lists, FR-185 (other tables, activity, unplaced, accounting), FR-193 key lines and preamble; engine-level steps of SC-170 (shape, tokens, anchors, no unplaced), SC-171 step 1 columns (a – d), SC-172 step 1, SC-174 step 1 tables and anchors, SC-176 step 1 label tokens, SC-177 step 1 anchors, SC-179 step 4 activity table, SC-170 (e) stray, SC-182 step 5 key words | none (START_HEAD, clean tree) | `documents/holding_tables.py` (P3); `tests/investment_engine_fixtures.py` (every contract fixture, stub and EXP literal, Helvetica widths via `tests/bill_engine_fixtures.py`, the P-checks, the accounting helper, C-* helpers); `tests/test_investment_engine.py` | `.venv/bin/python -m pytest tests/test_investment_engine.py -q`; `.venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_bill_engine.py tests/test_table_engine.py -q` (unchanged) |
| SL-02 | FR-182 (a) – (e) with G1, G18, G19, per-row per 100, FR-183 candidates and the cited-table hook, FR-184 column and signs, FR-187 decision (ending value, repeats, cash apart), guesses, adapter, `for_lines`, `account_parts`, `household_matches`; engine-level roles of SC-170 (a, c, d), SC-171 (a – e), SC-173 (a – d), SC-174 (a – d), SC-176 (a, d), SC-177 (a – d), SC-178 (b, c), SC-182 step 1 parts and (i), (ii), UNSURE; plan-level: each part's tables and anchors lie only on its own lines, part 1's ending value is never 18,000.00 | SL-01 | `finance/investment_tables.py` (P4, P9 rule); `tests/test_investment_engine.py` | `.venv/bin/python -m pytest tests/test_investment_engine.py -q` |
| SL-03 | FR-188 (price rule for every reading, storage, API field), FR-194 (key moves, held corrections) in the data layer, FR-196 migration; SC-176 (b) SCAN-BROK and (c) unit, SC-185 step 3, SC-183 variant "Two candidates" (direct publish); plan-level FR-194 unit tests (`tests/test_investment_corrections.py -k unit`): name → id move keeps id, corrections and lots; id → name move (G5); two reading holdings of one name (one exact, one new; no move); a hand-entered CD and a confirmation holding of the same name are never moved (D-P4); value row ids and `created_at` are unchanged
by a second identical publish (D-P7); held issue added, kept in history, applied again and gone when listed again; a correction never lands on another holding; `kept_reviewed` writes nothing. Edits the two migration-listing pins as SC-184 allows (R-B1, resolved): 001 – 084 still exact, exactly one later file `085_investment_printed_price.sql` accepted, nothing else changed. | SL-01 (fixtures module) | `library/migrations/085_investment_printed_price.sql`; `tests/test_receipt_engine_record.py` (`:732–736`) and `tests/test_bill_engine_record.py` (`:869–875`), the two pins only; `documents/extraction.py` (`investment_rows` price via `printed_rate`, P7.1); `finance/investments.py` (P7.3, P7.4, `holding_view`); `tests/test_investment_corrections.py`; `tests/test_investment_engine_record.py` (SC-176 b, the reading-level unit test `test_sc176_c_unit_…` and SC-185 step 3); `tests/test_migrations.py` (a `085` test, as `test_084_…` `:981`) | `.venv/bin/python -m pytest tests/test_investment_corrections.py -k "unit or two_candidates" -q`; `.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc176_b or sc176_c_unit or sc185_step3" -q`; `.venv/bin/python -m pytest tests/test_investments.py tests/test_provenance.py tests/test_statement_assets.py tests/test_tax_lots.py tests/test_traces.py tests/test_investment_confirmations.py tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature -q` |
| SL-04 | FR-186, FR-187 (record), FR-189 C1 – C4, FR-190, FR-191 (one account), FR-192's locators, FR-195, FR-196 version, FR-197 (one account), G14 storage; edits the six version pins (version string only); SC-170 (a – f), SC-171 (a – e), SC-172 (a, b), SC-173 (a – d), SC-174 (a – d), SC-175 (a – d), SC-176 (a, d), SC-177 (a – d), SC-178 (a – c), SC-179 (1 – 4), SC-180 (a), SC-185 (1, 2), SC-186 for IN-BROK-STRAY, IN-TWIN, IN-BROK-CASH; the contract's duplicate-capture variant for IN-BROK | SL-02, SL-03 | `documents/extraction.py` (P5, P6, P7.2, `HOLDINGS_FAILED`, `NO_HOLDING_TABLE`, `holdings_tables_of`, `holding_engine` in `paystub_table_context` and `read_form`, generic-branch guard, version); `tests/test_investment_engine_record.py` | `.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc170 or sc171 or sc172 or sc173 or sc174 or sc175 or sc176 or sc177 or sc178 or sc179 or sc180_a or sc185 or sc186_single or duplicate_brok" -q`; `.venv/bin/python -m pytest tests/test_investments.py tests/test_statement_assets.py tests/test_investment_confirmations.py tests/test_provenance.py tests/test_layout_consumers.py tests/test_extraction.py tests/test_receipt_engine_record.py tests/test_bill_engine_record.py tests/test_bill_printed_total.py tests/test_bill_account_holder.py tests/test_vision_indent.py tests/test_dining_receipts.py tests/test_table_engine_record.py tests/test_paystub_engine_record.py -q` (unchanged apart from the six version pins) |
| SL-05 | FR-194 end to end, FR-197 for corrections; SC-183 Journey A (1 – 4), Journey B (1 – 4 incl. the fault-path re-read), variants (reverse move, decided statement, correction wins) | SL-04 | `tests/test_investment_corrections.py` (journeys); fixes in `finance/investments.py` / `documents/extraction.py` only if a journey fails | `.venv/bin/python -m pytest tests/test_investment_corrections.py -q`; `.venv/bin/python -m pytest tests/test_investments.py tests/test_provenance.py tests/test_tax_lots.py -q` |
| SL-06 | FR-193 in Record, FR-191 for a split file, FR-197 for IN-MULTI; SC-182 (1 – 5), SC-180 (b), SC-186 IN-MULTI; the contract's retry, duplicate-capture, restart, concurrent and split-then-one variants; plan-level: a correction on account 2222's SYSP stays on it after Extract again (and never reaches account 1111) | SL-05 | `documents/extraction.py` (P6.1 parts, `investment_parts`, no per-part classification, `record` split note, `split` kind label); `tests/test_investment_engine_record.py` | `.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc182 or sc180_b or sc186_multi or multi_retry or multi_duplicate or multi_restart or multi_concurrent or split_then_one or split_correction" -q`; `.venv/bin/python -m pytest tests/test_document_split.py tests/test_bill_split.py tests/test_paystub_split.py tests/test_receipt_segments.py tests/test_invoice_engine.py -q` (unchanged) |
| SL-07 | FR-192 (provenance, Find), FR-188 page, FR-185/FR-186 notes visible; SC-181 (1 – 3), SC-176 step 5, SC-170 UI | SL-06 | `finance/provenance.py` (P8); `finance/investments.py` (`valuation` holdings and notes); `app/static/investments.js`, `app/static/receipt.js`, `app/static/document_v2.js` (P10); `tests/test_investment_engine_record.py -k sc181`; `tests/test_investment_engine_browser.py`; `docs/ui.md` only if a described component changes | `.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc181 or sc176_step5" -q`; `.venv/bin/python -m pytest tests/test_provenance.py tests/test_investments.py -q`; `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_investment_engine_browser.py tests/test_investments_v2_browser.py tests/test_document_v2_browser.py -q` |
| SL-08 | FR-198, FR-201; SC-187, SC-189 | SL-06 | `evals/investment_pdf_layouts.py`; `tests/investment_engine_generator.py`; `tests/test_investment_engine_generator.py` (≥ 100 files through the real reader and Record with stubs from inputs; each variation asserted from the cases' choices; misses print seed, index and choices; byte-identical regeneration; `-k diagnose` runs the script as a subprocess with `-I`); `scripts/statement_diagnose.py` (P11) | `.venv/bin/python -m pytest tests/test_investment_engine_generator.py -q`; `.venv/bin/python -m pytest tests/test_receipt_engine_generator.py tests/test_bill_engine_generator.py -q` (unchanged) |
| SL-09 | FR-199, FR-200; SC-188; edits the `tests/test_evals.py` 64-case assertions per SC-184 | SL-08 | `core/answers.py`, `evals/synthetic.py`, `evals/run.py`, `evals/graders.py`, `evals/report.py`, `evals/README.md` (P12); `tests/test_evals.py`; docs: `docs/documents.md` (new "Investment holdings from the printed columns" after "Receipt and invoice lines from the printed columns", every word list and rule P3 – P9), `docs/planning.md` "Reading statements", `docs/money.md` "Corrections" (Holdings: key moves, held), `docs/evals.md` "The two table readers", `docs/open-work.md` (FR-43 built; U1, U3, OD-3 activity, OD-11 before FR-44, undo for holding corrections, R4, R5, G1's headless ambiguity, investment notes on other pages) | `.venv/bin/python -m pytest tests/test_evals.py -q`; `.venv/bin/python -m evals.synthetic "$(mktemp -d)"` writes 68 cases |

## Final verification
After SL-09, once, on the final tree:
```
.venv/bin/python -m pytest -q
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_investment_engine_browser.py tests/test_investments_v2_browser.py \
  tests/test_document_v2_browser.py tests/test_receipt_engine_browser.py tests/test_bill_engine_browser.py -q
```
Before SL-01, the implement orchestrator runs the same two commands on START_HEAD (clean tracked tree) and records the failing
test ids in `plans/pdf-table-engine-investments/baseline-failures.txt` (referenced from `progress.yaml`). Those are the only
accepted failures. Any other failure outside SC-184's "Tests this change edits" list (as amended by R-B1) is a defect to fix, not an
expected value to edit. Docs: every `docs/<doc>.md "Heading"` citation in `src/` still resolves (`grep` at review, FR-200).

## Requirements & scenarios coverage matrix
| FR | Scenarios | Slice(s) | Test file |
|---|---|---|---|
| FR-178 | SC-170, SC-176 | SL-01, SL-04 | `tests/test_investment_engine.py`, `tests/test_investment_engine_record.py` |
| FR-179 | SC-171 | SL-01, SL-02, SL-04 | same |
| FR-180 | SC-172 | SL-01, SL-04 | same |
| FR-181 | SC-170, SC-174, SC-176, SC-177 | SL-01, SL-02, SL-04 | same |
| FR-182 | SC-170 (c, d), SC-171, SC-174, SC-176 | SL-02, SL-04 | same |
| FR-183 | SC-174 | SL-02, SL-04 | same |
| FR-184 | SC-170, SC-173 | SL-02, SL-04 | same |
| FR-185 | SC-170 (step 2, e), SC-179 step 4 | SL-01, SL-04 | same |
| FR-186 | SC-170, SC-172, SC-175 | SL-04 | `tests/test_investment_engine_record.py` |
| FR-187 | SC-177, SC-178 (c) | SL-02, SL-04 | both |
| FR-188 | SC-170, SC-176 | SL-03, SL-04, SL-07 | record tests; browser |
| FR-189 | SC-170, SC-172, SC-173, SC-176, SC-178 | SL-04 | record tests |
| FR-190 | SC-179, SC-184 | SL-04 | same |
| FR-191 | SC-180 | SL-04, SL-06 | same |
| FR-192 | SC-181 | SL-04 (locators), SL-07 | same; `tests/test_investment_engine_browser.py` |
| FR-193 | SC-182 | SL-01, SL-02, SL-06 | engine and record tests |
| FR-194 | SC-183 | SL-03, SL-05 | `tests/test_investment_corrections.py` |
| FR-195 | SC-184 | every slice's regression command; Final verification | existing suites; the edited tests SC-184 lists |
| FR-196 | SC-185, SC-184 | SL-03 (migration), SL-04 (version, six pins) | record tests; `tests/test_migrations.py` |
| FR-197 | SC-186, SC-183 step 4 | SL-04, SL-05, SL-06 | record and corrections tests |
| FR-198 | SC-187 | SL-08 | `tests/test_investment_engine_generator.py` |
| FR-199 | SC-188, SC-171, SC-174, SC-175 | SL-02, SL-04 (guesses), SL-09 | `tests/test_evals.py -k investment`; record tests' guess lists |
| FR-200 | — (doc diff at review) | SL-09 | — |
| FR-201 | SC-189 | SL-08 | `tests/test_investment_engine_generator.py -k diagnose` |

Test names carry their scenario and variant (`test_sc170_e_…`, `test_sc183_journey_b_step4_…`, `test_sc182_step4_ii_…`) so each
slice's `-k` expression selects only what that slice builds. The contract's traceability moves with one change: SC-176 (b), the
reading-level unit half of (c) (`test_sc176_c_unit_…`) and SC-185 step 3 are built in SL-03 (data layer) inside
`tests/test_investment_engine_record.py`; 401K-4DP's Record half of (c) (C1 holds) is SL-04's `sc176`.

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Isolation.** `tmp_path` libraries only; every new module imports `no_network` (autouse) from `tests/test_paystub_engine_record.py`.
  P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read.
- **Levels.** Engine and role tests (`tests/test_investment_engine.py`): integration tests on real readings of synthetic PDFs, no store
  or model, each independent. Record tests (`tests/test_investment_engine_record.py`, `tests/test_investment_corrections.py`) go
  through `capture`, the reading and `ExtractionService.enqueue` + `run` with `ReasoningConfig(base_url=local_model…,
  model="synthetic-reasoning")` and home currency USD, reusing `pdf_store`, `started`, `Run`. SC-183 Journeys A and B are single
  tests with ordered checkpoints. API steps use `create_app` and `TestClient`. Browser tests are opt-in (`RUN_BROWSER_TESTS=1`,
  `served()`).
- **Stubs.** `local_model` `by_schema`, one answer per part for split files. The engine fault is `monkeypatch.setattr(
  investment_tables, "read", raising RuntimeError("injected engine fault"))`. The previous version is `monkeypatch.setattr(extraction,
  "EXTRACTION_VERSION", "typed-extraction-v59-receipt-engine")` plus the engine fault while seeding (SC-179, SC-183, SC-185). SC-179
  step 3's reading without layout follows `tests/test_receipt_engine_record.py:603–613` (`read_result` wrapped, every
  `page.layout = None`). SCAN-BROK uses `tests/test_extraction.py` `transcribe`. The FR-194 unit tests seed accounts with
  `Investments.publish_statement` and `tests/test_investments.py` `statement` (direct, no model).
- **Oracle.** Expected values are the contract's hand-written literals in `tests/investment_engine_fixtures.py` and the generator's
  inputs, never the code under test. Final state is read back through `Investments(store).get(id)`, `.valuation(id)`, `.pending()`,
  `run["publication"]` (and `["segments"]`), the run's `result_json` (`normalized` notes, guesses, `cross_checks`),
  `GET /api/investments/{id}`, `GET /api/documents/{id}/segments`, `GET /api/provenance/…`, `provenance_for`, and SQL snapshots of
  `investment_accounts`, `holdings`, `investment_valuations`, `investment_events`, `record_corrections`, `document_segments`. The
  shared checks (C-money, C-docs, C-account, C-holdings, C-issues, C-checks, C-note, C-no-feature-issue, C-no-anchor-rows,
  C-no-grid, C-guesses, C-model-calls, C-segments, C-ledger) are helpers in `tests/investment_engine_fixtures.py`;
  C-no-anchor-rows and C-no-feature-issue run in every record test.

## Risks, unresolved decisions, alternatives
- **R-B1 Migration-listing pins (resolved by the human: contract amended, bundle re-approved).** See "Base". SC-184 now names
  `tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added` and
  `tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature`: each keeps asserting 001 – 084 exactly and
  accepts exactly one later file, `085_investment_printed_price.sql`; SL-03 edits them so and runs both in its targeted check.
- **R-B2 Library rewinds (resolved by the human: contract amended, bundle re-approved, hash on line 3).** Migration 085 (SL-03)
  broke 19 tests in `tests/test_document_split.py` and `tests/test_paystub_split.py`: their rewinds (`merged_library`, to
  `SPLIT_STEP - 1`; `library_at_076`) drop each later migration's additions and re-run the steps, but not 085's `price_text`, so
  re-running 085 fails with `duplicate column name: price_text`. SC-184 now lists both helpers as edited tests: each also drops
  `investment_valuations.price_text` exactly as it drops 081's and 083's columns; no other line of either file changes and every
  assertion stands. SC-184 also lets `tests/test_document_split.py::without_081_columns` (SC-13's dump compare) strip
  `CREATE TABLE "investment_valuations"` and, for the upgraded dump only, 085's trailing `NULL` on its `INSERT` lines, as the
  contract states. No slice row changes: a fix worker after SL-06 makes the edit and runs
  `.venv/bin/python -m pytest tests/test_document_split.py tests/test_paystub_split.py -q`.
- **R-B3 Last library rewind (resolved by the human: contract amended; hash on line 3).** Found by the final full suite: its only
  new failure was `tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing`,
  whose rewind `Old.take_back` (to version 72) does not drop 085's `price_text`, so re-running 085 fails with `duplicate column name:
  price_text`. SC-184 now lists the helper as an edited test: it also drops `investment_valuations.price_text` exactly as it drops
  081's and 083's columns; nothing else changes and every assertion stands. No slice row changes: a fix worker makes the edit and runs
  `.venv/bin/python -m pytest tests/test_statement_accounts.py -q`.
- **R1 Word-list reach.** Real statements print summary words the lists miss (U1). A missed anchor becomes a row or an unplaced line;
  C2 then fails and the statement shows an issue (it waits for review anyway). The diagnose mode measures it; the generator prints
  synonyms.
- **R2 G1 headless ambiguity.** A headless table with price left of quantity and every quantity at two decimals reads swapped. Both
  orientations hold the range in such cases, so values stay right but quantity and price swap; recorded in open work; the generator
  avoids it.
- **R3 Account split (OD-2).** A consolidated statement that reprints account numbers in running headers with different values per
  page is read as uncertain (one statement with an issue), never merged silently. D-P3 keeps continuation pages together.
- **R4 Key moves (OD-5).** A move happens only with exactly one statement-holding candidate of the same normalized name; any doubt
  makes a new holding and holds the old correction (fails safe: held, never misapplied). As FR-194 (a) says, the key follows every
  reading, so readings of different dates that print and omit a ticker move it back and forth; ids, corrections and history stay.
- **R7 Scans and the generic branch (D-P6).** Closed by evidence (P6.2): the branch is a no-op on scans today, so skipping it
  changes nothing there.
- **R5 Notes visibility.** Investment notes live in the run result and the valuation API; the Investments page itself shows none
  (open work).
- **R6 Scope.** 24 FRs in one plan; mitigated by milestones and the recorded split recommendation.
- **Alternatives considered.** Extending `item_tables` / `receipt_tables` for holdings (rejected: their anchors, money-off and
  worked-out rules differ, and phase 5 must not move, FR-195); evidence-link rows for holdings (rejected: needs a table rebuild of
  `financial_evidence_links`, against SC-185's one-column migration); re-classifying each split part (rejected: C-model-calls).
