---
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5bc3931
end_head: 8bbd7c1   # plus the handoff-only commit after it
commit: 8bbd7c1
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py -k \"sc194 or viewer_tables\" -q"
    exit_code: 0   # 9 passed
  - command: ".venv/bin/python -m pytest tests/test_table_finder_unchanged.py -k test_guard -q"
    exit_code: 0   # 9 passed (the 8 existing self-tests + the new (g) one)
  - command: ".venv/bin/python -m pytest tests/test_paystub_engine_record.py tests/test_table_engine_record.py tests/test_statement_rebuild.py tests/test_bill_engine_record.py tests/test_receipt_engine_record.py tests/test_investment_engine_record.py tests/test_table_finder_unchanged.py -q"
    exit_code: 0   # 421 passed, 1283 s
  - command: ".venv/bin/python -m ruff check src tests/test_table_finder_record.py"
    exit_code: 0
escalations: []
---

# SL-04 fix: the guard's (g) rule; engine tables in the run result

## Result
The previous worker's SL-04 code is kept unchanged (no defect found in it). I added the orchestrator's one rule to `tests/test_table_finder_unchanged.py`; baseline.json, every expected value and every other category rule are untouched. The guard now passes.

## Guard counts (SC-198 line from the run)
`2179 differences in CH-5: (a) 1474, (b) 0, (c) 18, (c') 0, (d) 0, (g) 687, (e) 0, (f) 0, (bstop) 0; CH-6 (old reader): 0 differences`
(g) is `result.engine_tables` on 687 files, one difference each: bill 120, investment 120, paystub 120, receipt 120, statement 200 (the 191 former (e) plus the 9 former (f) on the nine (c) statements), named 7 (BL-UTIL, IN-BROK, PS, RC-ONLINE, S, S+DAILY, W). Matches the earlier 678 (e) + 9 (f) = 687. The test output prints a per-file `(g) <file>: 1` line.

## The rule
`is_added_by_p5(path, was, now, old)`: true only when `path == ("result", "engine_tables")`, the baseline's `result` is a dict without that key, `was is None` and `now` is a list. It is the first branch in `record_items`' loop, ahead of the (bstop)/(b)/(d) and the (c')/(e)/(f) sorting, so no other difference on the file is reclassified, and `has_c` (computed from the requests) is unaffected. A same-named key anywhere else (normalized, publication, a row), a non-list value, or a baseline that already had the key falls through to the old rules. `report` counts (g) in the header line and lists it per file; the module docstring lists category (g).

## Self-test
`test_guard_g_is_only_the_result_top_level_engine_tables_key_and_decides_nothing_else`: the top-level key is (g); the key in `result.normalized`, `publication` or a row is (e), as is a non-list value or a baseline that already had the key; a changed value elsewhere on the same file is (e), and (f) when the file also has a (c) difference; a (c) file with only the key is (a), (c), (g).

## Notes
- `ruff check tests/test_table_finder_unchanged.py` reports I001 (import order, `table_finder_baseline` after `test_pdf_imports`); that is in SL-03's untouched import block, not changed here.
- `docs/open-work.md`'s uncommitted edit is untouched and unstaged.
- Saved-result JSON turns the `roles` keys into strings ("0", "1"); SL-05's JS reads the JSON (from the previous handoff).
