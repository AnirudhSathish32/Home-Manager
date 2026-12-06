```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 91df890
end_head: 00492f4          # the code commit; this handoff is committed on top in a separate commit
commit: 00492f4
changed_files:
  - src/home_manager/documents/shared_page.py          # new: SharedPage and parts, Grid, printed_grids, model_grids
  - src/home_manager/documents/page_converters.py      # new: convert_layout, convert_saved_image(_page), shared_of/pages_of + cache, ConversionError
  - tests/test_shared_page.py                          # new: 37 tests (type, converter, pins)
  - tests/reading_stages_fixtures.py                   # appended only: pin_sources/pin_cases/write_pins/check_pins, read_pdf_pages, generator_reading; two imports
  - tests/reading_stages_data/pins/**                  # new: 21 goldens (726 KB), written by write_pins()
  - tests/test_table_finder_sites.py                   # H2, SL-02 part: PATTERNS +1, ALLOWED +2
  - plans/reading-stages/handoffs/slice-SL-02.md
  # No consumer changed. docs/open-work.md, progress.yaml, .gitattributes, spec, contract, plan, approvals untouched and unstaged.
checks:
  - command: ".venv/bin/python -m pytest tests/test_shared_page.py -q"
    exit_code: 0     # 37 passed, 0 failed
  - command: ".venv/bin/python -m pytest tests/test_pdf.py tests/test_pdf_layout.py tests/test_vision_tables.py tests/test_table_finder_sites.py -q"
    exit_code: 0     # 79 passed, 0 failed (test_table_finder_sites alone: 25 passed)
  - command: ".venv/bin/python -m pytest tests/test_shared_page.py -q -k 'type or converter or pins'"
    exit_code: 0     # 37 passed (every test name carries one of the three words)
  - command: "git diff --quiet 0b8cdce -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: ".venv/bin/python -I -c 'import reading_stages_baseline'   # the SL-01 script still imports with the new fixtures"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check <the four new/changed files>"
    exit_code: 0     # after `--fix` of import order in my own blocks and one unused import
escalations: []
```

## Result

The shared page type, both converters, `printed_grids`, the version pins and H2's SL-02 edits are in. Nothing reads them yet.

- **`documents/shared_page.py`** (P1): `SharedPage` (`version` 1, `source`, `text`, `lines`, `layout_lines`, `pieces`, `blocks`, `tables`,
  `coordinate_system`, `to_preview`, `text_size`, `position_review`, `eligibility`), `Source`, `Piece`, `PositionedLine`, `Block`, `Grid`
  (origin enum exactly `pdf_text | vision_model | text_separators`), `GridCell`. Validation: coordinate system and mapping together; a page
  without positions has no pieces, positioned lines, blocks or printed grids and the verdict `no_positions`; every cited id exists.
  `printed_grids(page)` (implemented with `origin == "pdf_text"`) and `model_grids(page)` (the other two origins; SL-03 needs it for P5).
- **`documents/page_converters.py`** (P2, P3, P4 conversion and cache): `convert_layout(page, saved_version=None)`,
  `convert_saved_image(reading)`, `convert_saved_image_page(page, saved_version=None)`, `shared_of(page, saved_version=None)`,
  `pages_of(evidence)`, `ConversionError(converter, version)`, versions `pdf-converter-1` / `saved-image-converter-1`.
  `reading_unavailable` is SL-03's and is not here. Origin mapping per N8: `reported` → `vision_model`, `text_separators` → `text_separators`,
  never retagged (`GRID_ORIGINS`).
- **Pins** (`check_pins`, `write_pins` in `tests/reading_stages_fixtures.py`; goldens `tests/reading_stages_data/pins/<producer>/<shape>.json`, each naming
  `producer`, `version`, `saved`): `pdf-converter` × `pdf-pages-v3-layout` and `-v4-indent` × the five generators' case 0 (10), × `pdf-pages-v1`,
  `-v2-tables` (2); `saved-image-converter` × the seven image/group versions, `receipt-ocr-v1`, and a PDF vision page (9, the last named
  `pdf-pages-v4-indent.vision-page`). 21 files in all. Writing them twice gives byte-identical files.
- **H2, SL-02 part**: `PATTERNS["printed_grids("]` and READER entries `(page_converters.py, "*")`, `(shared_page.py, "*")`. Both entries have hits
  (`layout.tables` in the converter, the helper's definition and `pdf_text` comparison in the type), so the stale-entry test passes. No entry removed
  (that is SL-03/SL-04's), no function in the test file changed.

## Choices to know about (none changes a requirement)

1. **`Piece.glyph_boxes` has one entry per source character, not per `len(text)`.** P1 says "`len(text)` entries"; a UTF-16 pair in a PDF word is two engine
   indexes and one Python character (`pdf_layout.decode_character`), so the two differ. The validator requires at least `len(text)` entries; the converter
   copies `[characters[i].bbox for i in word.character_indexes]`, which is what `item_tables`/`holding_tables` index with `len(word.character_indexes)` today.
2. **`ConversionError` covers anything that goes wrong inside a converter**, including a `SharedPage` validation failure (for example a saved table citing
   a line the page lacks). The message is fixed text, `from None`; there is no page text in it.
3. **`Piece.baseline` is `None` when the first character has no origin** (the layout model allows it); `PageView` falls back to the box bottom today,
   and SL-04 does the same from `None`. In the five generators' case 0 every piece has one (asserted).
4. **Saved readings' `lines` are copied verbatim, including an OCR line's `block_ids`** (ids only; the OCR blocks, polygons and scores are never read, OD-8).
   SC-09.6's "no field from OCR blocks" is asserted as: no `polygon`/`confidence` in the dump, no pieces, no blocks.
5. **N8 in a real PDF reading:** a v3/v4 page's pipe-rebuilt table is saved by `complete_pdf` with origin `reported`, so its grid is `vision_model`
   (`test_type_verdict_for_a_real_overlapping_pdf_and_a_page_with_only_model_tables`). `text_separators` appears for `pdf-pages-v1/-v2-tables` pages and for
   saved image readings restored on load.
6. **The cache is keyed `id(page)` → (parts, {saved_version: SharedPage})`**: the same page converted with a different `saved_version` (`pages_of` passes the
   reading's `parser_version`, a bare `shared_of(page)` passes `None`) gives separate entries; `source.saved_version` is the only difference.
   A `SimpleNamespace` page cannot be weakly referenced, so it is converted every time and never kept (tested).
7. **`reading_stages_fixtures.py` was edited** (append-only, plus `pathlib` and `page_converters` imports), although the SL-02 row lists no fixtures file:
   plan P12 says `check_pins()` lives there and the SL-01 handoff left it for SL-02. Nothing in `ch*`/`parsers.json` changed (SC-14.4 check above).
8. **Test inputs:** the generators' case 0 are read with the real reader (`read_pdf_pages`, PDFium in a temp folder, no library). The statement and bill
   case 0 pages carry no printed grid (`tables` empty; the contract says TP-1 has one), so CK-TYPE.3's printed-table checks use the first generator page
   that has one (paystub case 0: one grid). The SL-01 data was not consulted for this. CK-TYPE.5 compares against `native_page` on every generator page and
   on pages with each of the three untrusted codes added to a copy of the loaded layout (the plan's TP-U doubles, applied to the loaded page) plus a real
   overlapping PDF and a real pipe-table PDF (TP-V).

## What SL-03/SL-04 should expect

- `shared_of` and `pages_of` are the entry points; `PageView` etc. take a `SharedPage`. `Piece.box` is in `coordinate_system` units and `to_preview` is the
  `page_to_preview` affine unchanged, so `visual_box(to_preview, box)` is the same expression on the same floats.
- `text_size` is the unscaled median glyph size (or `None`); `PageView.size` still multiplies by `hypot(matrix[0], matrix[1])` and takes `max(1, …)`.
- A vision grid's cells are `GridCell(id, text=quote, row=index in header_rows + rows, column=index, line_ids=[row.line_id], piece_ids=[])` and `row_ids`
  are the `VisionRow` ids, so SL-03 can rebuild `VisionTable`s exactly (`header_rows = range(len(table.header_rows))` come first).
- A page's `tables` lists printed grids first, then model grids, in saved order.

## Open issues for the orchestrator

1. `.gitattributes` still has no `-text` rule for `tests/reading_stages_data/**` (SL-01's open issue 1). The new pins are one-line JSON with a trailing newline;
   a Windows checkout with autocrlf would rewrite them and fail `check_pins`. Outside this slice's file list, not edited.
2. `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified in the tree; I did not touch or stage either.
3. The pins add 726 KB (investment case 0 is 176 KB per version). Say if smaller is wanted (for example the first page only).
