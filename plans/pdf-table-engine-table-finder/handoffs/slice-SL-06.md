---
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 7ff5f3df1593ac042bdf1b5d43a7929de038b973
end_head: "the handoff-only commit that follows the SL-06 code commit (see git log)"
commit: "see git log: the commit 'pdf-table-engine-table-finder: SL-06 Find on a confirmation trade ...'"
checks:
  - command: '.venv/bin/python -m pytest tests/test_table_finder_record.py -k "confirmation_provenance or sc195 or sc191" -q'
    exit_code: 0   # 7 passed
  - command: 'RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_table_finder_browser.py -k sc195 -q'
    exit_code: 0   # 1 passed
  - command: ".venv/bin/python -m pytest tests/test_provenance.py tests/test_investment_confirmations.py tests/test_investments.py tests/test_tax_lots.py -q"
    exit_code: 0   # 55 passed
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_document_v2_browser.py tests/test_record_components_browser.py -q"
    exit_code: 0   # 13 passed
  - command: "node --check src/home_manager/app/static/receipt.js; node --check src/home_manager/app/static/document_v2.js"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src tests/test_table_finder_browser.py tests/test_table_finder_record.py"
    exit_code: 1   # one I001 (import order) in tests/test_table_finder_record.py: the repo's tests don't follow isort; the same finding was noted in SL-02's handoff. `src` is clean.
escalations: []
changed_files:
  - src/home_manager/finance/provenance.py
  - src/home_manager/app/api.py
  - src/home_manager/app/static/receipt.js
  - src/home_manager/app/static/document_v2.js
  - docs/ui.md
  - tests/test_table_finder_record.py
  - tests/test_table_finder_browser.py
screenshots: /tmp/sl06/{before,after}/cf-grid-record-{1440,390}-{light,dark}.png   # uncommitted; "after" also holds the Tables-tab images of the same test
---

# SL-06: Find on a confirmation trade, and tax-form box provenance

No STOP. No existing test failed; no baseline failure appeared in these files.

## What changed
- `finance/provenance.py`: `TABLES["confirmation"] = "investment_confirmations"`; `confirmation_part(run, row)` (the run's saved `normalized.trades`, or for a split file the segment whose publication entry has `record_type == "investment_confirmation"` and the row's id); `_saved_locator` answers a confirmation (`trade-N`, or none for every trade's lines in order without repeats; any other `field` is `ValueError("Ask for one trade as trade-N.")`, the API's 400) and a tax form's box. `_extraction` returns early with the saved locator's lines, first quote and page of the first line, in the record's own `document_id`, with no `cells`, so no grid is read. A trade past the end gives lines `[]`, quote and page None.
- Tax form (the orchestrator's addition, SC-191 step 4): `field` equal to a saved box's number (`2a`) or to the correction's name (`1099-DIV box 2a`) answers from that box's `tax_form_boxes.locator_json`. For TX-1099 box 2a: page 1, lines `["page-1-layout-table-1-row-3"]`, quote the row's text. A field that is not a box (`payer`) takes the old header path unchanged. Boxes resolve one for one from saved data (`tax_form_boxes` rows keep `locator_json`); where two forms share a box number the first saved one answers (use the `FORM box N` name to choose).
- `app/api.py`: the route's `Literal` gains `"confirmation"`. Nothing else.
- `receipt.js` `renderConfirmationRecord(target, publication, findSource = null)`: each trade's `dd` gets `" "` and `button.link-button` "Find" (`type=button`, `data-trade="N"`, `aria-label` `Find trade N (<name>) in the source`), which calls `findSource('/api/provenance/confirmation/{id}?field=trade-N', 'trade N')`. `document_v2.js` passes `findSource`. The existing `findSource` lights `cited.lines` (no cells), or writes "No source line is cited for trade N.". No `style.css` change, no new token/class/colour/layout (the investment value's Find is the precedent).
- `docs/ui.md`: a **Purchase confirmations** bullet in "The document page" (beside Statements) and the `confirmation` type and tax-form boxes in "What's built" **Provenance**. Headings unchanged.

## One-for-one match (STOP check)
`publish_confirmation` inserts one `investment_events` row per `record["trades"]` entry in order, and `confirmation_view` lists them `ORDER BY e.id`. The test asserts on CF-GRID that the events' (note, amount) equal the saved trades' (name, amount_minor), and that `/api/investments/confirmations/{id}` lists the same trades.

## Tests
- `tests/test_table_finder_record.py`: `test_sc191_step_4_the_api_answers_box_2a_from_the_boxs_saved_locator` (both field names, box 1a cites its own lines, `payer` still answers, the saved-locator assertion stays in the sc191 test); `test_confirmation_provenance_a_trade_answers_from_its_saved_locator` (trade-1, trade-2, trade-3 `[]`, no field, `trade-0`/`value`/`trade-01`/`trade-x` 400, unknown id 400, non-integer id 422); `..._a_verified_confirmation_read_by_the_previous_version_answers_from_its_own_run` (SC-197: kept as reviewed, answers from the first run); `..._confirmation_part_picks_the_segment_...` (synthetic two-segment run). These use the `env` fixture (the real API) with `Filed`.
- `tests/test_table_finder_browser.py` sc195 extended: Record tab on CF-GRID: one Find per trade with its `aria-label`; trade 1 selects the 10 titled polygons; trade 2 its own row's words; Tab goes Find 1 → Find 2 (after the trade's text, `outline-style: solid`); at 1366×768 Confirm in view and no horizontal scroll; at 390 no horizontal scroll. The existing locator and `doc2.viewer.highlight` checks stay.

## Screenshots (scratch, uncommitted; `ui_shots.py` has no confirmation in its seed)
Before (START_HEAD JS, same test, taken before the Find assertions): `/tmp/sl06/before/cf-grid-record-{1440,390}-{light,dark}.png`. After: `/tmp/sl06/after/cf-grid-record-...` (same names). I viewed 1440 light and 390 dark of both. After: "Find" in accent beside each amount; at 390 it sits on the amount's line, no overflow. (The 390 full-page image shows the pinned decision bar over the record's top in both before and after, an artefact of full-page capture.)

## Open issues
- The pre-existing ruff I001 in `tests/test_table_finder_record.py` (import order) remains.
- `docs/open-work.md`'s uncommitted edit is untouched and unstaged.
