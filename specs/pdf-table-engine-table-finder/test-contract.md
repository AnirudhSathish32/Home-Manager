# Test contract: pdf-table-engine-table-finder
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature pdf-table-engine-table-finder
--stage spec`. It isn't copied here, because writing it in would change it.

Every expected value comes from `spec.md`, is worked out by hand from the synthetic fixtures below (arithmetic shown), or, for
the requirements whose acceptance is "unchanged" (FR-203, FR-208, FR-209, FR-212), is today's result captured **before any
`src/` change** (the characterization baseline, CH below; the existing tests' assertions at `7b8cf3f` are the oracle for the
existing suites). None comes from running the changed code. Open decisions OD-1 – OD-6 are taken at their written defaults (the
FRs are written with them). Where the spec leaves an outcome open or contradicts itself, it is listed under "Gaps", not invented;
the gaps the human should decide or confirm before approval are marked **(human)**.

## Conventions for every scenario
- **Environment.** A `tmp_path` library and database only. Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`, `P:\EvalCorpus`
  or their Linux equivalents. Record tests go through the real services as the earlier phases' record tests do
  (`tests/test_pdf.py` `pdf_store`; the `started(…)` / `Recorded` patterns of `tests/test_bill_engine_record.py` and
  `tests/test_statement_rebuild.py`): `make_pdf` into the Inbox, `capture`, the reading (no vision call for text pages), then
  `ExtractionService.enqueue` + `run` with `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")`, home currency
  USD. API steps use `create_app(…)` with `TestClient`. Browser steps are opt-in (`RUN_BROWSER_TESTS=1`, the `served()` helper,
  as `tests/test_paystub_engine_browser.py`).
- **Synthetic PDFs only:** `tests/test_pdf.py` `make_pdf` with dict pages of positioned items `(x, y, text)`, 10 pt Helvetica,
  page 612 × 792, built with the existing helpers (`tests/bill_engine_fixtures.py` `amounts_at`, `heading`, `left`;
  `tests/statement_account_fixtures.py` `page`, `table_items`). Every new page ends with the words-only footer `This document is
  for your records. Amounts are in US dollars.` at (40, 40), so no page is sent to the vision model and the footer holds no
  amount. "r R" means the token's right edge is at x R (Helvetica AFM widths, computed by the builder). Header lines are at x 40
  from y 780 down, 12 pt apart; table rows 16 pt apart.
- **P-checks.** Before a scenario's first checkpoint the test asserts the reading has the intended shape: every page is
  `embedded_text` and `native_page` is true; the page's `layout.tables` holds exactly the `pdf_text` tables the fixture says
  (id `page-1-layout-table-k`, the stated heading cells in row 0, the stated body row count), and the lines the stubs cite are
  the stated `{table.id}-row-{n}` lines or plain lines. A failed P-check is a fixture or reader problem (move the fixture's
  geometry, never an expected value); the reader is unchanged by this feature (FR-208), so a P-check that passes on the baseline
  commit passes after it.
- **C-net.** The autouse fixture blocking non-loopback sockets stays on. Only `local_model` on loopback is reachable.
- **Shared checks**
  - **C-no-grid:** for **every** request in `local_model["requests"]` of the run (Classification included), no entry of the
    request's `reported_tables` has a `table_id` containing `-layout-table-` (the id is the test, because engine tables are
    labelled `source: "pdf_text"` in the context, `extraction.paystub_table_context`). For the four new fixtures (no engine
    table, no vision table) every request also has no `reported_tables` key or an empty one, and no request's text contains
    `Use reported_tables headings to identify each amount's column` (FR-202).
  - **C-no-anchor:** `documents.native_values.anchor_rows` and `anchor_summary` (if they still exist) are wrapped with spies;
    no call during the run receives a table whose `source` is `pdf_text` or whose id contains `-layout-table-`; and no issue or
    note of the record contains any of: `has no unambiguous native source column; check the row.`, `has no unambiguous native
    source cell; check its column.`, `A statement amount has no debit/credit column; check its direction.`, `A row cites several
    native table rows; its column associations need review.`, `A table row with an unresolved required amount was left out of the
    ledger; review the source.` (FR-204).
  - **C-cited:** every recorded amount's evidence quote is in the text of the line it cites (today's check; the run would
    otherwise have failed validation), and no recorded evidence or locator names a reference with `source: "pdf_text"` that
    came from anchoring (a locator's `cell_ids` / `table_id` written by the engines' identity uses, FR-209, are allowed).
  - **C-docs:** the sha256 of each fixture's original and every file of its reading folder is unchanged by Extract and Extract
    again (FR-208: no saved reading is rewritten).
  - **C-ledger:** `tests/conftest.py` `assert_ledger_healthy(store)` passes at the end of every record test.
- **Doubles**

| Component | Real or double | Specification |
|---|---|---|
| PDF reader | Real | Every PDF fixture is read by the real reader (`pdf_layout.reconstruct`, `PDF_VERSION` `pdf-pages-v4-indent`). |
| Reasoning model | `local_model` by schema (`tests/model_server.py` `by_schema`) | Fixed answers per scenario (below); each answer cites lines found by a needle in the request's own lines (as `statement_account_fixtures.stub_row` does), quoting the cited line's whole text unless stated. Requests are recorded and inspected (C-no-grid). No live model output is asserted. |
| Statement engine fault (SC-192, CH-3) | `monkeypatch` | `finance.statement_tables.engine_pages` and `statement_tables.read` raise `RuntimeError("injected engine fault")`, as `tests/test_table_engine_record.py::test_sc19_an_engine_fault_falls_back…` does. |
| Previous version (SC-196, SC-197) | Fixture | `monkeypatch.setattr(extraction, "EXTRACTION_VERSION", "typed-extraction-v60-investment-engine")` while recording the seed, as the investment contract's SC-185 seeds v59. |
| Clock | Real | No assertion depends on today's date. |
| Generators (SC-198) | Real, seeded | `tests/table_engine_generator.py`, `paystub_engine_generator.py`, `bill_engine_generator.py`, `receipt_engine_generator.py`, `investment_engine_generator.py` with their committed seeds; `python -m evals.synthetic` for the `aligned` cases. |

- **Test files (new unless stated):** `tests/table_finder_fixtures.py` (builders, stubs, hand-written expected values);
  `tests/table_finder_baseline.py` (the characterization script, run once on START_HEAD, writing
  `tests/table_finder_data/baseline.json`, as `tests/receipt_engine_baseline.py` does); `tests/test_table_finder_record.py`
  (SC-190 – SC-193, SC-196, SC-197, API steps of SC-194, SC-195); `tests/test_table_finder_unchanged.py` (SC-198);
  `tests/test_table_finder_sites.py` (SC-199); `tests/test_table_finder_browser.py` (browser steps of SC-194 – SC-196, opt-in);
  the existing tests listed under "Existing tests this change edits". The plan may rename them; the traceability table moves
  with them.
- **Cleanup.** pytest removes `tmp_path`; browser tests close through `served()`; the baseline script uses a temporary folder
  and removes it.

## Characterization first (FR-212, FR-213, R5, U2)
The first slice changes no `src/` file. It adds the four new fixtures and `tests/table_finder_baseline.py`, runs it on START_HEAD
(the commit the plan starts from, `7b8cf3f` or its successor with no `src/` change), and commits the JSON it writes. The JSON is
today's behaviour, used only as the "unchanged" oracle, never regenerated by changed code. The script exits 1 and writes nothing
when a premise check (marked **premise**) fails: the plan then stops and asks the human (R5), it never edits an expected value.

| ID | What it captures (today) | Premise checks |
|---|---|---|
| CH-1 | CF-GRID and CF-LABEL recorded with STUB-CF-GRID / STUB-CF-LABEL: publication, trades, issues, notes. | **premise:** CF-GRID records no trade (publication `blocked`, reason `The institution, trade date or trades were not found, so nothing was recorded.`) and its notes contain `A table row with an unresolved required amount was left out of the ledger; review the source.` (SC-190's "today"); CF-LABEL records one trade, amount 250495. |
| CH-2 | TX-1099 recorded with STUB-TX: boxes, issues, notes. | **premise:** box `2a` (cited on the lot grid's row) is not recorded and a note says the row was left out; boxes `1a`, `1b` recorded. |
| CH-3 | ST-FAULT (W under the engine fault) with STUB-W-RIGHT, STUB-W-BAL, STUB-W-DIR: transactions, issues, notes. | **premise:** with STUB-W-BAL today's amounts are `[-120000, 250000, 15000]` (anchored to Withdrawals / Deposits; the stub gave the Balance cells). |
| CH-4 | LN-GRID with STUB-LN: header values, statuses, notes. | **premise:** a note `Monthly payment has no unambiguous native source cell; check its column.` is present. |
| CH-5 | For every engine-read fixture and generated file of SC-198: each page's saved `layout` (canonical JSON, sha256), `PDF_VERSION`; the normalized record (values, statuses, notes, issues, guesses, cross-check counts), every evidence quote and every `financial_evidence_links.locator_json`; per request: schema name, `lines` ids, the `reported_tables` ids that do **not** contain `-layout-table-`, and whether the "Use reported_tables headings…" sentence is present. | none (U2 is answered by SC-198's comparison, not here) |
| CH-6 | The old reader: for every statement fixture of `tests/statement_account_fixtures.py` and the statement generator's files, `pdf_import.analyze_legacy` rows (key, page, row, date, description, amount, balance), tables (id, kind, selected) and issues; `statement_rows.rebuild` output on S; the `table_readers` eval's summary counts on the synthetic corpus. PDF import's preview "not a transactions table" entries (id and row-0 headings) for S + DAILY (`sf.d_pages()`). | none |
| CH-7 | S (`sf.s_pages()`, `s_replies()`) and RC-ONLINE (`tests/receipt_engine_fixtures.py` `online_items()`, STUB-ONLINE of the receipts contract) recorded: every locator and citation line id, and for each the word ids it resolves to through the saved layout. | **premise:** S's transaction locators name `page-1-layout-table-1-row-…` cells (as `test_sc19_a_rebuilt_rows_provenance…` asserts). |

CH-1 – CH-4 are kept in the JSON as the record of what this phase changes (their after-values are the scenarios' expected
values below, from the spec, not from the JSON). CH-5 – CH-7 are compared for equality after the change (SC-196, SC-198).

## Fixtures
Money as printed; expected values in minor units. All new fixtures are one page.

### CF-GRID: a purchase confirmation with a headed trade grid (FR-213)
Header (x 40): 780 `SYNTH SECURITIES`; 768 `Trade Confirmation`; 756 `Account Number XXXX-3344`; 744 `Trade Date 11/02/2026`.
Grid heading at y 700: `Action` x 40, `Security` x 90, `Symbol` x 270, `Quantity` r 350, `Price` r 420, `Fees` r 480,
`Settlement` r 570.

| y | Action | Security | Symbol | r 350 | r 420 | r 480 | r 570 |
|---|---|---|---|---|---|---|---|
| 684 | `Buy` | `SYNTH TOTAL MARKET ETF` | `SYMX` | `10` | `250.00` | `4.95` | `2,504.95` |
| 668 | `Buy` | `SYNTH GROWTH CO` | `SYGC` | `20` | `120.10` | `0.00` | `2,402.00` |

P-check: one `pdf_text` table `page-1-layout-table-1`, row 0 the seven headings, two body rows; the trade lines are
`page-1-layout-table-1-row-1` and `-row-2`. Worked by hand: 10 × 250.00 = 2,500.00, + 4.95 = 2,504.95; 20 × 120.10 = 2,402.00,
+ 0.00 = 2,402.00. `Settlement` is not one of `anchor_rows`' confirmation amount headings (`net amount`, `net proceeds`, `net cost`,
`settlement amount`), so today the amount is unresolved and both rows are left out (CH-1).
**STUB-CF-GRID:** Classification `investment_confirmation` citing y 768, issuer `SYNTH SECURITIES`, date `2026-11-02` (y 744).
Summary: institution `SYNTH SECURITIES` (780), account name `Brokerage` (780), reference `3344` (756), trade date `2026-11-02`
(744), currency `USD` (744; a confirmation's currency is cited where the stub can quote a line, as the existing confirmation
tests do). Trades: (1) `buy`, `SYNTH TOTAL MARKET ETF`, `SYMX`, `etf`, quantity `10`, price `250.00`, fees `4.95`, amount
`2,504.95`, others null, evidence the row-1 line; (2) `buy`, `SYNTH GROWTH CO`, `SYGC`, `stock`, `20`, `120.10`, `0.00`,
`2,402.00`, evidence the row-2 line.

### CF-LABEL: the same first trade as labelled values (FR-213; the control)
Header as CF-GRID. Each line one text item at x 40 (so no columns): 720 `Action: Buy`; 708 `Security: SYNTH TOTAL MARKET ETF
(SYMX)`; 696 `Quantity: 10`; 684 `Price: 250.00`; 672 `Fees: 4.95`; 660 `Net Amount: 2,504.95`. P-check: no `pdf_text` table.
**STUB-CF-LABEL:** STUB-CF-GRID's classification and summary; one trade, trade (1)'s values, evidence lines 708 – 660.

### TX-1099: a consolidated 1099 page (FR-213)
Header (x 40): 780 `SYNTH SECURITIES`; 768 `2026 Consolidated Form 1099`; 756 `Account Number XXXX-3344`; 744 `Tax Year 2026`;
732 `Date Issued 01/31/2027`.
1099-DIV as labels, each line one text item at x 40: 712 `Form 1099-DIV Dividends and Distributions`; 696 `Box 1a Total ordinary
dividends 412.50`; 684 `Box 1b Qualified dividends 300.00`.
1099-B lot grid: title 656 `Form 1099-B Proceeds From Broker Transactions` (x 40); heading at y 636: `Description` x 40,
`Date Sold` x 230, `Proceeds` r 400, `Cost Basis` r 480, `Gain or Loss` r 570.

| y | Description (x 40) | Date Sold (x 230) | r 400 | r 480 | r 570 |
|---|---|---|---|---|---|
| 620 | `SYNTH GROWTH CO` | `06/15/2026` | `3,100.00` | `2,500.00` | `600.00` |
| 604 | `SYNTH BOND INDEX FUND` | `09/01/2026` | `1,800.00` | `1,950.00` | `-150.00` |
| 588 | `Box 2a Total capital gain distr.` | | | | `85.25` |

P-check: one `pdf_text` table whose row 0 is the five headings (none is `amount` or `total`) and whose body rows are the three
above; the y 588 line is `page-1-layout-table-1-row-3` (the contract's way of putting a DIV box "on a grid row", G5); the
DIV label lines are plain lines. Worked by hand: 3,100.00 − 2,500.00 = 600.00; 1,800.00 − 1,950.00 = −150.00.
**STUB-TX:** Classification `investment_tax_form` citing y 768. Summary: institution `SYNTH SECURITIES` (780), reference `3344`
(756), tax year `2026` (744), document date `2027-01-31` (732), currency `USD` (780 as quoted by the existing tax-form tests'
pattern). Boxes: `1099-DIV` `1a` `Total ordinary dividends` `412.50` (696); `1099-DIV` `1b` `Qualified dividends` `300.00` (684);
`1099-DIV` `2a` `Total capital gain distr.` `85.25` (the row-3 line); `1099-DIV` `1a` again, same values and line (a repeated
box). No lot is answered as a box (R2).

### ST-FAULT: a bank statement page the engine fault leaves unread (FR-213)
`sf.w_pages()` (W: `SYNTH BANK`, account 4821, period 08/01/2026 – 08/31/2026, opening 1,000.00, closing 2,450.00; heading
`HEADING5` = Date | Description | Withdrawals | Deposits | Balance; rows `W_ROWS`), recorded under the statement engine fault
double. W is drawn by the existing helpers, so FR-213's "bank statement page with a headed grid" needs no new builder (G12).
P-check: one `pdf_text` table with HEADING5 in row 0 and three body rows (`fx.native_transactions_tables`).
Stubs (summary `sf.w_summary`):
- **STUB-W-RIGHT:** w1 `1,200.00` debit, w2 `2,500.00` credit, w3 `150.00` credit. Worked: 1,000.00 − 1,200.00 + 2,500.00 +
  150.00 = 2,450.00 (holds).
- **STUB-W-BAL:** `sf.w_rows` (each amount is its Balance cell, direction from the columns): `200.00` debit, `2,300.00` credit,
  `2,450.00` credit; each printed in its cited row. Worked: 1,000.00 − 200.00 + 2,300.00 + 2,450.00 = 5,550.00 ≠ 2,450.00.
- **STUB-W-DIR:** STUB-W-RIGHT with w3 `debit`. Worked: 1,000.00 − 1,200.00 + 2,500.00 − 150.00 = 2,150.00 ≠ 2,450.00.

### LN-GRID: a loan statement with a headed balance table (FR-213)
Header (x 40): 780 `SYNTH MORTGAGE CO`; 768 `Loan Statement`; 756 `Loan Number XXXX-5566`; 744 `Statement Date 11/01/2026`;
732 `Interest Rate 6.25%`. Grid heading at y 700: `Date` x 40, `Description` x 120, `Payment` r 360, `Principal` r 430,
`Interest` r 500, `Principal Balance` r 590.

| y | Date | Description | r 360 | r 430 | r 500 | r 590 |
|---|---|---|---|---|---|---|
| 684 | `09/01/2026` | `Monthly payment` | `1,850.00` | `412.30` | `1,437.70` | `281,245.60` |
| 668 | `10/01/2026` | `Monthly payment` | `1,850.00` | `414.40` | `1,435.60` | `280,831.20` |

Worked: 412.30 + 1,437.70 = 1,850.00; 414.40 + 1,435.60 = 1,850.00; 281,245.60 − 414.40 = 280,831.20.
**STUB-LN:** Classification `loan_document` citing y 768. Summary: institution `SYNTH MORTGAGE CO` (780), account name
`Mortgage` (768), reference `5566` (756), period end `2026-11-01` (744), principal balance `280,831.20` and monthly payment
`1,850.00` both citing the y 668 grid row (`page-1-layout-table-1-row-2`), interest rate `6.25%` (732), currency `USD`.
Today `Principal Balance` matches the field's heading and is anchored; `Payment` doesn't match `monthly payment`, so the monthly
payment becomes ambiguous with a note (CH-4).

### Existing fixtures used
S (`sf.s_pages()`, `s_replies()`), S + DAILY (`sf.d_pages()`), BL-UTIL (`bill_engine_fixtures.util_pages()` with its stub from
`tests/test_bill_engine_record.py`), RC-ONLINE (`receipt_engine_fixtures.online_items()`), IN-BROK
(`investment_engine_fixtures.brok_pages()`, STUB-BROK), and the generators of SC-198. Their expected engine tables are their
phases' contracts' (`specs/pdf-table-engine/test-contract.md`, `…-bills…`, `…-receipts/test-contract.md`,
`…-investments/test-contract.md`).

## SC-190 — a confirmation's trades read from their lines (CF-GRID)
Requirement IDs: FR-202, FR-204, FR-205, FR-213
Initial state: empty library; CF-GRID in the Inbox; STUB-CF-GRID.
Actions/checkpoints:
1. P-check (CF-GRID above).
2. Extract -> `run["status"] == "succeeded"`; publication `record_type` `investment_confirmation`, `trades` 2,
   `review_status` `proposed`.
3. `run["result"]["normalized"]["trades"]` == two trades in order: (`buy`, `SYNTH TOTAL MARKET ETF`, `SYMX`, `etf`, quantity
   `"10"`, `price_minor` 25000, `fees_minor` 495, `amount_minor` 250495) and (`buy`, `SYNTH GROWTH CO`, `SYGC`, `stock`, `"20"`,
   12010, 0, 240200); each `locator.line_ids` == its grid row's line id.
4. `cross_checks` == 2 (10 × 25000 + 495 = 250495; 20 × 12010 + 0 = 240200); no issue starting `Trade 1 (` or `Trade 2 (`;
   no issue `No trade or purchase was read from the confirmation.`
5. C-no-grid; C-no-anchor; C-cited; C-docs.
6. `Investments(store).get(account_id)`: the account holds the two trades' holdings `proposed`; nothing counts until confirmed
   (`current` None), as `tests/test_investment_confirmations.py` asserts for a confirmation.
Variant (b) CF-LABEL with STUB-CF-LABEL -> one trade, trade (1)'s values, `cross_checks` 1, proposed; the normalized record,
notes and issues equal CH-1's CF-LABEL capture (no grid, so nothing changes).
Variant (c) CF-GRID with trade (1)'s stub amount `2,540.95` on every answer (not printed in its cited line) -> today's
citation check retries and then fails the run (FR-204 "retried, then failing the run, as today"): `run["status"] == "failed"`,
the error names trade 1's amount, no `investment_confirmations` row, and more than one `TradeLines` request (the retry). The
grid's `2,504.95` cell never replaces the model's value.
Evidence: `pytest tests/test_table_finder_record.py -k sc190`.

## SC-191 — a consolidated 1099's boxes (TX-1099)
Requirement IDs: FR-202, FR-204, FR-205, FR-213
Initial state: empty library; TX-1099 in the Inbox; STUB-TX.
Actions/checkpoints:
1. P-check (TX-1099 above).
2. Extract -> publication `record_type` `investment_tax_form`, `review_status` `proposed`.
3. `normalized["tax_year"]` 2026; `normalized["boxes"]` == [(`1099-DIV`, `1a`, `Total ordinary dividends`, 41250),
   (`1099-DIV`, `1b`, `Qualified dividends`, 30000), (`1099-DIV`, `2a`, `Total capital gain distr.`, 8525)] in that order: the
   repeated `1a` counted once; `2a` recorded although its grid has no amount / total heading (today: left out, CH-2); no box
   from a lot row (R2).
4. `GET /api/provenance/tax_form/{id}` for box `2a` -> page 1, lines `["page-1-layout-table-1-row-3"]`, quote the row's text.
5. C-no-grid; C-no-anchor; C-cited; C-docs. No issue `Tax form row … was not recorded`.
Evidence: `-k sc191`.

## SC-192 — a statement page the engine didn't read (ST-FAULT)
Requirement IDs: FR-204, FR-206
Initial state: empty library; W in the Inbox, captured; engine fault double on.
Actions/checkpoints:
1. P-check (ST-FAULT above).
2. Extract with STUB-W-RIGHT -> transactions (posted, amount_minor, description) == [(`2026-08-03`, −120000, `RENT`),
   (`2026-08-15`, 250000, `PAYROLL`), (`2026-08-20`, 15000, `REFUND SHOP`)]; `record["issues"].count(REBUILD_FAILED) == 1`;
   no issue starting `Statement arithmetic does not reconcile`; `review_status` `needs_review` (the fallback's issue, as today).
3. Variant STUB-W-BAL -> [(…, −20000, `RENT`), (…, 230000, `PAYROLL`), (…, 245000, `REFUND SHOP`)]: the model's amounts and
   directions stand (today: −120000, 250000, 15000, CH-3); one issue starting `Statement arithmetic does not reconcile` naming
   5,550.00 USD (the balance check decides review, R3).
4. Variant STUB-W-DIR -> w3 is −15000 (the direction the model gave); one arithmetic issue naming 2,150.00 USD.
5. Each variant: C-no-grid, C-no-anchor (no direction note, no row left out: three transactions every time), C-cited,
   no `financial_evidence_links` locator with `"rebuilt": true`.
6. Missed-row pass (FR-204 "the statement missed-row pass"): STUB-W-RIGHT with w3 omitted from the rows answer and the
   missed-row `Transactions` answer giving w3 as `2,450.00` credit citing its row -> a second `Transactions` request was sent
   (premise; else the stub is moved, not the expectation); w3 recorded as 245000 (the model's, printed in its line); C-no-anchor.
Evidence: `-k sc192`.

## SC-193 — a loan statement's header (LN-GRID)
Requirement IDs: FR-202, FR-206
Initial state: empty library; LN-GRID; STUB-LN.
Actions/checkpoints:
1. P-check (LN-GRID above).
2. Extract -> publication `review_status` `proposed`; normalized `value_minor` 28083120, `monthly_payment_minor` 185000,
   `annual_rate_bp` 625, `period_end` `2026-11-01`; each header field's evidence is the stub's (the y 668 row line with the stub's
   quote), not a cell reference.
3. No note or issue containing `has no unambiguous native source cell` (today: the monthly payment's, CH-4); C-no-grid;
   C-no-anchor; C-cited.
Evidence: `-k sc193`.

## SC-194 — the Tables tab shows the engines' tables
Requirement IDs: FR-207
Initial state: four libraries (or one), each with one document recorded by the new code: BL-UTIL (bill), RC-ONLINE (receipt),
IN-BROK (investment statement), S (bank statement); plus a pay stub (`paystub_engine_fixtures.ps_pages()`) as the unchanged
reference.
Actions/checkpoints (API, `tests/test_table_finder_record.py`):
1. The extraction run's result exposes, per engine-read text page, the engine's tables in the shape `pay_tables_for_viewer`
   gives (id, page, `roles` by cell index, header rows, rows with cells holding id, quote, `word_ids`, `line_id`, and
   `guesses`); the plan names the key (G8). For BL-UTIL, RC-ONLINE and IN-BROK the tables' ids and every row's cell quotes equal
   the `bill_engine` / `item_engine` / `holding_engine` tables sent in that run's rows request(s) for the same page (the
   engine's own tables, so the oracle is the request, not the viewer code). For S the table holds HEADING4 and the rows s1 – s5
   as printed (`sf.S_ROWS` dates, descriptions, amounts, balances). The pay stub's `pay_tables` equals CH-5's capture.
2. `result.layout_context.tables` (if the plan keeps it, G9) is not drawn: see the browser steps.
Actions/checkpoints (browser, `tests/test_table_finder_browser.py`, opt-in):
3. Open each document's page, Tables tab -> every `caption` reads `Page 1 · Table k · Read from the printed columns` (k from 1);
   no caption contains `From PDF text positions`; the number of tables equals step 1's for page 1.
4. Each header cell the engine gave a role carries `data-role` equal to that role (the visible role label wording is the
   plan's, G8); each table with guesses shows them (`.sv-guesses li`) in the guess's words.
5. Every non-blank engine cell is a button named `Show <quote> on PDF page 1`; choosing the first amount cell of the first body
   row lights exactly its words (`.sv-overlay polygon.selected` count == the cell's `word_ids` length, titles its words).
6. The pay stub's tab is as `test_sc71_the_tables_tab_shows_the_engines_table_roles_cells_and_guess` asserts (unchanged).
7. A scanned page (the scanned reading of `tests/test_document_v2_browser.py`'s second page) shows its vision tables with
   today's caption.
Evidence: `-k sc194` in both files.

## SC-195 — no printed grid on a page no engine reads (CF-GRID)
Requirement IDs: FR-207
Initial state: CF-GRID recorded (SC-190's end state).
Actions/checkpoints:
1. Browser: open the document page, Tables tab -> no `table.sv-table`; the panel's text is exactly `No table was read from the
   printed columns on this page. The extracted text is available in Text.`
2. Find on trade 1: the trade's saved locator `line_ids` == [`page-1-layout-table-1-row-1`]; resolving that id through the
   saved `page.layout.tables` (the resolution `trace.js` `showPage` / `highlight` uses for a `{table.id}-row-{n}` id) gives the
   row's words `Buy`, `SYNTH`, `TOTAL`, `MARKET`, `ETF`, `SYMX`, `10`, `250.00`, `4.95`, `2,504.95` (10 word ids).
   Browser: lighting that line id on the page selects 10 polygons with those titles. The control the user presses is open
   (G6, **human**).
3. The same document before extraction (only the reading run, as `test_native_pdf_cells_highlight_transformed_words…`'s
   page 1) shows the same message.
Evidence: `-k sc195`.

## SC-196 — records saved before the change still resolve
Requirement IDs: FR-203, FR-207, FR-209
Initial state: S and RC-ONLINE recorded with the previous-version double (STUB as CH-7), so their rows carry
`page-1-layout-table-1-row-…` line and cell ids.
Actions/checkpoints (one test per document, ordered):
1. Every evidence line id and `financial_evidence_links.locator_json` of the two records equals CH-7's capture (same ids, same
   `cell_ids`, `table_id`, `line_ids`, `word_ids`), and each id resolves through the saved layout to the same word ids as CH-7.
2. `GET /api/provenance/transaction/{s2}` -> as `test_sc19_a_rebuilt_rows_provenance_names_its_file_page_lines_and_words`
   asserts (page 1, its `cell_ids` all `page-1-layout-table-1-row-…`, quote `09/18 <s2 description> 0.02 0.38`).
3. `GET /api/provenance/receipt/{id}` for RC-ONLINE's first item -> the page, lines and cells of CH-7.
4. `evidence_lines` of both readings: the same ids and texts as CH-5 (a grid row is one line `{table.id}-row-{n}`, cells joined
   by `" | "`, FR-203); the text index (`library/text_index.py`) finds `RENT`-style row words in the same lines as before.
5. Browser: on S's page, Find from transaction s2 lights the same polygons as CH-7's word ids.
Evidence: `-k sc196`.

## SC-197 — version and existing records
Requirement IDs: FR-202, FR-210, FR-211
Initial state, recorded with the previous-version double: (1) CF-GRID with STUB-CF-GRID, undecided (the seed is the new code's
reading under the old label, as the investment contract's SC-185 seeds); (2) CF-LABEL with STUB-CF-LABEL in a second library,
verified through `Investments(store).review_confirmation(id, "verified")`.
Actions/checkpoints:
1. `EXTRACTION_VERSION` != `typed-extraction-v60-investment-engine`.
2. Extract again (force) on each -> (1) `reused: False`, SC-190 step 3's trades, the same confirmation and account ids, no
   second `investment_confirmations` row; (2) `publication["status"] == "kept_reviewed"`; its `investment_confirmations`,
   `investment_events` and `holdings` rows byte-identical to before.
3. Extract again on (1) a second time -> `investment_confirmations`, `investment_events`, `holdings`,
   `financial_evidence_links` rows identical (ids included, `updated_at` excepted); notes, issues and evidence identical; the
   second run's requests are the same schemas, count and payloads as the first's (FR-211); C-no-grid on both; C-net.
4. No migration file is added (`library/migrations` listing equals `7b8cf3f`'s).
Evidence: `-k sc197`.

## SC-198 — nothing else changes
Requirement IDs: FR-208, FR-212
Initial state: CH-5 and CH-6 committed.
Actions/checkpoints (`tests/test_table_finder_unchanged.py`):
1. Every fixture and generated file of CH-5 read again -> each page's saved layout sha256 and `PDF_VERSION` equal the baseline
   (FR-208); `pdf_layout.py` has no diff against START_HEAD (checked with `git diff --quiet START_HEAD -- src/home_manager/
   documents/pdf_layout.py`, skipped with a reason when not in a Git checkout).
2. Extracted with the same stubs -> normalized record, notes, issues, guesses, cross-check counts, evidence quotes and locators
   equal the baseline, field by field. Requests: the same schemas, line ids and non-grid `reported_tables` ids; the grid ids
   are gone (C-no-grid); the "Use reported_tables headings…" sentence is present exactly where the baseline had it **and** the
   request's context held an engine or vision table.
3. The old reader (CH-6) -> `analyze_legacy` rows, tables and issues, `statement_rows.rebuild` on S and the `table_readers`
   summary counts equal the baseline; PDF import's "not a transactions table" entries for S + DAILY equal the baseline (OD-5).
4. The existing suites of every engine kind pass unedited, except the tests listed below.
On any difference in step 2 for an engine-read statement's header (U2, R5) the test prints the fixture, field, baseline and
new value; the plan stops and asks the human. The baseline is never regenerated to make it pass.
Evidence: `pytest tests/test_table_finder_unchanged.py` and the full suite.

## SC-199 — only the allowlisted sites read the printed grid
Requirement IDs: FR-209
Actions/checkpoints (`tests/test_table_finder_sites.py`, no app run):
1. Scan `src/home_manager/**/*.py`, `src/home_manager/app/static/*.js`, `scripts/*.py`, `evals/**/*.py` for the reading
   patterns: `layout.tables` (incl. `page.layout.tables`, `.layout?.tables`), a block kind compared with `"table"`,
   `project_page(` with its tables result used, `evidence_tables(`, `reported_tables(`, `source` compared with `"pdf_text"`,
   `-layout-table-`, `layout_context.tables` / `layout_context?.tables`, `table_grid`, `PDFTable`, `PDFCell`.
2. Every hit lies in an allowlisted (file, enclosing function) entry; each entry names its FR-209 category: **reader**
   (`pdf_layout.reconstruct` and the layout model / validation, `pdf_reader` capture and load); **lines** (`layout_context`
   `project_page`, `evidence_lines`, `native_page`, `citation_lines`, `saved_lines`; FR-203); **cell identity**
   (`paystub_tables.PageMap.native_cell`, `table_engine`'s word-to-native-cell mapping and its `others`, `statement_tables`'
   table id, `provenance`); **old reader** (`pdf_import` `analyze_legacy` / `structure` / `native_spec` / `native_rows`,
   `statement_rows`, `evals/run.py` `table_readers`, `scripts/statement_diagnose.py`; D4); **import display**
   (`pdf_import`'s "not a transactions table" list, `library.js` import table list; OD-5); **find** (`trace.js` `showPage` /
   `highlight`, `receipt.js` `citedTargets`). The plan fills in the exact entries; none may be in `native_values`, in
   `extraction`'s prompt, anchoring or viewer-table code, in `reasoning.interpret`, or in `trace.js`'s table drawing.
3. Every allowlist entry still has at least one hit (no stale entry).
4. Self-test: a temporary module text with `for t in page.layout.tables: amount = t.cells[0].text` in a function not on the list
   is reported by the scanner (the scanner is called on the text, nothing is written to `src/`).
Evidence: `pytest tests/test_table_finder_sites.py`.

## Existing tests this change edits (FR-212, one by one)
Each is edited only as stated; any other existing test that fails is a stop (the plan asks the human), not an edit.

| Test | Requirement | Edit |
|---|---|---|
| `tests/test_layout_consumers.py::test_native_invoice_and_statement_copy_amount_not_unit_price_or_balance` | FR-204 | It asserts `anchor_rows` copies from a `pdf_text` table. Becomes: given the same tables, nothing is taken from them (values as the items gave them, no references), or is removed with `anchor_rows`. |
| `tests/test_layout_consumers.py::test_invoice_summary_and_holdings_keep_distinct_native_columns` | FR-204 | As above for `anchor_summary` / `anchor_rows` (investment statement branch). |
| `tests/test_statement_rebuild.py::test_an_opening_balance_cited_from_the_tables_beginning_balance_row_is_its_balance_cell` | FR-204 | As above for `anchor_summary` on S's Beginning / Ending Balance rows; the model's `0.00` stands with its own evidence. |
| `tests/test_statement_rebuild.py::test_sc18_p8_a_rebuild_that_fails_in_read_falls_back_to_the_models_rows_on_every_page_with_one_issue` | FR-204, FR-206 | Amounts `[36, 2, -38, 150000, -50000, 2]` become the model's rows, which are what `test_sc18_a_reading_without_layout_records_the_models_rows_as_today_with_the_note` records from the same stubs: `[36, 38, -38, 150000, -50000, 38]`; the comment changes; the issue count and `needs_review` stay. |
| `tests/test_table_engine_record.py::test_sc19_an_engine_fault_falls_back_to_the_models_rows_with_one_note_and_logs_no_document_text` | FR-204, FR-206 | Same amounts change as above; docstring updated; the logging and evidence assertions stay. |
| `tests/test_layout_consumers.py::test_native_paystub_reaches_ledger_search_and_source_cells` | FR-202 | Its loop asserts `reported_tables[0].source == "pdf_text"` on requests 0, 1 and −1; request 0 is Classification, which no longer carries the printed grid. The Classification request is dropped from the loop (and C-no-grid asserted on it); requests 1 and −1 keep the assertion only if they hold a `pay_engine` table (labelled `pdf_text`). |
| `tests/test_document_v2_browser.py::test_native_pdf_cells_highlight_transformed_words_and_keep_original_text` | FR-207 | Page 1's Tables tab no longer shows `From PDF text positions` or the `Show 2000.00 on PDF page 1` cell; it shows FR-207's message; the highlight steps move to the Text tab's line or are dropped; the scanned page 2's steps stay. |
| `tests/test_vision_indent.py`, `tests/test_pdf.py` assertions on the `layout_context` payload's `tables` | FR-207 | Only if the plan removes `tables` from `viewer_context` (G9); then the `tables` key's assertions go, `lines` stay. |

The engine record tests asserting no `-layout-table-` id reaches a prompt (bills, invoices, receipts, investment statements,
pay stubs) are unchanged and must keep passing.

## Failure, retry and duplicate variants
- **Retry after a failed run.** CF-GRID with the `TradeLines` stub erroring on the first run -> the run fails and publishes
  nothing; Extract again with working stubs -> exactly SC-190's end state, one confirmation.
- **Duplicate capture.** CF-GRID dropped into the Inbox twice -> one file (duplicate link, as today), one confirmation.
- **Restart.** A run stopped after reading and before publishing (as
  `tests/test_paystub_split.py::test_a_run_stopped_after_reading_and_before_publishing_is_recovered_and_read_again`) on TX-1099
  -> on restart, SC-191's end state.
- **Re-import.** S imported through PDF import (Add missed transactions), then again -> the second preview marks every row as
  already imported (FR-209: table ids and locators unchanged), as `tests/test_pdf_imports.py` does today.
- **Engine fault then recovery.** W recorded under the fault (SC-192 step 2), then Extract again without the fault -> the
  engine's reading (phase 1 SC-01 shape for W), no duplicate statement.

## Traceability
| FR | Scenarios | Test file / command |
|---|---|---|
| FR-202 | SC-190 – SC-193, SC-197, SC-198 step 2 | `tests/test_table_finder_record.py`, `tests/test_table_finder_unchanged.py` |
| FR-203 | SC-196, SC-198 | `tests/test_table_finder_record.py -k sc196`, `tests/test_table_finder_unchanged.py` |
| FR-204 | SC-190 – SC-193 (C-no-anchor), edited tests | `tests/test_table_finder_record.py`; the five edited anchoring / fallback tests |
| FR-205 | SC-190, SC-191 | `tests/test_table_finder_record.py -k "sc190 or sc191"` |
| FR-206 | SC-192, SC-193 | `-k "sc192 or sc193"`; the two edited fallback tests |
| FR-207 | SC-194, SC-195, SC-196 step 5 | `tests/test_table_finder_record.py`, `tests/test_table_finder_browser.py`; edited `test_document_v2_browser` |
| FR-208 | SC-198 steps 1, 3 | `tests/test_table_finder_unchanged.py` (CH-5, CH-6) |
| FR-209 | SC-199, SC-196 | `tests/test_table_finder_sites.py`, `-k sc196` |
| FR-210 | SC-197 | `-k sc197` |
| FR-211 | SC-197 step 3 | `-k sc197` |
| FR-212 | SC-198, CH-5 | `tests/test_table_finder_unchanged.py`, full suite, the edited-tests table |
| FR-213 | SC-190 – SC-193, CH-1 – CH-4 | `tests/table_finder_fixtures.py`, `tests/table_finder_baseline.py` |
| FR-214 | — | Doc diff at review (not a test): `docs/documents.md` "PDFs" and "Tables", `docs/ui.md` "Source viewer", `docs/open-work.md` "PDF table engine"; headings unchanged and every `docs/<doc>.md "Heading"` citation still resolves. |

| SC | FRs | Where |
|---|---|---|
| SC-190 | FR-202, FR-204, FR-205, FR-213 | record |
| SC-191 | FR-202, FR-204, FR-205, FR-213 | record |
| SC-192 | FR-204, FR-206 | record |
| SC-193 | FR-202, FR-206 | record |
| SC-194 | FR-207 | record (API), browser |
| SC-195 | FR-207 | record, browser |
| SC-196 | FR-203, FR-207, FR-209 | record, browser |
| SC-197 | FR-202, FR-210, FR-211 | record |
| SC-198 | FR-208, FR-212 | unchanged |
| SC-199 | FR-209 | sites |

## Gaps (the spec leaves these open or contradicts itself; not invented here)
- **G1 "Engine-kind requests unchanged" (FR-202's acceptance) vs. what FR-202 removes. (human)** Today the Classification
  request of every kind carries the printed grid (classification happens before any engine runs), and bank / card statements
  are an engine kind whose summary and rows requests carry the printed grid and the "Use reported_tables headings…" sentence.
  FR-202 removes both, so those requests do change. The contract reads "unchanged" as: the engine tables
  (`pay_engine`, `bill_engine`, `item_engine`, `holding_engine`) and vision tables in each request, its schema and its line ids
  are unchanged; only `-layout-table-` entries go (SC-198 step 2). For a long document `table_summary` and `whole` may also pick
  different summary lines once no grid is in the context; the fixtures are short, so nothing here depends on it.
- **G2 The headings sentence's condition.** FR-202 says it is sent "only when the context holds an engine or vision table";
  today it is gated on the part's tables, not on the summary's context. The contract asserts its absence on the four new
  fixtures and "baseline and context holds an engine or vision table" elsewhere; a part whose engine tables don't overlap the
  summary lines may lose the sentence. Which condition is meant is the plan's to state.
- **G3 U2 is likely, not hypothetical. (human)** On an engine-read statement `anchor_summary` runs today on the header with
  the printed grid: a header balance cited on a grid row (S's Beginning / Ending Balance rows) gets the cell's quote as its
  evidence and a cell reference. FR-212 requires the same evidence, FR-204 forbids the anchoring. If SC-198 shows only evidence
  and reference differences (values equal), R5 says stop and ask; the human may want to pre-accept "evidence of a header amount
  cited on a grid row becomes the model's citation" so the plan need not stop.
- **G4 The engine-fault fallback now keeps the model's misreads. (human)** The two edited fallback tests show it: on S under
  the fault, s2's amount becomes the model's `0.38` (its balance cell, printed in its line) instead of the grid's `0.02`. This is
  FR-206 / R3 as written (the balance check sends the statement to review); flagged because it is a visible regression on the
  user's own case S compared with today.
- **G5 "One on a grid row" (SC-191).** A 1099-DIV box would not normally sit in a 1099-B lot grid; to make "a box cited on a
  grid row with no amount heading" happen deterministically the contract prints box 2a as the grid's last row. A realistic
  alternative (a two-column page where the DIV labels share rows with the lot grid) depends on the reader's gutter rules.
- **G6 "Find on trade 1" (SC-195). (human)** The confirmation record (`receipt.js` `renderConfirmationRecord`) shows trades with
  no Find / Source control, and `/api/provenance/{record_type}` has no confirmation or trade type. The contract asserts the
  saved locator and its resolution to words, and lights the line in the browser through the viewer; it doesn't invent a control.
  The human should say whether this phase adds one (a UI change, OD-4's process) or SC-195 is read as the locator check.
- **G7 FR-207's message per page or per tab.** The fixtures are one page. On a file where page 1 has an engine table and page 2
  is a text page with none, whether page 2 shows the message beside page 1's tables is not said; the contract asserts nothing
  there.
- **G8 Engine tables in the run result and their role labels.** FR-207 says the tables carry roles "as the pay stub table does",
  but today only pay roles have labels (`PAY_ROLES`), and only `pay_tables` reaches the page. The result key, the statement
  engine's roles and the visible role words for bills, receipts, statements and holdings are the plan's (and `ui-ux-pro-max`'s);
  the contract asserts `data-role` values and the caption only.
- **G9 `layout_context.tables`.** Whether the parse result keeps sending the printed tables to the page (unused) or drops them
  is open; FR-208 covers only the saved layout. Either is accepted; the payload tests change only if it is dropped.
- **G10 Allowlist entries the spec doesn't name.** `layout_context.native_page` reads `layout.tables` to decide whether a page's
  lines are the native projection (it shapes the lines, so it is FR-203's); `scripts/statement_diagnose.py` and the evals'
  readers are the old reader's (D4); `paystub_table_context` maps engine sources to the label `"pdf_text"` (a label, not a
  read). The contract allowlists them in those categories.
- **G11 CF-GRID "no anchoring note" today.** Today's notes on CF-GRID are the amount's `… no unambiguous native source column`
  note and the left-out note (CH-1); after, neither (C-no-anchor). SC-190's wording matches.
- **G12 ST-FAULT is the existing W.** FR-213 lists "a bank statement page with a headed grid" among new fixtures; W
  (`sf.w_pages`) is exactly that grid, so the contract reuses it rather than drawing a copy. SC-192's "no debit/credit note"
  holds today too on a Withdrawals / Deposits grid; the variants STUB-W-BAL and STUB-W-DIR are what show the change.
- **G13 LN-GRID's characterization.** With the heading printed `Principal Balance` the principal balance is anchored today
  without a note; the note SC-193 forbids comes from the monthly payment, so STUB-LN cites both on the grid row.
- **G14 SC-197's "read by the previous version".** As in the earlier contracts, the seed is the new code under the old version
  label; a reading by the real old code can't be produced after the change.
- **G15 The new `EXTRACTION_VERSION` string** isn't given; the contract asserts only that it differs from v60.
- **G16 `cross_checks` on a confirmation.** The contract reads it as one per trade whose quantity × price ± fees holds
  (`confirmation_rows`); if the record counts other checks the expected 2 and 1 move with them only by spec amendment.
