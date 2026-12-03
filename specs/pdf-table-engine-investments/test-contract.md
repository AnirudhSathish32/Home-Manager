# Test contract: pdf-table-engine-investments
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature pdf-table-engine-investments
--stage spec`. It isn't copied here, because writing it in would change it.

Every expected value comes from `spec.md`, is worked out by hand from the synthetic fixtures below (arithmetic shown), comes
from the existing tests named below (their assertions at `618d31c` are the oracle for "unchanged"), or comes from a generator's
inputs. None comes from running the code under change. Open decisions OD-1 – OD-11 are taken at their recommended defaults
(the spec's FRs are written with them). Where the spec leaves an outcome open or contradicts itself, it is listed under "Gaps",
not invented; the gaps that need the human are marked **(human)**.

## Conventions for every scenario
- **Environment.** A `tmp_path` library and database only. Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`,
  `P:\EvalCorpus` or their Linux equivalents. Record tests go through the real services, as the bill and receipt record tests
  do (`tests/test_pdf.py` `pdf_store`; `tests/test_bill_engine_record.py`'s `started(…)` pattern): `make_pdf` into the Inbox,
  `capture`, the reading (no vision call for text pages), then `ExtractionService.enqueue` + `run` with
  `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")`, home currency USD. The statement is what the run
  publishes (`run["publication"]`: `record_type` `investment_valuation`, `account_id`, `id`, `status`); for split files,
  `run["publication"]["segments"]`. Database reads use `store.connection()`; account views use `Investments(store).get(id)`
  and `Investments(store).valuation(id)`. API steps use `create_app(…)` with `TestClient`. Browser steps are opt-in
  (`RUN_BROWSER_TESTS=1`, the `served()` helper).
- **Engine-level tests** call the engine on the saved reading as an investment statement, with no store and no model, and
  stay independent of one another. The entry point and result names are the plan's; the facts asserted (holding tables,
  columns with role and how each was decided, rows with label, cells and joined lines, section titles and totals, anchors by
  kind with their amount and column, other tables by kind, unplaced lines, guesses, notes, account parts) are the spec's.
- **Synthetic PDFs only:** `tests/test_pdf.py` `make_pdf` with dict pages of positioned items `(x, y, text)`, 10 pt
  Helvetica, page 612 × 792. Every page ends with the words-only footer `This statement is for your records. Amounts are in
  US dollars.` at (40, 40), so no page is sent to the vision model and the footer holds no amount.
- **Right-aligned amounts.** "r R" means the token's right edge is at x R: its left x is R minus its Helvetica width at
  10 pt (digits 5.56 pt; `,` `.` 2.78 pt; `-` 3.33 pt; `%` 8.89 pt; letters by the Helvetica AFM widths, computed in the
  fixture builder; `tests/bill_engine_fixtures.py` `amounts_at`, `heading`, `left` are reused). Labels and the Symbol column
  start at the stated left x. Header lines are at x 40 from y 780 down, 12 pt apart; table rows and summary lines are 16 pt
  apart; a line "under" a row is 12 pt below it.
- **P-checks.** Before a scenario's first checkpoint the test asserts the reading has the intended shape: every page is
  `embedded_text` (except the scanned reading of SC-176 b); each amount column's saved word boxes agree on their right edge
  within 0.5 pt; for IN-FLAT the opposite: its three dollar amounts' right edges differ pairwise by more than the engine's
  column tolerance. A failed P-check is a fixture or reader problem, never a reason to change an expected value.
- **C-net.** The autouse fixture blocking non-loopback sockets stays on. Only `local_model` on loopback is reachable.
- **Shared checks**
  - **C-money:** every `investment_valuations.value_minor`, `price_minor` and `cost_basis_minor` written is integer or null
    (`typeof`); `quantity` is text or null; currency USD.
  - **C-docs:** the sha256 of each fixture's original and every file of its reading folder is unchanged by Extract, Extract
    again, the split actions and the corrections.
  - **C-account(key tail, value):** exactly one `investment_accounts` row whose `account_key` ends with the key tail
    (`|1111|USD` …; the head is `normalize_name` of the institution, as `Investments.account_key`); its
    `investment_valuations` row with `holding_id IS NULL` and `as_of` `2026-10-31` has `value_minor` = value, `source`
    `statement`, `review_status` `proposed` (a statement always waits for you).
  - **C-holdings(expected):** the account's statement holding values for `2026-10-31` (`investment_valuations` with
    `holding_id` NOT NULL joined to `holdings`) equal the expected set exactly, keyed by `holding_key` (keys of names are
    built with `investments.holding_key` from the expected name, never typed by hand), no extra row; per holding:
    `name`, `instrument_class`, `identifier`, `value_minor`, `quantity` (the printed text), `price_minor`, the stored
    printed price (FR-188; the plan names the column, written **price text** here; null where not listed), `cost_basis_minor`,
    and where listed `rate_bp`, `maturity_date`.
  - **C-issues(list):** `Investments.valuation(id)["issues"]` (the account value's `validation_json`) equals the list, each
    entry given exactly or, where marked "facts", by substrings; `[]` means none.
  - **C-checks(n):** the record's `cross_checks` equals n (the contract's reading of FR-189, G3: one per C1 row that holds,
    one per C2 comparison that holds — holdings total and ending value —, one for C3, one per C4 section, one per FR-193
    household-summary match; today's holdings-sum check is C2 and adds nothing besides).
  - **C-note(text):** the text (or, where the spec gives no exact wording, every listed fact as a substring) is among the
    record's notes (the plan names the field, G14) and is **not** among its issues.
  - **C-no-feature-issue:** no issue mentions a column, a guess, a table, an unplaced or unclassified line, a section total,
    "native source column", "several native table rows" or "printed columns".
  - **C-no-anchor-rows:** `documents.native_values.anchor_rows` and `anchor_summary` are wrapped with spies; neither is
    called with kind `investment_statement` during the run (FR-190, OD-1); no issue and no note contains
    `no unambiguous native source column` or `A row cites several native table rows` (FR-189).
  - **C-no-grid:** every copied number's evidence cites a word or an engine cell, and no model request after the
    `Classification` request carries a `reported_tables` entry that is a `table_grid` table with `source == "pdf_text"`.
  - **C-guesses(kind: n):** the record's guess list (FR-199 kinds `value_column`, `cost_column`, `holdings_table`,
    `unclassified_row`) holds exactly the listed guesses, none other. "none" means empty.
  - **C-model-calls:** `local_model["requests"]` grows only by the reasoning calls the stubs answer: `Classification` once
    per file, then per part the investment summary and the rows (holdings) schema (the plan may add an engine-row schema as
    the bill phase did; stubs move with it); the engine and the account split add none.
  - **C-segments(n):** `document_segments` holds n rows for the file's current hash with ordinals 0 … n−1; the statement
    values of the file are segments 0 … n−1; every line of the account pages (from the first account key on) is in exactly
    one segment's range (page 1 of IN-MULTI: G10). For n = 1, no `document_segments` row.
  - **C-ledger:** `tests/conftest.py` `assert_ledger_healthy(store)` passes at the end of every record test.
- **Doubles**

| Component | Real or double | Specification |
|---|---|---|
| PDF reader | Real | Every PDF fixture is read by the real reader. |
| Reasoning model | `local_model` by schema (`tests/model_server.py` `by_schema`) | `Classification`: `investment_statement` citing the institution line. Investment summary (`HEADERS["investment_statement"]`): institution, account name, account reference (last four), period end `2026-10-31`, ending value, currency `USD`, each with its printed value and line. Rows (`InvestmentLine` entries): one holding per printed holding with `description`, `identifier`, `instrument_class`, `rate`, `maturity_date`, numbers as the scenario's stub says, evidence citing the row's first line (as `tests/test_investments.py` `row` builds them). For split files each list holds one answer per part, in file order. |
| Vision model (SC-176 b) | `local_model` vision stub | Returns the transcription lines given in the scenario, as `tests/test_extraction.py` `transcribe` builds image readings. |
| Engine fault (SC-180, seeds of SC-179, SC-183, SC-185) | `monkeypatch` | The investment engine's entry point raises `RuntimeError("injected engine fault")`. |
| Previous version (SC-179, SC-183, SC-185) | Fixture | `monkeypatch.setattr(extraction, "EXTRACTION_VERSION", "typed-extraction-v59-receipt-engine")` while recording the seed, with the engine fault double so the seed is the model's reading (the new code cannot reproduce v59's `anchor_rows` reading), as the receipt corrections tests seed v58. |
| Clock | Real | No assertion depends on today's date. |
| Investment layout generator (SC-187) | Real, seeded | Expected values from the generator's inputs, never from the engine. |

- **Test files (new unless stated):** `tests/investment_engine_fixtures.py` (builders, stubs and the hand-written expected
  values below); `tests/test_investment_engine.py` (engine level, SC-170 – SC-178, SC-182); `tests/test_investment_engine_record.py`
  (SC-170 – SC-182, SC-185, SC-186); `tests/test_investment_corrections.py` (SC-183); `tests/investment_engine_generator.py`
  and `tests/test_investment_engine_generator.py` (SC-187, SC-189); `tests/test_investment_engine_browser.py` (page steps of
  SC-176, SC-181, opt-in); `tests/test_evals.py` (extended, SC-188). The plan may rename them; the traceability table moves
  with them.
- **Cleanup.** pytest removes `tmp_path`; browser tests close through `served()`; the diagnose script's temporary folder is
  asserted gone (SC-189).

## Fixtures
Money is written as printed; expected values are minor units. All statements are for `2026-10-31`.

### IN-BROK: the brokerage statement (one page, headed)
Header (x 40): 780 `SYNTH BROKERAGE`; 768 `Account Number XXXX-1111`; 756 `Statement Period 10/01/2026 - 10/31/2026`.

Summary block, heading at y 728: `Account Summary` x 40, `This Period` r 440, `Year to Date` r 540.

| y | Label (x 40) | r 440 | r 540 | Kind (expected) |
|---|---|---|---|---|
| 712 | `Beginning Value` | 17,400.00 | 15,000.00 | anchor beginning value |
| 696 | `Deposits` | 500.00 | 2,500.00 | anchor flow (in) |
| 680 | `Withdrawals` | -200.00 | -700.00 | anchor flow (out) |
| 664 | `Dividends & Interest` | 45.10 | 310.55 | anchor flow (in) |
| 648 | `Fees` | -10.00 | -40.00 | anchor flow (out) |
| 632 | `Change in Value` | 264.90 | 929.45 | anchor change in value |
| 616 | `Ending Value` | 18,000.00 | 18,000.00 | anchor ending value |

Holdings, heading at y 584: `Description` x 40, `Symbol` x 190, `Quantity` r 270, `Price` r 330, `Market Value` r 400,
`Cost Basis` r 460, `Gain/Loss` r 515, `% of Account` r 585.

| y | Description (x 40) | Symbol (x 190) | r 270 | r 330 | r 400 | r 460 | r 515 | r 585 | Kind |
|---|---|---|---|---|---|---|---|---|---|
| 568 | `SYNTH TOTAL MARKET ETF` | `SYMX` | 40 | 250.00 | 10,000.00 | 8,000.00 | 2,000.00 | 55.6% | holding row |
| 552 | `SYNTH BOND INDEX FUND` | `SYBX` | 152.347 | 23.4567 | 3,573.56 | 3,600.00 | -26.44 | 19.9% | holding row |
| 536 | `SYNTH GROWTH CO` | `SYGC` | 25 | 120.10 | 3,002.50 | 2,500.00 | 502.50 | 16.7% | holding row |
| 520 | `Cash & Sweep` | | | | 1,423.94 | | | 7.9% | holding row (cash) |
| 496 | `Total Account Value` | | | | 18,000.00 | | | | anchor ending value |

Worked by hand (FR-182 a range: `q × (p − ½·up) − 0.005 ≤ v ≤ q × (p + ½·up) + 0.005`):
40 × 249.995 − 0.005 = 9,999.795 ≤ 10,000.00 ≤ 40 × 250.005 + 0.005 = 10,000.205; 152.347 × 23.45665 − 0.005 = 3,573.5453 ≤
3,573.56 ≤ 152.347 × 23.45675 + 0.005 = 3,573.5705 (centre 3,573.5578749); 25 × 120.095 − 0.005 = 3,002.370 ≤ 3,002.50 ≤
3,002.630. Gain = value − cost: 10,000.00 − 8,000.00 = 2,000.00; 3,573.56 − 3,600.00 = −26.44; 3,002.50 − 2,500.00 = 502.50.
10,000.00 + 3,573.56 + 3,002.50 + 1,423.94 = 18,000.00. This period 17,400.00 + 500.00 − 200.00 + 45.10 − 10.00 + 264.90 =
18,000.00; year to date 15,000.00 + 2,500.00 − 700.00 + 310.55 − 40.00 + 929.45 = 18,000.00. `23.4567` is 2,345.67 cents →
half up 2346. Every label-and-amount line is a row (4), an anchor (8) or the heading; no other table; nothing unplaced.

**STUB-BROK** (classes right): summary institution `SYNTH BROKERAGE`, account name `Brokerage`, reference `1111`, ending
`18,000.00` citing y 616, currency `USD`; holdings `SYNTH TOTAL MARKET ETF` (`SYMX`, `etf`), `SYNTH BOND INDEX FUND` (`SYBX`,
`mutual_fund`), `SYNTH GROWTH CO` (`SYGC`, `stock`), `Cash & Sweep` (no identifier, `cash`), numbers as printed; no activity.
**STUB-BROK-WRONG:** STUB-BROK with every number wrong: SYMX quantity `41`, price `251.00`, amount `10,100.00`, cost
`8,100.00`; SYBX `150.000`, `23.00`, `3,500.00`, `3,700.00`; SYGC `26`, `121.00`, `3,100.00`, `2,600.00`; cash `1,400.00`;
ending value `18,500.00`.

**EXP-BROK:** C-account(`|1111|USD`, 1800000); C-holdings:

| holding_key | name | class | identifier | value | quantity | price | price text | cost |
|---|---|---|---|---|---|---|---|---|
| `id:SYMX` | SYNTH TOTAL MARKET ETF | etf | SYMX | 1000000 | `40` | 25000 | null | 800000 |
| `id:SYBX` | SYNTH BOND INDEX FUND | mutual_fund | SYBX | 357356 | `152.347` | 2346 | `23.4567` | 360000 |
| `id:SYGC` | SYNTH GROWTH CO | stock | SYGC | 300250 | `25` | 12010 | null | 250000 |
| key of `Cash & Sweep` | Cash & Sweep | cash | null | 142394 | null | null | null | null |

C-issues([]); C-checks(5) (C1 3 + C2 1 + C3 1); no unplaced note; C-guesses none; no `investment_events` row.

### Variants of IN-BROK
- **IN-BROK-ODD (SC-171 b):** headings `Holding` x 40, `Ticker` x 190, `Units` r 270, `Each` r 330, `Worth` r 400, `Paid`
  r 460, `Change` r 515, `Weight` r 585; summary headings `Now` r 440, `Since Jan` r 540 (so FR-184 falls back to the
  left-most column: r 440).
- **IN-BROK-NOHEAD (SC-171 c):** no holdings heading line; the Price values at r 270 and the Quantity values at r 330
  (Market Value r 400 onwards unchanged). 152.347 × 23.4567 holds whichever is the price (G1).
- **IN-BROK-2P (SC-171 d):** page 1 as IN-BROK down to the SYBX row; page 2 header `SYNTH BROKERAGE` (780), then (i) the
  holdings heading repeated at y 740 with SYGC at 724, Cash & Sweep at 708, `Total Account Value` at 684; (ii) the same with
  no heading. Same columns (r positions) on both pages.
- **IN-BROK-UNIT (SC-170 c):** IN-BROK with a `Unit Cost` column at r 430 between Market Value and Cost Basis (Market Value
  moves to r 380, Price r 320, Quantity r 265; values SYMX `200.00`, SYBX `23.63`, SYGC `100.00`, cash none). Worked by
  hand: 40 × 200.00 = 8,000.00; 152.347 × 23.625 = 3,599.198 ≤ 3,600.00 ≤ 152.347 × 23.635 = 3,600.726; 25 × 100.00 =
  2,500.00: (Quantity, Unit Cost, Cost Basis) also satisfies FR-182 (a) (G18); Market Value is the value by (b) (sum
  18,000.00), and "a column where quantity × it = the cost basis is a unit cost and other".
- **IN-BROK-NOGAIN (SC-170 d):** IN-BROK with no Gain/Loss column and no heading line: the r 460 column (8,000.00, 3,600.00,
  2,500.00) is other (no gain column and no heading, FR-182 c).
- **IN-BROK-SIGNS (SC-173 b):** summary `Withdrawals 200.00` (unsigned) and `Fees (10.00)` in the this-period column.
- **IN-BROK-YTDFIRST (SC-173 c):** summary headings `Year to Date` r 440 and `This Period` r 540, the two columns' values
  swapped accordingly.
- **IN-BROK-ONECOL (SC-173 d):** summary with no heading line and two columns as IN-BROK (left-most is this period).
- **IN-BROK-CASH (SC-177 a):** no Cash & Sweep row; y 520 `Total Securities` 16,576.06 r 400; y 496 `Cash & Cash
  Equivalents` 1,423.94 r 400; y 472 `Total Account Value` 18,000.00 r 400; SYMX/SYBX/SYGC % column unchanged. Worked by
  hand: 10,000.00 + 3,573.56 + 3,002.50 = 16,576.06 = Total Securities; 16,576.06 ≠ 18,000.00; 16,576.06 + 1,423.94 =
  18,000.00. Stub: STUB-BROK without the cash holding.
- **IN-BROK-CASH-TWICE (SC-177 c):** IN-BROK (cash row 1,423.94) plus `Cash & Cash Equivalents` 1,423.94 r 400 at y 472
  below `Total Account Value`. Holdings without the anchor already make 18,000.00: the anchor is information.
- **IN-BROK-CASH-SHORT (SC-177 d):** IN-BROK-CASH with `Cash & Cash Equivalents 1,400.00`. 16,576.06 + 1,400.00 =
  17,976.06 ≠ 18,000.00 and 16,576.06 ≠ 18,000.00: the anchor is information, no cash holding.
- **IN-BROK-WRAP (SC-172):**

| y | Text (x 40) | Symbol | r 270 | r 330 | r 400 | r 460 | r 515 | r 585 | Kind |
|---|---|---|---|---|---|---|---|---|---|
| 568 | `Equities` | | | | | | | | section title |
| 552 | `SYNTH TOTAL MARKET ETF` | `SYMX` | 40 | 250.00 | 10,000.00 | 8,000.00 | 2,000.00 | 55.6% | holding row |
| 536 | `SYNTH GROWTH CO` | `SYGC` | 25 | 120.10 | 3,002.50 | 2,500.00 | 502.50 | 16.7% | holding row |
| 520 | `Total Equities` | | | | 13,002.50 | | | | section total |
| 496 | `Mutual Funds` | | | | | | | | section title |
| 480 | `SYNTH BOND INDEX FUND` | `SYBX` | 152.347 | 23.4567 | 3,573.56 | 3,600.00 | -26.44 | 19.9% | holding row |
| 468 | `ADMIRAL SHARES` | | | | | | | | joined to the row above |
| 452 | `Total Mutual Funds` | | | | 3,573.56 | | | | section total |
| 428 | `Cash & Equivalents` | | | | | | | | section title |
| 412 | `Cash & Sweep` | | | | 1,423.94 | | | 7.9% | holding row (cash) |
| 388 | `Total Account Value` | | | | 18,000.00 | | | | anchor ending value |

  Summary block and header as IN-BROK. Worked by hand: 10,000.00 + 3,002.50 = 13,002.50; 3,573.56 = 3,573.56. C4 holds
  twice. **WRAP-BADSEC (SC-172 b):** `Total Mutual Funds 3,537.56` (≠ 3,573.56).
- **IN-BROK-BAD (SC-178 a):** `Ending Value 18,100.00 18,100.00` (y 616, both columns) and `Total Account Value 18,100.00`.
  Worked by hand: holdings 18,000.00 ≠ 18,100.00; this period 18,000.00 ≠ 18,100.00.
- **IN-BROK-C1 (SC-178 b):** SYGC's row printed `25 120.10 3,012.50 2,500.00 512.50 16.7%` and Cash & Sweep `1,413.94`.
  Worked by hand: 3,002.370 ≤ v ≤ 3,002.630 does not hold 3,012.50, so (a) decides nothing (not every row) and the value
  column is decided by (b): 10,000.00 + 3,573.56 + 3,012.50 + 1,413.94 = 18,000.00; cost and gain by (c) (3,012.50 −
  2,500.00 = 512.50 on every row); quantity and price by their headings (FR-182 d, G19).
- **IN-BROK-TWOEND (SC-178 c):** IN-BROK with `Total Account Value 18,100.00` only (summary `Ending Value` stays 18,000.00).
- **IN-BROK-STRAY (SC-170 e):** IN-BROK plus `Pending settlement` x 40 with `250.00` at r 605 (outside every column) at
  y 456 (below `Total Account Value`).

### IN-401K: the plan statement (no symbols, a balance-by-source table)
Header: 780 `SYNTH RETIREMENT PLAN`; 768 `Account XXXX-3333`; 756 `Statement Period 10/01/2026 - 10/31/2026`. Heading at
y 728: `Investment` x 40, `Units` r 330, `Unit Price` r 400, `Balance` r 490.

| y | Label (x 40) | r 330 | r 400 | r 490 | Kind |
|---|---|---|---|---|---|
| 712 | `SYNTH 2050 TARGET FUND` | 1,234.567 | 10.12 | 12,494.19 | holding row |
| 696 | `SYNTH STABLE VALUE FUND` | 2,000.000 | 1.00 | 2,000.00 | holding row |
| 680 | `Total` | | | 14,494.19 | anchor holdings total |
| 652 | `Balance by Source` | | | | other table title |
| 636 | `Employee Deferral` | | | 9,000.00 | other table row |
| 620 | `Employer Match` | | | 5,494.19 | other table row |
| 604 | `Total` | | | 14,494.19 | other table total |
| 580 | `Vested Balance` | | | 13,994.19 | anchor information |
| 564 | `Ending Balance` | | | 14,494.19 | anchor ending value |

Worked by hand: 1,234.567 × 10.12 = 12,493.81804 ≠ 12,494.19, but 1,234.567 × 10.115 − 0.005 = 12,487.640 ≤ 12,494.19 ≤
1,234.567 × 10.125 + 0.005 = 12,499.996; 2,000.000 × 0.995 − 0.005 = 1,989.995 ≤ 2,000.00 ≤ 2,010.005; 12,494.19 + 2,000.00
= 14,494.19; 9,000.00 + 5,494.19 = 14,494.19 (both tables satisfy FR-182 b; only the funds table has a quantity × price
column). The Balance by Source amounts sit in the same r 490 column on purpose (R1).
**STUB-401K:** institution `SYNTH RETIREMENT PLAN`, account name `Retirement Plan`, reference `3333`, ending `14,494.19`
citing y 564; holdings `SYNTH 2050 TARGET FUND` (`target_date`) and `SYNTH STABLE VALUE FUND` (`other`) with numbers
wrong (`1,000.000`, `10.00`, `12,000.00`; `2,100.000`, `1.10`, `2,310.00`), no identifier.
**EXP-401K:** C-account(`|3333|USD`, 1449419); C-holdings `SYNTH 2050 TARGET FUND` target_date 1249419 quantity
`1,234.567` price 1012 no text, cost null; `SYNTH STABLE VALUE FUND` other 200000 `2,000.000` 100 no text; C-issues([]);
C-checks(4) (C1 2 + C2 2); C-guesses none; no holding from Balance by Source; 1399419 appears nowhere as a value.
- **401K-SOURCE-FIRST (SC-174 b):** the Balance by Source block (title and three lines) printed at y 728 – 680 and the
  funds table (heading and three lines) below it at y 652 – 588.
- **401K-NOUNITS (SC-174 c, d):** the funds table headed `Investment` x 40, `Balance` r 490 only (no Units, no Unit
  Price); rows `SYNTH 2050 TARGET FUND 12,494.19`, `SYNTH STABLE VALUE FUND 2,000.00`, `Total 14,494.19`. Both tables
  satisfy (b) and neither has a quantity × price column.
- **401K-4DP (SC-176 c):** IN-401K with the stable value price printed `1.0000`. 2,000.000 × 0.99995 − 0.005 = 1,999.895 ≤
  2,000.00 ≤ 2,000.105; `1.0000` is 100 whole cents.
- **IN-TWIN (SC-171 e):** header as IN-401K with `Account XXXX-5555`; no heading; rows `SYNTH FUND A` 5,100.00 r 400 /
  5,000.00 r 520; `SYNTH FUND B` 1,900.00 r 400 / 2,000.00 r 520; `Ending Balance` 7,000.00 r 520. 5,100.00 + 1,900.00 =
  7,000.00 = 5,000.00 + 2,000.00: both columns satisfy (b), no heading decides; r 520 is the right-most.

### IN-BOND: Treasuries and CDs priced per 100
Header: 780 `SYNTH FIXED INCOME`; 768 `Account Number XXXX-4444`; 756 `Statement Period 10/01/2026 - 10/31/2026`. Heading at
y 728: `Description` x 40, `Quantity` r 380, `Price` r 440, `Market Value` r 520.

| y | Label (x 40) | r 380 | r 440 | r 520 | Kind |
|---|---|---|---|---|---|
| 712 | `US TREASURY NOTE 4.25% 08/15/2030 912828XY1` | 10,000 | 99.875 | 9,987.50 | holding row |
| 696 | `SYNTH BANK CD 4.50% 03/31/2027` | 5,000 | 100.00 | 5,000.00 | holding row |
| 680 | `Money Market Sweep` | | | 512.50 | holding row |
| 656 | `Total Holdings` | | | 15,500.00 | anchor holdings total |
| 640 | `Accrued Interest` | | | 125.00 | anchor accrued interest |
| 624 | `Total Account Value` | | | 15,625.00 | anchor ending value |

Worked by hand (per 100): 10,000 × 99.8745 / 100 − 0.005 = 9,987.445 ≤ 9,987.50 ≤ 10,000 × 99.8755 / 100 + 0.005 = 9,987.555;
5,000 × 99.995 / 100 − 0.005 = 4,999.745 ≤ 5,000.00 ≤ 5,000.255; not per share (10,000 × 99.875 = 998,750.00); 9,987.50 +
5,000.00 + 512.50 = 15,500.00; 15,500.00 + 125.00 = 15,625.00. `99.875` is 9,987.5 cents → half up 9988 (half even would
also give 9988; the SYBX price discriminates instead).
**STUB-BOND:** institution `SYNTH FIXED INCOME`, reference `4444`, ending `15,625.00`; holdings `US Treasury Note`
(`912828XY1`, `treasury_note`, rate `4.25%`, maturity `2030-08-15`), `Synth Bank CD` (`cd`, rate `4.50%`, maturity
`2027-03-31`), `Money Market Sweep` (`money_market`); numbers wrong (Treasury `9,987.00` price `99.87`, CD `5,001.00`, sweep
`500.00`).
**EXP-BOND:** C-account(`|4444|USD`, 1562500); C-holdings `id:912828XY1` treasury_note 998750 quantity `10,000` price 9988
text `99.875` rate_bp 425 maturity `2030-08-15`; Synth Bank CD cd 500000 `5,000` 10000 no text rate_bp 450 maturity
`2027-03-31`; Money Market Sweep money_market 51250 no quantity or price; no holding for accrued interest; C-issues([]);
C-checks(4) (C1 2 + C2 2); `4.25%`, `4.50%`, `08/15/2030`, `03/31/2027` and `912828XY1` are label text (no cell, no amount).
- **BOND-MIXED (SC-176 d, G4):** IN-BROK (same header and columns) with a Treasury row added to the holdings table at
  y 520: `US TREASURY NOTE` x 40, Symbol blank, 10,000 r 270, 99.875 r 330, 9,987.50 r 400, 9,900.00 r 460, 87.50 r 515,
  `35.7%` r 585, and under it at y 508 `4.25% 08/15/2030 CUSIP 912828XY1` x 40 (a joined line); `Cash & Sweep` moves to
  y 492 and `Total Account Value 27,987.50` to y 468. The % column reads 35.7%, 12.8%, 10.7%, 35.7%, 5.1% (other). Summary
  block: `Deposits 10,000.00 12,000.00`, `Change in Value 752.40 1,416.95`, `Ending Value 27,987.50 27,987.50`, the other
  lines as IN-BROK. Worked by hand: 10,000.00 + 3,573.56 + 3,002.50 + 9,987.50 + 1,423.94 = 27,987.50; this period
  17,400.00 + 10,000.00 − 200.00 + 45.10 − 10.00 + 752.40 = 27,987.50; year to date 15,000.00 + 12,000.00 − 700.00 + 310.55
  − 40.00 + 1,416.95 = 27,987.50; 9,987.50 − 9,900.00 = 87.50; the Treasury holds only per 100 (9,987.445 ≤ 9,987.50 ≤
  9,987.555), the other three only per share. Stub: STUB-BROK plus `US Treasury Note` (`912828XY1`, `treasury_note`, rate
  `4.25%`, maturity `2030-08-15`) citing y 520, its numbers wrong as in STUB-BOND.

### IN-MULTI: two accounts in one file
- **Page 1:** 780 `SYNTH BROKERAGE`; 768 `Statement Period 10/01/2026 - 10/31/2026`; 740 `Household Summary`; 724 `Account
  XXXX-1111 Individual` 18,000.00 r 520; 708 `Account XXXX-2222 Roth IRA` 5,250.00 r 520; 692 `Total` 23,250.00 r 520.
- **Page 2:** 780 `SYNTH BROKERAGE`; 768 `Account Number XXXX-1111 Individual`; 756 `Statement Period 10/01/2026 -
  10/31/2026`; IN-BROK's holdings heading at y 728 and its four rows at 712, 696, 680, 664 (same columns); `Total Account
  Value` 18,000.00 r 400 at 640. No summary block.
- **Page 3:** 780 `SYNTH BROKERAGE`; 768 `Account Number XXXX-2222 Roth IRA`; 756 `Statement Period 10/01/2026 -
  10/31/2026`; IN-BROK's holdings heading at y 728; 712 `SYNTH S&P 500 INDEX` `SYSP` 10 r 270, 525.00 r 330, 5,250.00 r 400,
  `100.0%` r 585; 688 `Total Account Value` 5,250.00 r 400.
- Worked by hand: 10 × 524.995 − 0.005 = 5,249.945 ≤ 5,250.00 ≤ 5,250.055; 18,000.00 + 5,250.00 = 23,250.00. Page 1's
  `Account XXXX-…` lines name no account key word (account number, no., #); its two values match a part each.
- **STUB-MULTI:** one `Classification`; part 0 = STUB-BROK with account name `Individual` citing page 2; part 1:
  institution `SYNTH BROKERAGE`, account name `Roth IRA`, reference `2222`, ending `5,250.00`, holding `SYNTH S&P 500 INDEX`
  (`SYSP`, `etf`) with numbers wrong (`11`, `520.00`, `5,720.00`).
- **EXP-MULTI:** C-segments(2); part 0 EXP-BROK (C-account `|1111|USD` 1800000, the four holdings) with C-checks(5) (C1 3 +
  C2 1 + household 1); part 1 C-account(`|2222|USD`, 525000), C-holdings `id:SYSP` SYNTH S&P 500 INDEX etf 525000 `10` 52500
  no text, cost null, C-checks(3) (C1 1 + C2 1 + household 1); the `|2222|USD` account's kind is what `printed_kind` gives
  for `Roth IRA` (`roth_ira`, today's rule); each part carries the split note (facts: it was split, two accounts); C-issues([])
  on both; no holding from page 1.
- **IN-MULTI-UNSURE:** IN-MULTI with page 3 also printing `Linked Account Number XXXX-1111` x 40 at y 600 (words only).
  Stub: one summary (reference `1111`) and the five holdings.

### IN-FLAT: holdings printed as prose (no columns)
780 `SYNTH BROKERAGE`; 768 `Account Number XXXX-1111`; 756 `Statement Period 10/01/2026 - 10/31/2026`; each line below one
run at x 40: 728 `You held 40 shares of SYNTH TOTAL MARKET ETF worth $10,000.00 at the end of the period.`; 712 `You also
held 100 shares of SYNTH GROWTH CO worth $2,500.00.`; 696 `Your account was worth $12,500.00 on October 31.`
Worked by hand: 10,000.00 + 2,500.00 = 12,500.00. **STUB-FLAT:** ending `12,500.00` citing y 696; holdings `SYNTH TOTAL
MARKET ETF` (`etf`, quantity `40`, amount `10,000.00`, citing 728) and `SYNTH GROWTH CO` (`stock`, `100`, `2,500.00`, citing
712), no identifiers, no prices.
**EXP-FLAT** (today's rules, `extraction.py` `investment_rows`: numbers printed in their cited lines are kept):
C-account(`|1111|USD`, 1250000); C-holdings `SYNTH TOTAL MARKET ETF` etf 1000000 `40` price null; `SYNTH GROWTH CO` stock
250000 `100` price null; C-issues([]); C-checks(1) (today's sum check, 1,250,000 = 1,250,000).

### SCAN-BROK: IN-BROK as a scanned page (SC-176 b)
A one-page image-only PDF (`make_pdf` page `None`); the vision stub transcribes: `SYNTH BROKERAGE`, `Account Number
XXXX-1111`, `Statement Period 10/01/2026 - 10/31/2026`, `SYNTH TOTAL MARKET ETF SYMX 40 250.00 10,000.00 8,000.00 2,000.00`,
`SYNTH BOND INDEX FUND SYBX 152.347 23.4567 3,573.56 3,600.00 -26.44`, `SYNTH GROWTH CO SYGC 25 120.10 3,002.50 2,500.00
502.50`, `Cash & Sweep 1,423.94`, `Total Account Value 18,000.00`; stub STUB-BROK (right) citing those lines.

### IN-BROK-SOLD: a reissued statement of the same date without SYGC (SC-183)
IN-BROK with the SYGC row removed, `Cash & Sweep` 4,426.44 (`24.6%`), the rows below moving up 16 pt. Worked by hand:
3,002.50 + 1,423.94 = 4,426.44; 10,000.00 + 3,573.56 + 4,426.44 = 18,000.00; the summary block is unchanged and holds.
A different file (different hash) for the same account and date. Stub: STUB-BROK without SYGC, cash `4,426.44`.

### GEN: the investment layout generator (SC-187)
Seeded (`SEED` fixed in `tests/investment_engine_generator.py`), at least 100 files, covering every variation FR-198 lists;
each case carries its expected holdings (description, quantity text, price minor and printed text, value, cost basis,
instrument class), ending value, cash printed apart, accrued interest, the account split (pages per account) and expected
guesses from its inputs; the model's classification is stubbed from the inputs.

## SC-170 — every holding number from its printed cell (IN-BROK)
Requirement IDs: FR-178, FR-181, FR-182, FR-184, FR-185, FR-186, FR-189
Initial state: empty library; IN-BROK in the Inbox; STUB-BROK-WRONG.
Actions/checkpoints:
1. Capture and read -> P-checks pass.
2. Engine level -> one holding table on page 1; columns: r 270 quantity, r 330 price, r 400 value (decided by FR-182 a on
   three rows), r 460 cost basis and r 515 gain (decided by c: value − cost = gain on three rows; −26.44 is in r 515), r 585
   other (percentages are never money), the Symbol column text; four rows with values 10,000.00, 3,573.56, 3,002.50,
   1,423.94; `SYMX`, `SYBX`, `SYGC` label text; anchors: beginning 17,400.00, flows 500.00, −200.00, 45.10, −10.00, change
   264.90 and ending 18,000.00 (y 616), each from the this-period column r 440, the r 540 values other; ending 18,000.00
   again at y 496 (`Total Account Value`, same value, so no repeated-value note); no other table; no unplaced line; no guess. Rows + anchors = every label-and-amount line
   (FR-185).
3. Extract -> EXP-BROK although every number the stub gave is wrong; C-no-grid; C-no-anchor-rows; C-no-feature-issue;
   C-money; C-docs; C-model-calls (3 requests); waits in Review (`Investments.pending()` lists the value).
4. The holdings request carries the engine's holding table as cells (each row's cells with their role) and no `table_grid`
   table.
5. No holding for any anchor line (`Total Account Value`, `Ending Value`, `Beginning Value`, flows).
Variants:
- (b) STUB-BROK (right) -> EXP-BROK.
- (c) IN-BROK-UNIT with STUB-BROK -> engine level: r 380 value, r 430 other (unit cost), r 460 cost basis; EXP-BROK; no
  holding's value or price equals a Unit Cost value.
- (d) IN-BROK-NOGAIN with STUB-BROK -> EXP-BROK with every `cost_basis_minor` null; C-guesses none (FR-182 c: a cost
  column needs a gain column or a heading).
- (e) IN-BROK-STRAY with STUB-BROK -> EXP-BROK; C-note contains `Page 1` and `Pending settlement`; C-no-feature-issue;
  C-issues([]) (G13).
- (f) Shuffled content stream (every item drawn in random order) -> EXP-BROK.
Expected final state:
- Database: one `investment_accounts` row; one account value row 1800000 (`proposed`, `validation_json` `[]`); four
  `holdings`; four holding value rows per C-holdings; zero `investment_events`; C-ledger.
- UI: the Investments page's account shows the four holdings with quantity, price, value and cost basis (today's display),
  SYBX's price as `23.4567` (FR-188).
Evidence: `pytest tests/test_investment_engine.py tests/test_investment_engine_record.py -k sc170`.

## SC-171 — columns by alignment, headings never required
Requirement IDs: FR-179, FR-182, FR-199 (guess `value_column`)
Initial state: (a) IN-BROK, (b) IN-BROK-ODD, (c) IN-BROK-NOHEAD, (d) IN-BROK-2P (i) and (ii); STUB-BROK-WRONG each.
Actions/checkpoints:
1. Engine level on each -> one holding table (for d, one table over both pages, page 2's rows in page 1's columns) with the
   same roles: quantity (the Quantity values wherever printed), price, value, cost basis, gain, other; (a) and (b) name
   their heading words; no guess.
2. Extract each -> EXP-BROK (same holdings and numbers each time; for c, SYBX quantity `152.347` and price 2346 with text
   `23.4567`, G1); C-no-grid; C-issues([]).
3. (e) IN-TWIN, stub classes right (`SYNTH FUND A`, `SYNTH FUND B`, class `mutual_fund`, numbers wrong) -> engine level:
   r 520 value, r 400 other, one `value_column` guess; Extract -> C-account(`|5555|USD`, 700000); holdings 500000 and
   200000; C-note contains `Page 1` and the right-most choice; C-guesses(`value_column`: 1); C-no-feature-issue.
Evidence: `-k sc171`.

## SC-172 — lines under a holding, sections and their totals (IN-BROK-WRAP)
Requirement IDs: FR-180, FR-186, FR-189 (C4)
Initial state: IN-BROK-WRAP; STUB-BROK plus a fifth holding `ADMIRAL SHARES` (`mutual_fund`, amount `3,573.56`) citing
y 468.
Actions/checkpoints:
1. Engine level -> section titles `Equities`, `Mutual Funds`, `Cash & Equivalents`; section totals 13,002.50 and 3,573.56;
   four rows; `ADMIRAL SHARES` joined to the SYBX row (no row, no amount); `Cash & Equivalents` is no cash anchor (no
   amount).
2. Extract -> EXP-BROK holdings (four) with SYBX's evidence listing y 480 and y 468; no holding for `ADMIRAL SHARES`,
   `Total Equities` or `Total Mutual Funds`; C-note naming `ADMIRAL SHARES` (two model holdings on one row, FR-186; G15);
   C-checks(7) (C1 3 + C2 1 + C3 1 + C4 2); C-issues([]).
3. (b) WRAP-BADSEC -> the same holdings; C-note contains `Total Mutual Funds`, `3,537.56` and `3,573.56`; C-issues([])
   (a section total is a note, FR-189 C4); C-checks(6).
Evidence: `-k sc172`.

## SC-173 — the account summary block
Requirement IDs: FR-184, FR-189 (C3)
Initial state: (a) IN-BROK; (b) IN-BROK-SIGNS; (c) IN-BROK-YTDFIRST; (d) IN-BROK-ONECOL; STUB-BROK each.
Actions/checkpoints:
1. (a) Engine level -> the this-period column r 440 (headed `This Period`); r 540 other; C3 judged 17,400.00 + 500.00 −
   200.00 + 45.10 − 10.00 + 264.90 = 18,000.00 and holds; no value comes from r 540 (15,000.00 appears nowhere).
2. (b) -> withdrawals −200.00 (unsigned, money out) and fees −10.00 (parentheses); C3 holds; C-issues([]).
3. (c) -> the this-period column is r 540 (by its heading); C3 judged on 17,400.00 and holds.
4. (d) -> the left-most column r 440; C3 holds.
Evidence: `-k sc173`.

## SC-174 — plan statements and a table that adds up but isn't the holdings (IN-401K, R1)
Requirement IDs: FR-181, FR-182, FR-183, FR-199 (guess `holdings_table`)
Initial state: IN-401K; STUB-401K.
Actions/checkpoints:
1. Engine level -> holding table: r 330 quantity, r 400 price, r 490 value by FR-182 (a) (12,494.19 within the range,
   2,000.00 within its range); `Total 14,494.19` (y 680) holdings total anchor; Balance by Source an other table (kind
   balance by source) with three lines; `Vested Balance` information; `Ending Balance` ending value; no guess.
2. Extract -> EXP-401K; C1 holds by range (no issue about 12,493.82); C-no-grid.
3. (b) 401K-SOURCE-FIRST -> EXP-401K (the funds table still the holdings: it has the quantity × price column).
4. (c) 401K-NOUNITS, stub listing both funds with values citing their rows -> the funds table is the holdings (the model's
   rows cite it); holdings 1249419 and 200000, quantity and price null; C-guesses none.
5. (d) 401K-NOUNITS, stub listing no holdings -> the first table in reading order is the holdings, C-guesses(
   `holdings_table`: 1, `unclassified_row`: 2); both funds recorded with their printed labels, class `other`; C-note
   contains `Page 1` and the table choice; C-issues([]).
Evidence: `-k sc174`.

## SC-175 — matching model holdings to engine rows
Requirement IDs: FR-186, FR-199 (guess `unclassified_row`)
Initial state: IN-BROK; STUB-BROK without SYNTH GROWTH CO and with an extra holding `Total Account Value` 18,000.00 citing
y 496.
Variants: (b) the stub lists SYMX twice citing y 568; (c) the stub adds `SYNTH EXTRA FUND` 250.00 citing the y 756
`Statement Period` line; (d) on IN-BROK-STRAY, the stub adds `Pending settlement` 250.00 citing y 456.
Actions/checkpoints:
1. Extract -> holdings SYMX, SYBX, cash as EXP-BROK; SYGC recorded with value 300250, quantity `25`, price 12010, cost
   250000, class `other`, its name the printed label (starts with `SYNTH GROWTH CO`; G9); C-note naming `SYNTH GROWTH CO`;
   C-note contains `Total Account Value` and `printed total`; C-guesses(`unclassified_row`: 1); C-checks(5); C-issues([]);
   C-no-feature-issue.
2. (b) -> one SYMX holding (1000000); a C-note naming the second citation.
3. (c) -> no value 25000 recorded for `SYNTH EXTRA FUND` (250.00 is not printed in its cited line); a C-note naming it;
   EXP-BROK values otherwise (whether a holding row without a value is created: G23).
4. (d) -> a holding `Pending settlement` 25000 (printed in its cited line, FR-186) with a C-note; C-issues(facts:
   `18,250.00`, `18,000.00`) (C2: 18,000.00 + 250.00 = 18,250.00 ≠ 18,000.00); no unplaced note for y 456.
Evidence: `-k sc175`.

## SC-176 — bonds per 100 and prices with more decimals than the currency
Requirement IDs: FR-178, FR-182, FR-188, FR-189
Actions/checkpoints:
1. (a) IN-BOND, STUB-BOND -> engine level: r 380 quantity, r 440 price, r 520 value decided per 100; `Total Holdings`
   holdings total, `Accrued Interest` accrued interest, `Total Account Value` ending value; the label tokens `4.25%`,
   `4.50%`, `08/15/2030`, `03/31/2027`, `912828XY1` are label text. Extract -> EXP-BOND; C1 holds per 100 on both rows; C2
   holds on 15,500.00 and with accrued interest on 15,625.00; no "more precision" issue.
2. (b) SCAN-BROK -> holdings as EXP-BROK (the model's numbers, each printed in its cited line); SYBX `price_minor` 2346,
   price text `23.4567`; no issue contains `Amount has more precision than USD allows`; C-checks(1) (today's sum check; C1 is
   not run on a scan); C-issues([]); C-no-anchor-rows.
3. (c) 401K-4DP -> stable value price 100, price text null (`1.0000` is whole cents); C1 holds; and a reading-level unit
   test: a holding price token `10.1200` -> 1012, no text; `23.4567` -> 2346 with text `23.4567`; `99.875` -> 9988 with text.
4. (d) BOND-MIXED -> per-row judgement (G4): C1 holds on SYMX, SYBX, SYGC per share and on the Treasury per 100; holdings
   EXP-BROK plus `id:912828XY1` treasury_note 998750 `10,000` 9988 `99.875` cost 990000 rate_bp 425 maturity
   `2030-08-15` (the rate, maturity and CUSIP printed in its joined line, which it cites); C-account(`|1111|USD`, 2798750);
   C-checks(6) (C1 4 + C2 1 + C3 1); C-issues([]).
5. `GET /api/investments/{account_id}` (IN-BROK) -> SYBX's price as the server sends it shows `23.4567`; browser (opt-in):
   the Investments page shows `23.4567` built from the server's value. The value trace is unchanged and not asserted here
   (FR-188, G8).
Evidence: `-k sc176`; `tests/test_investment_engine_browser.py -k sc176`.

## SC-177 — cash printed apart
Requirement IDs: FR-187
Actions/checkpoints:
1. (a) IN-BROK-CASH -> engine level: `Total Securities` holdings total 16,576.06; `Cash & Cash Equivalents` cash anchor
   1,423.94 outside the table. Extract -> C-holdings: EXP-BROK's three securities plus a `cash` holding described `Cash &
   Cash Equivalents`, value 142394, no quantity or price; C-account(`|1111|USD`, 1800000); C-issues([]) (C2 judged per
   SC-177: holdings 16,576.06 = Total Securities and 16,576.06 + 1,423.94 = 18,000.00, G2); C-checks(6).
2. (b) IN-BROK -> exactly one cash holding (`Cash & Sweep`, 142394).
3. (c) IN-BROK-CASH-TWICE -> exactly one cash holding (`Cash & Sweep`); the anchor is information; C-issues([]).
4. (d) IN-BROK-CASH-SHORT -> three holdings, no cash holding; C-issues(facts: `16,576.06`, `18,000.00`) (C2); no other
   issue.
Evidence: `-k sc177`.

## SC-178 — checks keep the statement in Review with issues
Requirement IDs: FR-189, FR-187
Actions/checkpoints:
1. (a) IN-BROK-BAD, STUB-BROK -> all four holdings as EXP-BROK; C-account(`|1111|USD`, 1810000) `proposed`; C-issues
   exactly two: one with facts `18,000.00` and `18,100.00` (C2, today's wording "Holdings add up to 18,000.00 USD, but the
   ending value is 18,100.00 USD; a holding may be missing or misread." where the plan keeps it), one starting `The account
   summary doesn't add up:` (C3); C-checks(3) (C1 only).
2. (b) IN-BROK-C1, STUB-BROK -> holdings as EXP-BROK except SYGC 301250 and cash 141394; quantity `25`, price 12010 kept;
   C-issues exactly one: facts `Holding 3`, `SYNTH GROWTH CO`, `quantity × price makes`, `3,012.50` (the range bounds'
   format: G16); C2 and C3 hold; C-checks(4) (C1 2 + C2 1 + C3 1).
3. (c) IN-BROK-TWOEND -> ending value 1800000 (first on page 1 in reading order: y 616); C-note contains `18,100.00`;
   C-issues([]).
Evidence: `-k sc178`.

## SC-179 — pages with no holding table (IN-FLAT)
Requirement IDs: FR-190
Initial state: IN-FLAT recorded with the previous-version double (version patched to v59, engine fault double) and
STUB-FLAT; P-check (flat shape).
Actions/checkpoints:
1. Seed -> EXP-FLAT.
2. Remove both doubles; Extract again (`reused: False`) with STUB-FLAT -> EXP-FLAT exactly (same holding ids); C-note(`Page 1:
   no holdings table was found in the printed columns, so its amounts are the reading's; check them.`); C-issues([]) (no new
   issue); C-no-anchor-rows.
3. A reading saved without layout (`layout_context` absent; the plan names how the test builds it) of IN-BROK with STUB-BROK
   -> read like a scan: the model's numbers with today's citation checks (EXP-BROK values) and FR-188's price text; no page
   note; C-no-grid.
4. Activity keeps the model's values: IN-BROK with an added activity block below the holdings (title `Activity` y 440; `10/15/2026
   Dividend SYBX` 45.10 r 400 at 424; `10/20/2026 Deposit` 500.00 r 400 at 408) and a stub listing those two as activity
   (`dividend` 45.10, `contribution` `personal` 500.00) -> engine level: an other table (activity) with two rows, no holding;
   Extract -> two `investment_events` (2026-10-15 dividend 4510, 2026-10-20 contribution 50000); EXP-BROK holdings; C-issues([]).
Evidence: `-k sc179`.

## SC-180 — engine failure
Requirement IDs: FR-191
Initial state: the engine fault double. (a) IN-BROK with STUB-BROK; (b) IN-MULTI with a stub answering one summary
(reference `1111`, ending `18,000.00`) and the five holdings.
Actions/checkpoints:
1. (a) Extract -> run succeeded; C-note(`The holdings couldn't be read from the printed columns, so the reading's amounts were
   used; check them.`); holdings and ending value are the model's (EXP-BROK values, each printed in its cited line; SYBX price
   2346 with text); C-checks(1); C-no-anchor-rows; `caplog` has one `log_failure` record naming `RuntimeError` and no record
   containing `SYNTH`, `SYMX` or `18,000.00`.
2. (b) -> C-segments(1); one statement with the failure note; no split note; one `log_failure` record for the file (values of
   the unsplit statement not asserted beyond: one account `|1111|USD`, G12).
Evidence: `-k sc180`.

## SC-181 — evidence lights the printed words
Requirement IDs: FR-192
Initial state: SC-172 done (IN-BROK-WRAP recorded).
Actions/checkpoints:
1. `GET /api/provenance/holding/{SYBX id}` (and, where the plan keeps the per-holding citation on the value row,
   `GET /api/provenance/investment_valuation/{SYBX value id}`) -> the document lines list y 480 and y 468, in order; the value
   cites the word `3,573.56` on y 480 (or its cell); quantity cites `152.347`, price `23.4567`, cost basis `3,600.00`.
2. `GET /api/provenance/investment_valuation/{account value id}?field=value` -> cites a `18,000.00` word on an ending-value
   anchor (y 616 r 440 or y 388), never the r 540 Year to Date word.
3. Browser (opt-in): Find on SYBX lights both lines and `3,573.56`; Find on the ending value lights the cited `18,000.00`.
Evidence: `-k sc181`; `tests/test_investment_engine_browser.py -k sc181`.

## SC-182 — several accounts in one file
Requirement IDs: FR-193
Actions/checkpoints (each a fresh library):
1. IN-MULTI, STUB-MULTI -> engine level: two account parts, pages 2 and 3 (page 1 belongs to no part's holdings; its two
   per-account lines are an other table); EXP-MULTI; `GET /api/documents/{id}/segments` -> 2 segments, not confirmed; each
   part read on its own lines (part 1 has no anchor or row of page 2, and the reverse); C-model-calls (one Classification, a
   summary and a rows request per part).
2. IN-MULTI-UNSURE -> C-segments(1); one statement with C-issues containing exactly one entry starting `This statement may
   hold more than one account (` and ending `its holdings were read as one account. Check them.`; five holdings recorded
   (SYMX, SYBX, SYGC, cash, SYSP); no second investment account; whether the ending value is 1800000 and whether a C2 issue
   is added is not asserted (G12).
3. Your split wins: IN-MULTI-UNSURE, then `PUT /api/documents/{id}/segments` with a start at page 3's first line -> two
   statements, accounts `|1111|USD` and `|2222|USD`, no "may hold more than one account" issue; Extract again keeps the
   user's split (bills FR-130).
4. Variants of uncertainty: (i) IN-MULTI with page 3's `Total Account Value` line removed (a part with no ending value);
   (ii) IN-MULTI with page 3's key printed `Account Number XXXX-1111` (two parts with the same key) -> each one statement with
   the issue.
5. Unit tests on the account key words: `Account Number XXXX-1111`, `Account No. XXXX-1111`, `Account # XXXX-1111` are the
   same key (last four `1111`); `Account XXXX-1111 Individual` on page 1 is not a key (G10).
Evidence: `pytest tests/test_investment_engine_record.py -k sc182`.

## SC-183 — holding corrections after a re-read
Requirement IDs: FR-194
### Journey A: the same holding under a new key (one test, ordered checkpoints)
Seed (previous-version double): IN-BROK recorded at v59 with the engine fault double and STUB-BROK whose SYGC has no
identifier: keys `id:SYMX`, `id:SYBX`, key of `SYNTH GROWTH CO` (`name:…`), key of `Cash & Sweep`. SYGC's holding id H.
1. User: `POST /api/investments/holdings/H/correction` `{"field": "value", "text": "3000.00", "as_of": "2026-10-31"}` -> its
   value row 300000; one `record_corrections` row (`record_type` `holding`, `record_id` H, field `value 2026-10-31`, value
   `3000.00`).
2. Remove the doubles; Extract again under the new version with STUB-BROK (SYGC identifier `SYGC`) -> SYGC is holding H
   (same id), `holding_key` `id:SYGC`, `identifier` `SYGC`; its 2026-10-31 value 300000 (the correction); the account has
   four holdings (no new row); C-issues([]) (the checks run on the copied values: C2 18,000.00 holds).
3. Kept: the correction row unchanged; `provenance_for(db, "holding", H)` shows the override (`count` 1).
4. Extract again on the unchanged reading -> the same ids, key and value (FR-197).
### Journey B: held when the holding isn't listed
Seed: a second library, Journey A's seed and step 1.
1. Drop IN-BROK-SOLD into the Inbox and Extract (STUB-BROK without SYGC) -> the 2026-10-31 account value is rewritten from
   the new file (1800000, `proposed`); holdings SYMX, SYBX and cash 442644; no 2026-10-31 value row for H; no holding's value
   is 300000; C-issues exactly one: `Your change to SYNTH GROWTH CO (value on 2026-10-31) wasn't applied: this reading
   doesn't list that holding. Check the holdings and make the change again.`
2. Kept: the correction row unchanged and still the latest of its field; holding H still exists (history).
3. Extract again on IN-BROK (the original file, forced) -> SYGC listed again: H's value 300000, the held issue gone, C-issues([]).
4. (b) The same through a fault-path re-read: from Journey A's seed and step 1, Extract again with the engine fault double
   and a stub omitting SYGC -> the held issue as step 1 plus today's sum issue (facts `14,997.50`, `18,000.00`:
   10,000.00 + 3,573.56 + 1,423.94 = 14,997.50); nothing written onto another holding (G6).
### Variants
- **Reverse key move (G5):** seed through the engine (key `id:SYGC`), correct its value to 3,000.00, then Extract again with
  the engine fault double and a stub giving SYGC no identifier -> holding H kept, key becomes the name key, value 300000.
- **Two candidates:** an account published directly (`Investments.publish_statement`) with holdings `id:SYGC` and `id:SYGX`,
  both named `SYNTH GROWTH CO`, each with a 2026-10-31 value corrected (3,000.00 and 1,000.00); a reading listing `SYNTH
  GROWTH CO` with no identifier -> a new holding (name key), neither re-keyed; both corrections held, two issues naming
  `SYNTH GROWTH CO` and 2026-10-31; the new holding's value is the printed one.
- **Decided statement:** Journey A with the account value verified through `POST /api/investments/valuations/{id}/review`
  before step 2 -> `kept_reviewed`; `holdings`, `investment_valuations` and `record_corrections` byte-identical.
- **Correction on a listed holding wins:** Journey A step 2's value is 300000, not the printed 300250 (today's rule stands).
Expected final state (Journey A after step 4): one account, four holdings, one `record_corrections` row, value `proposed`;
C-ledger.
Evidence: `pytest tests/test_investment_corrections.py`.

## SC-184 — nothing else changes
Requirement IDs: FR-195
Each passes unchanged: `tests/test_investments.py` (including
`test_investment_rows_keep_only_what_is_printed`, G17, and `test_a_statement_records_holdings_and_activity_that_follow_its_review`),
`tests/test_investment_confirmations.py`, `tests/test_statement_assets.py`, `tests/test_tax_lots.py`, `tests/test_traces.py`,
`tests/test_provenance.py` (including `test_holdings_can_be_corrected_and_stay_corrected`), `tests/test_document_split.py`
(except below), `tests/test_tax_engines.py`, `tests/test_table_engine*.py`, `tests/test_statement_*.py` (except below),
`tests/test_paystub_*.py` (except below),
`tests/test_bill_*.py` (except below), `tests/test_receipt_*.py` (except below), `tests/test_invoice_*.py`,
`tests/test_dining_*.py` (except below), `tests/test_vision_indent.py` (except below), `tests/test_engine_worksheets.py`,
`tests/test_pdf_layout.py`, `tests/test_extraction.py`, `tests/test_layout_consumers.py` (see below), and the statement, pay
stub, bill and receipt generators.
**Tests this change edits** (and only these, each with its requirement):
- `tests/test_layout_consumers.py::test_invoice_summary_and_holdings_keep_distinct_native_columns` (FR-190, OD-11): unchanged
  while `anchor_rows` still accepts `investment_statement`; if the plan removes that branch, only its holdings half changes
  (the call's kind becomes `investment_confirmation`, the asserted `("10", "25.00", "250.00")` stands) and the invoice half
  stands.
- `tests/test_evals.py`, the tests asserting 64 cases (FR-199): `test_a_dry_run_checks_everything_and_writes_nothing` (64 ->
  68, `192 documents` -> `204`), `test_the_synthetic_corpus_and_the_example_config_are_valid`,
  `test_table_engine_aligned_statements_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_pay_stub_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_bill_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_receipt_aligned_files_are_added_after_the_existing_documents_and_change_none_of_them`,
  `test_receipt_table_comparison_leaves_out_image_receipts_counts_a_failing_engine_and_suppresses_few_files` and
  `test_a_documents_dry_run_with_formats_counts_vision_calls_without_native_pdf_pages` (64 -> 68 documents, `256` -> `272`);
  the first 64 ids and answers unchanged, vision-call counts (`about 76`) unchanged (the four are text PDFs).
- Tests pinning the old version string (FR-196): `tests/test_receipt_engine_record.py:330`,
  `tests/test_bill_engine_record.py:249`, `tests/test_bill_printed_total.py:367`, `tests/test_bill_account_holder.py:311`,
  `tests/test_vision_indent.py:444` and `tests/test_dining_receipts.py:758` (its `LIKE 'typed-extraction-v59%'`). Only the
  version string changes, to the new `EXTRACTION_VERSION`; every other assertion stands.
- Tests pinning the migration listing at 84 files (FR-195, OD-4, R-B1):
  `tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature` (`:869–875`) and
  `tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added` (`:732–736`). Each keeps asserting the
  listing 001 to 084 exactly as today (names and order) and accepts exactly one later file,
  `085_investment_printed_price.sql`, and nothing else after it; every other assertion stands.
- The two library rewinds that re-run later migration steps (FR-188, OD-4, R-B2):
  `tests/test_document_split.py::merged_library` (`:326–338`, the rewind to `SPLIT_STEP - 1`) and
  `tests/test_paystub_split.py::library_at_076` (`:88–94`). Each also drops `investment_valuations.price_text` (085's only
  addition), exactly as it already drops 081's and 083's columns, so re-running 085 does not fail with `duplicate column
  name: price_text`; no other line of either file changes, and every assertion stands. Also (R-B2):
  `tests/test_document_split.py::without_081_columns` (`:756–765`, SC-13's dump compare) may also strip lines starting
  `CREATE TABLE "investment_valuations"` and, for the upgraded dump only, the trailing `NULL` (085's `price_text`) on
  `INSERT INTO "investment_valuations"` lines, exactly as it treats 081's and 083's; its docstring or comment may mention 085;
  nothing else changes, and every assertion stands.
- The last library rewind of that kind (FR-188, OD-4, R-B3): `tests/test_statement_accounts.py::Old.take_back` (`:318–344`,
  the rewind to version 72 that SC-07's upgrade test re-runs). It also drops `investment_valuations.price_text` (085's only
  addition), exactly as it already drops 081's and 083's columns, so re-running 085 does not fail with `duplicate column name:
  price_text`; no other line of the file changes, and every assertion stands.
- None other is known at `618d31c`. Any other test whose expected value changes is a defect against this contract; the
  handoff names it with the requirement before it is edited.
Evidence: the suites above.

## SC-185 — version and existing records
Requirement IDs: FR-196
Initial state, recorded with the previous-version double (STUB-BROK): (1) IN-BROK undecided; (2) IN-BROK in a second
library, verified through `POST /api/investments/valuations/{id}/review`.
Actions/checkpoints:
1. `EXTRACTION_VERSION` != `typed-extraction-v59-receipt-engine`.
2. Start, then Extract again on each -> (1) `reused: False`, EXP-BROK with no failure note, the same account and holding ids;
   (2) `status` `kept_reviewed`; `investment_valuations`, `holdings` and `investment_events` rows byte-identical.
3. Migrations: at most one new file, which only adds one nullable column to `investment_valuations` (OD-4) and holds no
   `UPDATE`, `INSERT` or `DELETE`; after migrating a library holding (1)'s seed, every existing row's new column is NULL and
   every other column unchanged. That file is `085_investment_printed_price.sql`, the one SC-184's listing tests accept.
Evidence: `-k sc185`.

## SC-186 — determinism
Requirement IDs: FR-197
Initial state: IN-BROK-STRAY (an unplaced line), IN-TWIN (a guess), IN-BROK-CASH (cash apart), IN-MULTI.
Actions/checkpoints: Extract, then a second run on the same reading (forced through `ExtractionService.enqueue` + `run`) ->
identical `investment_accounts`, `holdings`, `investment_valuations` (ids included, `updated_at` excepted),
`record_corrections`, `financial_evidence_links`, `document_segments`, notes, issues, guess lists and evidence; engine-level
reads run twice on each reading give equal results; C-model-calls (the second run's requests are the same schemas and count as
the first's; the engine adds none; C-net holds).
Evidence: `-k sc186`.

## SC-187 — the generator
Requirement IDs: FR-198
Actions/checkpoints: every generated file is built with `make_pdf`, read, and recorded with stubs drawn from its inputs ->
every holding (value, quantity text, price minor and printed text when not whole cents, cost basis), ending value, cash
printed apart and split exact; every document's checks hold; the run covers each FR-198 variation at least once (asserted
from the cases' choices: brokerage, retirement plan and HSA; headings known, unknown, none, one and two lines; column orders;
symbol column and symbol in the label; quantities with 0 – 4 decimals and prices with 2 – 4 decimals, some only within the
range; a value without quantity or price; bonds and CDs per 100; cost and gain columns, a unit cost column, a prior value
column, `% of account`; sections with titles and totals; cash as a row and printed apart; accrued interest; a summary block
with one and two columns, and none; a balance-by-source table; an activity table; wrapped names; two pages with a
continuation; one, two and three accounts a file; a whole-number currency). A miss prints seed, index and layout choices,
never fails silently.
Evidence: `pytest tests/test_investment_engine_generator.py`.

## SC-188 — evals
Requirement IDs: FR-199
Uses `tests/test_evals.py`'s pattern (`evals.run.run` on a synthetic corpus with `local_model`).
- `core/answers.py` accepts `investment_statement`: critical fields institution, period end, currency, ending value; rows
  `holdings` with description, quantity and value; an answers file of another type reads as before (existing answers tests
  pass). Donation offers no investment statement (`documents/donations.py` `RECORD_DOCUMENT_TYPES` unchanged; a donation of an
  investment statement is refused as today).
- `python -m evals.synthetic <tmp>` writes 68 cases: the existing 64 with the same ids and answers, then IN-BROK, IN-401K,
  IN-BOND and IN-MULTI shapes drawn by the generator from fixed choices with their own seed, each `native_pdf`, tag
  `aligned`, answers from their generator inputs; IN-MULTI's case carries one answer per account (as split cases do).
- `summary.json` `investment_tables` has exactly `engine`, with `documents`, `holdings`, `exact`, `left_out`, `checkable`,
  `checks_held`, `products_held`, `with_issues`, `unplaced`, `failed`, `files_split`, `split_right` and shares; on the four
  files: `exact` == `holdings`, `left_out` 0, `failed` 0, `unplaced` 0, `checks_held` == `checkable`, `products_held` == the
  number of answer rows printing quantity, price and value, `files_split` 1, `split_right` 1; `guesses` by kind made == right;
  scanned investment statements are not counted.
- A failing engine on one file counts `failed` 1 and the others still count (as the receipt comparison test).
- `summary.json` passes the allowlist (`evals/report.py` `allowed_keys`, extended with the new keys) and holds no
  description, ticker, amount, quantity or date.
Evidence: `pytest tests/test_evals.py -k investment`.

## SC-189 — the `investment` diagnose mode
Requirement IDs: FR-201
Initial state: IN-BROK and IN-MULTI written to `tmp_path` as PDFs.
Actions/checkpoints: run `python scripts/statement_diagnose.py <file> investment` as a subprocess (no model configured) ->
exit 0; IN-BROK output gives per page the holding tables, each column's edges and zone as a percentage of the page width, its
role and how it was decided (value by the product range, cost and gain by arithmetic), counts of holding rows (4), joined
lines (0), sections (0), anchors by kind (ending value 2, beginning value 1, flows 4, change in value 1), other tables (0),
unplaced lines (0); C1 yes, C2 yes, C3 yes; guesses none; IN-MULTI output contains `2 accounts: pages 2, 3`; neither output
contains (case-sensitive) any of: `SYNTH`, `BROKERAGE`, `TOTAL`, `MARKET`, `ETF`, `BOND`, `INDEX`, `GROWTH`, `SYMX`, `SYBX`,
`SYGC`, `SYSP`, `S&P`, `Sweep`, `Household`, `Individual`, `Roth`, `IRA`, `Account Number`, `Statement Period`, `Description`,
`Symbol`, `Quantity`, `Price`, `Market Value`, `Cost Basis`, `Gain/Loss`, `% of Account`, `This Period`, `Year to Date`,
`Beginning Value`, `Deposits`, `Withdrawals`, `Dividends`, `Fees`, `Change in Value`, `Ending Value`, `Total Account Value`,
`XXXX`, `1111`, `2222`; any fixture amount or quantity as printed (`17,400.00`, `15,000.00`, `500.00`, `2,500.00`, `200.00`,
`700.00`, `45.10`, `310.55`, `10.00`, `40.00`, `264.90`, `929.45`, `18,000.00`, `10,000.00`, `8,000.00`, `2,000.00`,
`3,573.56`, `3,600.00`, `26.44`, `3,002.50`, `502.50`, `1,423.94`, `250.00`, `23.4567`, `120.10`, `152.347`, `55.6%`,
`19.9%`, `16.7%`, `7.9%`, `5,250.00`, `23,250.00`, `525.00`, `100.0%`) or in minor units (`1740000`, `1800000`, `1000000`,
`357356`, `300250`, `142394`, `525000`, `2325000`, `2346`, `12010`); any fixture date in `MM/DD/YYYY` or ISO form; the
temporary folder it reported is gone afterwards; no `local_model` request. Role and kind names the spec defines (quantity,
price, value, cost basis, gain, other, ending value, cash, …) may print in lower case.
Evidence: `pytest tests/test_investment_engine_generator.py -k diagnose`.

## Failure, retry and duplicate variants (across scenarios)
- **Retry after a failed run.** IN-MULTI with the summary stub failing for part 1 on the first run (a model error) -> the run
  fails and publishes nothing (no `investment_accounts`, `investment_valuations` or `document_segments` row); Extract again
  with working stubs -> exactly SC-182 step 1's end state, no duplicate segment or account.
- **Duplicate capture.** IN-BROK dropped into the Inbox twice -> one file (duplicate link, as today), one account, one value;
  IN-MULTI twice -> one file, two accounts, two values.
- **Restart.** Extraction stopped after reading and before publishing (as
  `tests/test_paystub_split.py::test_a_run_stopped_after_reading_and_before_publishing_is_recovered_and_read_again`) on
  IN-MULTI -> on restart the end state equals SC-182 step 1.
- **Concurrent Extract.** Two Extract requests for IN-MULTI in a row -> one run (the existing queue's dedupe), two statements.
- **Split, then read as one.** IN-MULTI recorded (two accounts), then the user's split removed (`PUT …/segments` with one
  part) -> each account keeps its 2026-10-31 value by account and date as today; no value moves between accounts.

## Traceability
| FR | Scenarios | Test file / command |
|---|---|---|
| FR-178 | SC-170, SC-176 | `tests/test_investment_engine.py`, `tests/test_investment_engine_record.py` |
| FR-179 | SC-171 | same |
| FR-180 | SC-172 | same |
| FR-181 | SC-170, SC-174, SC-176, SC-177 | same |
| FR-182 | SC-170 (c, d), SC-171, SC-174, SC-176 | same |
| FR-183 | SC-174 | same |
| FR-184 | SC-170, SC-173 | same |
| FR-185 | SC-170 (step 2, e), SC-179 step 4 | same |
| FR-186 | SC-170, SC-172, SC-175 | same |
| FR-187 | SC-177, SC-178 (c) | same |
| FR-188 | SC-170, SC-176 | same; browser for SC-176 step 5 |
| FR-189 | SC-170, SC-172, SC-173, SC-176, SC-178 | same |
| FR-190 | SC-179, SC-184 | `tests/test_investment_engine_record.py` |
| FR-191 | SC-180 | same |
| FR-192 | SC-181 | same; `tests/test_investment_engine_browser.py` |
| FR-193 | SC-182 | same |
| FR-194 | SC-183 | `tests/test_investment_corrections.py` |
| FR-195 | SC-184 | existing suites; the edited tests listed in SC-184 |
| FR-196 | SC-185, SC-184 | `tests/test_investment_engine_record.py` |
| FR-197 | SC-186, SC-183 step 4 | same |
| FR-198 | SC-187 | `tests/test_investment_engine_generator.py` |
| FR-199 | SC-188, SC-171, SC-174, SC-175 | `tests/test_evals.py -k investment` and the record tests' guess lists |
| FR-200 | — | doc diff at review (not a test): the five docs and headings FR-200 names; every `docs/<doc>.md "Heading"` citation still resolves |
| FR-201 | SC-189 | `tests/test_investment_engine_generator.py -k diagnose` |

## Gaps (the spec leaves these open; not invented here)
The contract asserts only what it states for each; the plan's choice may add an assertion but changes no expected value
written here. **(human)** marks the ones the human should decide or confirm before approval.
- **G1 Which column of a product pair is the quantity without headings.** FR-182 (a) is symmetric in q and p, and in
  IN-BROK-NOHEAD SYBX holds either way (23.4567 × 152.3465 … 152.3475 also contains 3,573.56). SC-171 gives the outcome
  (quantity `152.347`, price `23.4567`); the rule is the plan's.
- **G2 C2 against a holdings total when cash is printed apart.** Resolved by the spec: FR-189 C2 compares the holdings total with the holdings alone and adds cash printed apart only for the ending value (SC-177).
- **G3 How the checks count in `cross_checks`.** FR-189 says "each check that holds adds"; whether C2's two comparisons count
  once or twice, whether C4 counts, and whether an FR-193 household match counts in the same field is the contract's reading
  (one each, see C-checks). The plan may record them elsewhere, but must keep the counts written here or the human amends
  them.
- **G4 Per 100 judged per row or per column.** Resolved by the spec: per row (FR-182 (a), FR-189 C1, SC-176 BOND-MIXED).
- **G5 FR-194 (a)'s reverse case.** "or the same identifier, when the reading has none" can't match on an identifier the
  reading lacks. The contract reads it as: the reading's normalized name equals the stored name of exactly one holding that
  has an identifier (the reverse-key variant of SC-183).
- **G6 SC-183's held case on an engine page.** Resolved by the spec: SC-183 names IN-BROK-SOLD and a re-read after an engine failure (Journey B steps 1 and 4).
- **G7 "Undo removes it".** Resolved by the spec: FR-194 drops the sentence and undo for holding corrections is a non-goal of this phase; SC-183 has no undo step.
- **G8 "The value trace shows the printed price".** Resolved by the spec: FR-188 names the Investments page only; the value trace is unchanged (SC-176 step 5).
- **G9 A symbol column and the printed label.** Whether IN-BROK's Symbol column (x 190) is part of an unclassified row's
  printed label, and whether such a row keeps the printed symbol as its identifier, is open. SC-175 asserts the name starts
  with `SYNTH GROWTH CO` and the numbers; not its key.
- **G10 Account keys on a household summary page.** FR-193's uncertainty "a page printing two keys" would hit page 1 of
  IN-MULTI if `Account XXXX-1111` counted as a key; the key words (account number, no., #) exclude it, and the contract
  relies on that (SC-182 step 5). Which segment page 1's lines belong to (segment 0, or none) is the plan's; C-segments
  covers the account pages only. Pages 2 and 3 repeat the institution and period lines so each part's summary cites its own
  pages; whether a part may cite a header printed only on page 1 is open.
- **G11 A one-holding table.** Phase 1 FR-04 needs two rows to support a column; IN-MULTI page 3 has one holding (plus its
  total). SC-182 expects the holding read from its cells; how the column is supported (heading, total line, page 2's
  geometry) is the plan's.
- **G12 Values of an unsplit or merged multi-account file.** IN-MULTI-UNSURE and IN-MULTI under an engine fault print two
  ending values with none on page 1; FR-187's "first on the statement's first page" doesn't decide. The contract asserts
  counts, issue and notes, not the ending value or C2.
- **G13 A lone stray amount.** FR-185 counts lines "with an amount token in an amount column", and a single token at r 605
  makes no column (FR-04's two-row support). As the receipts contract did (GROC-STRAY), the contract expects it as an
  unplaced line with a note.
- **G14 Where notes, guesses and checks are kept on an investment statement.** Today's record has `issues` and
  `cross_checks`; C-note and C-guesses name facts, the plan names the fields.
- **G15 Note wording.** Exact wording is given for the FR-190 and FR-191 notes, the FR-193 and FR-194 issues and today's sum
  issue; the C3 issue by its prefix; other notes (unplaced, unclassified, printed total left out, two holdings on one row,
  repeated summary values, column and table guesses, split, C4) are checked by the facts they must name.
- **G16 The C1 range format.** "quantity × price makes X – Y" doesn't say how X and Y are rounded (3,002.370 – 3,002.630
  for SYGC); SC-178 asserts the other facts.
- **G17 FR-195's named tests.** `test_investment_rows_keep_only_what_is_printed` holds no price, so FR-188 changes none of its
  assertions; the contract expects it unchanged. `tests/test_layout_consumers.py:536` sits in
  `test_invoice_summary_and_holdings_keep_distinct_native_columns` and is a unit test of `anchor_rows`; it changes only if
  the plan removes `anchor_rows`' investment-statement branch (SC-184).
- **G18 Two triples satisfy FR-182 (a).** A unit cost column makes (quantity, unit cost, cost basis) a second product triple
  (IN-BROK-UNIT). The contract follows FR-182's unit-cost sentence and (b): Market Value is the value.
- **G19 When (a) fails on one row.** In IN-BROK-C1 (a) decides nothing for the table; FR-182 (d) makes headings the only
  guide for quantity and price. With no headings those numbers would be other (and lost); the contract asserts the headed
  case only.
- **G20 The eval counts of a split file.** Whether IN-MULTI counts as one `documents` entry or two, and how its answers are
  shaped, follow the existing split cases (`stubs`); the contract asserts `files_split` and `split_right` only.
- **G21 Value-column heading words.** FR-182 (d) lets headings break a tie but lists no value heading words; IN-TWIN has no
  heading, so nothing here depends on them.
- **G22 Answers format version.** Whether adding `investment_statement` bumps `home-manager-answers/2` is the plan's; /1 and
  /2 files must still read.
- **G23 A model holding citing no engine row whose amount isn't printed.** FR-186 keeps its value only when printed; whether
  the holding is still created without a value (today's `write_holdings` keeps valueless holdings) is open. SC-175 (c)
  asserts no value and a note.
