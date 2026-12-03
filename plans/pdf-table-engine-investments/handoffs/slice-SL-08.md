```yaml
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: add57181c7a85a1cc5c1fd10918c62542a7138da
end_head: fcfe821ea8cf668f27697ce4fcebc22c97dfa943   # the code commit; the handoff commit follows it
commit: fcfe821ea8cf668f27697ce4fcebc22c97dfa943
changed_files:
  - evals/investment_pdf_layouts.py              # new: the seeded layout generator (P12), `make(seed, index, **choices)`, `variations`, `AVOIDED`
  - tests/investment_engine_generator.py         # new: SEED 20261201, CASES 120, `layout`, `build`
  - tests/test_investment_engine_generator.py    # new: 253 tests (rows, Record, coverage, determinism, diagnose)
  - scripts/statement_diagnose.py                # `investment` mode (P11)
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine_generator.py -q"
    exit_code: 0   # 253 passed (120 engine-row cases, 120 Record cases, 8 diagnose, 5 generator-only)
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py tests/test_bill_engine_generator.py -q"
    exit_code: 0   # 538 passed, 120 skipped (unchanged suites)
  - command: ".venv/bin/python -m ruff check evals/investment_pdf_layouts.py tests/investment_engine_generator.py tests/test_investment_engine_generator.py scripts/statement_diagnose.py"
    exit_code: 0
escalations: []
```

# SL-08 handoff: the investment layout generator and the `investment` diagnose mode

## What changed
- **`evals/investment_pdf_layouts.py`** (P12). `make(seed, index, **choices)` returns a `Layout` (`pages` for `make_pdf`, `accounts`, `choices`). Balanced draws (`pick`) over: kind (brokerage, plan, HSA); heading known / two-line known / unknown / two-line unknown / none; column order (qpv, pqv, vqp, or a balance only); symbol column / ticker in label / none; quantity 0–4 decimals, price 2–4 decimals, prices rounded so only the range holds; cash row / apart / none; value-only rows; bonds and CDs per 100 (rate, maturity and CUSIP on the joined line); cost + gain, cost alone (known heading), unit cost, prior value, `% of account`; sections with totals; holdings total printed or not; accrued interest; a summary block of none / one / two / two with unknown heads / two swapped columns; balance by source (before or after); an activity table; wrapped names; two pages (heading repeated or not); 1–3 accounts (household page + key lines); a whole-number currency (JPY). Expected values come from the inputs: each holding's description, identifier, class, printed quantity, price minor and printed text, value, cost basis; the ending value, cash apart, accrued, block, section totals, the checks Record should count, the guesses (`cost_column` when only column order says which is cost), first page and pages. `variations(layout)` gives the coverage tags; `AVOIDED` lists the layouts kept clear of.
- **`tests/test_investment_engine_generator.py`** (SC-187, SC-189). 120 files: each read by the real reader; (1) the engine's rows per part (after `choose` with the cited lines) equal the generator's rows exactly; (2) Record through the real services with `local_model` stubs from the inputs (classification once, a summary and a holdings answer per account, one `InvestmentLines` per account; the model's numbers and ending value are **wrong in every odd-numbered case**, right in the even ones) → every holding (C-holdings), ending value (C-account), money types, no issues, `cross_checks` equal to the count computed from the inputs, guesses equal, notes only the guess note / split note, segments and accounts as expected, no `-layout-table-` table sent, three kinds of question counted; coverage of every FR-198 variation (`REQUIRED`); byte-identical regeneration of all 120 PDFs; sums by construction; the G1 avoidance. `-k diagnose`: IN-BROK and IN-MULTI as files through `python -I scripts/statement_diagnose.py <pdf> investment` (TMPDIR a fresh folder, folder line stripped before the banned-string scan, folder asserted gone, nothing left behind, no model request), the contract's counts and `2 accounts: pages 2, 3`, the whole banned-string list, no date or `\d+.\d{2,}` amount; plus ten generated files (one per kind, account count, page count, currency, cash style, block style) whose output holds none of their own words, ticker, account digits, printed amounts, dates, and whose row counts and account pages equal the generator's, and no `C1/C2/C3 no`.
- **`scripts/statement_diagnose.py`**: `investment_section` (P11). Prints `temporary folder:` inside the `with` block, per page the holding tables (column kind, alignment, edge / extent / zone as whole percents `NN%` of the page width so no amount like `7.9%` can print, role, how decided, heading words), counts of rows, joined lines, sections, anchors by kind, other tables by kind and rows, unplaced lines; guesses by kind; per account `C1 / C2 / C3 yes | no | not printed`; `N accounts: pages …` (`1 account: pages …`). Parts and checks come from `account_parts` / `for_lines` as Record reads them; no model. The `receipt` mode is unchanged.

## Engine / store findings (the generator keeps clear of each; none changes engine behaviour here)
1. **Real defect, outside this spec (pre-existing store key):** `holding_key` → `ledger.normalize_name` strips digits (`STORE_NOISE`), so two holdings with no ticker whose names differ only in digits (`SYNTH 2050 TARGET FUND`, `SYNTH 2040 TARGET FUND`) get one key and the second value row replaces the first. Found with seed 20261201 case 1 (the pool then had both names; the DB held 5 of 6 holdings while the normalized record listed 6). Not in FR-178 – FR-201, so not fixed; recommend adding to docs/open-work.md. The generator keeps one such name per statement.
2. **Whole-number currency flows under 1,000** print without a separator, read as `integer` tokens, and `flow_value` returns None for them, so the block drops the flow and C3 raises "The account summary doesn't add up" (seen in JPY cases before the generator printed flows ≥ 1,000). Edge case of FR-184; listed for open work.
3. **Summary-block headings closer than 15 pt** print as one run, so the this-period column is not told from the other (the left one is taken; an "ending value printed as A and B" note and a false C2/C3 issue follow, and a cash printed apart is then lost). The generator puts the two block columns ≥ 100 pt apart. Likewise a block column whose left or right edges are within 14 pt of a table cell's (SL-01's noted merge) is avoided by `clear_edges`, which checks the actual amounts.
4. Other avoided layouts (also in `AVOIDED`): headless table with price left of quantity and every quantity at ≥ 2 decimals (R2/G1; gets one whole-number quantity); cost basis alone without a cost heading (read as `other`); gain left of cost with no heading and no negative gain; more than six amount columns; rates with 3 decimals (`3.875%`, Record rounds with an issue); sections on two pages; continuation pages in multi-account files; bonds, accrued interest and rounded prices in JPY.
5. No defect found in the engine itself: with those layouts removed, all 120 files read exactly (rows, roles, parts) and record exactly, including the wrong-stub half, notes and guesses.

## Decisions to check
- The generator test's expected `cross_checks` is computed from the inputs (C1 per row printing quantity, price and value, +1 holdings total when printed, +1 sum to the ending value, +1 block, +1 per section total, +1 household); it matched the engine on all 120.
- `INVESTMENT_SPLIT_NOTE` is the only note allowed besides the cost-column guess note.
- SEED 20261201 / 120 cases (≥ 100 required); `variations` for a block uses the account's actual style (a two-column request that found no clear edges degrades to one column and is tagged so).
- A run of the Record cases takes about 3 minutes (1.4 s a file).

## Open issues
- docs/open-work.md and progress.yaml untouched (SL-09 writes docs): items 1–4 above are for it.
- The migration-085 split-test failures from the SL-06 handoff were not touched.

## Narrative
Wrote the generator in the receipt generator's style (balanced draws, `settle` rules, a cursor printer) and the test in the bill generator's (engine rows, then Record through `Inv`). The first pass read 110 of 120 files; the misses were all generator layouts the engine is documented not to read (block columns merging with table columns, columns closer than the text is wide, wide first amounts against the symbol column) except finding 1, which is a store defect. No helper subagents, no escalations.
