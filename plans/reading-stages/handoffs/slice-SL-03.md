```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: d177742
end_head: 5583e09      # the code commit; this handoff is committed on top in a separate commit
commit: 5583e09
changed_files:
  - src/home_manager/documents/layout_context.py       # native_page, project_page, evidence_*, context_tables over shared pages; HANDOFF_VERSION; vision_tables_of
  - src/home_manager/documents/receipt_service.py      # load (shared), get (never raises for conversion), new view
  - src/home_manager/documents/page_converters.py      # reading_unavailable (+ logger)
  - src/home_manager/documents/extraction.py           # run: pages_of + reading_unavailable right after read_result
  - src/home_manager/app/api.py                        # GET /api/receipt-runs/{id}: get -> view
  - tests/test_table_finder_sites.py                   # H2, SL-03 part: ALLOWED entry (layout_context.py, native_page) removed
  - tests/test_reading_stages_saved.py                 # new: SC-09 (x13 versions), SC-09.4/.5/.6/.6a/.7, CK-TYPE.6, SC-10, SC-10-V1
  - tests/test_reading_stages_unchanged.py             # new: SC-14.1 handoff items (-k handoff), CK-API.1/.2 (-k api)
  - tests/reading_stages_fixtures.py                   # appended only: baseline(), golden_part/item, handoff_pages, handoff_differences
  - plans/reading-stages/handoffs/slice-SL-03.md
  # docs/open-work.md, progress.yaml, .gitattributes, spec, contract, plan, approvals, tests/reading_stages_data/** untouched and unstaged/unchanged.
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_saved.py tests/test_shared_page.py -q"
    exit_code: 0     # 84 passed, 0 failed (47 saved + 37 shared page)
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k \"handoff or api\" -q"
    exit_code: 0     # 13 passed, 0 failed
  - command: ".venv/bin/python -m pytest tests/test_layout_consumers.py tests/test_text_index.py tests/test_pdf.py tests/test_api.py tests/test_document_groups.py tests/test_vision_indent.py tests/test_paystub_cleanup.py tests/test_extraction.py tests/test_table_finder_sites.py -q"
    exit_code: 0     # 172 passed, 0 failed
  - command: "all 680 CH-1 generator cases (statement 200, bill/paystub/receipt/investment 120 each), handoff_differences vs ch1/<generator>.json.gz   # one-off script, not a test"
    exit_code: 0     # 680 read, 0 differences
  - command: "git diff --quiet 1f7ba56 -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check <changed src and test files>"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_bill_split.py tests/test_bill_engine.py tests/test_bill_engine_record.py tests/test_receipt_engine.py tests/test_pdf_imports.py tests/test_statement_rebuild.py tests/test_receipt_side_lines.py tests/test_paystub_engine_record.py tests/test_investment_engine.py tests/test_pdf_layout.py -q   # focused: existing tests that import the changed functions, outside the three commands"
    exit_code: 0     # 1339 passed, 0 failed
escalations: []
```

## Result

The handoff projection, the viewer context, search's `saved_lines` and the run's load path now read shared pages. `GET /api/receipt-runs/{id}` goes through the new
`ReceiptService.view`; every convertible reading returns exactly what `get` returned (CH-5 equal, CK-API.1/.2), an unconvertible one is a 400 naming the stage.

- **`layout_context.py`** (P5 rows): `native_page(page)` is `shared_of(page).eligibility == "eligible"`; `project_page` walks `blocks`/`layout_lines`/`row_ids`/cells (same
  `TextLine` and `SimpleNamespace` outputs, `word_ids` = a cell's `piece_ids`); `evidence_lines`, `evidence_tables`, `context_tables` run over `pages_of(evidence)`, and the
  model/pipe tables come back as `VisionTable` objects rebuilt by the new `vision_tables_of(shared)` from `shared_page.model_grids` (inverse of the converters' mapping; no
  `pdf_text` string appears in the file outside `viewer_context`'s source test and `project_page`'s `source="pdf_text"` tag, both already allowlisted). `viewer_context` and
  `citation_lines` are unchanged code; `saved_lines` is unchanged (it calls `read_result`, then `evidence_lines`). New `HANDOFF_VERSION = "handoff-1"`.
- **`receipt_service.py`**: `get` is now a thin wrapper of `load(run_id) -> (row, evidence)`. `load` builds `layout_context` for a `PDFResult` through shared pages and **leaves
  the key out on `ConversionError`**; it never raises for conversion, so the ~30 other callers (publish, enqueue, history, batch, reasoning, donations, manager) are unaffected
  (reviews.md pass-1 M2). `view` = `get` plus `pages_of(evidence)` for every reading with a result (PDF and image); `ConversionError` -> `reading_unavailable`.
- **`page_converters.reading_unavailable(run_id, exc)`**: one `log.warning("reading conversion failed run=%s stage=converter converter=%s version=%s")` (no message, no text) and
  `ValueError("This reading can't be shown: stage converter failed for reading <run id>.")`, which `app/api.py`'s existing `ValueError` -> 400 `{"detail": ...}` mapping returns.
- **`extraction.py`** (the `run` at the former `:5898`): right after `read_result(parse["result"])`, `pages_of(evidence)`; a `ConversionError` becomes `reading_unavailable(parse
  run id, exc)`, which the run's existing handler stores as its `error` (it is a `ValueError`): the extraction run ends `failed` naming the reading and the stage.
- **`app/api.py`**: only `receipt_result` changed (`get` -> `view`). History and `/api/receipts/{id}/extractions` untouched.
- **H2, SL-03 part**: removed `(documents/layout_context.py, "native_page")` from `ALLOWED`; the line that no longer hits is the old `native_page`'s
  `not page.layout.tables` emptiness test (old `layout_context.py:15`), now the converter's verdict. The guard test passes (25 passed); no other entry changed, `PATTERNS`
  unchanged in this slice. The other `layout_context.py` entries (`project_page`, `evidence_lines`, `evidence_tables`, `viewer_context`) still have hits.

## Tests

- `tests/test_reading_stages_saved.py`
  - SC-09.1 – .3 for each of the 13 versions: `GET`-shape row, `viewer_context`, `evidence_*`, `saved_lines`, `citation_lines`, per-page `native_page`/`project_page`, search hits and the Record with the fixed stub, each compared with `ch4.json` (bounded form);
  - SC-09.4 (row, folder and files unchanged after get/view/search/extract; no `raw-reply*`/`stage-record*` file — `stages.record`/`raw_replies` don't exist until SL-06, so "none"/`[]` is not asserted through them);
  - SC-09.5, .6, .6a (shared pages' lines/ids/tables/origins/producer/verdict; OCR has no polygon or confidence);
  - SC-09.7 (no migration added since `a445ff1`; skipped without git);
  - CK-TYPE.6 (a case of each generator, `handoff_differences` vs `ch1/*.json.gz`);
  - SC-10 and SC-10-V1: checkpoints 1 – 5 and the unchanged row/folder, beside a healthy reading (golden `get` equal, search, extract).
- `tests/test_reading_stages_unchanged.py -k "handoff or api"`: every 10th case of each generator, TP-U-OVL/-UNI/-DEG, TP-V and MX-1, the synthetic eval PDFs (handoff items vs
  CH-1); CH-5 (`GET` per reading kind, history, Settings, unknown run) equal, with no key naming a stage or raw reply; `view` equals `get` for the 13 saved readings.
  (The full 680 cases were also compared once by a script: 0 differences.)
- Helpers appended to `tests/reading_stages_fixtures.py`: `baseline()` imports `reading_stages_baseline` as a module and puts `table_finder_baseline.capture` back (the script
  replaces it at import, which would leak into other tests), `handoff_pages` and `handoff_differences` (the handoff items of a CH-1/CH-4 capture, **without** `PageView`, so
  SL-04's `PageView(SharedPage)` doesn't break these tests; the baseline script's own `page_view` is the engines' and will be stale after SL-04, as it is a once-run script).

## Judgement calls (none changes a requirement)

1. **SC-10 corruptions.** SC-10: a layout issue code no reader ever wrote (`zqx_unknown_issue`, coverage `needs_review`), which `PDFResult` accepts and the PDF converter
   refuses (plan P2). SC-10-V1: the plan's example (a table cell citing a missing line) can't be built: `ReceiptResult` validates saved tables against their lines on load
   (`verify_saved_tables`), so no table that loads is refused by the grid. The corruption is a `parser_version` string no writer ever saved
   (`receipt-vision-v99-unknown`); `ReceiptResult.parser_version` is a free string and `convert_saved_image` accepts the twelve known versions only (plan P3). The row's
   `parse_runs.parser_version` stays `receipt-vision-v7-indent`.
2. **CK-TYPE.6 is in `tests/test_reading_stages_saved.py`**, not `test_shared_page.py`: that file is SL-02's existing file and not on the SL-03 row's list, and the contract's
   traceability puts SC-09/SC-10 and the handoff items in the saved/unchanged files.
3. **`evidence_lines` converts through `pages_of(evidence)` (one conversion per page, keyed by the reading's version)**, so `evidence_lines`, `evidence_tables` and
   `context_tables` share one cached conversion per page; `native_page(page)` on a bare page converts with `saved_version=None` (a second, cached, entry). Output is identical.
4. **`load`** is a new public method of `ReceiptService` (the shared body of `get` and `view`); `get`'s signature and return are unchanged.
5. **A conversion failure in `get` is silent** (no log; the key is omitted); the log line comes from `view` and the extraction run. `get` has ~30 callers and would otherwise
   log on each.
6. SC-10.1 builds the extraction through `reading_stages_baseline.record` with a stub; the run fails before any reasoning request (asserted: no requests).

## What SL-04 should expect

- `native_page(page)` already costs a `shared_of(page)` call; engine gates in SL-04 can use `shared_of(page).coordinate_system is not None` directly.
- `tests/reading_stages_baseline.py` `page_view` (`PageView(page.layout)`) and the `table_engine.read` etc. captures will need the new `PageView`; the SL-03 tests don't call them.
- `evidence_tables` etc. now require every page of an evidence object to be convertible (`ConversionError` otherwise); an existing test that fakes pages with a
  `SimpleNamespace` lacking `layout`, `lines`, `vision_tables` or `method` will fail at `shared_of` (none did in the SL-03 regression list).

## Open issues for the orchestrator

1. `.gitattributes` still lacks the `-text` rule for `tests/reading_stages_data/**` (SL-01's open issue 1, SL-02's issue 1); not in this slice's file list.
2. `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified; I did not touch or stage either.
3. SC-09.4's "`stages.record` is none, `stages.raw_replies` is `[]`" is covered by "no such file in the run folder" only; SL-06 should add the function-level assertion for the 13 readings.
