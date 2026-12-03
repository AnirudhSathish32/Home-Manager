```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: bee8acdbb0221fada8cfb9f4c6e7a6db3a4c3b0f
end_head: ccfad605915a12b983e5dccfeb3b86641adb83a0   # the code commit; the handoff commit follows it
commit: ccfad605915a12b983e5dccfeb3b86641adb83a0
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine.py -q"
    exit_code: 0   # 301 passed (217 from SL-01, now including the repaired UNIT test, and 84 new)
  - command: ".venv/bin/python -m ruff check src/home_manager/finance/investment_tables.py tests/test_investment_engine.py tests/investment_engine_fixtures.py"
    exit_code: 0
  - command: "tests/test_receipt_engine.py tests/test_bill_engine.py tests/test_table_engine.py"
    exit_code: null   # not run: no shared engine code was touched (only the new finance/investment_tables.py and two test files)
escalations: []
```

# SL-02 handoff: what the columns mean

## Changed files
- `src/home_manager/finance/investment_tables.py` (new): roles, table choice, summary, cash apart, guesses, adapter, `for_lines`, `choose`, `account_parts`, `household_matches`. Pure (imports `documents/holding_tables`, `paystub_tables` helpers, `core.money.EXPONENTS`; nothing from `extraction`, a store, a model, a clock).
- `tests/test_investment_engine.py`: 84 new engine-level tests (SC-170 a/c/d, SC-171 a–e, SC-173 a–d, SC-174 a–d, SC-176 a/d, SC-177 a–d, SC-178 a–c, SC-182 step 1 and (i)/(ii)/UNSURE, G1, G18, the adapter, per-part reading, determinism, purity).
- `tests/investment_engine_fixtures.py`: `unit_pages()` repaired (finding 1); constants `UNIT_EDGES`, `UNIT_SUMMARY_EDGES`, `UNIT_HEAD` added.
Not touched: specs, plan, `progress.yaml`, approvals, `delegations.log`, `docs/open-work.md` (both `docs/open-work.md` and `progress.yaml` were modified before the slice and are left unstaged).

## Orchestrator findings
1. **IN-BROK-UNIT** now has the heading line (with `Unit Cost`), the Gain/Loss values and the summary block, the contract's column order and every value. **Positions-only deviation:** right edges are r 265 / 312 / 380 / 430 / 488 / 543 / 610 (contract: 265 / 320 / 380 / 430 / 460 / 515 / 585), and the summary's Year to Date column is at r 515 (not 540). Why: at the contract's r 460, `8,000.00` prints over `200.00`; Price r 320 and Market Value r 380 headings touch (the reader merged them into `PriceMarket Value`); Gain/Loss values and Year to Date values share left edges / sit within the column tolerance and merge. Probed with a scratch script until the reader gave six clean columns. `test_sc170_c_a_unit_cost_column_is_a_column_of_its_own` and the new roles test assert SC-170 (c) as the contract states it (value column, unit cost `other`, cost basis, no value/price equal to a Unit Cost value), naming the real r positions in comments. The new G18 second-rule test reuses the page with every `18,000.00` printed as `17,999.00`.
2. **`c_*` helpers**: their SQL column names were checked against a fresh migrated `Store` (all of `investment_valuations`, `holdings`, `investment_accounts` columns used exist; all four statements execute). They are still not exercised by any test. `c_holdings` does not yet compare `cost_basis_minor` or the stored printed price (`price_text`, SL-03's column): SL-03/SL-04 must extend it.

## Public surface for SL-03+ (`finance/investment_tables.py`)
- `read(evidence, currency=None) -> Holdings`; `for_lines(holdings, line_ids, preamble_pages=None, currency=None)`; `choose(holdings, cited_evidence_line_ids)` (FR-183 hook: re-decides the table choice on a reading or a part; the model cites **evidence** line ids, mapped through `lines_of`); `account_parts(holdings, lines)` (`lines`: anything with `.id`, in order; returns `AccountParts(parts: [Part(first_line_id, last_line_id, last_four, pages)], certain, reason, household)`); `part_line_ids(lines, part)`; `household_matches(holdings, part_or_last_four, ending: Decimal) -> [HoldingRow]` (call it on the **whole-file** `Holdings`); `block_amounts(summary) -> BlockAmounts(beginning, flows (signed), change, ending)` for C3; `value_of(anchor, summary.periods)`, `signed`.
- `Holdings`: `reading` (holdings tables only; losers and no-value tables are in `reading.other_tables`, kind from their title else `other`), `roles: [Roles(table_id, roles, decided_by, per_100)]`, `candidates: [Candidate(table, roles, guesses, product, sums)]`, `adapted`, `guesses`, `notes`, `engine_pages`, `summary`, `cash_apart` (anchor or None), `raw`, `evidence`, `maps`, `prepared`, `base`, `pages`.
- `Summary`: `ending`, `ending_value`, `ending_others`, `holdings_total`, `accrued`/`accrued_value`, `cash_anchors`, `block`, `this_period`, `periods`, `sections`.

## Behaviours and choices worth checking
- Roles follow the plan: (a) per row per share first then per 100; G1; G18 by sum then cost-and-gain minuend; (b) sum to a target (holdings total, ending − accrued, that − each cash anchor); (c) negative → gain, else headings, else left with `cost_column` guess and the plan's note; with no gain column cost only by heading; (d) headings (G19) for quantity/price when (a) fails and value when no sum; (e) single; two sums → right-most with `value_column`. The symbol column's role is `other` and it is one of the adapted row's cells (adapter: cell 0 label, then one cell per table column **including the symbol column**; roles keyed by cell index; `per_100` per row; `source="holding_engine"`).
- `decided_by` values: `product`, `sum`, `arithmetic`, `heading`, `single`, `guess` (cost/gain share one value per pair).
- Heading classes come from the SL-01 word lists, whole words, longest phrase wins; a heading matching `unit cost` / `average cost` / `cost per share` is `other` (a small addition: otherwise `Unit Cost` would read as a cost heading).
- FR-183: only candidates whose value column adds up to a target compete; with `product` they win, else the cited one, else the first with the `holdings_table` guess. A candidate with no value column is an other table. `choose` rebuilds from `holdings.raw`.
- FR-184: this-period column = heading matching the `THIS_PERIOD_HEADS` words, else left-most; `flow_value` makes an unsigned out-flow negative; printed minus/parentheses are kept.
- FR-187: ending value = first ending anchor on the part's first page, else first in reading order; others with a different value → `ending_others` and the plan's note (text as printed, "A and B"). The "part's first page" is the lowest page among the part's lines (whole file: lowest text page).
- Cash apart: first cash anchor outside every table where Σ table holdings ≠ ending − accrued and Σ + cash = ending − accrued. A cash-word line printed **between the last row and a closing anchor** stays a row (SL-01's rule): a cash line must come after the closing total to be an anchor.
- `account_parts` (P9): needs two or more key lines; preamble before the first; a page with two different last fours, non-adjacent or unmerged same-four blocks, or a block with no holding table or no ending value is uncertain. The reason text is the full issue sentence (`...accounts ending A and B on pages P); its holdings were read as one account. Check them.`; with all keys the same it lists the blocks' last fours, e.g. `1111 and 1111`; "page" is singular for one page). Part 0 starts at the file's first line, later parts at the first line of their first page.
- `Holdings.notes` = guess texts then the ending-value note; none of these is an issue (OD-8).

## Plan-level tests
Per-part rule asserted explicitly: `test_sc182_step1_each_part_is_read_on_its_own_lines_and_part_ones_ending_value_is_never_18000` (every table row and anchor line of a part lies in that part's own lines; part 1 has no anchor or row of page 2 and part 0 none of page 3; part 1's ending is 5,250.00, no part-1 anchor token is `18,000.00`; whole-file `read` shows why: ending 18,000.00 with 5,250.00 in `ending_others`) and `..._part_ones_table_closes_on_its_own_total_not_part_twos_and_the_reverse`.

## Open issues
- `c_holdings` (fixtures) should check cost basis and price text when SL-03/SL-04 first use it.
- The `Holdings.currency` is only used for the half-minor-unit of FR-182 (a); SL-04 should pass the file's currency to `read` (default USD two decimals).
- The part-reading preamble: `for_lines` defaults to the whole file's preamble pages; part 0 therefore carries the household table in `reading.other_tables`, later parts do not.

## Narrative
Built `finance/investment_tables.py` on `holding_tables` (SL-01), following `receipt_tables`' shape (`read`, `build`, `for_lines`, adapter). Roles, table choice, summary, cash apart, guesses, adapter, per-part reading and the account split rule are verified on the synthetic fixtures only. One mistake during test writing (a Python string replace with an empty search string corrupted `tests/test_investment_engine.py`) was undone by stripping the inserted text; the file was checked (301 tests collect and pass). No escalations, no helper subagents.
