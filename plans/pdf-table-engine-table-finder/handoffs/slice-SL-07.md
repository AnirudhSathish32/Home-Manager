---
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 1ba9350dcc488be8a3223466f6f1dbf7dea06d22
end_head: "the handoff-only commit that follows the SL-07 code commit (see git log)"
commit: "bc91cbb68c0f589939f76ed7b02810ae5b374662"
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_sites.py tests/test_table_finder_unchanged.py -q"
    exit_code: 0   # 38 passed (25 sites + 13 guard), 13m07s. The sites file's import order was then fixed (ruff I001, mine) and `pytest tests/test_table_finder_sites.py -q` re-run: 25 passed.
  - command: '.venv/bin/python -m pytest tests/test_table_finder_record.py -k "sc196 or reimport" -q'
    exit_code: 0   # 3 passed
  - command: ".venv/bin/python -m pytest tests/test_pdf_imports.py tests/test_provenance.py -q"
    exit_code: 0   # 167 passed
  - command: ".venv/bin/python -m ruff check tests/test_table_finder_sites.py tests/test_table_finder_record.py"
    exit_code: 1   # one I001 in tests/test_table_finder_record.py (import order); pre-existing, noted in SL-02 and SL-06. sites.py is clean.
escalations: []
changed_files:
  - tests/test_table_finder_sites.py   # new
  - tests/test_table_finder_record.py  # SC-196 and re-import tests appended; two imports added (evidence_lines, text_index)
failures_vs_baseline: none (no failure in any run; nothing from baseline-failures.txt appeared)
src_changes: none
---

# SL-07: reading-site scanner (SC-199) and saved-evidence continuity (SC-196, re-import)

No STOP. The scanner found **no unexpected hit**: every read of the printed grid in `src/`, `scripts/`, `evals/` is in P7's allowlist. `src/` is untouched.

## One stale P7 entry (reported, not silently dropped)
P7 lists `documents/pdf_reader.py` (whole file) under **reader**. It has no reading-pattern hit (its `vision_tables` imports and `restore_text_tables` match none of P7's patterns), so P7's "each entry has at least one hit" rule would fail on it. I left it out of the committed allowlist and put a comment saying so in `tests/test_table_finder_sites.py`. If you want it kept, the stale-entry check needs a "whole file, may be empty" flag; I did not add one. The other P7 entries all have hits. The two entries P7 says to list only if the regex still matches (`extraction.anchor_paystub.named`, `ExtractionService.read`'s `== "pay_engine"`) have no hit and are not listed, as P7 says.

## The scanner (`tests/test_table_finder_sites.py`)
`hits(path, text)` -> `[(function, line, pattern, code)]`. Python: `ast` for docstring ranges and for the innermost `def` (qualified `Class.method`, `outer.inner`, `<module>`), `tokenize` for `#` comments. JS: `//` tails and `/* */` removed outside strings; enclosing function = nearest preceding `function name(` or method `name(...) {` line. Patterns are P7's, verbatim in effect. Files: `src/home_manager/**/*.py` (not `vendor`), `app/static/*.js`, `scripts/*.py`, `evals/**/*.py`.

Allowlist as committed, `(file, function) -> category` (paths under `src/home_manager/` unless shown):

| Site | Category |
|---|---|
| `documents/pdf_layout.py` (whole file) | reader |
| `documents/layout_context.py` `native_page`, `project_page`, `evidence_lines`, `evidence_tables`, `viewer_context` | lines (FR-203) |
| `documents/extraction.py` `units` | lines (FR-203) |
| `finance/paystub_tables.py` `PageMap.__init__` | cell identity |
| `documents/table_engine.py` `read_page` | cell identity |
| `finance/statement_tables.py` `Reader.__init__` | cell identity |
| `finance/pdf_import.py` `<module>` (imports), `native_rows`, `structure` | old reader (D4) |
| `scripts/statement_diagnose.py` `<module>` | old reader (D4) |
| `finance/pdf_import.py` `as_analysis`, `other_top` | import display (OD-5) |
| `app/static/trace.js` `showPage`, `highlight` | find |
| `app/static/receipt.js` `citedTargets` (hit: `-layout-table-`), `ledgerRows`, `paystubBreakdown` (hits: `pdf_text` comparison) | find |
| `app/static/document_v2.js` `doc2Fields`, `doc2RowSources`, `doc2Other` | find |

Tests (25): every hit is allowlisted with a category; no entry is stale; no entry (and no hit) in `native_values.py`, `reasoning.py`, `app.js`, `ui.js`, `finance.js`, `trace.js` `render` (trace.js's only hits are `showPage` and `highlight`), and `extraction.py`'s only entry is `units`; the file list covers what it should; SC-199 step 4's self-test (`for t in page.layout.tables: amount = t.cells[0].text` in a function not on the list is reported with its function and line, nothing written to `src/`); one parametrized self-test per pattern and for innermost-function naming; docstrings, comments and non-reads are not hits; JS functions, methods and comments.

## SC-196 / re-import (`tests/test_table_finder_record.py`, appended)
Expected values are the committed baseline's CH-5 (evidence links, request line ids) and CH-7 (ids -> word ids), not the code's output.
- `test_sc196_a_statement_recorded_by_the_previous_version_...`: S recorded under `EXTRACTION_VERSION = typed-extraction-v60-investment-engine`. Step 1: `financial_evidence_links` equal CH-5's; every id its locators and saved result name resolves through the saved layout to CH-7's word ids (all non-empty). Step 2: `/api/provenance/transaction/{s2}` = page 1, CH-5's `line_ids` / `cell_ids` (all `page-1-layout-table-1-row-…`), quote `09/18 <s2> 0.02 0.38`. Step 4: the requests' line ids equal CH-5's; every grid row is one line `{table.id}-row-{n}` whose cells join with ` | `; the text index finds `PAYROLL SYNTH WORKS` in the passage holding `page-1-layout-table-1-row-4`, and `document_lines` returns that row's text.
- `test_sc196_a_receipt_recorded_by_the_previous_version_...`: RC-ONLINE likewise. Step 1 as above; step 3: `/api/provenance/receipt/{id}` = CH-5's receipt link lines, page 1, quote; `field=subtotal` = the saved `summary_cell_evidence.subtotal` cell; the first item's saved locator cells resolve to CH-7's word ids. Step 4 as above.
- `test_reimport_s_imported_through_pdf_import_then_again_...`: S previewed, imported (5 inserted), previewed again (5 `already_recorded`, 0 new), imported again (0 inserted, 5 duplicates); preview table ids, row keys, `cell_ids`, `line_ids` and the saved locators equal CH-6's old-reader capture; the transaction count stays 5.

Notes on choices:
- **Walking the saved result for CH-7 skips its top-level `engine_tables` key** (added by SL-04, guard category (g), absent from the baseline); without that the new key's header row ids appear as extra names.
- **"RC-ONLINE's first item" through the API:** `/api/provenance/` serves `receipt`, not `receipt_item`, so the first item is checked through its saved locator resolved via the layout, and the receipt itself through the API.
- A second PDF import writes a second `financial_evidence_links` row per duplicate (existing behaviour, 10 rows after two imports of 5); the test asserts they name the same cells rather than a count of 5.
- **SC-196 step 5 (browser, Find from s2)** is not in this slice's scope (`test_table_finder_browser.py`, opt-in); not run or added.

## Open issues
- The `pdf_reader.py` stale entry above, for the orchestrator.
- Pre-existing ruff I001 in `tests/test_table_finder_record.py`.
- `docs/open-work.md`'s uncommitted edit is untouched and unstaged.
