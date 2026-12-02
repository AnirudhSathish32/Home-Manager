# Table engine, phase 6: text-PDF investment statements read from their printed columns
Feature: pdf-table-engine-investments

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: `specs/pdf-table-engine/spec.md` FR-43 (makes it concrete; adds cash printed apart, accrued interest, prices per 100 of face
value and the account summary to its arithmetic, see "Supersedes") and D4 for this kind (OD-1); `specs/pdf-table-engine-paystubs-cleanup/spec.md`
non-goal "`pdf_layout.table_grid`, `anchor_rows` and `anchor_summary` stay for … investment documents", for text-PDF investment
statements; `docs/planning.md` "Reading statements" (what is kept and how it is checked) and `docs/money.md` "Corrections" ("Holdings")
for a holding the new reading no longer lists (FR-194, OD-5).
Every other requirement of those specs stands, including pdf-table-engine FR-01 – FR-34, phases 2 – 5 as built (pay stubs, bills FR-100 –
FR-135, `specs/bill-total-and-account-holder` FR-136 – FR-150, receipts and invoices FR-151 – FR-177). Purchase confirmations
(`investment_confirmation`) and 1099 / 5498 forms (`investment_tax_form`) stay out. IDs continue after the receipts phase (FR-177, SC-169).

## Decisions already made (not to be re-asked)
- **D1 – D2 from phase 1** (user, 2026-10-27) hold: no per-institution templates; one engine for every text PDF; what proves a table
  was read right is a small arithmetic check per document kind (phase 1 D1, D2).
- **D3 Investment statements are this phase** (phase 1 FR-43; `docs/open-work.md` "PDF table engine": "FR-43 investment statements:
  holdings from the engine; shares × price = value, and holdings sum to the account total"). This spec and its test contract are
  approved before anything is built (phase 1 OD-5). Replacing `pdf_layout.table_grid` for every consumer (FR-44) stays out.
- **D4 Task brief** (2026-12-02): cover checks (shares × price = value within printed rounding; holdings + cash = account total; where
  printed, beginning value + flows + change = ending value), held corrections on holdings, multi-account statements, the old path per
  phase 1 D4, eval counts and a diagnose mode that prints shapes and counts only. Scanned statements, tax forms and per-institution
  templates are non-goals. Anything that changes stored data is an open decision for the human (OD-1 – OD-11), not a guess.

## Goal / users / scope / non-goals
**Goal.** A text-PDF investment statement (brokerage, IRA, 401(k) / 403(b), HSA, 529) gives every holding's quantity, price, market
value and cost basis from the columns they are printed in, and its ending value, cash and accrued interest from the lines that print
them. The holdings must add up to the account's own printed total, and each holding's quantity × price must make its value within
the printed rounding, so a misread holding can't change an account's value quietly. The model names and classifies the holdings; it
never decides which printed number is a holding's value.

**Users.** The household user recording investment statements (Extract / Record) and confirming them in Review; every figure built on
holdings: the Investments page, account values and shares by section and tax treatment, net worth, the forecast, gains where a cost
basis is printed, lot gains (`with_lots` compares the statement's shares with the open lots), required minimum distributions
(account values), the value traces (`finance/wealth_traces.py`).

**In scope.**
- The engine reads holding tables: rows, columns, lines under a holding, section titles and totals, summary lines, the account
  summary block, other tables, nothing dropped silently (FR-178 – FR-185).
- Record copies a text-PDF statement's holding numbers and ending value from the engine, with the checks (FR-186 – FR-192).
- A file holding several accounts is split into one statement per account (FR-193, OD-2).
- A holding correction that a new reading can't place is held, never lost or moved (FR-194, OD-5).
- Unchanged kinds, version, determinism, generator, evals, docs and an `investment` diagnose mode (FR-195 – FR-201).

**Non-goals.**
- Scanned and photographed statements (no word positions): read as today, apart from FR-188 and FR-194, which apply to every
  investment statement reading.
- Purchase confirmations and 1099 / 5498 tax forms: unchanged; they keep `anchor_rows` / `anchor_summary` (OD-11).
- Activity tables (contributions, dividends, buys, sells): not read by the engine in this phase; activity keeps the model's values
  with today's citation checks (OD-3).
- Per-institution templates (D1); decimal-comma amounts (phase 1 OD-3); holdings priced in another currency than the account's
  (R5); short positions, margin debit balances and other negative holdings (today's rule: refused with an issue, R4).
- How an account's kind, section and tax treatment are decided (`printed_kind`), account matching across statements
  (`account_key`), the linked savings account, tax lots, maturities and the I bond method: all unchanged apart from where a statement's
  printed numbers come from.
- Donating investment statements to the eval corpus (OD-6); removing `anchor_rows`, `anchor_summary` or `pdf_layout.table_grid` (FR-44).
- Any model or network call added by the engine.
- Undo for holding corrections: none exists (`app/api.py:63` `RecordType` has no `holding`) and this phase adds none; a held
  correction goes only when a later reading lists the holding (FR-194). Recorded in `docs/open-work.md` when the feature is built.

## Existing behavior (verified paths, assumptions, unknowns)
Paths under `src/home_manager/` unless noted. Read at HEAD `5c6b054`.

**How a text-PDF investment statement is read today.**
- Kind `investment_statement` (`documents/extraction.py:67`), chosen by the classifier (`:181`, `:731`). Its summary form is
  `HEADERS["investment_statement"]` (`:90`): institution, account name, account reference, period end, ending value, currency. There is
  no period start, beginning value, cash total or accrued interest field.
- Its rows are `InvestmentLine` (`:456` – `:470`): `row_type` holding or activity, description, identifier (ticker or CUSIP),
  instrument class (`finance/investments.py:39` `INSTRUMENT_CLASSES`, including `cash` "Cash or sweep" and `money_market`), activity
  type, contribution source, date, quantity, price, amount (a holding's market value or an activity's amount), cost basis, rate,
  maturity date. Asked by `ROWS` (`:618`) with the direction at `:850` – `:856` (holdings include "the cash or money market sweep";
  totals are never rows). Up to 200 rows (`:607`).
- The engine never runs for this kind. `ExtractionService.run` calls the pay, bill and item engines only for pay stubs, bills and
  receipts (`:5300` – `:5325`). In `read` the investment statement falls to the generic branch `elif tables and header is not None`
  (`:5568` – `:5580`): `tables = reported_tables(evidence)` (`:5472`; `reported_tables` `:1017` is the reader's `table_grid` tables,
  which need a printed heading), then `native_values.anchor_summary` (ending value from a column headed "ending value", "market value"
  or "account value", `documents/native_values.py:26`) and `anchor_rows` (`:84`; a holding's amount from a column headed "market
  value", "value" or "ending value", an activity's from "amount" or "net amount", `:102` – `:103`; quantity from "quantity", "qty",
  "shares", "units"; price from "price", "unit price", "share price", "price per share"; cost basis from "cost basis", "basis",
  `:5` – `:16`). A value with no such column gives "… has no unambiguous native source column; check the row." (`:128`). A page with no
  `table_grid` table keeps the model's numbers.
- `normalize` (`extraction.py:3467` – `:3474`) sets `investment_kind` from printed words, `value_minor` from the ending value (a
  negative one is refused with an issue), then `investment_rows` (`:4259` – `:4298`): a ticker kept only when printed in the row's
  citation (silently dropped otherwise), a quantity kept only when printed there ("Investment row N: the quantity is not printed in
  its cited line and was left out."), a negative holding value refused ("Holding N (name) has a negative value and was not
  recorded."), an activity without date or amount refused. Money goes through `money` (`:3232`), so a price printed with more decimals
  than the currency allows (`23.4567`) is refused with "Holding N price: Amount has more precision than USD allows." and the price is
  lost. The only arithmetic check: when every holding has a value, "Holdings add up to X, but the ending value is Y; a holding may be
  missing or misread." (`:4297`). Shares × price is never checked for a statement (only for confirmations, `confirmation_rows` `:4300`).
- **It always waits for you.** A statement with institution, date and ending value publishes as `proposed` whatever the checks found
  (`:5256` – `:5263`, "Statement values always wait for the user"); issues are listed on the value in Review (`validation_json`).
  So in this kind "review" means an issue listed on the value, never a change of what counts automatically.

**How it is published** (`finance/investments.py`).
- `publish_statement` (`:1114`): one account per institution, last four (else name) and currency (`account_key` `:1096`, `account_for`
  `:1100`); one account value per statement date (`investment_valuations`, `holding_id` NULL). A value you typed for that date, or this
  file already verified or rejected, is kept (`kept_reviewed`, `:1129` – `:1130`); otherwise the value is rewritten and your value
  correction re-applied (`:1133` – `:1137`).
- `write_holdings` (`:1149`): deletes the date's statement holding values, then matches each holding by `holding_key` (`:112`:
  `id:<ticker or CUSIP>`, else `name:<normalized name>`; never by position; `UNIQUE(account_id, holding_key)`,
  `library/migrations/036_investments.sql:56`), writes its value, `quantity` (text), `price_minor`, `cost_basis_minor`
  (`investment_valuations`, `:74`; `price_minor` is an integer, so no printed price with more decimals can be stored), then
  `reapply_holding` (`:1002`) on every holding it wrote.
- Activity becomes `investment_events` (`write_events` `:1177`), not added twice across overlapping statements.
- A file is always one document and one account: only receipts, pay stubs and bills are split (`extraction.py:5325`).

**Holding corrections today.** `POST /api/investments/holdings/{id}/correction` (`app/api.py:1644`, `Investments.correct_holding`
`:963`) corrects a holding's `rate`, `maturity_date` or its `value <as_of>` on one statement date, stored in `record_corrections`
(`record_type 'holding'`, keyed by the holding, not by position) and put back by `reapply_holding` after every statement or
confirmation. Tested by `tests/test_provenance.py::test_holdings_can_be_corrected_and_stay_corrected` (`:251`). Because the key is the
ticker or the model's name, a re-read that names the holding differently (a ticker now printed in its citation, a different name)
makes a new holding: the old one's value for that date is deleted and its value correction no longer applies anywhere, with no
message (no test covers it).

**The engine today** reads statements (`documents/table_engine.py` `read` `:1072`, `finance/statement_tables.py`), pay stubs
(`documents/pay_tables.py`, `finance/paystub_tables.py`), bills (`documents/charge_tables.py` `:696`, `finance/bill_tables.py` `:393`)
and receipts and invoices (`documents/item_tables.py` `:728`, `finance/receipt_tables.py` `:436`). Exact products use
`finance/document_checks.py` `product` (`:30`, half up, within one minor unit).

**Tests, evals, diagnose.**
- Investment statement tests: `tests/test_investments.py` (`:57`, `:176`, `:207` `test_investment_rows_keep_only_what_is_printed`,
  `:221`), `tests/test_statement_assets.py:24`, `tests/test_provenance.py:251`, `tests/test_layout_consumers.py:536` (a unit test of
  `anchor_rows` for this kind). None uses a text PDF with positioned words.
- The synthetic eval corpus has 64 documents (`evals/synthetic.py:1`) and no investment statement. The answers format
  (`core/answers.py:20` `DOCUMENT_TYPES`, `:28` `CRITICAL`) has no investment type, and donation offers none
  (`documents/donations.py:37`), so the donated corpus can hold no checked investment statement (OD-6).
- Layout generators: statements (200 files), pay stubs, bills and receipts (120 each, `tests/*_engine_generator.py`).
- `scripts/statement_diagnose.py` has statement, `paystub`, `bill` and `receipt` modes (`:351` – `:362`); no investment mode.

**Assumptions**
- A1: A holding prints its label and its market value on one visual line, or the label wraps onto the lines directly below; quantity,
  price, cost basis, gain and other numbers print on the same line in columns.
- A2: Statements name their summary amounts in words (ending value, total account value, cash, accrued interest, beginning value,
  deposits, withdrawals, change in value). Column headings are never required.
- A3: Activity rows begin with a date; holding rows don't.
- A4: One currency per account.

**Unknowns**
- U1: How many of the user's investment statements are text PDFs, and of which shapes (brokerage, 401(k) provider, HSA). The user
  has not said this phase is worth building for their own statements; it is built because the phase plan calls for it (D3). The
  `investment` diagnose mode (FR-201) answers it without showing text.
- U2: Whether the user's files hold several accounts (OD-2).
- U3: Real-statement accuracy can't be measured by the evals until investment statements can be donated (OD-6).

## Functional requirements

### The engine: holding tables (text PDFs)
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-178 | **Holding rows.** On an investment statement, a row starts at a visual line with text at its left (the label) and an amount token in an amount column, with no date at its start (a dated line is an activity line, FR-185, A3). In the label, a ticker, a CUSIP, a rate (`4.25%`) and a maturity date (`08/15/2030`) are label text, never money or quantity. A percentage is never money. A number followed by `shares`, `sh`, `units` is a quantity. Footnote marks joined to an amount (`1,423.94*`) are not part of it. | IN-BROK's four holding lines give rows with values 10,000.00, 3,573.56, 3,002.50 and 1,423.94; `SYMX`, `SYBX` and `SYGC` are label text; IN-BOND's `4.25%` and `08/15/2030` are label text (SC-170, SC-176). |
| FR-179 | **Columns by alignment** as phase 1 FR-04 (same tolerance); quantity and price columns are numeric columns like any other. Headings, when printed (one or two lines, or one run over several columns), label the columns under them; their wording is never required. A table continued on the next page keeps its columns when the page repeats or omits the heading. | IN-BROK with known headings, unknown headings and none gives the same columns (SC-171). |
| FR-180 | **Lines under a holding and sections.** A line directly under a row with no amount in an amount column joins that row's label and citation (a wrapped name, a CUSIP line, `Dividends reinvested`); it is never a holding. A line with text and no amount directly above a group of rows (`Equities`, `Mutual Funds`, `Cash & Equivalents`) is a section title. A line naming a total of a section (`Total Equities`, `Total Mutual Funds`) is a section total anchor, never a holding. | IN-BROK-WRAP: `SYNTH BOND INDEX FUND` with `ADMIRAL SHARES` under it is one holding citing both lines; `Total Mutual Funds 3,573.56` is no holding (SC-172). |
| FR-181 | **Summary lines.** A line naming a summary amount is an anchor with its printed amount, never a holding, wherever it is printed: **ending value** (ending value, ending account value, total account value, account value, total value, ending balance, closing value, net account value, total portfolio value); **holdings total** (total holdings, total securities, total investments, total portfolio, total market value, total printed directly under a holding table); **cash** (cash, cash & cash equivalents, cash and sweep, sweep, core position, money market, cash balance) when printed outside a holding table; **accrued interest**; **beginning value** (beginning value, beginning balance, beginning account value, opening value, starting value, prior value); **flows** (deposits, contributions, withdrawals, distributions, transfers in, transfers out, dividends, interest, income, fees, charges); **change in value** (change in value, change in market value, market change, investment gain/loss, gain/loss); **information** (vested balance, vested value, total cost basis, unrealized gain/loss, estimated annual income, yield, loan balance). The words are a fixed list, case-insensitive, whole words, kept in one place and documented; the plan may add synonyms the generator finds. A vested balance is never the ending value. | IN-BROK's summary block gives beginning 17,400.00, deposits 500.00, withdrawals −200.00, dividends 45.10, fees −10.00, change 264.90 and ending 18,000.00, and no holdings; IN-401K's `Vested Balance 13,994.19` is information (SC-170, SC-174). |
| FR-182 | **Roles** per holding table, in order. **(a) Quantity, price and value:** three columns where, on every row printing all three, the value lies within the range the printed price's rounding allows, `q × (p − ½·up) − ½ minor unit ≤ v ≤ q × (p + ½·up) + ½ minor unit` (q the printed quantity, taken as exact; up one unit in the last printed decimal place of the price), or the same with the product divided by 100 (a price per 100 of face value: bonds, Treasuries, CDs), decided per row, not per column, so a table mixing shares and bonds is read. **(b) Value:** else the column whose amounts add up to the holdings total, or to the ending value less cash printed apart and accrued interest (FR-187). **(c) Cost basis and gain:** two other columns where value − first = second on every row printing all three are cost basis and gain; the one holding a negative amount is the gain; else headings; else the left one is cost basis, with the guess note (kind `cost_column`); with no gain column, a column is cost basis only by its heading (cost basis, cost, total cost, basis, adjusted cost). A column where quantity × it = the cost basis is a unit cost and other. **(d)** Headings break a tie and are the only guide when (a) – (c) decide nothing; **(e)** one amount column is the value. Every other column (a prior value, % of account, yield, estimated income, unit cost) is **other** and never money. Two columns both satisfying (b) with no heading deciding: the right-most is the value, with the guess note (kind `value_column`). | IN-BROK: Market Value by (a); Cost Basis and Gain by (c) (−26.44); `% of Account` other. IN-401K's 12,494.19 is within the range of 1,234.567 × 10.12 (1,234.567 × 10.115 = 12,487.65 to 1,234.567 × 10.125 = 12,499.99). IN-BOND's 10,000 × 99.875 / 100 = 9,987.50 (SC-170, SC-174, SC-176). |
| FR-183 | **The holdings table, among tables that add up.** A table whose amounts also add up to the account total but that is not the holdings (balance by source, asset allocation, by asset class) is another table and gives no holdings. When two tables' columns both satisfy FR-182 (b), the holdings table is the one with a quantity × price column (FR-182 a); else the one the model's holding rows cite; else the first in reading order, with the guess note (kind `holdings_table`). | IN-401K: the funds table gives two holdings; `Balance by Source` (9,000.00 + 5,494.19 = 14,494.19) gives none (SC-174). |
| FR-184 | **The account summary block.** Beginning value, flows, change in value and ending value printed together form the summary block. When it prints two amount columns (this period and year to date), the this-period column is the one headed this period, current period, this statement, month or quarter; else the left-most; the other is other. Flows take their printed sign (minus, parentheses), and an unsigned withdrawal, distribution, transfer out, fee or charge is money out. | IN-BROK's This Period column is used; the Year to Date column (beginning 15,000.00) is other (SC-170, SC-173). |
| FR-185 | **Other tables and nothing dropped silently.** Activity tables (rows starting with a date), a balance-by-source table, an allocation table, an income summary and a realized-gain table are other tables and give no holdings. Every line on the statement's text pages with an amount token in an amount column is a holding row, a joined line, a section title or total, an anchor, a row of another table, or an **unplaced line**, listed in a note with page and text (a note, not an issue, OD-8). | holding rows + joined lines + anchors + other-table rows + unplaced = every such line (SC-170). |

### Where the engine is used (Record)
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-186 | Record uses the engine's holding tables on every `embedded_text` page with layout of an investment statement (OD-1: engine only). The model is shown the engine's holding tables (as cells) instead of the reader's printed tables, and classifies each holding row (description, identifier, instrument class, rate, maturity date) citing it; the description is the model's, cited; identifier, rate and maturity keep today's rule (kept only when printed in the cited line). Every quantity, price, market value and cost basis is copied from the row's cell in its role column; a blank cell stays blank; quantity is stored as its printed text. The model's numbers decide nothing there. **Matching** (bills FR-112, receipts FR-160): two model holdings on one row keep the first, with a note; a model holding citing an anchor or a total is left out with a note ("… is a printed total, not a holding"); an engine holding row no model holding cites is still recorded (description its printed label, instrument class `other`, a note, guess kind `unclassified_row`); a model holding citing no engine row keeps its value only when printed in its cited line, with a note. | IN-BROK with a stub answering every number wrong records the printed numbers; a stub omitting SYNTH GROWTH CO still records it with its label and the note; a stub listing `Total Account Value` as a holding has it left out (SC-170, SC-175). |
| FR-187 | **Summary amounts.** The ending value comes from its anchor, else the model's with today's checks; when it prints more than one different value, the first on the statement's first page in reading order is used with a note naming the others (bills FR-111). **Cash printed apart** (OD-9): a cash anchor outside every holding table is recorded as a holding of class `cash`, description its printed label, value its amount, only when the holdings without it don't make the ending value and with it (and accrued interest when printed) do; otherwise it is information (a cash row inside the holdings is never counted twice). Accrued interest is never a holding; it is a term of the account total check (FR-189) when printed. | IN-BROK-CASH records a cash holding 1,423.94 from `Cash & Cash Equivalents`, ending value 18,000.00; IN-BROK (cash as a row) records it once (SC-177). |
| FR-188 | **Prices with more decimals than the currency allows** (OD-4; bills D21, D25). A holding's price whose value is not a whole number of minor units (`23.4567`) is judged by its value: kept exactly as printed text beside the price, `price_minor` rounded half up (2346), no "more precision" issue; the product check uses the printed price; the Investments page shows the printed price (the value trace is unchanged). `10.1200` is stored as 1012 with no text kept. This applies to every investment statement reading, text PDF or not. | IN-BROK's SYNTH BOND INDEX FUND: `price_minor` 2346, printed price `23.4567`, no precision issue, product check holds (SC-176). |
| FR-189 | **Checks**, on the copied values, each failure an issue listed on the value in Review (the statement waits for you as always, `extraction.py:5260`): **(C1)** each holding printing quantity, price and value: within the range of FR-182 (a), or the same per 100 when the instrument class is a bond, Treasury or CD or the row was decided per 100 (per row, FR-182 (a)) ("Holding N (name): quantity × price makes X – Y, but its value is V."); **(C2)** the holdings add up to the holdings total when printed (cash printed apart, FR-187, is not added: that total excludes it), and the holdings plus cash printed apart, plus accrued interest when printed, add up to the ending value (today's wording, naming cash and accrued interest when they were added); **(C3)** where the summary block prints beginning value, ending value and a change in value: beginning + flows + change = ending, in the this-period column ("The account summary doesn't add up: …"); **(C4)** a section total equals its section's holdings (a note when it doesn't, as phase 1's column totals). Each check that holds adds to `cross_checks`. On engine pages the anchoring notes ("… has no unambiguous native source column", "A row cites several native table rows") are not raised. The engine adds no issue of its own apart from FR-193 and FR-194. | IN-BROK: C1 holds on three rows, C2 18,000.00, C3 this period holds. IN-BROK-BAD (`Total Account Value 18,100.00`): C2 issue naming 18,000.00 and 18,100.00; C3 issue; every holding still recorded (SC-170, SC-178). |
| FR-190 | **Pages with no holding table, readings without layout, and activity.** A text page with no holding table is read like a scanned statement: the model's values with today's citation checks, and the note "Page N: no holdings table was found in the printed columns, so its amounts are the reading's; check them." The reader's printed tables decide nothing for an investment statement on any page: `anchor_rows` / `anchor_summary` are not used for this kind. Activity rows keep the model's values with today's citation checks on every page (OD-3). | IN-FLAT (holdings printed as prose) reads the same values as at v59, with the note and no new issue (SC-179). |
| FR-191 | **Engine failure** (an exception): the statement is read like a scanned one with the note "The holdings couldn't be read from the printed columns, so the reading's amounts were used; check them.", logged by `log_failure` without document text. In a file of several accounts every part is read that way and the file is not split. | SC-180. |
| FR-192 | **Evidence.** Each copied quantity, price, value and cost basis cites its printed words; a holding with joined lines cites every line; the ending value cites its anchor; Find on a holding and on the ending value lights the printed amount. | `GET /api/provenance` for SYNTH BOND INDEX FUND lists both lines and cites `3,573.56` (SC-181). |
| FR-193 | **Several accounts in one file** (OD-2). When the statement's text pages print two or more account keys (account number, account no., account #, with its masked digits), each followed by its own holding table and its own ending value, the file is split into one statement per account (segments 0, 1, …), each read on its own lines with the engine rows, anchors and tables in it, its own model summary, its own checks and its own account (`account_key`, by its last four), with a note naming the split. Pages before the first account's key (a household summary listing several accounts) belong to no account's holdings: their per-account values are another table, and when one equals a part's ending value with the same last four it adds to that part's `cross_checks`. When the split is uncertain (a page printing two keys, a part with no ending value, two parts with the same key), the file is read as one statement with the issue "This statement may hold more than one account (…); its holdings were read as one account. Check them." Your own split (Split here) wins, as for bills (bills FR-130). | IN-MULTI gives two statements: account 1111 (ending 18,000.00, four holdings) and account 2222 (ending 5,250.00, one holding), two investment accounts, each with its checks holding; the summary page's 18,000.00 and 5,250.00 add a cross-check each. IN-MULTI-UNSURE: one statement with the issue (SC-182). |
| FR-194 | **Holding corrections after a re-read** (OD-5). **(a) Same holding, new key:** when a reading's holding matches no holding of the account by its key, but exactly one holding of the account matches it by the other key (the same normalized name with no identifier stored, when the reading now has one; or the same identifier, when the reading has none), it is that holding: its id, corrections, lots and history stay, and its key becomes the reading's. **(b) Held:** a value correction (`value <as_of>`) on a holding that a new reading of the same statement date no longer lists is held: not applied, kept in the history, and the statement's value gets the issue "Your change to NAME (value on DATE) wasn't applied: this reading doesn't list that holding. Check the holdings and make the change again." It applies again, and the issue goes, when a later reading lists the holding again. A correction is never applied to another holding. What stands today stands: a correction on a listed holding wins over the printed value; a statement you verified or rejected is never rewritten. | SC-183: IN-BROK recorded at v59 with SYNTH GROWTH CO under `name:` (the stub gave no ticker), its 2026-10-31 value corrected to 3,000.00; after the engine re-read (ticker printed in the citation), the holding keeps its id and the correction (value 3,000.00). A reissued statement of the same date without the holding (IN-BROK-SOLD), and a re-read after an engine failure whose stub drops it: the correction is held with the issue. |

### Unchanged kinds, data, measurement
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-195 | **Unchanged.** Scanned and photographed investment statements (apart from FR-188, FR-194), purchase confirmations, tax forms, bank and card statements, pay stubs, bills, receipts and invoices read exactly as before; every generator, the `aligned` eval cases and the investment, confirmation, tax form, statement, pay stub, bill and receipt suites pass unchanged, except tests the test contract lists one by one with the requirement that changes them (at least `tests/test_layout_consumers.py:536`'s investment statement case, FR-190, and `test_investment_rows_keep_only_what_is_printed` where FR-188 changes a price). | SC-184. |
| FR-196 | `EXTRACTION_VERSION` changes (from `typed-extraction-v59-receipt-engine`), so older readings aren't reused. No migration rewrites a record (OD-4's stored printed price is additive: existing rows keep it empty). A statement you verified or rejected is never rewritten; Extract again re-reads an undecided one, holdings matched by FR-194. | SC-185. |
| FR-197 | Deterministic: the same reading gives the same holdings, values, anchors, guesses, notes, issues, evidence and split; Extract again on an unchanged reading changes nothing; the engine makes no model or network call. | SC-186. |
| FR-198 | **Investment statement layout generator.** At least 100 synthetic text-PDF statement files from a fixed seed, varying: kind (brokerage, retirement plan, HSA); headings known, unknown, none, one or two lines; column order; symbol column or symbol in the label; quantities with 0 – 4 decimals and prices with 2 – 4 decimals (some prices rounded so only the range holds); a value printed without quantity or price (cash, plan funds); bonds and CDs priced per 100; cost basis and gain columns, a unit cost column, a prior value column, `% of account`; sections with titles and totals; cash as a row or printed apart; accrued interest; a summary block with one or two columns, or none; a balance-by-source table; an activity table; wrapped names; two pages with a continuation; one to three accounts a file; whole-number currencies. Each records every holding, ending value and split exactly (expected from the generator's inputs, the model's classification stubbed from them). | The generator test passes with zero misses; failures print seed and layout (SC-187). |
| FR-199 | **Eval** (OD-6). The answers format accepts `investment_statement` for synthetic cases: fields institution, period end, currency and ending value; rows holdings with description, quantity and value. Donation still offers no investment statement. The synthetic corpus gains four aligned-column text-PDF files (IN-BROK, IN-401K, IN-BOND and IN-MULTI as below, drawn by the generator from fixed choices), appended after the existing 64 documents so no id or answer changes. The documents suite reports `investment_tables: {engine}` for text-PDF investment statements: `documents`, `holdings`, `exact` (placed with the right value and, where answered, quantity), `left_out`, `checkable`, `checks_held` (C2), `products_held` (C1 rows), `with_issues`, `unplaced`, `failed`, `files_split`, `split_right` and shares; guesses (`value_column`, `cost_column`, `holdings_table`, `unclassified_row`) add to `guesses` by kind with how many were right. Counts only, so `summary.json` passes the allowlist. | `python -m evals.run` on the synthetic corpus shows the counts, exact on the four files, IN-MULTI split right, every guess right (SC-188). |
| FR-200 | **Docs.** `docs/documents.md` gains "Investment holdings from the printed columns" (rows, sections, anchors with their word lists, roles and the rounding range, per-100 prices, cash apart, the summary block, other tables, pages without a table, failure, several accounts); `docs/planning.md` "Reading statements" says what a text PDF's holdings come from and the checks; `docs/money.md` "Corrections" ("Holdings") says when a holding's correction is held (FR-194); `docs/evals.md` "The two table readers" covers investment statements; `docs/open-work.md` moves FR-43 to built and records what is left (U1, U3, OD-3's activity, OD-11's confirmations and tax forms before FR-44, and whatever the plan leaves). Headings stay stable. | Doc diff present. |
| FR-201 | **The `investment` diagnose mode.** `python scripts/statement_diagnose.py "<PDF>" investment` reads the file as an investment statement and prints, per page: the holding tables found (each column's edges and zone as a percentage of the page width, its role and how it was decided), counts of holding rows, joined lines, sections, anchors by kind, other tables by kind and unplaced lines; whether C1 – C3 held (yes / no / not printed), never the amounts; the guesses by kind; how many accounts it splits into and the pages of each. Shapes and counts only: no label, heading word, institution, ticker, account digit, amount, quantity or date. It reads into a temporary folder deleted at the end, and needs no model. | SC-189: on IN-BROK and IN-MULTI the output gives the counts and "2 accounts: pages 2, 3"; none of the fixtures' words, tickers, digits, amounts or dates appear. |

## Boundary with the investment features
- `docs/planning.md` "Reading statements": holdings are still matched by ticker or CUSIP, else by name (FR-194 adds the move between
  the two); each holding still gets a value for the statement date; activity entries still become events, not added twice.
- Tax lots (`finance/tax_lots.py`): unchanged. A statement's quantity is still compared with the open lots' shares (`with_lots`); the
  quantity is the printed text.
- Value traces (`finance/wealth_traces.py`): unchanged; only the market-quote line shows a price (`:44`). FR-188's printed price is
  shown on the Investments page.
- Purchase confirmations and tax forms: unchanged (OD-11).

## Invariants, privacy, security and data retention
- Nothing leaves the machine; no model or network call is added.
- Money stays exact (`core/money.to_minor`, `Decimal` tokens); no float decides a role, a range or a check.
- Every recorded value is a printed number; a price with more decimals is kept as printed beside its half-up rounding (FR-188); a
  cash holding printed apart is a printed amount proved by the account total (FR-187). A guess only chooses which printed column or
  table; it never makes up an amount, and is written down (FR-199).
- An investment statement still always waits for you; nothing from this feature counts a value automatically.
- A holding correction never moves to another holding (FR-194); nothing the user did is deleted.
- Account numbers stay masked to their last four; the diagnose output never prints text, amounts or digits.
- Synthetic fixtures only. P:\Finances, %LOCALAPPDATA%\HomeManager and P:\EvalCorpus are never read (CLAUDE.md); the diagnose mode is
  run by the user, who shares only counts.

## Errors, recovery, duplicates, restart behavior
- Engine exception: FR-191. Roles undecided: a guess with a note (FR-182, FR-183). Unplaced and unclassified rows: notes (FR-185,
  FR-186). Issues from this feature: C1 – C3 failing (FR-189), an uncertain split (FR-193), a held correction (FR-194).
- Corrections outlive reading again (FR-194); Extract again is idempotent (FR-197).
- Duplicates: a file captured twice is one file (as today); a statement date already valued from another file is rewritten as today
  unless you decided on it.
- A run that fails part-way publishes nothing, as today; Extract again then gives exactly the records of a clean run. A split file
  that is later read as one (or the reverse) keeps each account's values by account and date, as today.

## Nondeterministic outputs and how they are verified
- The engine, the role arithmetic and the account split are deterministic, verified by exact values hand-written in the test
  contract, never computed by the code under test; generator cases take expected values from the generator's inputs.
- The model's classification and summary come from fixed stubs (`tests/model_server.py` `by_schema`); no test asserts a live model's
  output. Real-statement accuracy is measured by nobody until OD-6's alternative is built; the diagnose mode gives the user counts.

## Scenarios (expand into test-contract.md with design-tests before approval)
Fixtures are synthetic text PDFs (`tests/test_pdf.py` `make_pdf`, positioned words), amounts right-aligned, USD unless stated.
Arithmetic below is hand-checked.

**IN-BROK** (brokerage, one account): `SYNTH BROKERAGE`; `Account Number XXXX-1111`; `Statement Period 10/01/2026 - 10/31/2026`.
Summary block headed `This Period  Year to Date`: `Beginning Value 17,400.00 15,000.00`; `Deposits 500.00 2,500.00`;
`Withdrawals -200.00 -700.00`; `Dividends & Interest 45.10 310.55`; `Fees -10.00 -40.00`; `Change in Value 264.90 929.45`;
`Ending Value 18,000.00 18,000.00`. Holdings headed `Description Symbol Quantity Price Market Value Cost Basis Gain/Loss % of Account`:
`SYNTH TOTAL MARKET ETF SYMX 40 250.00 10,000.00 8,000.00 2,000.00 55.6%`;
`SYNTH BOND INDEX FUND SYBX 152.347 23.4567 3,573.56 3,600.00 -26.44 19.9%`;
`SYNTH GROWTH CO SYGC 25 120.10 3,002.50 2,500.00 502.50 16.7%`; `Cash & Sweep 1,423.94 7.9%`;
`Total Account Value 18,000.00`. Checks: 40 × 250.00 = 10,000.00; 152.347 × 23.4567 = 3,573.5578749 → 3,573.56;
25 × 120.10 = 3,002.50; 10,000.00 − 8,000.00 = 2,000.00; 3,573.56 − 3,600.00 = −26.44; 3,002.50 − 2,500.00 = 502.50;
10,000.00 + 3,573.56 + 3,002.50 + 1,423.94 = 18,000.00; this period 17,400.00 + 500.00 − 200.00 + 45.10 − 10.00 + 264.90 = 18,000.00;
year to date 15,000.00 + 2,500.00 − 700.00 + 310.55 − 40.00 + 929.45 = 18,000.00.
**IN-BROK-CASH**: no cash row; `Total Securities 16,576.06` under the table; `Cash & Cash Equivalents 1,423.94` and
`Total Account Value 18,000.00` below it (16,576.06 + 1,423.94 = 18,000.00). **IN-BROK-WRAP**: SYNTH BOND INDEX FUND's name wraps
onto `ADMIRAL SHARES`, under a section title `Mutual Funds` with `Total Mutual Funds 3,573.56`. **IN-BROK-BAD**:
`Total Account Value 18,100.00` and `Ending Value 18,100.00` in both summary columns.

**IN-401K** (plan statement, no symbols): `SYNTH RETIREMENT PLAN`; `Account XXXX-3333`; headed `Investment Units Unit Price Balance`:
`SYNTH 2050 TARGET FUND 1,234.567 10.12 12,494.19`; `SYNTH STABLE VALUE FUND 2,000.000 1.00 2,000.00`; `Total 14,494.19`;
`Balance by Source`: `Employee Deferral 9,000.00`, `Employer Match 5,494.19`, `Total 14,494.19`; `Vested Balance 13,994.19`;
`Ending Balance 14,494.19`. Checks: 1,234.567 × 10.12 = 12,493.82, which is not 12,494.19, but the range 1,234.567 × 10.115 = 12,487.65 to
1,234.567 × 10.125 = 12,499.99 holds it; 2,000.000 × 1.00 = 2,000.00; 12,494.19 + 2,000.00 = 14,494.19; 9,000.00 + 5,494.19 = 14,494.19.

**IN-BOND**: headed `Description Quantity Price Market Value`: `US TREASURY NOTE 4.25% 08/15/2030 912828XY1 10,000 99.875 9,987.50`;
`SYNTH BANK CD 4.50% 03/31/2027 5,000 100.00 5,000.00`; `Money Market Sweep 512.50`; `Total Holdings 15,500.00`;
`Accrued Interest 125.00`; `Total Account Value 15,625.00`. Checks: 10,000 × 99.875 / 100 = 9,987.50; 5,000 × 100.00 / 100 =
5,000.00; 9,987.50 + 5,000.00 + 512.50 = 15,500.00; 15,500.00 + 125.00 = 15,625.00.

**IN-MULTI**: page 1 `Household Summary`: `Account XXXX-1111 Individual 18,000.00`, `Account XXXX-2222 Roth IRA 5,250.00`,
`Total 23,250.00`; page 2: IN-BROK's account line, holdings and `Total Account Value 18,000.00`; page 3:
`Account Number XXXX-2222 Roth IRA`, `SYNTH S&P 500 INDEX SYSP 10 525.00 5,250.00`, `Total Account Value 5,250.00`. Checks:
10 × 525.00 = 5,250.00; 18,000.00 + 5,250.00 = 23,250.00. **IN-MULTI-UNSURE**: page 3 also prints `XXXX-1111`.

**IN-FLAT**: one page of flowing sentences (`You held 40 shares of SYNTH TOTAL MARKET ETF worth $10,000.00 …`), no aligned columns.

| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-170 | FR-178, FR-181, FR-182, FR-184 – FR-186, FR-189 | IN-BROK; stub classifies the four holdings with every number wrong and answers the ending value wrong | Extract; open the account | One account (key `…|1111|USD`), value 1800000 on 2026-10-31; holdings SYMX 1000000 (qty `40`, price 25000, cost 800000), SYBX 357356 (qty `152.347`, price 2346 + text `23.4567`, cost 360000), SYGC 300250 (qty `25`, price 12010, cost 250000), Cash & Sweep 142394 (class cash, no qty or price); C1 ×3, C2, C3 hold (`cross_checks` counts them); no issue from this feature; no unplaced note; no `table_grid` table in any request after classification; waits in Review as always |
| SC-171 | FR-179, FR-182 | IN-BROK with known headings; unknown heading words; none, with Price and Quantity swapped | Extract each | The same holdings and numbers each time |
| SC-172 | FR-180 | IN-BROK-WRAP; stub cites `ADMIRAL SHARES` as a holding | Extract | SYBX one holding citing both lines; `ADMIRAL SHARES` no holding (note); `Total Mutual Funds` no holding; C4 holds |
| SC-173 | FR-184, FR-189 | IN-BROK | Extract | C3 judged in This Period (17,400.00 → 18,000.00); Year to Date column other; no value from it |
| SC-174 | FR-181 – FR-183 | IN-401K | Extract | Two holdings 1249419 (qty `1,234.567`, price 1012) and 200000; C1 holds by range; ending value 1449419, not 13,994.19; Balance by Source gives no holding |
| SC-175 | FR-186 | IN-BROK; stub omits SYNTH GROWTH CO and lists `Total Account Value` as a holding | Extract | SYGC recorded with its printed label, class other, note, guess `unclassified_row`; Total left out with a note; C2 holds |
| SC-176 | FR-178, FR-182, FR-188, FR-189 | IN-BOND; IN-BROK read by a scan stub whose model price is `23.4567`; BOND-MIXED (IN-BROK with a Treasury row added) | Extract each | Treasury 998750 (qty `10,000`, price 9988 + text `99.875`), CD 500000, sweep 51250; C1 holds per 100; C2 holds with accrued interest 125.00; ending 1562500; `4.25%` no amount. Scan: price 2346 + text, no precision issue. BOND-MIXED: per 100 judged per row, C1 holds per share on the shares and per 100 on the Treasury, ending 2798750 |
| SC-177 | FR-187 | IN-BROK-CASH; IN-BROK | Extract each | First: a cash holding 142394 described `Cash & Cash Equivalents`, C2 holds; second: one cash holding, not two |
| SC-178 | FR-189 | IN-BROK-BAD | Extract | Issue naming 18,000.00 and 18,100.00 (C2); C3 issue; all four holdings recorded; value 1810000 waits in Review |
| SC-179 | FR-190 | IN-FLAT recorded at v59 | Extract again | The same holdings and values as at v59, the "no holdings table" note, no new issue |
| SC-180 | FR-191 | IN-BROK with the engine made to raise; IN-MULTI the same | Extract | Read like a scan with the failure note, logged without text; IN-MULTI one statement, not split |
| SC-181 | FR-192 | SC-172 done | `GET /api/provenance` for SYBX and the ending value | SYBX lists both lines and cites `3,573.56`; ending value cites `18,000.00` |
| SC-182 | FR-193 | IN-MULTI; IN-MULTI-UNSURE | Extract each; `GET …/segments` | IN-MULTI: two statements (segments 0, 1), accounts `…|1111|USD` (1800000, four holdings) and `…|2222|USD` (525000, one holding), each with the split note and C1 / C2 holding and one cross-check from page 1. UNSURE: one statement with the "may hold more than one account" issue |
| SC-183 | FR-194 | IN-BROK recorded at v59 with a stub giving SYGC no identifier (key `name:synth growth co`), value 2026-10-31 corrected to 3,000.00; a second library the same, then IN-BROK-SOLD (a reissued statement of 2026-10-31 without SYGC), and a re-read after an engine failure whose stub omits SYGC | Extract again under the new version | First: SYGC keeps its holding id, key becomes `id:SYGC`, value 300000 (the correction) and its history. Second (each case): the correction is held, the value has the issue naming SYNTH GROWTH CO and 2026-10-31, the correction is still in the history; a later reading listing SYGC applies it again and the issue goes |
| SC-184 | FR-195 | Existing suites and generators | Run | Pass, except the tests the contract lists |
| SC-185 | FR-196 | IN-BROK recorded at v59 undecided; a verified copy in a second library | Start; Extract again | Undecided one re-read by the engine; verified one unchanged (`kept_reviewed`) |
| SC-186 | FR-197 | IN-BROK, and IN-MULTI | Extract, then Extract again | Identical values, notes, issues, guesses, evidence and split; zero engine model calls |
| SC-187 | FR-198 | 100+ seeded generated files | Generator test | Every holding, ending value and split exact |
| SC-188 | FR-199 | Synthetic corpus with the four aligned files | `python -m evals.run` | `investment_tables` counts; the four files exact; IN-MULTI split right; guesses right; allowlist passes; the first 64 ids and answers unchanged |
| SC-189 | FR-201 | IN-BROK and IN-MULTI as files | Run the script with `investment` | Per-page counts and roles; C1 – C3 yes / no; "2 accounts: pages 2, 3"; no fixture word, ticker, digit, amount or date; the temporary folder is gone |

## Supersedes
- pdf-table-engine FR-43 "shares × price = value; holdings sum to the account total" → FR-189: the product judged within the printed
  rounding (and per 100 for bonds), the total with cash printed apart and accrued interest, plus the summary block where printed.
- pdf-table-engine D4 "old path per kind until parity" → OD-1 for investment statements (parity can't be measured, OD-6).
- pdf-table-engine-paystubs-cleanup non-goal "`table_grid`, `anchor_rows` and `anchor_summary` stay for … investment documents" → not
  for text-PDF investment statements (FR-186, FR-190); they stay for confirmations and tax forms (OD-11).
- docs/planning.md "Reading statements": "a quantity … is kept only when it is printed on its cited line" → on engine pages copied
  from its cell (FR-186); a price with more decimals is no longer refused (FR-188).
- docs/money.md "Corrections" ("Holdings"): a holding's value correction is held, not silently lost, when the new reading no longer
  lists the holding, and a holding whose key changes keeps its corrections (FR-194).

## Out of scope / product decisions requiring approval
**Open decisions (recommended defaults; the FRs above are written with the defaults, and an alternative changes the FRs named)**
- **OD-1 Engine only, no old path** (phase 1 D4). *Default:* a text-PDF statement's holdings come from the engine; a page without a
  holding table, a reading without layout or an engine fault is read like a scan; `anchor_rows` / `anchor_summary` never decide for
  this kind (FR-186, FR-190, FR-191). *Why:* pay stubs, bills and receipts did the same (bills D6, receipts OD-1); D4's parity can't be
  measured here because no donated investment statement can exist (OD-6); and `anchor_rows` needs printed headings. Alternative: keep
  `anchor_rows` for pages without a holding table until OD-6's donation exists.
- **OD-2 Several accounts in one file are split** (domain risk: a consolidated statement's accounts merged into one). Consequence if
  unhandled: an IRA's holdings counted in a taxable account (wrong tax treatment, wrong RMD basis), or every such statement carrying a
  sum issue. *Default:* FR-193 (split by account keys; uncertain → one statement with an issue). *Why:* bills D11 chose an automatic
  split over a review flag; it creates investment accounts, so it needs your yes. Alternative: detect and add the issue only.
- **OD-3 Activity stays the model's** (scope). *Default:* activity tables are other tables; activity rows keep the model's values with
  citation checks (FR-190); engine-read activity is open work. *Why:* FR-43 names holdings; activity doesn't change an account's value
  and has its own sign and type rules. Consequence: on a headed activity table, today's `anchor_rows` "Amount" column anchoring is lost
  (the citation check stays). Alternative: read activity rows on the engine in this phase (larger: dates, signs, quantity × price =
  amount on trades).
- **OD-4 Store the printed price** (changes stored data: one additive nullable column on statement holding values). *Default:*
  FR-188, as bills D21 ("store the rate and populate the cents field"). *Why:* fund prices print 3 – 4 decimals; today they are refused
  and the trace's `quantity × price` shows a wrong price. Alternative: no schema change; `price_minor` rounded half up only, the printed
  text kept in the reading's record, the page and trace show the rounded price.
- **OD-5 Holding identity and held corrections** (domain risk: a re-read names a holding differently). Consequence: a new holding
  row, the old one's value for that date gone and its correction silently lost. *Default:* FR-194 (move between ticker and name keys
  when exactly one holding matches; hold a value correction whose holding isn't listed). *Why:* receipts OD-6 / bills D15 hold rather
  than lose a correction; this rewrites a holding's key, so it needs your yes. Alternative: hold only, never re-key.
- **OD-6 Eval answers for investment statements, synthetic only.** *Default:* the answers format accepts `investment_statement` (FR-199)
  for the synthetic cases; donation stays closed, so the donated corpus has none and real accuracy stays unmeasured (U3, open work).
  Alternative: also open donation for investment statements (a donation page and answers-checking change; its own spec).
- **OD-7 Summary block check is an issue.** *Default:* C3 failing is an issue on the value (FR-189). *Why:* the statement waits for
  you anyway, and a misread ending value shows there first. Alternative: a note only.
- **OD-8 Guess, don't issue.** *Default:* unplaced lines, unclassified rows, column and table guesses are notes; issues only from
  C1 – C3, an uncertain split and a held correction (bills D7, receipts OD-2).
- **OD-9 Cash printed apart becomes a cash holding** (domain risk: a sweep balance shown only in the summary). Consequence: holdings
  short of the total on every such statement, and the account's cash share missing. *Default:* FR-187, only when the account total
  proves it. Alternative: an issue, no holding.
- **OD-10 Diagnose mode.** *Default:* FR-201. *Why:* answers U1 and U2 without showing text, as the `bill` and `receipt` modes did.
- **OD-11 Confirmations and tax forms stay on today's path.** *Default:* unchanged; `docs/open-work.md` records that FR-44 needs them
  (and statement pages with no engine table) moved off `anchor_rows` / `anchor_summary` first. *Why:* FR-43 is statements; tax forms are
  a non-goal (D4).

**Domain risk candidates** (raised, not built unless accepted)
- **R1 A table that adds up to the total but isn't the holdings** (balance by source, allocation): FR-183's default; accepted with this
  spec unless you say otherwise.
- **R2 Bonds priced per 100 of face value**: FR-182 (a) / C1's default; same.
- **R3 Holding identity drift**: OD-5.
- **R4 Negative holdings** (a margin debit, a short position, negative cash). Consequence: today's "negative value" issue and a C2
  issue. *Default:* unchanged (an issue); supporting them is open work.
- **R5 Holdings priced in another currency** (a foreign stock with a converted value). Consequence: C1 fails on that row. *Default:*
  unchanged; the C1 issue names it; not built.

**Out of scope:** scanned statements; confirmations and tax forms; activity on the engine (OD-3); donation of investment statements;
removing `anchor_rows` / `table_grid` (FR-44); decimal commas; per-institution templates; negative holdings; foreign-currency holdings.
