# Table engine, phase 7: nothing decides from the reader's header-required table finder — implementation plan
Spec: specs/pdf-table-engine-table-finder/spec.md (with specs/pdf-table-engine-table-finder/test-contract.md)
Spec sha256: 0f3c0212c2f0e6f8dcb41dd1534f89385e2308d63a87c76f23d23d5b9c3a7f3a
Review-Risk: HIGH
Review-Risk-Rationale: It changes which printed number becomes a recorded amount, a statement row's direction or a row's presence in the
ledger on every text-PDF document kind with no engine (confirmations, tax forms, loans, statement pages the engine didn't read), removes
review notes that came from the printed grid, and changes the prompt of every kind (financial correctness on every text PDF).

<!-- Approval lives in approvals/pdf-table-engine-table-finder.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/pdf-table-engine-table-finder/progress.yaml, never in this file. -->

**Scope.** FR-202 – FR-214 and SC-190 – SC-199 of the approved spec and test contract (13 FRs), open decisions OD-1 – OD-6 at their
written defaults. That is more than plan-feature's guide of about 10 FRs and needs seven slices. The bundle is approved as one feature,
so it is planned as one, in three milestones:
- **M1, today's behaviour pinned** (no `src/` change): SL-01.
- **M2, no consumer decides from the grid, and nothing else moved**: SL-02 (prompts, anchoring, notes, version), SL-03 (the SC-198
  unchanged guard against the baseline, run right after the change so its STOP points come before any page work).
- **M3, page, guards and docs**: SL-04 (engine tables in the run result), SL-05 (Tables tab), SL-06 (reading-site scanner,
  saved-evidence continuity), SL-07 (docs).

**Split recommendation (recorded, not acted on).** If smaller approvals are wanted, the natural cut is M1 + M2 + SL-06 (the money:
FR-202 – FR-206, FR-208 – FR-213) and SL-04, SL-05, SL-07 second (the page and docs: FR-207, FR-214). The sites test (SC-199) would then
allowlist `trace.js`'s printed-table drawing until the second part lands.

**Base.** Line numbers are from HEAD `141bbbe`; `src/`, `tests/`, `evals/` and `scripts/` are byte-identical to the spec's `377e6a8`
(`git diff --stat 377e6a8 141bbbe -- src tests evals scripts` is empty), so the spec's citations hold. Paths are under
`src/home_manager/` unless they start with `tests/`, `evals/`, `scripts/`, `plans/` or `docs/`. **Precondition of SL-01:** the
tracked tree has no change under `src/`, `tests/`, `evals/` or `scripts/` and no untracked file sits under `src/` or `tests/`; another
session may commit in this checkout, so the orchestrator re-checks every citation below against START_HEAD. At planning time
`docs/open-work.md` carries an uncommitted edit that is not this feature's; see SL-07's precondition (H7).

**Route-back R-B1 (open; needs the human before SL-02 can finish).** FR-210 changes `EXTRACTION_VERSION`, which necessarily breaks seven
existing tests that pin today's string, and the contract's "Existing tests this change edits" table does not list them (it says any
other failing test is a stop). Verified at `141bbbe`:
`tests/test_bill_account_holder.py:311`, `tests/test_bill_printed_total.py:367`, `tests/test_bill_engine_record.py:249`,
`tests/test_receipt_engine_record.py:330`, `tests/test_investment_engine_record.py:884`, `tests/test_vision_indent.py:444` (each
`== "typed-extraction-v60-investment-engine"`) and `tests/test_dining_receipts.py:758` (`LIKE 'typed-extraction-v60%'`). The phase 6
contract listed its version pins (its SC-184); this one omits them. Resolution needed: the human amends the contract's table to add the
seven (edit: the version string or `LIKE` prefix only; every other assertion stands) and re-approves the bundle, or tells the
orchestrator in writing to treat them as listed. SL-02 makes that edit only after one of the two; until then SL-02 STOPs at the version
bump with every other part done. The plan's line 3 then takes the new bundle hash.

## Verified repository integration points

| Area | Where (HEAD `141bbbe`) | What this plan uses |
|---|---|---|
| Reader (unchanged) | `documents/pdf_layout.py` `reconstruct` `:342`, `table_grid` `:453`, `PDFTable` `:65`, `PDFCell` `:55`, load validation `:185–237`; `documents/pdf_reader.py` `capture_layout` `:181`, `PDF_VERSION` `:14`, `restore_text_tables` (`:65`) | Not edited (FR-208). SC-198 asserts no diff to `pdf_layout.py` |
| Projection | `documents/layout_context.py`: `native_page` `:12` (reads `layout.tables`), `project_page` `:18` (grid row → one line `{table.id}-row-{n}`, cells joined `" | "`, `pdf_text` tables), `evidence_lines` `:41`, `evidence_tables` `:48`, `citation_lines` `:57`, `viewer_context` `:63` (`tables` = the `pdf_text` tables), `saved_lines` `:76` | `project_page`, `evidence_lines`, `evidence_tables`, `viewer_context` stay as they are (FR-203; tests call `evidence_tables` and `viewer_context` directly: `tests/test_layout_consumers.py:47`, `:53`, `:60`, `:70`, `:81`, `:92`, `:499`, `:521`, `:531`, `:543`, `tests/test_paystub_cleanup.py:662`, `:873`, `tests/test_statement_rebuild.py:942`). A new `context_tables(evidence)` is what any model or Record reads |
| Prompt context | `documents/extraction.py` `reported_tables` `:1019` (= `evidence_tables`); `paystub_table_context` `:1232` (engine sources labelled `"pdf_text"` `:1239`); `paystub_chunks` `:1253`; `table_summary` `:1275`; `pay_tables_of` `:1353`; `without_printed_tables` `:1365`; `items_tables_of` `:1745`; `holdings_tables_of` `:2080`; classification in `run` `:5874–5876`; `extract` `:5352` (`table_summary … if tables else whole` `:5361`); `read_form` headings sentence `:5392–5393`; row questions `:5470–5510`; `documents/reasoning.py` `interpret` `:101–112` (`evidence_tables` `:106`) | `reported_tables` is deleted; every call reads `context_tables` (P2) |
| Native anchoring | `documents/native_values.py` `anchor_summary` `:32`, `column` `:69`, `reference` `:79` (labels a cell reference `"source": "pdf_text"`), `anchor_rows` `:84`; callers `extraction.py` generic branch `:6210–6222`, statement missed-row pass `missed_rows` `:5506–5537` | The generic branch and the missed-row anchoring are removed; the two functions stay as no-op shims (P3) |
| Grid-row notes | `extraction.py` `read` `:6236–6255` ("Several extracted records cite the same native table row…", "{n} native table row(s) were not accounted for…"), reading only `source == "pdf_text"` tables | Removed (P3, H6) |
| Pay-cell references | `extraction.py` `anchor_paystub` `named` `:2588`, `read` `:6186` (`in ("pdf_text", "pay_engine")`) | Become `== "pay_engine"`: a `pdf_text` table can no longer reach them (P2) |
| Read / run | `read` `:6042` (bill / item / holding parts `:6068–6090`; `tables = reported_tables(evidence)` `:6095`; suppression `:6098–6104`; `on_invoice` `:6106–6129`; `InvoiceBill` branch `:6136–6142`; statement fault fallback `:6152–6160`); `run` `:5854` (engines `:5880–5906`; `pay_tables` `:6006–6007`); `record` statement rebuild `:5705–5727`; `EXTRACTION_VERSION` `:68` | P2 – P5 |
| Viewer shape | `extraction.py` `viewer_cell` `:1370`, `viewer_row` `:1374`, `pay_tables_for_viewer` `:1401` (id, page, roles by cell index, header rows, rows, guesses) | Generalised for every engine; `pay_tables` itself unchanged (P5) |
| Engine adapted tables | `finance/bill_tables.py` `BillTables.adapted` `:74`, `guesses` `:75`; `finance/receipt_tables.py` `ItemTables.adapted` `:79`, `adapted_table` `:388`; `finance/investment_tables.py` `Holdings.adapted` `:104`, `adapted_table` `:459`; `finance/paystub_tables.py` adapted pay table `:512`, `cell_of` `:454`, `PageMap.native_cell` `:449` | Viewer tables per part (P5) |
| Statement engine | `finance/statement_tables.py` `StatementReading` `:96` (`tables`, `roles`, `pages`), `Reader.__init__` `cell_words` `:487`, table id from native cells `:995–1001`, `engine_pages` `:1068`, `read` `:1073`; `documents/table_engine.py` `EngineTable` `:166`, `EngineRow` `:121` (`dates`, `amounts`, `word_ids`, `candidate`), `Column` `:110`, `read_page` native-cell map `:968`, `others` `:1042` | A viewer adapter for the statement engine (P5) |
| Old reader / import (unchanged) | `finance/pdf_import.py` `native_spec` `:277`, `native_rows` `:288`, `structure` `:334` (`layout.tables` `:345`), `as_analysis` "other" tables `:741–746`, `other_top` `:858–861`; `finance/statement_rows.py`; `evals/run.py` `table_readers` `:225–240`; `scripts/statement_diagnose.py` `:509–510`, `viewer_context` `:531` | FR-208, OD-5 |
| Page | `app/static/trace.js` `PAY_ROLES` `:258`, `render` `:358` (Tables tab `:367–420`: printed tables `:367–373`, empty messages `:375–383`, captions `:388–389`, role labels `:415–416`), `showPage` `:466` (`:473`), `highlight` `:493` (`:499`), `setEngineTables` `:543`; `app/static/document_v2.js` `doc2EngineTables` `:350`, `run.result?.pay_tables` `:369`; `app/static/receipt.js` `citedTargets` `:96`, `ledgerRows` `:430`, `paystubBreakdown` `:616`; `document_v2.js` `doc2Fields` `:647`, `doc2RowSources` `:950`, `doc2Other` `:1039` | P6 |
| Tests reused | `tests/test_pdf.py` `make_pdf`, `pdf_store`; `tests/statement_account_fixtures.py` (`w_pages`, `w_rows`, `w_summary`, `s_pages`, `s_replies`, `d_pages`, `page`, `table_items`, `stub_row`); `tests/bill_engine_fixtures.py` `left`, `amounts_at`, `heading`; `tests/receipt_engine_fixtures.py` `online_items`; `tests/investment_engine_fixtures.py` `brok_pages`; `tests/paystub_engine_fixtures.py` `ps_pages`; `tests/model_server.py` `by_schema`; `tests/conftest.py` `local_model`, `assert_ledger_healthy`; `tests/receipt_engine_baseline.py` (the shape of a START_HEAD baseline script, `-I`, `sys.path` set-up); `tests/test_paystub_engine_browser.py` `served`, `:55` `test_sc71_…`; `tests/test_investment_engine_record.py` `anchoring` fixture `:312–322` (`getattr(native_values, "anchor_rows" / "anchor_summary")`) | New modules reuse them |
| Tests edited (contract table) | `tests/test_layout_consumers.py::test_native_invoice_and_statement_copy_amount_not_unit_price_or_balance` `:66`, `::test_invoice_summary_and_holdings_keep_distinct_native_columns` `:517`, `::test_native_paystub_reaches_ledger_search_and_source_cells` `:102`; `tests/test_statement_rebuild.py::test_an_opening_balance_cited_from_the_tables_beginning_balance_row_is_its_balance_cell` `:935`, `::test_sc18_p8_a_rebuild_that_fails_in_read_falls_back_…`; `tests/test_table_engine_record.py::test_sc19_an_engine_fault_falls_back_…`; `tests/test_document_v2_browser.py::test_native_pdf_cells_highlight_transformed_words_and_keep_original_text` `:30` | Edited only as the contract states, in the slice named |
| Tests edited (R-B1, pending) | The seven version pins above | SL-02, only after R-B1 is resolved |
| Docs | `docs/documents.md` "PDFs" `:271` (the **Tables** paragraph `:306`); `docs/ui.md` component table row `sourceViewer` `:788` (under "Observability components" `:750`; the code's citation `docs/ui.md "Source viewer"` names this row, not a heading); `docs/ui.md` "Screen rules" `:8`; `docs/open-work.md` "PDF table engine" `:319` | SL-07 |

## Architecture, contracts, data flow and decisions

### P1 The rule
A printed grid (`pdf_layout.PDFTable`, projected as a `source="pdf_text"` table) reaches no model and no Record decision. It stays in
three places only: the saved reading (unchanged, FR-208), the evidence lines and ids derived from it (FR-203), and the identity /
old-reader / import-display / Find uses of FR-209. The finder and `reconstruct` are not touched.

### P2 Context tables (FR-202)
- **`layout_context.context_tables(evidence)` (new).** The tables a model or Record may be given: for each page that is not
  `native_page`, its `vision_tables.tables` (as `evidence_tables` gives them today); for a native page, none. A flat reading (no
  `pages`) gives `getattr(evidence, "vision_tables" …)` exactly as `evidence_tables` does for it today. It never calls `project_page`'s
  table result. `evidence_tables` and `viewer_context` stay for the projection's own tests and the payload (G9).
- **`extraction.reported_tables` is deleted;** its five call sites (`:5874`, `:6095`, `:6127`, `:6141`, `:6142`) call `context_tables`.
  `without_printed_tables` (`:1365`) is deleted and its three callers (`pay_tables_of` `:1358`, `read` `:6104`, `on_invoice` `:6128`)
  use their table list as is: it no longer holds a `pdf_text` table,
  so the result is the same list. `anchor_paystub` `:2588` and `read` `:6186` compare `source == "pay_engine"` only.
- **`reasoning.interpret`** (`:106`) uses `context_tables(result)`.
- **The headings sentence (G2).** `read_form` sends "Use reported_tables headings to identify each amount's column…" when the summary
  request's own context is non-empty (`if summary_context:` replaces `if tables:` at `:5392`). Since `context_tables` holds only engine
  and vision tables, this is FR-202's "only when the context holds an engine or vision table", per request. Consequence on engine kinds:
  a part whose engine tables lie on no summary line loses the sentence; SC-198 step 2 expects exactly that (baseline ∧ context).
- **Classification** uses `whole(lines, notes)` on a text PDF with no vision table (G1: `table_summary` is used only when context
  tables exist), because `extract` already does `table_summary(...) if tables else whole(...)`.
- `paystub_table_context`'s label map (`:1239`, engine sources shown to the model as `"pdf_text"`) is a label, not a read, and stays (G10).

### P3 No anchoring on the printed grid (FR-204 – FR-206)
- **Generic branch removed.** `read` `:6210–6222` (the `elif tables and header is not None and … != "investment_statement"` branch) is
  deleted. For every kind without an engine path in `read` (bank and card statements, confirmations, tax forms, loans, employment and
  every other header kind) header and rows are the model's, checked by today's checks (`ask`'s citation check with its retry, then a
  failed run; `confirmation_rows` `:4863`; `tax_form_rows` `:4912`; statement balances and `missed_statement_lines` `:1099`).
  `cell_references` stays `[]` and `summary_references` `{}` for them. On a scan the branch was already a no-op (both functions build
  `by_line` from `pdf_text` tables only, `native_values.py:34`, `:86`), so scans are unchanged.
- **Missed-row pass.** `missed_rows` (`:5506`) no longer anchors: the `if tables:` anchoring block (`:5524–5527`) and the parallel
  `references.insert` (after `:5533`) go; found rows are placed in printed order as today, and `references` is returned as given (it is
  `[]` for every statement now). Its `tables` parameter is dropped with its one caller (`:6235`).
- **`native_values.anchor_rows` / `anchor_summary` become shims** that take nothing: `anchor_rows(kind, rows, tables, notes)` returns
  `(list(rows), [{} for _ in rows])`, `anchor_summary(header, tables, notes)` returns `(header, {})`, neither touches `notes`, and
  neither reads `tables`. Nothing in `src/` calls them. Why kept: `tests/test_investment_engine_record.py:312–322` wraps them by name
  (not on the contract's edit list, so deleting them is a stop), and the contract's edit for the three anchoring tests reads "given the
  same tables, nothing is taken from them (values as the items gave them, no references)". `ROLES`, `SUMMARY_ROLES` and `column` are
  deleted unless another module imports them (the slice greps; `reference` stays, it labels engine cell references).
  `docs/open-work.md` records deleting the shims (and the fixture's `getattr`) with the old statement path.
- **Grid-row notes removed (H6).** `read` `:6236–6255` reads only `pdf_text` tables; with none in `tables` it can never fire, and
  FR-209 forbids the read. The block is deleted: "Several extracted records cite the same native table row…" and "{n} native table
  row(s) were not accounted for…" no longer appear. For pay stubs, bills, receipts, invoices and investment statements this is already
  true today (their printed tables are suppressed); for bank and card statements it is true today on rebuilt pages only (their tables are
  dropped before the block, `:6231–6233`), so the change reaches statement pages the engine didn't read (H6).
- **What each kind keeps** (FR-205, FR-206): confirmations' quantity × price ± fees check and citation-only quantity / rate, always
  proposed (`:5821–5829`); tax forms' box number and citation check, a repeated box counted once, always proposed; a statement page the
  engine didn't read (no engine table, or the `REBUILD_FAILED` fallback) keeps the model's rows, directions and amounts, checked by
  citation, `missed_statement_lines` and the balance check; loans and header-only kinds keep the model's cited values.

### P4 Version (FR-210, FR-211, G15)
`EXTRACTION_VERSION = "typed-extraction-v61-no-printed-grid"`. No migration, no stored-data change; `kept_reviewed` protects verified
and rejected records as today. Determinism: P2 – P5 add no clock, randomness, model or network call; the viewer tables are a pure
function of the reading and the run's engine results.

### P5 Engine tables in the run result (FR-207 data, G8)
- **Key.** The run result gains `engine_tables`: a list in `pay_tables_for_viewer`'s shape (`id`, `page`, `roles` by cell index,
  `header_rows`, `rows` with `id`, `line_id`, `total`, `cells` of `id`, `quote`, `word_ids`, `line_id`; `guesses`), one entry per table
  per page, for the bill, item, holding and statement engines. `pay_tables` is unchanged (SC-194 step 1 compares it to CH-5).
- **`extraction.engine_tables_for_viewer(part, guesses)` (new)**, generalising `pay_tables_for_viewer`'s table loop: for each
  `part.adapted` table and each of its `pages`, the rows on that page (`getattr(row, "page", None)` else `line_page(row.line_id)`),
  `viewer_row(row, getattr(row, "total", False))`, `roles = dict(table.roles)`, guesses = the texts of `guesses` whose `table_id` is
  the table's, on the table's first page only (as `pay_tables_for_viewer`). `pay_tables_for_viewer` keeps its own code path.
- **Which part.** `read` returns `engine_tables` per reading: from `bill_part` when `from_columns` and not `invoice_read`; from
  `item_part` when `from_items` (receipt, or an invoice read by the item engine); from `holding_part` (after `investment_tables.choose`)
  when `from_holdings`; else `[]`. Guesses: the reading's `guesses` (already `asdict` with `table_id` and `text`). So the tables shown are
  the ones that reading's rows request carried (SC-194 step 1's oracle).
- **Statements.** `statement_tables.viewer_tables(reading, result)` (new, pure; `result` is the saved reading, for word boxes through
  `table_engine.PageView`). Tables: every `reading.tables` table of kind `transactions`, `balance` or `schedule` (kind `other` is not
  shown: the engine read nothing from it). Per page of the table:
  - **Header row**, one cell per column (cell 0 is the first column, as every statement column is a real column). The heading lines are
    the page's layout lines whose whitespace-normalised text is in `table.headings` and that lie above the table's first row on that
    page; a column's header cell holds the words of those lines whose box's horizontal centre lies in `column.zone`, its quote those
    words joined by spaces, its `word_ids` theirs and its `line_id` the first such word's evidence line (as `PageMap.layout_lines` gives
    it). A page with no printed heading (a continuation page) has blank header cells with no words; they are not buttons (SC-194 step 5
    concerns non-blank cells). No engine code changes for this.
  - **Body rows**: every `EngineRow` on that page in printed order, **except rejected rows** (`reject` set: not recorded, so not
    shown); a `candidate` row (an opening / closing balance line) is shown with `total: true` (drawn muted, as a pay total row). One
    cell per column: a date column's cell from the row's date token whose box lies in the column's zone, an amount column's from
    `row.amounts[column.id]`, the text column's from the row's `word_ids` that are in no date or amount token; a cell's `word_ids` are
    its tokens' words, `line_id` the row's first evidence line; a column with nothing printed is a blank cell.
  - **Ids.** Row `{table.id}-p{page}-row-{row.row}` (header `{table.id}-p{page}-head`); cell `{row id}-cell-{i}` by column index,
    except that a body cell whose words are exactly one native cell takes that cell's id (as `PageMap.native_cell` does for the other
    engines), so Find and `data-cell-id` agree with saved citations. Deterministic for one reading.
  - `roles[i]` is `date` / `description` for date / text columns, else `reading.roles[table.id][column.id]` (`in`, `out`, `signed`,
    `balance`, `other`). No guesses.
- **How the statement tables leave `publish`.** The statement engine is read inside `ExtractionService.publish` (`rebuild`,
  `:5706–5727`), which returns `(normalized record, publication)` to `record` (`:6355`). `publish` gains a keyword `viewer=None` (a
  dict); `record` passes a fresh `{}` and, after `publish` returns, sets `result["engine_tables"] = viewer.get("engine_tables", [])`.
  `publish` fills `viewer["engine_tables"] = statement_tables.viewer_tables(rebuild, evidence)` right after `statement_tables.read`
  succeeds with `rebuild.available`; on `REBUILD_FAILED`, an unavailable rebuild, or any return before the read, nothing is set, so the
  result holds `[]`. Nothing goes into `normalized` or `publication` (SC-198 compares the normalized record field by field). The engine
  is read only when `publish` resolved a currency (`:5707`), so a statement with no currency shows the no-table message, as its record
  has no engine rows either.
- **Run.** After the transaction's outcomes, `result["engine_tables"]` is every reading's (`read`, P5 "Which part") and every
  outcome result's (`record`, statements) `engine_tables`. Entries with the same `(id, page)` (two parts of one file reading rows of one
  table on one page) are merged into one: their rows in printed order (by the position of each row's `line_id` in the evidence lines),
  header rows and guesses from the first. `pay_tables` is set as today. Both are in `result_json`; nothing else is stored. `run` pops
  `engine_tables` from each outcome result before building `result["segments"]` (`:5996`), so a segment entry carries no copy.

### P6 The Tables tab (FR-207, OD-4)
UI work: the slice loads **`ui-ux-pro-max`** (visual decisions; persisted system `design-system/home-manager/MASTER.md`) and
**`ui-redesign`** (process, the selector contract, synthetic before/after screenshots with its `.claude/skills/ui-redesign/scripts/ui_shots.py`), and keeps
`docs/ui.md` "Screen rules" (tokens only, no new hex, no CDN asset, no framework or build step, strict CSP, decision in view, source
beside the record, money from the server). The change reuses existing components only (`.sv-table`, `.sv-role`, `.sv-guesses`,
`.link-button`); no new token or stylesheet rule is planned, and any the skill proposes is limited to `style.css`'s token block.
- `document_v2.js` (`:369`) passes `[...(run.result?.pay_tables || []), ...(run.result?.engine_tables || [])]` to `setEngineTables`;
  the empty-run path passes `[]` as today.
- `trace.js` `render` no longer reads `result.layout_context.tables`: the tab lists the engine tables, then the vision tables of
  pages with no engine table (as today). The `native` branch (`:373`, the "From PDF text positions" caption, the native find-cell) is
  removed. Every engine table is captioned `Page N · Table k · Read from the printed columns` (today's engine caption) with find-cells
  (`highlight(cell.word_ids)`, `tell(null, [cell.line_id])`) as the pay table has.
- **Roles.** A `ROLE_LABELS` map replaces `PAY_ROLES` at the header: today's pay entries verbatim (SC-71 unchanged), plus `charge`
  "Charge", `line_total` "Line total", `unit_price` "Unit price", `quantity` "Quantity", `price` "Price", `value` "Value",
  `cost_basis` "Cost basis", `gain` "Gain or loss", `in` "Money in", `out` "Money out", `signed` "Amount", `balance` "Balance", `date`
  "Date", `description` "Description" (wording may be refined by `ui-ux-pro-max`; the `data-role` value is always the role key, which
  is what the contract asserts). Every header cell with a role gets `data-role`; one whose role has no label gets no `.sv-role` line
  (today `data-role` is set only for a labelled pay role, `trace.js:415–416`; that gate goes).
- **Empty tab (G7, tab level).** When the tab has no table to show: not read yet → today's message; an `embedded_text` page with no
  layout → today's Read-again message; a `vision_table_invalid` issue → today's message; else, when the reading has an `embedded_text`
  page with a layout → exactly `No table was read from the printed columns on this page. The extracted text is available in Text.`
  (this replaces today's "No reliable table structure…" and the `pdf_table_ambiguous` message for text readings); else (a scan) today's
  message. A text page with no table in a file whose other pages have tables adds nothing (G7).
- Find on a record is unchanged: `showPage` / `highlight` still resolve a printed cell id or `{table.id}-row-{n}` id through the saved
  `page.layout.tables` (FR-203, FR-209).

### P7 Reading-site scanner (SC-199, G10)
`tests/test_table_finder_sites.py` holds a scanner function `hits(path, text)`. Python: parse with `ast`, drop docstring line ranges and
`#` comments (via `tokenize`); JS: drop `//` comment tails. Patterns (regex on the remaining code): `\blayout\w*\??\.tables\b` (so
`layout_page.tables` counts), `\.kind\s*[!=]==?\s*"table"` and its reverse, `\bproject_page\(`, `\bevidence_tables\(`,
`\breported_tables\(`, a comparison with `"pdf_text"` (`[!=]==?\s*"pdf_text"`, `"pdf_text"\s*[!=]==?`, `"pdf_text"` inside an `in (…)`
tuple), `-layout-table-`, `layout_context\??\.tables`, `\btable_grid\b`, `\bPDFTable\b`, `\bPDFCell\b`. The enclosing function is the
innermost `def` (Python, by `ast`) or the nearest preceding `function name(` / method `name(…) {` (JS). The allowlist, `(file,
function) → category`, expected after SL-05:

| Category | Entries |
|---|---|
| reader | `documents/pdf_layout.py` (whole file); `documents/pdf_reader.py` (whole file) |
| lines (FR-203) | `layout_context.native_page`, `project_page`, `evidence_lines`, `evidence_tables`, `viewer_context` (G9); `extraction.units` |
| cell identity | `paystub_tables.PageMap` construction (`:416`); `table_engine.read_page`; `statement_tables.Reader.__init__`; `extraction.anchor_paystub.named` and `ExtractionService.read` (the `== "pay_engine"` comparisons only if the regex still matches them; else not listed) |
| old reader (D4) | `pdf_import` module imports, `native_rows`, `structure`; `scripts/statement_diagnose.py` (module level) |
| import display (OD-5) | `pdf_import.as_analysis`, `pdf_import.other_top` |
| find | `trace.js` `showPage`, `highlight`; `receipt.js` `citedTargets`, `ledgerRows`, `paystubBreakdown`; `document_v2.js` `doc2Fields`, `doc2RowSources`, `doc2Other` (the last five compare a saved cell reference's `source` with `"pdf_text"`: engines label their cell references so, `native_values.reference`) |

The worker runs the scanner, and every hit must match an entry above. An unexpected hit is removed from `src/` if it reads the grid
to decide something, and otherwise brought to the orchestrator; the allowlist is not widened silently. The test asserts no entry in
`native_values`, in `extraction`'s prompt / anchoring / viewer code, in `reasoning.interpret` or in `trace.js` `render`. Each entry has
at least one hit (no stale entry), and the self-test of SC-199 step 4 passes.

### P8 Characterization baseline (SL-01)
`tests/table_finder_baseline.py`, run once on START_HEAD as `.venv/bin/python -I tests/table_finder_baseline.py`, in the shape of
`tests/receipt_engine_baseline.py`: a temporary library, the loopback model double, synthetic fixtures only. It writes
`tests/table_finder_data/baseline.json` with CH-1 – CH-7 exactly as the contract lists them, and exits 1 writing nothing when a
**premise** check fails (CH-1, CH-2, CH-3, CH-4, CH-7). CH-5 covers every engine-read fixture the contract names (S, S + DAILY, W
without the fault, BL-UTIL, RC-ONLINE, IN-BROK, the pay stub `ps_pages`) and every file of the five generators at their committed
seeds, recorded with each generator test's own stub builder (imported from its test module, not rewritten). The JSON stores hashes
for saved layouts and canonical JSON for records and requests; keys are sorted so the file is byte-stable. It is committed in SL-01
and never regenerated by changed code.

### P9 Fixtures (FR-213)
`tests/table_finder_fixtures.py`: builders for CF-GRID, CF-LABEL, TX-1099 and LN-GRID drawn with `make_pdf` and the existing helpers
(right edges by Helvetica AFM widths as `bill_engine_fixtures` computes them), each page ending with the words-only footer; ST-FAULT is
`sf.w_pages()` (G12); the stubs STUB-CF-GRID, STUB-CF-LABEL, STUB-TX, STUB-W-RIGHT / BAL / DIR, STUB-LN by schema citing lines found by
a needle in the request's own lines; the expected values as hand-written literals with the contract's arithmetic in comments; the
P-checks and the C-no-grid, C-no-anchor, C-cited, C-docs helpers. A P-check that fails moves the fixture's geometry, never an
expected value.

### P10 The unchanged guard and its difference categories (SC-198, SL-03)
`tests/test_table_finder_unchanged.py` compares CH-5 / CH-6 field by field and sorts every difference into one category, printing
fixture (or generator seed and index), field, baseline and new value:
- **(a) expected**: a `-layout-table-` table id gone from a request's `reported_tables`; the headings sentence gone from a request
  whose context now holds no engine or vision table (SC-198 step 2's rule). Pass.
- **(b) R5 / U2 / G3**: any difference in an engine-read statement's header field (value, status, evidence quote, cell reference /
  `summary_cell_evidence`, locator `cells`). **STOP**, unless the human pre-accepted G3 at plan approval; then evidence- and
  reference-only differences pass and are listed in the handoff, and a value or status difference still STOPs.
- **(c) FR-202 request shape (G1-ext)**: on a file whose requests carried the printed grid before (Classification of every text PDF;
  bank / card statement summary and rows requests), a request's line ids or the number of rows requests differ because the summary is
  now chosen by `whole` instead of `table_summary` (`:5361`, `:1275`, `:2655`) or the rows are chunked by `chunks` instead of
  `paystub_chunks` (`:5470`, `:1004`, `:1253`); and a record note that comes only from that choice ("The document is too long to read in
  one call…"). **STOP**, unless the human pre-accepted G1-ext at plan approval; then these pass and are listed.
- **(d) H6**: one of the two grid-row coverage notes gone from a statement page the engine didn't read. Pass when H6's default stands
  (listed in the handoff).
- **(e) anything else** on a file with no (c) difference (a recorded value, row, direction, status, issue, guess, cross-check count, evidence quote or locator, a saved
  layout hash, `PDF_VERSION`, the old reader's output, PDF import's "not a transactions table" entries, `pay_tables`): a defect in
  SL-02 to fix, never a baseline edit. On a file that also has a (c) difference, any other difference is reported with it and STOPs
  with it (the stubs may answer differently once the requests change); the worker never restores grid-sized chunking to remove it.
The baseline is never regenerated. SL-03 runs the guard on every CH-5 / CH-6 item; SL-06 and the Final verification run it again.

### Decisions taken in this plan (contract gaps the contract leaves to the plan; none changes an expected value)
- **G2** the sentence goes with the summary request's own context (P2).
- **G7** the message is tab-level (P6).
- **G8** key `engine_tables`; roles and labels as P5 / P6; `data-role` is the role key.
- **G9** `layout_context.tables` is kept in the payload (unused by the page). Evidence: `tests/test_layout_consumers.py:53` asserts it
  and is not on the edit list. So `tests/test_vision_indent.py` and `tests/test_pdf.py` are not edited.
- **G10** allowlist as P7.
- **G11, G12, G13, G14** taken as the contract reads them (SC-190's "no anchoring note" is C-no-anchor; ST-FAULT is W; STUB-LN cites both
  values on the grid row; SC-197's seed is the new code under the old label).
- **G15** `typed-extraction-v61-no-printed-grid`.
- **G16** `cross_checks` is read as the count of trades whose quantity × price ± fees holds; SL-01 records CF-LABEL's count (CH-1). If
  the record counts other checks, SL-02 STOPs (a spec amendment), it does not edit 2 / 1.

## Decisions for the human at plan approval
The plan adopts the contract's stated reading for each; nothing below blocks building except R-B1.

| # | Decision | Plan's default | What changes if you choose otherwise |
|---|---|---|---|
| R-B1 | The seven `EXTRACTION_VERSION` pins (Base) are not on the contract's edit list | Amend the contract's table to add them (string or `LIKE` prefix only) and re-approve, or tell the orchestrator in writing to treat them as listed | Without either, SL-02 STOPs at the version bump; FR-210 can't be met without editing them |
| G1 | "Engine-kind requests unchanged" | Read as: engine and vision tables, schemas and line ids of every request unchanged; only `-layout-table-` entries go (Classification of every kind and bank / card statement requests do change); long documents may pick different summary lines once no grid is in context | A stricter reading ("byte-identical requests for engine kinds") contradicts FR-202 for Classification and statements: it needs a spec amendment |
| G1-ext (raised by pass 1) | On statements (an engine kind whose requests carry the grid today) and every text PDF's Classification, removing the grid can change which summary lines are sent (`whole` vs `table_summary`), where rows requests are chunked, and the "too long to read in one call" note, on files over the size limits; SC-198 step 2 compares request line ids | **Not pre-accepted.** SL-03 sorts these as category (c) (P10) and STOPs if any occurs | Pre-accept them as FR-202's consequence: category (c) then passes and is listed in the handoff. Rejecting them needs a spec change (keep `table_summary` / `paystub_chunks` sizing as if the grid were there) |
| G3 | U2 / R5: an engine-read statement's header amount cited on a grid row gets the cell's quote and a cell reference today | **Not pre-accepted.** SL-03's SC-198 comparison STOPs on any header difference (category (b), P10) and prints fixture, field, baseline and new value | Pre-accept "evidence of a header amount cited on a grid row becomes the model's citation, values equal" now: SL-03 then accepts evidence / reference-only header diffs (listed in the handoff) and still STOPs on a value or status diff |
| G4 | The engine-fault fallback keeps the model's misreads | Adopt FR-206 / R3: on S under the fault, s2 becomes the model's 0.38 (its balance cell) instead of 0.02; the balance check sends it to review | Keeping a grid-based direction / amount repair there contradicts FR-204; needs a spec change (or an engine-based repair, a new phase) |
| G5 | SC-191's "box on a grid row" | Box 2a printed as the lot grid's last row (deterministic) | A two-column page sharing rows depends on the reader's gutter rules; the fixture and P-check change, not the expected boxes |
| G6 | "Find on trade 1" (SC-195) | Read as the locator check plus lighting the trade's line in the viewer (`doc2.viewer.highlight([...])`); no new control on the confirmation record | If you want a Find / Source control on confirmation trades, one more UI slice adds it (`receipt.js` `renderConfirmationRecord`, a `confirmation` provenance type in `finance/provenance.py` and `app/api.py`, `docs/ui.md`), planned with `ui-ux-pro-max` and `ui-redesign` |
| H6 (raised by the plan) | The two grid-row coverage notes ("Several extracted records cite the same native table row…", "{n} native table row(s) were not accounted for…") stop on text pages with no engine, because they read the printed grid (FR-209) | Remove them. Statements keep `missed_statement_lines`; confirmations and tax forms always wait; a loan (LN-GRID's uncited 09/01 row) or another header-only kind loses that note. SL-01's CH-1 – CH-4 record where it fires today | Keeping a coverage note needs a line-based rule (uncited lines with a date and an amount, as statements have) for other kinds: a spec change |
| H7 (housekeeping) | `docs/open-work.md` has an uncommitted edit that isn't this feature's | Commit or discard it before SL-07 | SL-07 STOPs rather than editing over it |

## Error handling, idempotency and recovery
- Citation failures, retries and failed runs are today's (`ask`): FR-204's "retried, then failing the run". SC-190 variant (c) pins it.
- An engine fault: each kind's failure note and scan-like read as built; none of them uses the printed grid any more (P3).
- `engine_tables` is derived per run; a failed or cancelled run stores none; Extract again recomputes it (FR-211).
- No saved reading, layout, record, correction or locator is rewritten (C-docs, SC-196); Extract again on a verified or rejected record
  is `kept_reviewed` (SC-197).

## Privacy/security and migration impact
No migration, no stored-data change, no new dependency, no model or network call (C-net stays). Fixtures are synthetic and in Git;
nothing reads `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`. The UI change adds no asset, CDN or inline script (CSP).

## Vertical slices
Every slice: targeted checks only. Any failing existing test that the contract's edit table (plus R-B1 once resolved) does not list is a
**STOP** (ask the human), never an edit.

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-213; CH-1 – CH-7; P-checks of SC-190 – SC-193 | none (START_HEAD, clean tree) | `tests/table_finder_fixtures.py` (P9); `tests/table_finder_baseline.py` (P8); `tests/table_finder_data/baseline.json` (written by the script on START_HEAD, committed); `tests/test_table_finder_record.py` (P-check tests only, `-k pcheck`). No `src/` change. **STOP:** the script exits 1 on a premise failure (CH-1 – CH-4, CH-7) → ask the human; never edit an expected value. G16: record CF-LABEL's `cross_checks` | `.venv/bin/python -I tests/table_finder_baseline.py` (exit 0, JSON written); `.venv/bin/python -m pytest tests/test_table_finder_record.py -k pcheck -q`; `git diff --quiet START_HEAD -- src` |
| SL-02 | FR-202, FR-204, FR-205, FR-206, FR-210, FR-211; SC-190 (a – c), SC-191, SC-192 (steps 1 – 6), SC-193, SC-197; the contract's failure variants (retry, duplicate capture, restart, engine fault then recovery) | SL-01 | `documents/layout_context.py` (`context_tables`); `documents/extraction.py` (P2, P3, P4); `documents/reasoning.py`; `documents/native_values.py` (shims); edits the six contract-listed tests as the contract states (`test_layout_consumers` ×3, `test_statement_rebuild` ×2, `test_table_engine_record` ×1); the seven version pins **only after R-B1**; `tests/test_table_finder_record.py`. **STOP:** R-B1 unresolved; any unlisted test failing; G16 mismatch | `.venv/bin/python -m pytest tests/test_table_finder_record.py -k "pcheck or sc190 or sc191 or sc192 or sc193 or sc197 or retry or duplicate or restart or recovery" -q`; `.venv/bin/python -m pytest tests/test_layout_consumers.py tests/test_statement_rebuild.py tests/test_table_engine_record.py tests/test_investment_confirmations.py tests/test_tax_lots.py tests/test_investments.py tests/test_provenance.py tests/test_extraction.py tests/test_paystub_cleanup.py tests/test_paystub_engine_record.py tests/test_bill_engine_record.py tests/test_bill_split.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_investment_engine_record.py tests/test_vision_indent.py tests/test_pdf.py tests/test_bill_account_holder.py tests/test_bill_printed_total.py tests/test_dining_receipts.py -q` |
| SL-03 | FR-208, FR-212, FR-202 (SC-198 step 2); SC-198 (1 – 4) | SL-02 | `tests/test_table_finder_unchanged.py` (P10). No `src/` change unless a category (e) defect is found, then only the SL-02 code that caused it. **STOP:** a category (b) difference (R5 / U2 / G3) or a category (c) difference (G1-ext), each unless the human pre-accepted it; never a baseline edit | `.venv/bin/python -m pytest tests/test_table_finder_unchanged.py -q`; `.venv/bin/python -m pytest tests/test_pdf_layout.py tests/test_pdf_imports.py tests/test_table_engine.py tests/test_table_engine_generator.py tests/test_paystub_engine_generator.py tests/test_bill_engine_generator.py tests/test_receipt_engine_generator.py tests/test_investment_engine_generator.py -q` (unchanged) |
| SL-04 | FR-207 (data), FR-211 for `engine_tables`; SC-194 steps 1 – 2 (API); plan-level: `pay_tables` equals CH-5's capture; Extract again gives an equal `engine_tables` (determinism) | SL-03 | `documents/extraction.py` (P5: `engine_tables_for_viewer`, `read` returns it, `publish(viewer=…)`, `record` and `run` merge it); `finance/statement_tables.py` (`viewer_tables`); `tests/test_table_finder_record.py -k "sc194 or viewer_tables"` (the API steps; a unit test of `viewer_tables` on S and W: header cells hold the heading words with their word ids, rejected rows absent, candidate rows `total`, roles as P5; Extract again on BL-UTIL and S gives an equal `engine_tables`) | `.venv/bin/python -m pytest tests/test_table_finder_record.py -k "sc194 or viewer_tables" -q`; `.venv/bin/python -m pytest tests/test_paystub_engine_record.py tests/test_table_engine_record.py tests/test_statement_rebuild.py tests/test_bill_engine_record.py tests/test_receipt_engine_record.py tests/test_investment_engine_record.py tests/test_table_finder_unchanged.py -q` |
| SL-05 | FR-207 (page); SC-194 steps 3 – 7, SC-195 (1 – 3), SC-196 step 5 | SL-04 | Loads `ui-ux-pro-max` and `ui-redesign` first; `app/static/trace.js`, `app/static/document_v2.js` (P6); `app/static/style.css` only for a token the skill requires (token block only); `tests/test_table_finder_browser.py`; edits `tests/test_document_v2_browser.py::test_native_pdf_cells_highlight_transformed_words_and_keep_original_text` as the contract states; before/after screenshots of a bill's, a statement's and CF-GRID's Tables tab with the `ui-redesign` skill's `.claude/skills/ui-redesign/scripts/ui_shots.py` on synthetic data (if the script can't open a document's Tables tab, the browser test saves the screenshots instead), attached to the handoff. Respects `docs/ui.md` "Screen rules" | `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_table_finder_browser.py tests/test_document_v2_browser.py tests/test_paystub_engine_browser.py -q`; `.venv/bin/python -m pytest tests/test_table_finder_record.py -k "sc194 or sc195" -q` |
| SL-06 | FR-203, FR-209; SC-196 (1 – 4), SC-199 (1 – 4); the re-import variant; SC-198 re-run | SL-05 | `tests/test_table_finder_sites.py` (P7); `tests/test_table_finder_record.py -k "sc196 or reimport"`; `src/` changes only to remove an unexpected grid read the scanner finds (brought to the orchestrator first) | `.venv/bin/python -m pytest tests/test_table_finder_sites.py tests/test_table_finder_unchanged.py -q`; `.venv/bin/python -m pytest tests/test_table_finder_record.py -k "sc196 or reimport" -q`; `.venv/bin/python -m pytest tests/test_pdf_imports.py tests/test_provenance.py -q` |
| SL-07 | FR-214 | SL-06; H7 resolved | `docs/documents.md` "PDFs" (code copies amounts only from engine tables; printed tables kept for citations and the old statement reader; the **Tables** paragraph says the tab shows the engines' tables and the no-table message); `docs/ui.md` `sourceViewer` row (Tables tab for every engine kind, roles, empty message); `docs/open-work.md` "PDF table engine" (FR-44 built; deleting `table_grid`, the reader's line shaping that uses it, FR-209's identity uses, the `native_values` shims and `tests/test_investment_engine_record.py`'s `anchoring` fixture go with "Remove the old statement path"; drop "Purchase confirmations and tax forms are not on the engine" for what's left: U1, OD-1's alternative, R1, R2, G6 if declined, H6's line-based coverage note). Headings unchanged. **STOP** if H7 is unresolved | every `docs/<doc>.md "Heading"` citation in `src/` resolves as before (`grep -rhoE 'docs/[a-z-]+\.md "[^"]+"' src \| sort -u`, each heading checked); `git diff --stat -- docs` shows only the three files |

## Final verification
After SL-07, once, on the final tree:
```
.venv/bin/python -m pytest -q
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_table_finder_browser.py tests/test_document_v2_browser.py \
  tests/test_paystub_engine_browser.py tests/test_bill_engine_browser.py tests/test_receipt_engine_browser.py \
  tests/test_investment_engine_browser.py tests/test_table_engine_browser.py -q
```
Before SL-01 the implement orchestrator runs the same two commands on START_HEAD (clean tracked tree) and records the failing test ids
in `plans/pdf-table-engine-table-finder/baseline-failures.txt` (referenced from `progress.yaml`). Those are the only accepted failures.
Any other failure outside the contract's edit table (plus R-B1 once resolved) is a STOP. The `table_readers` eval's counts are part of
SC-198 (CH-6), so no separate eval run is needed.

## Requirements & scenarios coverage matrix
| FR | Scenarios | Slice(s) | Test |
|---|---|---|---|
| FR-202 | SC-190 – SC-193, SC-197, SC-198 step 2 | SL-02, SL-03 | `test_table_finder_record.py`, `test_table_finder_unchanged.py` |
| FR-203 | SC-196, SC-198 | SL-06, SL-03 | `-k sc196`, `test_table_finder_unchanged.py` |
| FR-204 | SC-190 – SC-193 (C-no-anchor), edited tests | SL-02 | `test_table_finder_record.py`, the five anchoring / fallback edits |
| FR-205 | SC-190, SC-191 | SL-02 | `-k "sc190 or sc191"` |
| FR-206 | SC-192, SC-193 | SL-02 | `-k "sc192 or sc193"`, the two fallback edits |
| FR-207 | SC-194, SC-195, SC-196 step 5 | SL-04, SL-05 | `-k "sc194 or sc195"`, `test_table_finder_browser.py`, edited `test_document_v2_browser` |
| FR-208 | SC-198 steps 1, 3 | SL-03 | `test_table_finder_unchanged.py` |
| FR-209 | SC-199, SC-196 | SL-06 | `test_table_finder_sites.py`, `-k sc196` |
| FR-210 | SC-197 | SL-02 | `-k sc197` |
| FR-211 | SC-197 step 3; `engine_tables` determinism | SL-02, SL-04 | `-k sc197`, `-k sc194` |
| FR-212 | SC-198, CH-5 | SL-01, SL-03 | `test_table_finder_unchanged.py`, Final verification |
| FR-213 | SC-190 – SC-193, CH-1 – CH-4 | SL-01 | `table_finder_fixtures.py`, `table_finder_baseline.py` |
| FR-214 | — | SL-07 | doc diff at review |

| SC | Slice | Test |
|---|---|---|
| SC-190 | SL-01 (P-check), SL-02 | `-k sc190` |
| SC-191 | SL-01, SL-02 | `-k sc191` |
| SC-192 | SL-01, SL-02 | `-k sc192` |
| SC-193 | SL-01, SL-02 | `-k sc193` |
| SC-194 | SL-04 (API), SL-05 (browser) | `-k sc194` in both files |
| SC-195 | SL-05 | `-k sc195` |
| SC-196 | SL-06 (API), SL-05 (browser step 5) | `-k sc196` |
| SC-197 | SL-02 | `-k sc197` |
| SC-198 | SL-03 (re-run in SL-04, SL-06, Final) | `test_table_finder_unchanged.py` |
| SC-199 | SL-06 | `test_table_finder_sites.py` |

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Environment.** `tmp_path` libraries only; record tests through the real services (`make_pdf` → Inbox → capture → reading →
  `ExtractionService.enqueue` + `run`, `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")`, USD); API through
  `create_app` + `TestClient`; browser tests opt-in (`RUN_BROWSER_TESTS=1`, `served()`). Unit tests: `statement_tables.viewer_tables`,
  the scanner's self-test.
- **Doubles.** The model by schema (`by_schema`), requests recorded and inspected; the statement engine fault by `monkeypatch`
  (`statement_tables.engine_pages` and `read` raise); the previous version by patching `EXTRACTION_VERSION` while seeding (G14). The
  socket guard stays on.
- **Oracles.** Changed behaviour: the contract's hand-worked values (SC-190 – SC-195, SC-197). Unchanged behaviour: `baseline.json`
  captured on START_HEAD before any `src/` change (SC-196, SC-198) and the existing suites' assertions. Final state is asserted on the
  database rows (`investment_confirmations`, `investment_events`, `holdings`, `transactions`, `financial_evidence_links`), the run's
  `result_json` and the reading folder's file hashes (C-docs), never on the changed code's own output.

## Risks, unresolved decisions, alternatives
- **R-B1, G1, G3 – G6, H6, H7:** see "Decisions for the human at plan approval".
- **Unlisted test breakage beyond R-B1.** Removing the grid from Classification changes `table_summary` → `whole` on text PDFs (G1);
  a test asserting an exact Classification payload or summary-line set on a text PDF would fail. A grep at planning found none
  (`reported_tables` assertions are on engine tables, vision pages, or exclude Classification: `tests/test_paystub_cleanup.py:675`,
  `tests/test_bill_split.py:1136`), but the full suite decides; a failure is a STOP.
- **CH-5 size.** Five generators' files recorded with stubs make the baseline script slow (minutes); it runs once. If it exceeds 30
  minutes the worker may record a fixed seeded subset per generator, named in the JSON, and SC-198 compares that subset (the
  contract's "every generated file" then needs the human's acceptance; recorded as a STOP, not assumed).
- **Statement viewer cells.** P5's per-column cells for a statement are new code over `EngineRow` tokens; a description cell split
  across lines shows its words from every line of the row. Covered by the `viewer_tables` unit test on S and W.
- **Pre-existing citation.** Code cites `docs/ui.md "Source viewer"`, which is a component-table row, not a heading; FR-214 keeps
  headings stable, so it is left as is and noted in the handoff.
- **R1 – R4 of the spec** are accepted at their defaults (confirmations and tax forms always wait; balance checks send a misread
  statement to review). **R5** is G3.
- **Alternatives considered.** Changing `evidence_tables` itself to drop `pdf_text` (rejected: thirteen direct calls in unlisted tests
  expect the projection); deleting `anchor_rows` / `anchor_summary` (rejected: an unlisted fixture wraps them by name); dropping
  `layout_context.tables` from the payload (rejected: `tests/test_layout_consumers.py:53`, unlisted); a new result key per engine
  (rejected: one `engine_tables` list keeps the page's code to one path).
