---
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 53fb7d4e1d6583d0e9afd2121e3561abfb7b5686
end_head: 8b80627   # plus the handoff-only commit after it
commit: 8b80627
checks:
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_table_finder_browser.py tests/test_document_v2_browser.py tests/test_paystub_engine_browser.py -q"
    exit_code: 0   # 17 passed (3 new + 14 existing). The brief said 27 passed on START_HEAD for the existing files; this command collects 14 existing tests, so the "27" was a different count.
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py -k \"sc194 or sc195\" -q"
    exit_code: 0   # 6 passed
  - command: ".venv/bin/python -m ruff check tests/test_table_finder_browser.py"
    exit_code: 0
  - command: "node --check src/home_manager/app/static/trace.js; node --check src/home_manager/app/static/document_v2.js"
    exit_code: 0
escalations: []
changed_files:
  - src/home_manager/app/static/trace.js
  - src/home_manager/app/static/document_v2.js
  - tests/test_table_finder_browser.py   # new
  - tests/test_document_v2_browser.py    # the one contract edit
---

# SL-05: the Tables tab lists the engines' tables

## What changed
- `document_v2.js`: `doc2Extraction` passes `[...pay_tables, ...engine_tables]` to `setEngineTables`. The empty-run path still passes `[]`.
- `trace.js` (P6):
  - `render` no longer reads `layout_context.tables`. The tab lists the engine tables, then the vision tables of pages with no engine table.
  - The `native` branch is gone (caption "From PDF text positions", the native find-cell, `rowSpan`/`colSpan`). Every engine table is captioned `Page N · Table k · Read from the printed columns`, with find-cells as the pay table had.
  - `PAY_ROLES` became `ROLE_LABELS`: the nine pay labels verbatim, plus charge, line_total, unit_price, quantity, price, value, cost_basis, gain, in, out, signed, balance, date and description. Every header cell with a role in `table.roles[position]` gets `data-role`, and a `.sv-role` line only when the role has a label. The lookup uses the position, which works for the string keys of the saved result.
  - Row "Source" buttons now always select the Text tab, because there is no native table any more.
  - Empty tab (G7), in this order:
    1. Not read yet gives today's message.
    2. `vision_table_invalid` gives today's message. `pdf_table_ambiguous` no longer counts.
    3. An `embedded_text` page with no layout gives the Read-again message.
    4. Any `embedded_text` page (with layout) gives `No table was read from the printed columns on this page. The extracted text is available in Text.`
    5. Otherwise (a scan) gives "No reliable table structure was found…".
  - I kept today's order of rejected before Read-again; the plan lists them the other way round. The two don't co-occur in practice.
- No `style.css` change: no new token, class or rule (the existing `.sv-table`, `.sv-role`, `.sv-guesses` and `.link-button` are reused). Neither skill proposed anything forbidden by docs/ui.md "Screen rules" (no CDN asset, framework or build step).
- `tests/test_table_finder_browser.py` (new, opt-in):
  - SC-194 steps 3 – 5 and 7 on BL-UTIL, RC-ONLINE, IN-BROK and S, recorded in one served library:
    - captions, `data-role` per header cell against the run result's `roles`, `.sv-guesses li` against the result's guesses, every non-blank cell a `Show <quote> on PDF page 1` button, and the first amount cell of the first body row lighting exactly its words;
    - a scanned page's vision table keeps `Page 1 · Table 1 · Reported by vision`.
  - SC-195 steps 1 – 3 on CF-GRID: the message before and after extraction with no `table.sv-table`, the trades' saved `line_ids`, the row's 10 words, and `highlight([page-1-layout-table-1-row-1])` selecting 10 polygons with those titles.
  - SC-196 step 5: S recorded with the previous-version double; Find on s2 lights the words CH-7 resolved for its locator ids.
  - SC-194 step 6 (the pay stub's tab) stays in `test_paystub_engine_browser.py::test_sc71…`, unchanged and passing.
  - Screenshots are saved when `TABLE_FINDER_SHOTS=<folder>` is set.
- `tests/test_document_v2_browser.py::test_native_pdf_cells_highlight_transformed_words_and_keep_original_text`, edited only as the contract states:
  - Page 1's Tables tab now asserts no `.sv-table` and the FR-207 message.
  - The "Show 2000.00" highlight became a layout-line highlight of page 1's first line (the contract allows the highlight steps to move or drop).
  - The page 2 steps are unchanged.

## Screenshots (scratch, not committed; the ui-redesign skill commits none)
`ui_shots.py` seeds its own household and cannot open a document's Tables tab or seed these documents, so the browser test saved them (fallback in the plan row). Each is 1440 and 390, light and dark, full page.
- Before (START_HEAD code, same test): `/tmp/sl05/before/{bill,statement,cf-grid-tables-read,cf-grid-tables}-tables-{1440,390}-{light,dark}.png` (16 files). The bill and statement show "From PDF text positions"; CF-GRID shows its printed grid.
  - The `cf-grid-tables-*` before images show the pre-extraction state. A stale-route issue in the first run was fixed (the test now reloads), so only the `-read` ones are reliable "before" for CF-GRID.
- After: `/tmp/sl05/after/` (same names): `Read from the printed columns` captions, the roles under the headings and the one message on CF-GRID. I viewed bill 1440 light, statement 390 dark and CF-GRID 1440 light and 390 dark; no horizontal overflow or page errors. The `ui_shots.py` `HORIZONTAL OVERFLOW` print is not available, but the browser tests assert no page errors, CSP violations or outside requests.

## Open issues
- At 390 the `Tables` tab label is clipped ("Tal") by the "Original preserved" chip. This is in the before images too (pre-existing, not this slice).
- `tests/test_document_v2_browser.py:426` has an existing ruff I001 (import order in `_newer_reading`). It is not touched here.
- `docs/open-work.md`'s uncommitted edit is untouched and unstaged.
