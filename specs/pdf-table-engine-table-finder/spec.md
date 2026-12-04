# Table engine, phase 7: nothing decides from the reader's header-required table finder
Feature: pdf-table-engine-table-finder

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: `specs/pdf-table-engine/spec.md` FR-44 (makes it concrete: what "replaced for every consumer" means, which consumers there are,
and what each uses instead, see "Supersedes"); `specs/pdf-table-engine-investments/spec.md` OD-11 (purchase confirmations and tax forms
stop reading through the printed grid, OD-1 here); `specs/pdf-table-engine-paystubs-cleanup/spec.md` non-goal "`pdf_layout.table_grid`,
`anchor_rows` and `anchor_summary` stay for … statements and investment documents"; `docs/documents.md` "PDFs" (what code copies
from printed columns, and what **Tables** shows); `docs/ui.md` "Source viewer" (the Tables tab).
Every other requirement of those specs stands, including pdf-table-engine FR-01 – FR-34 and D4 (the old statement path stays until the
donated-corpus run), and phases 2 – 6 as built (pay stubs, bills FR-100 – FR-135, `specs/bill-total-and-account-holder` FR-136 –
FR-150, receipts and invoices FR-151 – FR-177, investment statements FR-178 – FR-201). IDs continue after phase 6 (FR-201, SC-189).

## Decisions already made (not to be re-asked)
- **D1 – D2 from phase 1** (user, 2026-10-27) hold: no per-institution templates; one engine for every text PDF; a table is proved
  read right by a small arithmetic check per document kind, never by its heading wording.
- **D3 This is FR-44's own spec** (phase 1 OD-5): this spec, and a test contract from `design-tests`, are approved before anything is
  built.
- **D4 The old statement path stays** (phase 1 D4; `docs/open-work.md` "Remove the old statement path"). Its removal is gated on your
  donated-corpus run, so it is not this phase. This spec must not change what the old reader (`pdf_import.analyze_legacy`, used by
  `statement_rows.rebuild` and the `table_readers` eval) reads, or the comparison you still have to run would no longer measure the old
  reader (FR-208).
- **D5 Task brief** (2026-12-04): find every consumer of `table_grid`, say what each needs, decide explicitly how purchase confirmations
  and tax forms (left on today's path by phase 6 OD-11) relate to this phase, and prefer defaults that let this phase be planned and built
  without further input.

## Goal / users / scope / non-goals
**Goal.** No amount, column role, row, dropped row, prompt context or highlighted table on any document comes from the PDF reader's
header-required table finder (`pdf_layout.table_grid`) any more. Where a document kind has an engine, the engine's tables decide and
are what you see; where it has none (purchase confirmations, tax forms, loan documents, classification before the kind is known), the
model reads the printed lines and today's citation and arithmetic checks judge it, as for any page with no table. The finder's output
is kept in the saved reading only as the identity of evidence already saved (line, table and cell ids that records and citations point
at) and as the old statement reader's input until D4's removal; that removal then deletes the finder with it.

**Users.** The household user recording any text-PDF document (Extract / Record), adding missed transactions (PDF import), reading
the document page's Tables tab and using Find; every figure recorded from a text PDF.

**In scope.**
- Layout context: the reader's printed tables are never given to a model (FR-202, FR-203).
- Native anchoring: `anchor_rows` / `anchor_summary` never run on the reader's printed tables, for any kind; purchase confirmations, tax
  forms, loan documents and statement pages the engine didn't read are read from their lines with today's checks (FR-204 – FR-206).
- The document page: the Tables tab shows engine tables for every kind an engine reads, and no printed-grid table; Find still lights the
  printed words (FR-207).
- What stays, and only as identity or as the old reader's input (FR-208, FR-209).
- Version, determinism, unchanged engine results, fixtures, docs (FR-210 – FR-214).

**Non-goals.**
- Removing the old statement path, its engine-fault fallback (phase 1 FR-24) or `scripts/statement_diagnose.py`'s use of old
  `pdf_import` internals (D4; `docs/open-work.md`). Deleting `table_grid` itself goes with that removal (OD-2).
- Changing the PDF reader: `pdf_layout.reconstruct` (lines, blocks, regions, the gutter rules, the `unresolved_columns` and
  `pdf_layout_review` issues) and `PDF_VERSION` (`pdf-pages-v4-indent`) are unchanged, so no PDF needs **Read again** and every saved
  reading keeps its layout byte for byte (OD-2, OD-3).
- An engine for purchase confirmations or tax forms (a trade table, a 1099-B lot table); OD-1's alternative.
- Scanned and photographed pages: their vision tables (`vision_tables`, source not `pdf_text`) are unchanged, including as model
  context and in the Tables tab; `anchor_paystub` for photos is unchanged.
- What the engines read and decide for statements, pay stubs, bills, receipts, invoices and investment statements (FR-212).
- How a document is classified, other than the classification question no longer carrying printed-grid tables (FR-202).
- Eval cases or donation for confirmations or tax forms (OD-6).
- Any model or network call added.

## Existing behavior (verified paths, assumptions, unknowns)
Paths under `src/home_manager/` unless noted. Read at HEAD `377e6a8`.

**The finder and what it produces.**
- `documents/pdf_layout.py:453` `table_grid(region)` ("Require a printed textual header and repeated numeric body alignment") is a nested
  function of `reconstruct` (`:342`). It is called only inside `reconstruct`: by `emit` (`:535`, `:548`, `:550`, `:568`) to decide a region
  is a table, to isolate a table from a title or footnote and to refuse a gutter split through a table, and by `table_at_end` / the region
  merge (`:612`, `:617`) to join rows after a blank stretch to the table above. So it also shapes the reader's lines and blocks, not only
  its tables.
- A found grid becomes a `PDFTable` (`:65`, `header_rows=[0]` always, `rows ≥ 2`, blank cells kept) with `PDFCell`s (`:55`) and a
  `kind="table"` block (`:577` – `:587`); its rows are also ordinary layout lines (`add_line`). `unresolved_columns` is added when a page
  is split at a gutter through numbers with no grid (`:570`) or when a region's rows have several segments and no grid (`:585` – `:587`). The
  saved layout is re-validated on load (`:185` – `:237`: every word in exactly one cell, blank cells kept, table and block cover the
  same lines, cells in visual order).
- The layout is captured once, when the PDF is read (`documents/pdf_reader.py:181` `capture_layout`), and saved in the reading; a page's
  layout issues become one `pdf_layout_review` issue (`:79` – `:81`). Readings are keyed by `PDF_VERSION` (`:14`;
  `documents/receipt_service.py:65`), so changing `reconstruct` affects only new readings.

**Consumers** (every reader of `layout.tables`, the table blocks, or the `pdf_text` tables projected from them).
1. **Evidence lines (identity and text).** `documents/layout_context.py:18` `project_page` turns each table block into one line per grid
   row, id `{table.id}-row-{n}`, text the cells joined by `" | "`, and the cells (id, quote, `word_ids`) into `pdf_text` tables
   (`:38`). `evidence_lines` (`:41`) gives these lines to every consumer of a native page: the prompts, citations, the engines' page maps,
   the text index (`saved_lines` `:76`, `library/text_index.py:73`). `native_page` (`:12`) treats a page with no native table but with
   separator `vision_tables` as not native.
2. **Layout context to the model.** `documents/extraction.py:1019` `reported_tables` = `evidence_tables` (`layout_context.py:48`).
   `paystub_table_context` (`:1232`) sends them as `reported_tables` (table id, header rows and rows with cell ids and texts) with the
   classification question (`:5361` `table_summary`, `:5874`), the summary question (with "Use reported_tables headings to identify
   each amount's column", `:5392` – `:5393`), the row questions (`:5470` `paystub_chunks`), and general reasoning
   (`documents/reasoning.py:106` – `:112`). Pay stubs, bills, receipts / invoices and investment statements take the `pdf_text` tables
   away once their engine runs or fails (`extraction.py:6096` – `:6104`, `:6127` – `:6128`, `without_printed_tables` `:1365`); bank and
   card statements, purchase confirmations, tax forms, loan, employment and every other kind still get them.
3. **Native anchoring.** `documents/native_values.py:32` `anchor_summary` and `:84` `anchor_rows`, called at `extraction.py:6210` –
   `:6222` for every kind but investment statements, and at `:5526` (statement missed-row pass). For a model value cited on exactly one
   `pdf_text` grid row, the cell under a heading from fixed word lists (`ROLES` `:5`, `SUMMARY_ROLES` `:18`, confirmation net amount
   `:104` – `:105`, statement debit / credit `:108` – `:120`) replaces the model's value; with no unambiguous heading the value is set to
   none with a note ("… has no unambiguous native source column; check the row.", "A statement amount has no debit/credit column; check
   its direction."), and for `bank_statement`, `credit_card_statement`, `investment_confirmation` and `investment_tax_form` a row whose
   required amount is unresolved is **left out** ("A table row with an unresolved required amount was left out of the ledger; review
   the source.", `:129` – `:132`). A tax box's amount is anchored only under a column headed amount / total, so a 1099 grid without such
   a heading drops the box today. `loan_document` gets `anchor_summary` on its header.
4. **The document page.** `app/static/trace.js:367` – `:415` draws `result.layout_context.tables` (`layout_context.py:62`
   `viewer_context`) in the Tables tab as "From PDF text positions", except on pages with a pay-engine table, which show the pay
   engine's table instead (`state.engineTables`, set from the run's `pay_tables`, `app/static/document_v2.js:350` – `:370`,
   `extraction.py:1401` `pay_tables_for_viewer`; `docs/ui.md` "Source viewer"). Bills, receipts, invoices, investment statements and
   bank / card statements show the printed grid. `showPage` / `highlight` (`trace.js:473`, `:499`) resolve a cell id or a
   `{table.id}-row-{n}` id to its words through the saved `page.layout.tables`; `receipt.js:96` `citedTargets` passes a cell id only when
   it matches `-layout-table-`.
5. **Engines (identity only).** `finance/paystub_tables.py:449` `PageMap.native_cell` gives an engine cell the native cell's id when its
   words are exactly one native cell (all four row engines); `documents/table_engine.py:968` maps words to native cells for a statement
   row's `cell_ids`, and `:1042` lists the native tables whose words no row cited as `others`. `finance/statement_tables.py:63`, `:999`:
   a PDF import table's id is the native table id when its first row cites native cells; locators save `table_id` / `cell_ids`
   (`finance/provenance.py:149` – `:153` reads them back).
6. **PDF import (Add missed transactions).** The engine path lists the native tables no row cited as "not a transactions table" with
   their row-0 headings (`finance/pdf_import.py:741` – `:746`, shown by `app/static/library.js:286` – `:291`). The old reader
   (`analyze_legacy` / `structure`, `pdf_import.py:334`) reads `layout.tables` directly (row-0 heading → transactions or other,
   `native_spec` `:277`, `native_rows` `:288`); it is used by `finance/statement_rows.py:129` `selected` / `rebuild` and by the
   `table_readers` eval (`evals/run.py:225` – `:240`). The `unresolved_columns` waiver reads layout issues (`pdf_import.py:408`, `:779`;
   `extraction.py:1425` – `:1433`).

**Purchase confirmations and tax forms.** `investment_confirmation` (`extraction.py:94`, rows `TradeLine` `:476`) is one or a few trades
printed as labelled values; `confirmation_rows` (`:4863`) checks citations, keeps quantity and rate only when printed in the cited line,
and checks quantity × price ± fees = amount for shares. `investment_tax_form` (`:96`, rows `TaxBox` `:495`) is labelled boxes;
`tax_form_rows` (`:4912`) checks the box number and the amount's citation and counts a repeated box once. Both always wait for you
(`:5821` – `:5829`, "proposed"). The printed grid matters to them only when a page prints a headed column table (a multi-trade
confirmation, a consolidated 1099's 1099-B lot grid). Phase 1 already made tax forms a non-goal of the engine ("labelled boxes, not
tables, and keep the form reader", `specs/pdf-table-engine/spec.md:65`). W-2s are `employment_document`, header only and filed
(`extraction.py:5699`, `PUBLISHED` `:112`).

**Tests touching the consumers.** `tests/test_pdf_layout.py` (finder shapes, ids, validation), `tests/test_layout_consumers.py`
(projection ids, native anchoring for statements, pay stubs and an investment row), `tests/test_pdf_imports.py` /
`tests/pdf_import_fixtures.py` (hand-built `PDFTable`s), `tests/test_statement_rebuild.py`, `tests/test_table_engine.py`,
`tests/test_table_engine_record.py` (`locator["table_id"] == "page-1-layout-table-1"`), `tests/test_pdf.py`,
`tests/test_vision_indent.py` (the `layout_context` payload), and the engine record tests asserting no `-layout-table-` id reaches a
prompt (bills, invoices, receipts, investment statements, pay stubs). Confirmation and tax form tests
(`tests/test_investment_confirmations.py:13`, `tests/test_tax_lots.py:86`, `tests/test_investments.py:339`, `:361`,
`tests/test_provenance.py:75`) use stubbed lines with no `pdf_text` table: no test reads a text-PDF confirmation or tax form with a
printed grid, and no eval case or generator covers either kind.

**Assumptions**
- A1: Purchase confirmations print one or a few trades as labelled values; a multi-trade grid is uncommon (U1).
- A2: A tax form's box amounts sit beside their box labels; a consolidated 1099's lot grid, where printed, is detail the form reader
  does not record as boxes anyway.
- A3: Every text-PDF page an engine reads already gets its amounts from the engine; anchoring on such a page decides nothing today
  except where `anchor_summary` touches a header amount (checked by FR-212's characterization).

**Unknowns**
- U1: How many of your confirmations and tax forms are text PDFs with a headed column table, so how often today's anchoring decided an
  amount. Not measurable without opening your files (CLAUDE.md); the effect is bounded because both kinds always wait for you.
- U2: Whether `anchor_summary` changes any engine-read statement's header today (A3); the characterization tests answer it on the
  synthetic fixtures.

## Functional requirements
### Layout context
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-202 | **No printed grid in any prompt.** For every document kind and every question (classification, summary or form, rows, missed rows, general reasoning), the `reported_tables` context never contains a `pdf_text` table (a table id containing `-layout-table-`), and the "Use reported_tables headings to identify each amount's column" instruction is sent only when the context holds an engine or vision table. Engine tables (`pay_engine`, `bill_engine`, `item_engine`, `holding_engine`) and scanned pages' vision tables are sent exactly as today. | SC-190 – SC-193, SC-197: recorded requests carry no `-layout-table-` table id; engine-kind requests unchanged. |
| FR-203 | **Lines unchanged.** The evidence lines a model reads and cites are today's (`project_page`: a printed-grid row stays one line `{table.id}-row-{n}` whose text joins its cells with `" | "`), so every saved citation, correction and text-index entry still resolves (OD-3). | SC-196: a record saved before the change cites the same line ids and Find lights the same words. |

### Native anchoring
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-204 | **No anchoring on the printed grid.** `anchor_summary` and `anchor_rows` never take a value, a direction, or a row's place in the ledger from a `pdf_text` table, for any kind or pass (the summary, the rows, the statement missed-row pass). A model value stands or falls by today's checks for its kind: the amount must be printed in its cited line (retried, then failing the run, as today), quantities and rates kept only when printed in their citation, and the kind's arithmetic (statement balances, confirmation quantity × price ± fees = amount, a tax box counted once). The notes "… has no unambiguous native source column; check the row.", "… has no unambiguous native source cell; check its column.", "A statement amount has no debit/credit column; check its direction.", "A row cites several native table rows; its column associations need review." and "A table row with an unresolved required amount was left out of the ledger; review the source." no longer come from a printed grid. | SC-190 – SC-195. |
| FR-205 | **Purchase confirmations and tax forms on a text PDF** (OD-1). A confirmation's trades and a tax form's boxes printed in a headed column table are read from their lines like the rest of the document: no trade or box is dropped or blanked because a grid column's heading wasn't in a word list, and no amount is taken from a grid cell. Both still always wait for you (proposed), with today's issues from `confirmation_rows` and `tax_form_rows`. A tax form box under a grid with no amount / total heading is now recorded (today: left out). | SC-190, SC-191. |
| FR-206 | **Statements, loans and other kinds without an engine table.** A bank or card statement page the engine didn't read (no engine table on it, or the engine-fault fallback with `REBUILD_FAILED`, phase 1 FR-24) keeps the model's rows judged by today's citation, missed-row and balance checks, with no grid anchoring and no row left out for a grid column; the statement's balance checks decide its review as today. A `loan_document`'s and every other header-only kind's amounts are the model's, checked against their citations. Engine-read statement pages are unchanged (FR-212). | SC-192, SC-193. |

### The document page
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-207 | **Tables tab from the engines** (OD-4). A text-PDF page shows, in the source viewer's Tables tab, the tables the engine read on it for the record shown, for every engine kind: bank and card statements, pay stubs (as today), bills, receipts and invoices, investment statements. Each is captioned "Page N · Table k · Read from the printed columns", carries its column roles and guesses where the engine has them (as the pay stub table does), and each cell with words is a find-cell button that lights those words. A text page with no engine table shows no printed-grid table: the tab shows the page's vision tables if it has any, else "No table was read from the printed columns on this page. The extracted text is available in Text." Pages of a scanned PDF are unchanged. Find from a record still lights the cited words: a citation of a printed-grid cell or row id (saved before or after this change) resolves through the saved layout as today. | SC-194, SC-195, SC-196. |

### What stays
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-208 | **The reader and the old statement reader are unchanged** (D4, OD-2). `reconstruct`, `table_grid`, the saved layout (lines, blocks, tables, cells, issues) and `PDF_VERSION` are byte-for-byte unchanged on every fixture; `analyze_legacy` / `statement_rows.rebuild` and the `table_readers` eval give the same rows and counts as before. | SC-198: saved layouts and the legacy reader's output equal the baseline. |
| FR-209 | **Identity uses stay** (OD-2, OD-5). The finder's ids may still be used, deciding no value: as evidence line, table and cell ids (FR-203); an engine cell taking a native cell's id when its words are exactly that cell (`PageMap.native_cell`); a statement row's `cell_ids`; a PDF import table's id and saved locators; and PDF import's display-only "not a transactions table" entries for printed tables no row used. Nothing else outside `pdf_layout.reconstruct`, the old statement reader and these uses reads `layout.tables`, a `kind="table"` block, or a `pdf_text` table; a test enforces it (an allowlist of the reading sites). | SC-199. |

### Version, determinism, measurement, docs
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-210 | `EXTRACTION_VERSION` changes (from `typed-extraction-v60-investment-engine`), so older readings aren't reused; Extract again re-reads an undecided record; a record you verified or rejected is never rewritten. No migration, no stored-data change. | SC-197. |
| FR-211 | Deterministic: the same reading gives the same values, notes, issues, evidence and Tables tab; no model or network call is added. | SC-197. |
| FR-212 | **Engine kinds unchanged.** Every statement, pay stub, bill, receipt, invoice and investment statement layout generator, the `aligned` eval cases and those kinds' suites give the same recorded values, notes, issues and evidence as before, except tests the test contract lists one by one with the requirement that changes them (at least `tests/test_layout_consumers.py`'s native-anchoring cases, FR-204, and tests asserting the printed table in the Tables tab, FR-207). Characterization tests written before the change pin today's results for engine-read statements' header amounts (U2). | SC-198. |
| FR-213 | **Fixtures.** Synthetic text-PDF fixtures in `tests/` (drawn with the existing layout helpers, no real data): a purchase confirmation with a headed trade grid of two trades whose net amount column is headed with a word outside `ROLES` (e.g. "Settlement"), and one printed as labelled values; a consolidated 1099 page with a headed 1099-B lot grid plus labelled 1099-DIV boxes, the grid with no "amount" heading; a bank statement page with a headed grid the engine fault double leaves unread; a loan statement with a headed balance table. Each is first run as a characterization test against today's code, recording today's result, before the change. | SC-190 – SC-193. |
| FR-214 | **Docs.** `docs/documents.md` "PDFs" says code copies amounts only from engine tables and that printed tables found by the reader are kept for citations and the old statement reader only; "Tables" says the tab shows the engines' tables; `docs/ui.md` "Source viewer" describes the Tables tab for every engine kind; `docs/open-work.md` "PDF table engine" moves FR-44 to built, records that deleting `table_grid` (and the reader's line shaping that uses it, and the identity uses of FR-209) goes with "Remove the old statement path", and drops "Purchase confirmations and tax forms are not on the engine" in favour of what is left (U1, OD-1's alternative). Headings stay stable. | Doc diff present. |

## Invariants, privacy, security and data retention
- Nothing leaves the machine; no model or network call is added. No fixture holds real data; all are synthetic and in Git.
- Money stays exact; every recorded value is a printed number checked against its citation, as today.
- No saved reading, layout, record, correction or locator is rewritten; old citations and locators keep resolving (FR-203, FR-207,
  FR-209). Records you verified or rejected are never rewritten (FR-210).
- Nothing from this feature makes a record count automatically that waited for you before: confirmations, tax forms and investment
  statements still always wait; other kinds keep their check-based review.

## Errors, recovery, duplicates, restart behavior
- An engine fault is handled as each phase built it (the kind's failure note, then the page read like a scan); with this change that
  fallback never uses the printed grid either.
- A run interrupted mid-extraction leaves the previous reading in place, as today; Extract again is idempotent (FR-211).
- No new duplicates: PDF import's table ids and locators are unchanged (FR-209), so a re-import of an already imported statement
  matches as today.

## Nondeterministic outputs and how they are verified
The model's answers are fixed stub responses in every test (the existing `transcribe` / `ask` stubs); requests are recorded and
inspected for table context (FR-202). No live model output is asserted.

## Scenarios
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-190 | FR-202, FR-204, FR-205, FR-213 | CF-GRID: text-PDF confirmation, headed grid of two buy trades (Quantity, Price, Fees, Settlement); stub answers both trades with the printed values | Extract | Two trades recorded, proposed, amounts as printed, quantity × price + fees check counted for each; no request holds a `-layout-table-` table; no anchoring note. (Today, the characterization: settlement isn't a known heading, so both trades are left out.) |
| SC-191 | FR-202, FR-204, FR-205, FR-213 | TX-1099: consolidated 1099 page, 1099-DIV boxes as labels plus a headed 1099-B grid with no amount heading; stub answers the DIV boxes citing their lines (one on a grid row) | Extract | Every answered box recorded once, proposed; none left out for a grid column; no grid table in any request |
| SC-192 | FR-204, FR-206 | ST-FAULT: bank statement page with a headed Date / Description / Withdrawals / Deposits / Balance grid; engine fault double; stub rows with the printed amounts and directions | Extract | Model rows recorded with `REBUILD_FAILED` as today; directions as the model gave them; balance check decides review; no debit/credit note; no row left out for a grid column |
| SC-193 | FR-202, FR-206 | LN-GRID: loan statement with a headed Principal Balance / Payment table; stub header cites the balance's row | Extract | Principal balance as the model's cited value (proposed); no "no unambiguous native source cell" note; no grid in the request |
| SC-194 | FR-207 | A bill, a receipt, an investment statement and a bank statement fixture already used by their phases, extracted | Open each document page, Tables tab | Each text page shows its engine tables ("Read from the printed columns", roles, guesses), no "From PDF text positions" table; a cell's Find lights its words |
| SC-195 | FR-207 | CF-GRID extracted | Open the document page, Tables tab; Find on trade 1 | The tab shows the no-table message; Find lights the trade's cited words |
| SC-196 | FR-203, FR-207, FR-209 | A statement and a receipt recorded by the previous version (citations and locators naming `page-1-layout-table-1-row-…` cells) | Open the document page; Find on a row; open provenance | Same line ids resolve; Find lights the same words; provenance shows the same page, table and cells |
| SC-197 | FR-202, FR-210, FR-211 | An undecided confirmation and a verified one, read by the previous version | Extract again on each; then again on the undecided one | The undecided one is re-read under the new version; the verified one unchanged; the second Extract again changes nothing |
| SC-198 | FR-208, FR-212 | The statement, pay stub, bill, receipt and investment generators' seeded files and the `aligned` eval cases | Read and extract (stubbed); run the legacy reader and `table_readers` | Saved layouts byte-identical to the baseline; recorded values, notes, issues and evidence equal the baseline except the contract's listed tests; legacy reader rows and counts equal the baseline |
| SC-199 | FR-209 | The source tree | Run the reading-site test | Only the allowlisted sites read `layout.tables`, table blocks or `pdf_text` tables |

`design-tests` is recommended before approval: the change touches every kind's extraction path and the document page.

## Supersedes
- pdf-table-engine FR-44 "`pdf_layout.table_grid` is replaced by the engine for every consumer (layout context, native anchoring, the
  document page's cell highlights)" → FR-202 – FR-207 for the consumers; the finder itself stays in the reader, as identity and the old
  reader's input, until D4's removal deletes it (FR-208, FR-209, OD-2).
- pdf-table-engine-investments OD-11 "Confirmations and tax forms stay on today's path" → read from their lines with no grid anchoring
  (FR-205, OD-1).
- pdf-table-engine-paystubs-cleanup non-goal "`table_grid`, `anchor_rows` and `anchor_summary` stay for … statements and investment
  documents" → `anchor_rows` / `anchor_summary` no longer read printed grids for any kind (FR-204); `table_grid` stays per FR-208.
- `docs/documents.md` "PDFs" ("Code copies monetary values from recognized printed columns"; "**Tables** shows native cells as **From PDF
  text positions**") → FR-204, FR-207.

## Out of scope / product decisions requiring approval
**Open decisions (recommended defaults; the FRs above are written with the defaults, and an alternative changes the FRs named)**
- **OD-1 Confirmations and tax forms: in this phase, by leaving the grid, not by a new engine.** *Default:* in scope here (FR-205): their
  text pages are read from lines with today's citation and arithmetic checks, and nothing is anchored on the printed grid. *Why:* they
  are not column tables (a confirmation is one or a few labelled trades; a tax form is boxes, and phase 1 already ruled tax forms out of the
  engine); today's grid anchoring helps them only on a headed grid with a heading from a fixed word list and otherwise drops the trade or
  box; both always wait for you, and confirmations keep their quantity × price ± fees check. Separate prerequisite specs would block FR-44
  on two engines with no evidence they are needed (U1) and no fixture or eval case for either kind. *Consequence:* on a multi-trade grid
  whose net amount column today anchors, the model's amount (checked against its cited line and the trade arithmetic) replaces the cell's.
  *Alternative:* two prerequisite specs first (an engine trade table for confirmations; a 1099-B lot table for consolidated 1099s), and this
  spec waits for both; FR-205 then reads "from the engine".
- **OD-2 "Replaced for every consumer" means consumers stop deciding from it; the finder is deleted with the old statement path.**
  *Default:* `table_grid` and `reconstruct` stay unchanged (FR-208), consumers stop using its tables (FR-202 – FR-207), and only identity
  uses stay (FR-209); `docs/open-work.md` ties its deletion to "Remove the old statement path". *Why:* the old statement reader reads the
  finder's tables, and D4's comparison you still have to run must measure it unchanged; the finder also shapes the reader's lines (table
  isolation, gutter refusal), so removing it changes every new reading's lines and ids and may split tables into column lines for every
  engine; keeping the reader unchanged needs no **Read again** and no saved-id migration. *Alternative A:* replace the finder inside the
  reader with an engine-built grid (new `PDF_VERSION`, every PDF read again, line and cell ids change, the old reader compared on different
  input). *Alternative B:* delete it now, with D4's removal pulled into this phase (needs your donated-corpus run first).
- **OD-3 Evidence lines keep today's ids and text.** *Default:* FR-203 (a grid row stays one `" | "`-joined line). *Why:* every saved
  citation, correction, locator and text-index entry names these ids; the line still holds only printed words in order. *Alternative:*
  plain space-joined visual lines (the model no longer sees the grid's cell breaks), with old ids kept resolvable as aliases; larger, and
  changes what every prompt and citation quote holds.
- **OD-4 The Tables tab shows engine tables for every engine kind** (a page change; `ui-ux-pro-max` and `docs/ui.md` "Screen rules"
  apply in planning). *Default:* FR-207, built the way the pay stub tab is (roles, guesses, find-cells). *Why:* FR-44 names the page's
  cell highlights; showing nothing on bill, receipt, statement and holdings pages would lose the tab there. *Alternative:* keep showing the
  printed grid as display only, captioned "Printed layout (not used for amounts)", and only pay stubs show engine tables.
- **OD-5 PDF import keeps listing unused printed tables as "not a transactions table".** *Default:* kept as a display-only entry (FR-209),
  removed with the old statement path. *Why:* it decides nothing, tells you why a table wasn't imported, and lives beside the old reader's
  code. *Alternative:* list only what the engine read; the entries disappear now.
- **OD-6 Fixtures in tests only.** *Default:* FR-213's synthetic fixtures in `tests/`; no eval case, answers format or donation for
  confirmations or tax forms. *Why:* the answers format has no type for either; adding one is its own spec. *Alternative:* add synthetic
  eval cases with an answers type for both kinds.

**Domain risk candidates** (raised, not built unless accepted)
- **R1 A multi-trade confirmation's columns swapped by the model** (net amount vs principal on a CD or Treasury, where quantity × price
  isn't checked). Consequence: a wrong amount proposed. *Default:* accepted; a confirmation always waits for you, and the amount must be
  printed in its cited line. Alternative: OD-1's engine trade table.
- **R2 A 1099-B lot grid's proceeds or basis read as box amounts.** Consequence: a wrong box. *Default:* unchanged rules (a box needs a
  printed box number, counted once); the lot grid is not recorded as boxes. Today such a row is more often dropped than anchored.
- **R3 A statement page the engine didn't read loses the debit / credit column's direction.** Consequence: a model's sign error.
  *Default:* accepted; the balance checks send the statement to review, as on any page with no table, and the engine reads headed grids
  better than the finder (phase 1).
- **R4 The classification question loses the grid context** and a borderline document changes kind. *Default:* accepted; the lines
  still hold the printed words; SC-198's baseline shows no change on the fixtures.
- **R5 `anchor_summary` silently fixed an engine-read statement's header amount today** (U2). *Default:* the characterization tests
  (FR-212) find out first; if a fixture changes, the plan stops and asks before accepting the change.

**Out of scope:** removing the old statement path (D4); deleting `table_grid` or changing the reader (OD-2); engines for confirmations
or tax forms (OD-1); scanned pages and vision tables; eval cases for confirmations and tax forms (OD-6); decimal commas; per-institution
templates.

**Needs your answer before approval:** none is required; the defaults are buildable as written. OD-1 and OD-2 are the ones that change
the phase's size if you choose otherwise.
