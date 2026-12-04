```yaml
slice: SL-11
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: c7829f8a637c1844090b645ef52e2fe150aa4fa1
end_head: f66d83aa5a5f76cc8f0d9857b9e1506ccad3b9bf   # code commit; the handoff commit follows it
commit: f66d83aa5a5f76cc8f0d9857b9e1506ccad3b9bf
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine.py -q"
    exit_code: 0   # 316 passed
  - command: ".venv/bin/python -m pytest tests/test_investment_engine_record.py -q"
    exit_code: 0   # 88 passed (about 2 minutes)
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q"
    exit_code: 0   # 61 passed (about 2 minutes)
escalations: []
```

Fix for code review round 2, CR2-1 (MAJOR). Synthetic data only; no requirement or contract value changed.

- **Fix.** New `extraction.py holding_currency(lines, home_currency, holdings)`: `item_currency` over the part's lines minus the lines on the whole file's
  `holdings.reading.preamble_pages` (the household cover). `Record.read` uses it for each part's `investment_tables.for_lines(..., currency=...)`, and
  `evals/run.py investment_table_readers` uses it per part (`holding_currency(part lines, case home, whole) or file currency`). Files with no household
  preamble behave as before (the fallback to the home currency is kept when the account's own lines print no code or two).
- **Regression test (failed before the fix).** `tests/test_investment_engine_record.py::test_cr2_1_a_usd_account_first_in_a_file_whose_cover_prints_kwd_keeps_its_quantity_and_price_because_the_household_page_is_not_its_currency`.
  New fixture `IN-MULTI-KWD-FIRST` (`multi_currency_pages(usd_first=True)` in `tests/investment_engine_fixtures.py`): the headless USD account is the first part, the
  cover prints `Household reporting currency KWD`. Read with `home="KWD"` the USD account stores quantities 0.125, 0.375, 0.625 at price 1005.
  Before the fix the test failed with `[(None, None, 126), ...] != [('0.125', 1005, 126), ...]`; after, it passes.
- **Eval reader.** No dedicated test (as for CR1-4); it runs on the synthetic corpus in `test_evals.py`, which passes.
- **Docs (`docs/documents.md "Investment holdings from the printed columns"`, headings unchanged).** The Rows bullet says a number followed by shares/sh/units in a number
  column is a quantity (FR-178, CR1-2); the Failure bullet says a failure at any engine step reads the statement like a scan with the note, a user's own split kept
  (FR-191, CR1-3); "Several accounts in one file" says each account is judged by its own currency, the household page's lines left out (FR-182, CR1-4, CR2-1); "Ending value and
  cash printed apart" says the household page never decides an account's ending value (CR1-1).

Notes for the orchestrator:
- The new test cites the USD page's ending value on the `11.31` line (`cites="11.31"`): that headless page prints its total apart from its label.
- The record and eval test files each take about two minutes; running them in parallel looked like a hang but was only slow. The full suite was not run.
- Open issues: none.
