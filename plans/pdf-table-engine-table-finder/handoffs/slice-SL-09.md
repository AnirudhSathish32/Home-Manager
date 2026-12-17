---
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: d7ad0c17481c66b8bbeb8935f95da2ece3b05d3c
end_head: 25912b6   # plus the handoff-only commit after it
commit: 25912b6
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py tests/test_provenance.py tests/test_statement_rebuild.py tests/test_table_engine_record.py tests/test_table_engine.py -q"
    exit_code: 0   # 475 passed
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_table_finder_browser.py tests/test_document_v2_browser.py -q"
    exit_code: 0   # 14 passed
  - command: ".venv/bin/python -m pytest tests/test_table_finder_unchanged.py -q"
    exit_code: 0   # 13 passed, 946 s (guard's counts unchanged: it asserts them against the baseline)
  - command: ".venv/bin/python -m ruff check <changed files>"
    exit_code: 1   # one I001 import-sort in tests/test_table_finder_record.py, present at HEAD too (not introduced here)
escalations: []
---

# SL-09: fixes for code review round 1 (CR1-1, CR1-2)

## CR1-1 (MAJOR): viewer heading/date cells on a shifted continuation page
Cause: `viewer_tables` matched words and date tokens against `table.columns[*].zone` (first page's coordinates), while the engine reads a
continuation page through `shifted(layout, offset)`. The offset was not kept.
Fix (reuses the engine's own offset, nothing re-derived):
- `table_engine.EngineTable.offsets: dict[int, float]` (defaulted, last field): `read_page` stores the `continuation` offset for a page it moved
  (absent when 0), so pages with no shift are unchanged.
- `statement_tables.centre_in(box, zone, offset=0)`; `viewer_tables` passes the page's offset for heading words and date tokens. A schedule
  table (which shares its parent's columns and pages) reads its parent's offsets.
Recorded rows and amounts are untouched (the engine's reading logic is unchanged; only the offset is recorded).
Test: `tests/test_table_finder_record.py::test_viewer_tables_shifted_continuation_page_gets_its_heading_and_date_cells_by_its_own_columns`
(k3 with page 2 drawn 40 pt right): nine rows recorded, page 2 header cells Date, Description, Withdrawals, Deposits, Balance each with its own
word id, every body row's date cell holds its date word ids, page 1 equals the unshifted output, page 2 quotes equal the unshifted ones. Fails
without the viewer change (index 2 `''` != `'Withdrawals'`). Unshifted S, W, k3 tests unchanged and passing.
Note: the offset is in the layout's own units (page 2 at 40 pt gives 80), so the test doesn't hard-code the number.

## CR1-2 (MINOR): provenance of a corrected tax-form box by bare number
`provenance._tax_box` (new, shared with `_saved_locator`) resolves a field to its box; `provenance_for` then looks corrections up under the
canonical `FORM box N` name. Test: `tests/test_provenance.py::test_a_corrected_tax_form_box_answers_as_an_override_by_its_number_and_by_its_printed_name`
(before the correction both answer extracted; after it `1` and `1099-INT box 1` answer override with the same override; another box and a header
field have none). Fails against HEAD's provenance.py.

## Changed files
src/home_manager/documents/table_engine.py, src/home_manager/finance/statement_tables.py, src/home_manager/finance/provenance.py,
tests/test_table_finder_record.py, tests/test_provenance.py. No change to spec, contract, plan, progress, approvals, docs or baseline.json.
Open issues: none. (docs/ describes engine tables; the new `offsets` field is not documented there: out of scope for this worker.)
