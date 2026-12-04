```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ddcea994e742737c7b27c650b0efef11276c8141
end_head: 9e94b388621557b0355de833efe7ae84a7a4ecc7   # code commit; the handoff commit follows it
commit: 9e94b388621557b0355de833efe7ae84a7a4ecc7
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine.py tests/test_investment_engine_record.py tests/test_investment_corrections.py tests/test_investment_engine_generator.py tests/test_evals.py -q"
    exit_code: 0   # 735 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_bill_engine.py tests/test_table_engine.py -q"
    exit_code: 0   # 773 passed (extraction.py is shared)
escalations: []
```

Fixes for code review round 1. Each finding has the smallest change and one regression test that failed before the fix and passes after
(each seen failing by reverting only that file or line, then restoring it). No requirement or contract value changed. Synthetic data only.

| Finding | Fix | Regression test (failed before) |
|---|---|---|
| CR1-1 | `finance/investment_tables.py summarise`: anchors and summary blocks on `raw.preamble_pages` (the household page) are left out of the part's ending, holdings total, accrued, cash anchors and block, and `first_page` ignores them. `household_matches` is untouched, so the household rows keep their separate cross-check. | `test_investment_engine.py::test_cr1_1_the_household_page_s_total_account_value_never_decides_the_first_part_s_ending_value` (new fixture `IN-MULTI-COVER`: cover prints `Total Account Value 23,250.00`; before, ending 23,250.00 on page 1; now 18,000.00 on page 2, no note, household match kept) |
| CR1-2 | `documents/holding_tables.py merge_units(view, line)`: `40 shares` is one number token (quotes `40`, word ids and box cover both words, so the unit is cited and the right edge aligns) when its run starts with it, it is printed apart (> 0.6 font size) from the words before it, or only numbers follow it; inside the label's words it stays label text as before. | reader: `test_investment_engine.py::test_cr1_2_...` (fixture `IN-BROK-SHARES`; before the quantity column held only `152.347`, now `["40","152.347","25"]`, roles as IN-BROK). Record: `test_investment_engine_record.py::test_cr1_2_a_quantity_printed_with_its_unit_word_is_copied_and_checked_by_c1` (quantities 40/152.347/25 copied, C1 holds, EXP_BROK; before it failed on the C-holdings check). IN-FLAT's prose stays label text (existing tests pass). |
| CR1-3 | `documents/extraction.py`: new `HoldingsEngineFailed`; `for_lines` and `choose` raise it, `run` catches it around the part reads, logs one `holding table read` record (no text), sets `HOLDINGS_FAILED`, restores the run's notes and recomputes the parts with `investment_parts` (a user's own split is kept, else one part, so the rule never splits), then reads again like a scan with the note. `investment_parts` now returns `(parts, reason, holdings)`; an exception in `account_parts` returns `HOLDINGS_FAILED` and logs under the same event name (was `account split`, no note). | `test_investment_engine_record.py::test_cr1_3_*`: `..._a_part_read_that_raises_reads_the_statement_like_a_scan_with_the_note` (for_lines), `..._a_table_choice_that_raises_...` (choose), `..._an_account_split_that_raises_...` (account_parts, IN-MULTI one statement, no segments), plus `..._keeps_your_own_split_...` (for_lines, user split survives, each part has the note). All 4 failed before (run failed, or no note). |
| CR1-4 | `extraction.py read`: `for_lines(..., currency=item_currency(lines, home_currency))` with the part's own lines (as receipts do). `evals/run.py investment_table_readers`: the same per part (`item_currency(part lines, case home) or file currency`, also for the minor-unit conversion). | Engine: `test_investment_engine.py::test_cr1_4_each_part_is_judged_by_its_own_currency_...` (fixture `IN-MULTI-KWD`: KWD account plus a headless USD account with cent-rounded values). Record: `test_investment_engine_record.py::test_cr1_4_a_usd_account_in_a_file_read_in_the_home_currency_kwd_keeps_its_quantity_and_price_...` (`Inv.extract(home="KWD")`; before, the USD part had quantity/price None; now 0.125/0.375/0.625 at 1005, C1 x3 + C2 + household = 5 checks). The eval reader's change has no dedicated test (it runs on the synthetic corpus in `test_evals.py`, which passes). |
| CR1-5 | `evals/graders.py`: C2 sums every placed row, the unmatched extras too (`total + sum(remaining placed rows) + accrued`). | `test_evals.py::test_cr1_5_the_investment_check_counts_every_placed_row_so_an_extra_placed_holding_breaks_it` (expected 100, placed 100 and 200, ending 100: exact 1, checks_held 0). |
| CR1-6 | `evals/run.py`: new `files_in_review(publication)` (1 if any part is in review, else 0, None when nothing was published), used for `with_issues`. | `test_evals.py::test_cr1_6_a_split_file_in_review_counts_once_not_once_per_part` (two parts in review give 1; before, `review_count` gave 2 and the new function did not exist, so the test fails on import). |

Notes for the orchestrator:
- A bug found and fixed on the way: the first CR1-4 edit passed the currency as `for_lines`' third positional argument (`preamble_pages`); the Record test caught it, it is now `currency=`.
- CR1-3 costs one extra round of model questions when `choose` raises (the statement is read again from scratch as a scan). The tests supply the replies twice. A `for_lines` or `account_parts` failure happens before any question, so it costs none.
- CR1-2 keeps the unit as the cited word of the quantity cell (its word ids), not as a separate field; the engine's roles still come from the printed numbers.
- Docs: `docs/` was not touched. SL-09's text on FR-178 ("a number followed by shares ... ") and FR-191 (failure after the first read) may want a line; `holding_tables.py`'s module docstring was updated.
- Open issues: none. The full suite was not run (the orchestrator does that once).
