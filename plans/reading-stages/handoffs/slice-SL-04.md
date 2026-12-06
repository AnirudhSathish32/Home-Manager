```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 05ac2e6
end_head: 8a21d8b   # the code commit; this handoff is committed on top in a separate commit
commit: 8a21d8b
changed_files:
  - src/home_manager/documents/table_engine.py        # PageView(SharedPage), read_pages, ENGINES_VERSION, read_page on shared pages
  - src/home_manager/documents/charge_tables.py       # read over pages_of
  - src/home_manager/documents/pay_tables.py          # read over pages_of (imported through table_engine, see judgement call 3)
  - src/home_manager/documents/item_tables.py         # prepare/prepare_pages, read/read_pages, split_marks on pieces
  - src/home_manager/documents/holding_tables.py      # prepare, read, split_marks on pieces
  - src/home_manager/documents/extraction.py          # the engine gates, page sets and pay_layout_notes over pages_of
  - src/home_manager/documents/page_converters.py     # one line group: glyph_boxes None for a word with fewer characters than letters (judgement call 2)
  - src/home_manager/finance/pdf_import.py            # structure, as_analysis, other_top, last_fours, document_currency ...
  - src/home_manager/finance/statement_rows.py, statement_tables.py, receipt_tables.py, bill_tables.py, paystub_tables.py, investment_tables.py
  - scripts/statement_diagnose.py                     # PageView(shared_of(page)), printed_grids loop
  - tests/test_reading_stages_static.py               # new: CK-STATIC.1, .1a(i)(ii), .2, .3, .4, .5
  - tests/test_reading_stages_unchanged.py            # additions: -k "pdf or pageview or versions", SC-01.1 - .2, SC-01-V1, SC-14.2
  - tests/reading_stages_fixtures.py                  # additions only: fake_shared_page, shared_page_view, bounded_differences, internal_views, pdf_differences, record_differences
  - tests/test_table_finder_sites.py                  # H2, SL-04 part: two ALLOWED entries removed
  - tests/test_bill_engine.py, test_bill_engine_record.py, test_statement_rebuild.py, test_paystub_engine.py, test_receipt_engine.py,
    tests/test_table_engine.py, test_pdf_imports.py, test_investment_engine.py   # H1 (list below)
  - plans/reading-stages/handoffs/slice-SL-04.md
  # docs/open-work.md, progress.yaml, .gitattributes, spec, contract, plan, approvals, tests/reading_stages_data/** untouched and unstaged.
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0     # 11 passed, 0 failed
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k \"pdf or pageview or versions\" -q"
    exit_code: 0     # 29 passed, 0 failed, 7 deselected (run on the final tree)
  - command: ".venv/bin/python -m pytest <the SL-04 row's 25 engine/finance/extraction test files> -q"
    exit_code: 0     # 3689 passed, 0 failed, 120 skipped (final tree, 54 min). An earlier run of the same list had 4 failures, all fixed, see "Failures found on the way"
  - command: "all 680 CH-1 generator cases (statement 200, bill/paystub/receipt/investment 120 each): pdf_differences vs ch1/<generator>.json.gz   # one-off script, not a test"
    exit_code: 0     # 680 read, 0 differences (run twice: before and after the last src change; both runs 0 differences)
  - command: "git diff --quiet 0b8cdce -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src scripts <changed tests>"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_shared_page.py tests/test_reading_stages_saved.py tests/test_table_finder_sites.py -q   # SL-02/SL-03 files, after the page_converters change"
    exit_code: 0     # passed (run together with test_paystub_engine.py and test_pdf_imports.py: 488 passed, 1 failed = the static test's own import check, fixed after)
escalations: []
```

## Result

Every engine, the seven finance layers and `documents/extraction.py` now read the shared page; none reads a `PDFLayout`. `PageView` takes a `SharedPage` and raises
`TypeError` for anything else. No recorded output differs from the reference data.

- **`table_engine.py`**: `PageView(page: SharedPage)` computes `box`, `baseline`, `size`, `rows`, `row_of`, `line_of` from `pieces`, `to_preview`, `text_size`, `layout_lines` with
  today's expressions; `self.page` replaces `self.layout`. `read_page(number, shared, previous)` takes cells from `printed_grids(shared)` and `piece_ids`. `read(result, …)` is now
  `read_pages(pages_of(result), …)`; a page is read when `coordinate_system is not None`. New `ENGINES_VERSION = "table-engines-1"`.
- **`item_tables`**: `read_pages(shared, keep, prepared_pages)` and `prepare_pages` (P7's shadow path), with `read`/`prepare` delegating. `split_marks` (here and in `holding_tables`)
  cuts a word at `piece.glyph_boxes[:cut]` / `[cut:]`; `len(word.character_indexes)` became `len(piece.glyph_boxes or ())` (same test, same result). `charge_tables.read`, `pay_tables.read`,
  `holding_tables.read/prepare` take the shared pages of the result.
- **Finance layers** (P5 table): `native_page(page)` gates became `page.eligibility == "eligible"`; `page.method == "embedded_text" and page.layout is not None` became `page.coordinate_system is not None`
  (or `page.source.path == "pdf"` where the old test was the method alone, e.g. `laid_out`, the scanned-page issue); `layout.lines/words/raw_text/issues/tables` became
  `layout_lines/pieces/text/position_review/printed_grids(...)`; `cell.word_ids` of a grid cell is `piece_ids`; `native_rows(table: Grid, …)` (`row_count`/`column_count`). `PageMap` calls `shared_of(page)` first
  and still accepts a `PDFPage`. `extraction.py`: the six `PageMap` gates, three engine gates, four page sets and `pay_layout_notes` (`position_review == "columns_only"`).
- **`scripts/statement_diagnose.py`**: its `PageView` calls and the `layout.tables` loop moved to `shared_of(page)` / `printed_grids(...)`.
- **H2, SL-04 part**: removed `(pdf_import.py, <module>)` (its only hit was the `PDFTable` import, old `pdf_import.py:21`) and `(pdf_import.py, native_rows)` (its only hit was the `PDFTable` annotation, old `:288`, now `Grid`). `PATTERNS` unchanged.
  No new hit at an unlisted site: every new `printed_grids(` call is in a function already listed (`structure`, `as_analysis`, `other_top`, `read_page`, `Reader.__init__`, `scripts/statement_diagnose.py`).
  I avoided a `"pdf_text"` comparison in the finance modules (the guard's pattern) by testing `page.source.path == "pdf"`.

## H1: existing-test lines edited (argument expression or fake object only)

Line numbers are those the plan gives (b98b017). `PageView(...)` argument became `shared_of(<page>)`; `view.layout.words` became `view.page.pieces`.
- `test_bill_engine.py:144` (`PageView(shared_of(reader("BL-RENT").pages[0]))`), `:280`
- `test_statement_rebuild.py:72, 80, 99, 169, 188`
- `test_paystub_engine.py:110, 154, 171, 344`
- `test_receipt_engine.py:164, 548`
- `test_table_engine.py:109, 119, 129, 171, 181, 190, 465, 777` (PageView) and `:110, 112, 781` (`view.layout.words` → `view.page.pieces`; 781 is an `assert` line whose only change is that read)
- `test_pdf_imports.py:833`
- `test_investment_engine.py:137, 314, 562`
- `test_bill_engine_record.py:1009-1010`: the fake page is `fake_shared_page(position_review="columns_only")` (new helper in `reading_stages_fixtures.py`: a minimal valid `SharedPage`); the fake evidence also gains `parser_version="pdf-pages-v4-indent"`, because `pages_of(evidence)` reads it.
- **Additions the edits force, not listed in P12:** one `from home_manager.documents.page_converters import shared_of` line in each of the eight files above that call it, `from reading_stages_fixtures import fake_shared_page` in `test_bill_engine_record.py`, and in `test_bill_engine.py` the line `layout = fx.layout(reader("BL-RENT"), 1)` (old `:143`) deleted, since after the edit it was an unused variable (ruff F841).
- The re-grep of `tests/` for `.layout.` reads on a view found only `test_table_engine.py:110, 112, 781` (listed). Other `page.layout.*` reads in tests are on a `PDFResult` page, not a view, and still work. `tests/receipt_engine_baseline.py:53` left as it was.
- No assertion changed. `test_reading_stages_static.py` `test_ck_static_5…` checks this against `b98b017`: the changed files are exactly the plan's list, and an `assert` line differs only in a `PageView(...)` argument or `view.layout.words`.

## The all-680 comparison

`pdf_differences` (in `tests/reading_stages_fixtures.py`) builds everything `base.capture_pdf` captured at b98b017 (saved result, per-page method/line ids/`native_page`/`project_page`/`PageView` rows, baselines, boxes, `size`, `row_baseline`,
`line_of`, `row_of`, the handoff and viewer reads, the five engines, the seven finance layers) from the reading and compares it with `ch1/<generator>.json.gz`, down through every part the bounded capture keeps.
A one-off script (`/tmp`, not committed) ran it on **all 680 cases: 0 differences**.
The committed tests sample (every tenth case and the first of each generator, 68 cases; `PageView` of every page of every second sampled case; the full Record, which runs the reasoning stubs through `extraction`, for every twentieth case, 34 cases). They also cover TP-U-OVL/-UNI/-DEG, TP-V, MX-1's text page and the synthetic eval PDFs, TP-1 through the service (SC-01.1 – .2), and the five version constants (SC-14.2, CH-6).
The Record was compared for the sample only, not for all 680.

## Judgement calls (none changes a requirement)

1. **One part of the characterization is not compared: a finance layer's `prepared` attribute.** `receipt_tables.read` and `investment_tables.read` return a dataclass holding `prepared` (the engine's tokenized pages with their `PageView`s). CH-1 dumped it attribute by attribute: a view's `layout` (the whole `PDFLayout`) and each line's words as `PDFWord`s. Those internals are now a shared page and pieces, so the dump differs by construction; nothing recorded is in it. `evidence`, `maps`, `base`, `adapted`, `raw`, `reading`, `candidates` and the rest of every layer are byte-equal (same sha256 at every level). `internal_views` in `reading_stages_fixtures.py` names the one path skipped (`finance/<layer>/prepared`); the views' rows, baselines and sizes are compared through the pages' `page_view` (CK-STATIC.1a(iii)). This is the one place I did not hold the code to the data; if you disagree it needs an amendment of the baseline, which I did not make.
2. **`page_converters.py` (SL-02's file) changed by one line group.** `tests/pdf_import_fixtures.synthetic_page` builds words with **one character per word whatever the text** (hand-built, `model_construct`). SL-02's `Piece` validator (at least one glyph box per letter) refused them, so `pdf_import.analyze` on `fx.synthetic_result(...)` (two existing tests: `test_analyzer_sc16_20001_rows…`, `test_analyzer_sc16_250_rejected_rows…`) raised `ConversionError`. The converter now leaves `glyph_boxes` `None` when a word has fewer characters than letters. This changes nothing the engines read: `split_marks` only splits a word whose character count equals its text's, and that is the same test as before. No real read PDF has such a word (all 680 cases, 0 differences). Alternative: relax the validator in `shared_page.py`; I preferred not to loosen SL-02's type.
3. **`pay_tables.py` takes `pages_of` from `table_engine`.** `tests/test_paystub_engine.py::test_rows_the_module_imports_no_finance_store_or_model_code` pins the exact set of modules `pay_tables` imports (`dataclasses, itertools, re, statistics, table_engine`), so a `from .page_converters import …` would fail an existing assertion. `table_engine` imports `pages_of` and `pay_tables` imports it from there. CK-STATIC.4's "each reader imports the shared page" check accepts that for `pay_tables` only (`BY_THE_ENGINE`).
4. **SC-01.1: the golden is the reader's `result.json`, the service's `parse_runs.result_json` adds a top-level `lines`** (joined from the pages; asserted equal to the pages' line ids); the test compares everything else byte-equal. This is how it was at b98b017 as well.
5. **SC-01-V1's Record payload:** CH-1 holds no Record for TP-U ×3, TP-V or MX-1 (only the `read`), so the C-SAME parts compared are the saved result, line ids, viewer context and every engine/finance item; there is no reasoning payload golden to compare for those files.
6. **`PageView` and the other new places that test "is this a text page" use `coordinate_system is not None` (a page with positions) or `source.path == "pdf"` (any text page, with or without a layout)**, as P5 says; the latter where the old test was `method == "embedded_text"` alone (`laid_out`, the scanned-page issue, `statement_rows.Reading.views`).
7. **CK-STATIC.1's expression match for `ReceiptService.publish`** is on the whole read (`page.layout is None`, `page.layout.preview_width`, `page.layout.preview_height`); the scan reports each `.layout` attribute together with the attribute or `is None` test it belongs to.

## Failures found on the way (all fixed; not escalations)

The first full run of the SL-04 test list: 4 failed, 3685 passed. (1) `test_table_finder_sites` stale-entry check: the two `pdf_import` entries (H2, removed as planned); (2) `test_paystub_engine` imports pin (judgement call 3); (3) and (4) the two `pdf_imports` SC-16 tests (judgement call 2). Rerun on the final tree: 3689 passed, 0 failed, 120 skipped.

## Open issues for the orchestrator

1. `tests/reading_stages_baseline.py`'s own `page_view` still calls `PageView(page.layout)`: it is the once-run script, stale after this slice, as SL-03 said. Tests use `reading_stages_fixtures.shared_page_view`.
2. `.gitattributes` still lacks the `-text` rule for `tests/reading_stages_data/**` (SL-01's open issue 1); not in this slice's file list.
3. `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified; I did not touch or stage either.
4. CK-STATIC.6 and the shadow-engine static check (SC-11.4) belong to SL-07 and SL-05; `test_reading_stages_static.py` has no test for them yet.
