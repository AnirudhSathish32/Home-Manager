---
slice: SL-04
result: blocked
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: fbd952cdc1c8ecaf3d944dce34197f97fe790fcf
end_head: fbd952cdc1c8ecaf3d944dce34197f97fe790fcf   # plus the handoff-only commit; the code is NOT committed (see below)
commit: null
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py -k \"sc194 or viewer_tables\" -q"
    exit_code: 0   # 9 passed (re-run after ruff's import sort)
  - command: ".venv/bin/python -m pytest tests/test_paystub_engine_record.py tests/test_table_engine_record.py tests/test_statement_rebuild.py tests/test_bill_engine_record.py tests/test_receipt_engine_record.py tests/test_investment_engine_record.py tests/test_table_finder_unchanged.py -q"
    exit_code: 1   # 1 failed, 419 passed, 1336 s. Failed: tests/test_table_finder_unchanged.py::test_sc198_step2_every_difference_in_a_record_or_request_is_an_expected_one
  - command: ".venv/bin/python -m ruff check src tests/test_table_finder_record.py"
    exit_code: 0
escalations:
  - "STOP: test_table_finder_unchanged.py step 2 fails. The guard compares each file's whole saved `result`; SL-04's new top-level key `result.engine_tables` (plan P5, G8) is reported as 687 differences: (e) 678 (generated bill 120, investment 120, paystub 120, receipt 120, statement 191, named 7) and (f) 9 (the nine (c) statements: case105, 112, 143, 156, 158, 169, 172, 22, 28). Every one is the field `result.engine_tables`; there is no other (b), (e), (f) or bstop item. (a) 1474, (c) 18, (c') 0, (d) 0, CH-6 0 are as in SL-03."
src_change: "yes, uncommitted in the working tree: src/home_manager/documents/extraction.py, src/home_manager/finance/statement_tables.py, tests/test_table_finder_record.py"
---

# SL-04: engine tables in the run result: blocked on the SC-198 guard

## Result
The slice is implemented and its own checks pass, but the guard (`test_table_finder_unchanged.py`) fails, which the brief makes a STOP. I did not edit the guard, the baseline, or any expected value, and I did not commit the code (HEAD still passes the guard; the diff is in the working tree for the orchestrator to keep, adjust or discard). Only this handoff is committed.

## The conflict (needs an orchestrator / plan decision)
P5 puts `engine_tables` in the run's saved `result`, and the guard (SL-03) diffs the whole `result` field by field against the baseline, so a key the baseline never had is an (e) difference on a file with no (c) change and an (f) on a (c) file. The guard's sorting has no rule for "a new key by design" (SC-198 / P10 only list printed-grid items for (a), (c), (d)). The test itself lists nothing for `engine_tables`/`pay_tables` as ignored. Options (not mine to take): (1) the guard's capture/compare drops `result.engine_tables` as a key SL-04 adds on purpose (an edit to the guard and a P10 rule, not a baseline edit); (2) keep `engine_tables` out of `result` and store it elsewhere (contradicts P5, G8, FR-207's API step "the run's result exposes"). `pay_tables` was not a problem before because the baseline already held it.

## What was built (uncommitted)
- `documents/extraction.py`: `engine_tables_for_viewer(part, guesses)` (pay_tables_for_viewer's shape, one entry per table per page, guesses on the first page only; `pay_tables_for_viewer` untouched); `merged_engine_tables(readings, lines)` (same `(id, page)` merged, rows sorted by the evidence line's position, header and guesses from the first); `read` returns `engine_tables` (`bill_part` when `from_columns` and not `invoice_read`, else `item_part`, else `holding_part` after `choose`, else `[]`); `publish(..., viewer=None)` fills `viewer["engine_tables"]` after `statement_tables.read` succeeds with `available` (a failure of `viewer_tables` is logged and leaves `[]`; nothing is set on `REBUILD_FAILED`, an unavailable rebuild or an early return); `record` passes `viewer={}` and sets `result["engine_tables"]` = the reading's plus the viewer's (nothing in `normalized` or the publication); `run` pops `engine_tables` from each outcome result before `segments`, merges them and sets `result["engine_tables"]` (always present, `[]` when none), then `pay_tables` as before. SL-03's empty `cell_evidence` for statement rows is kept.
- `finance/statement_tables.py`: `viewer_tables(reading, result)` (pure; kinds transactions / balance / schedule; header cell = heading words (visual rows whose text is in `table.headings`, found upward from the table's first row on that page) with centre in the column zone, with word ids; rejected rows absent; candidate rows `total`; body cells by column (date token in zone, `row.amounts[column.id]`, description = the row's other words); ids `{table.id}-p{page}-head` / `-row-{n}` / `-cell-{i}`, a cell holding exactly one native cell takes its id via `PageMap.native_cell`; `roles` by cell index `date` / `description` / the reading's role else `other`; no guesses). Imports `PageMap` from `paystub_tables` (no cycle).
- `tests/test_table_finder_record.py`: 9 new tests: BL-UTIL, RC-ONLINE, IN-BROK engine_tables equal the tables (ids, header and every row's cell texts) their rows requests carried (the oracle is the request), cells' word ids print their quotes, no `engine_tables` in `normalized` / publication, Extract again gives equal `engine_tables` and equal request tables; S (HEADING4, rows s1 – s5 as printed, roles, native cell ids, determinism on Extract again); PS `pay_tables` equals CH-5's capture and `engine_tables == []`; ST-FAULT with the engine fault has `engine_tables == []`; `viewer_tables` unit tests on S, W, and a mutated S reading (rejected row absent, candidate row `total`, kind `other` not shown).

## Notes
- Saved result's JSON turns `roles` keys into strings ("0", "1", ...); the direct `viewer_tables` call has int keys. SL-05's JS reads the JSON.
- Every other test in verification 2 passed (419), so no existing test outside the contract's edit table fails and no baseline-failure comparison is needed (`baseline-failures.txt` lists unrelated agent tests).
- `docs/open-work.md`'s uncommitted edit is untouched and unstaged.
