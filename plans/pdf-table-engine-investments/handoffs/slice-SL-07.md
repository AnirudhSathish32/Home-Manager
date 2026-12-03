```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 364fd2447d639de6d3de5c6e7c2e85f583000d37
end_head: d7b870c   # the code commit; the handoff commit follows it
commit: d7b870c
changed_files:
  - src/home_manager/finance/provenance.py
  - src/home_manager/finance/investments.py
  - src/home_manager/app/static/investments.js
  - src/home_manager/app/static/receipt.js
  - src/home_manager/app/static/document_v2.js
  - tests/test_investment_engine_record.py      # SC-181 steps 1-2, SC-176 step 5 (server), split-file parts
  - tests/test_investment_engine_browser.py     # new: SC-176 step 5, SC-181 step 3, notes
checks:
  - command: '.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc181 or sc176_step5" -q'
    exit_code: 0   # 5 passed
  - command: ".venv/bin/python -m pytest tests/test_provenance.py tests/test_investments.py -q"
    exit_code: 0   # 49 passed
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_investment_engine_browser.py tests/test_investments_v2_browser.py tests/test_document_v2_browser.py -q"
    exit_code: 0   # 16 passed (the known date-dependent document test passed today)
  - command: ".venv/bin/python -m pytest tests/test_investment_engine_record.py tests/test_investment_corrections.py tests/test_statement_assets.py tests/test_investment_confirmations.py tests/test_ui_parity.py -q"
    exit_code: 0   # 111 passed, 9 skipped (opt-in browser)
  - command: ".venv/bin/python -m ruff check src tests/test_investment_engine_record.py tests/test_investment_engine_browser.py"
    exit_code: 0
  - command: "mutation probes (not committed; files restored and diff-checked): investments.js price_text branch reverted; Find on a holding without its lines"
    exit_code: 1   # test_sc176_step5 browser and test_sc181_step3 browser failed in both
escalations: []
```

# SL-07 handoff: evidence, Find and the printed price on the pages

## What changed
- **`finance/provenance.py` (P8).** `investment_part(run, value)` picks the run's part for a value: for a split file the segment whose publication entry is this value (an account's value row) or this value's account (a holding's), else the whole result; it also returns that part's holdings by `holding_id` (SL-03 writes it into the normalized entry). For `investment_valuation`, `field` defaults to `value`; for an account's value row `value` aliases the part's `header.ending_value` and `summary_cell_evidence["ending_value"]`, so the part's own ending anchor is cited (account 2222 cites `5,250.00`, never `18,000.00`). A holding's value row, and a `holding` record (via its newest statement value row with a run, `statement_value_of`), cite the holding's `locator.line_ids` (row line, then joined lines, in order) and, for `value`/`quantity`/`price`/`cost_basis`, its `locator.cells[field]` word. A holding with no reading value row (hand-entered, quote) has no lines and no cells. Corrections still filter by the `field` given, unchanged.
- **`finance/investments.py`.** `Investments.valuation(id)` adds `holdings` (`[{holding_id, value_id, name, value (server money), price_text}]` for that account and date, in the reading's printed order, from the same part) and `notes` (the part's `normalized["notes"]`; empty for a holding value row).
- **`investments.js`.** The price cell shows `holding.price_text` as sent when present, else today's money cell. Nothing else on the page changed, and the value trace is untouched (FR-188, G8).
- **`receipt.js`.** `renderInvestmentRecord(target, publication, path, findSource)`: Find beside the Value (`aria-label` "Find value in the source"), a small holdings table (name, the server's value, Find per holding, `aria-label` "Find NAME in the source"), and the notes in the existing `ul.doc2-notes` ("Notes from the reading"). Reused `table-wrap`, `ledger-rows`, `source-link`, `link-button`, `amount()`: no new CSS, tokens, fonts or assets. The printed price is not shown on the document page.
- **`document_v2.js`.** `doc2Other` defines `findSource(url, label, withLines)` (the provenance-to-highlight path of `doc2Fields`, `citedTargets`, `state.viewer.highlight`) and passes it to `renderInvestmentRecord` for both call sites. The ending value lights the cited word only; a holding lights its lines plus the cited word.

## Tests
`tests/test_investment_engine_record.py` (6 new): SC-181 step 1 (lines y 480 then y 468 in order, value/quantity/price/cost basis cells' words `3,573.56`/`152.347`/`23.4567`/`3,600.00`; `holding` and `investment_valuation` give the same document), step 2 (the cited word is `18,000.00` with right edge r 440, never Year to Date's; same by default), IN-MULTI (account 2222 cites `5,250.00` on page 3 and its own holding, account 1111 `18,000.00` on page 2), a holding with no reading has no evidence, SC-176 step 5 server side (`Investments.get` sends `23.4567`; `valuation` holdings in printed order with server money and notes = the run's notes), and a split file's holdings/notes are each account's own. `tests/test_investment_engine_browser.py` (new, 3): SC-176 step 5 (Investments page shows `23.4567`, not `23.46`; an ordinary price keeps its money cell), SC-181 step 3 (Find on SYBX lights `3,573.56` and `ADMIRAL`, no other holding's value; Find on the ending value lights exactly `18,000.00`), and the notes list (equals the server's notes; absent when there is none; no `23.4567` on the document page).

## Decisions to check
1. **`field` default.** For `investment_valuation` records `field=None` now means `value` (it cited nothing before). Correction filtering still uses the field as passed.
2. **Value display.** The server's money text in this app is `10,000.00 USD`; the tests assert that, not `$`.
3. **`holding` record verification** (`verification_of`) still reads the holdings row (`verified`), not its value row's review status; not asked for by FR-192, left as it was.
4. **Docs.** `docs/ui.md` describes no changed component, so it is untouched; docs are SL-09.
5. SC-181 step 1's "y 480 and y 468" is asserted through the lines' text order and the word box (y 470–490), not by raw y of both lines.

## Open issues (not this slice)
- The 19 split/paystub-split migration-085 failures from the SL-06 handoff are unchanged and untouched here.
- `docs/open-work.md` and `progress.yaml` were not touched.

## Narrative
Provenance had no investment evidence: the run's header cites `ending_value`, not `value`, a holding had no run, and a split file's second account read part 0. The slice picks the part by publication id or account, reads the holding's saved locator (which SL-04 already stored with cells and `holding_id`), and exposes holdings and notes on `valuation`. The page only passes the server's words to the existing viewer highlight and shows the server's price text; no money is computed in JS. No helper subagents, no escalations.
