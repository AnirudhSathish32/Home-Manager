```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 35309354a7d256e606e666f77de6074af2d8dacd
end_head: 3c49a00c6f3f5084145b13696f59db330a7835b0   # the code commit; the handoff commit follows it
commit: 3c49a00c6f3f5084145b13696f59db330a7835b0
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine.py -q"
    exit_code: 0   # 217 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_bill_engine.py tests/test_table_engine.py -q"
    exit_code: 0   # 773 passed (unchanged suites)
  - command: ".venv/bin/python -m ruff check <the three new files>"
    exit_code: 0
escalations: []
```

# SL-01 handoff: the holding reader

## Changed files (all new)
- `src/home_manager/documents/holding_tables.py`: the reader (P3). Pure: imports `table_engine`, `pay_tables`, `item_tables`/`bill_split` helpers only; no `finance/`, no `extraction`, no clock, no randomness.
- `tests/investment_engine_fixtures.py`: every contract fixture (`FIXTURES`, `NOT_NATIVE`), the engine-level facts (`BROK_*`, `K401_*`, `BOND_*`, `MULTI_HOUSEHOLD`, `LABEL_TEXT`), the record expectations and stubs (`EXP_*`, `STUB_*`), the accounting recount `label_and_amount_lines`, and the `c_*` helpers.
- `tests/test_investment_engine.py`: 217 engine-level tests (P-checks for every native fixture; SC-170 step 2 and (c)–(f); SC-171 step 1; SC-172 step 1; SC-174 step 1; SC-176 step 1; SC-177 step 1; SC-179 step 4; SC-182 step 5 key lines; the household page and per-part `keep` readings; FR-178 footnote marks; FR-181 word lists; FR-185 accounting recount; determinism; purity).

Not touched: specs, plan, `progress.yaml`, approvals, `delegations.log`, `docs/open-work.md` (both were already modified before the slice and are left unstaged).

## Public surface (for SL-02)
`holding_tables.read(result, keep=None, prepared_pages=None, preamble_pages=None) -> HoldingReading` with `tables`, `other_tables`, `anchors`, `blocks`, `keys`, `unplaced`, `pages_without_tables`, `line_pages`, `preamble_pages`; plus `prepare`, `key_of_line`, `anchor_kind`, `table_title_kind` and the word lists (`ANCHOR_WORDS`, `KEY_WORDS`, ...). Roles (FR-182/183/184/187) and `account_parts` are not here.

## Deviations and additions to note
- `read` takes an extra `preamble_pages` keyword (so a part reading can keep page 1 as household preamble).
- `HoldingTable` / `OtherTable` carry extra `kind` and `title` fields; the symbol cell is also kept in `HoldingRow.cells`.
- The FR-185 tally counts rows, anchors, other-table rows and unplaced lines; joined lines (wrapped names, rate/maturity/CUSIP lines) carry no amount in a column and are not counted. Preamble pages are not listed in `pages_without_tables`.
- **IN-BROK-UNIT geometry differs from the contract** (r265/320/380/430/480, no Gain/Loss values, no heading line). The contract's Cost Basis r460 prints `8,000.00` over `200.00` and the heading words overlap; Gain/Loss at r525 has left edges that coincide with the Year-to-Date summary values', so grouping reads the two as one left-aligned column. No expected value depends on those cells.
- **IN-BROK-NOTES is an added fixture** (footnote marks joined to `10,000.00*` and `1,423.94*`, FR-178).
- Heading support for a column (G11, one-holding table on IN-MULTI page 3) also accepts a prefix or suffix phrase of a run, because the engine merges `Price Market Value ...` into one run when there are no zones.
- A column's `align` can come out `centre` when all its values have the same width; the tests never assert `align`.

## Open issues
- The `c_money`, `c_account`, `c_holdings`, `c_issues`, `c_checks` helpers in the fixtures module are database-bound and are not exercised in SL-01; their SQL column names should be checked when SL-02+ first use them.
- The reader assigns summary-block anchors' tokens to table columns in the same grouping pass (needed for a `Total` under a table). Where a table column's left or right edges coincide with a summary column's, the two can merge (the UNIT case above); not a contract scenario.

## Narrative
Built the holding reader on the shared table engine's tokens, line classes (activity, anchor, row, text) and `choose_alignments`, with continuation across pages, sections and their totals, joined lines, titled other tables, household preamble pages, key lines, unplaced lines and per-part `keep` readings. All of it is verified on synthetic fixtures only. No escalations; no helper subagents used.
