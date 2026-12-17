```yaml
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e584774
end_head: 1908385   # the code commit; this handoff is committed on top in a separate commit
commit: 1908385
changed_files:
  - src/home_manager/documents/format_parsers.py        # new: parse helpers (moved), parse_reply, ParsedReply, FormatError, ImageFrame, FORMAT_PARSERS (P6)
  - src/home_manager/documents/shadow_engine.py         # new: shadow_engine_rows (P7); called by nothing in src
  - src/home_manager/models/vision.py                   # transcribe/_transcribe_text/_transcribe_spans call parse_reply; VisionText.reply/attempt; re-exports
  - tests/test_shared_page.py                           # additions: SC-03-P parser tests, P-SP geometry, SC-18 parser pins; one line edited (see judgement call 5)
  - tests/test_reading_stages_shadow.py                 # new: SC-11.1 - .3
  - tests/test_reading_stages_static.py                 # additions: SC-11.4 (-k shadow)
  - tests/test_reading_stages_unchanged.py              # additions: -k photo (CH-2 all cases, format inputs, rescue cases, parsers.json through the reader)
  - tests/reading_stages_fixtures.py                    # additions: parser pin producers, PIN_REPLIES, parser_pin_cases; pin_cases() extends itself with them
  - tests/reading_stages_data/pins/{v7-lines,spans,v6-text,layout-text}-parser/{main,rescue}.json   # new goldens (8 files)
  - plans/reading-stages/handoffs/slice-SL-05.md
  # docs/open-work.md, plans/reading-stages/progress.yaml (modified by the orchestrator), .gitattributes, spec, contract, plan, approvals and
  # tests/reading_stages_data/{ch1..ch7,ch2_stubs,parsers.json} untouched and unstaged.
checks:
  - command: ".venv/bin/python -m pytest tests/test_shared_page.py tests/test_reading_stages_shadow.py tests/test_reading_stages_static.py -q"
    exit_code: 0     # 114 passed, 0 failed
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k photo -q"
    exit_code: 0     # 3 passed, 0 failed, 36 deselected (about 79 s; run twice, both green)
  - command: ".venv/bin/python -m pytest tests/test_vision_indent.py tests/test_vision_tables.py tests/test_eval_tasks.py tests/test_evals.py tests/test_document_groups.py tests/test_regions.py tests/test_pdf.py tests/test_table_finder_sites.py -q"
    exit_code: 0     # 173 passed, 0 failed (196 s)
  - command: ".venv/bin/python -m pytest tests/test_reading_formats.py tests/test_reading_format_capture.py tests/test_library.py -q   # focused: the reader's other callers"
    exit_code: 0     # 49 passed, 0 failed, 1 skipped (the capture writer, needs CAPTURE_READING_BASELINE=1: not run)
  - command: "git diff --quiet 1f7ba56 -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src scripts <changed tests>"
    exit_code: 0
escalations: []
```

## Result

The image reader now parses every reply through `documents/format_parsers.py`, the four format parsers and the shadow engine exist, and no recorded output differs from the reference data.

- **CH-2:** all 62 image cases (synthetic eval images and receipt-layout cases, each read with its committed stub and recorded), the three `reading_format_data` captures (equal to the committed `v7_*` files) and the three rescue cases (RS-IMAGE, RS-SCAN, RS-GROUP, each with its two-request or three-request schema sequence) equal `ch2.json` exactly. The committed stub of every case equals the stub the test builds. Nothing was sampled.
- **parsers.json:** all 12 rows (P-V7a – f, P-SP, P-SPr, P-V6, P-V6r, P-LT, P-LTr) match three ways: (1) the shared page's lines `(id, text, indent)` and tables equal the image reading (`line-N`) and the scanned PDF (`page-1-line-N`) lines and `vision_tables` the app saved; (2) `parse_reply`'s lines, tables, table_issue, rows, spans, notes and format equal `transcribe`'s recorded output; (3) the app's reader (`transcribe`, `transcribe_preview`, `complete_pdf`) still builds the recorded lines, tables and issue codes from the same replies.
- **SC-11:** rows found. SP-1 through `FORMAT_PARSERS["spans"]` gives an `eligible` page with 49 pieces and 28 lines; `shadow_engine_rows` returns `table_engine: 0` rows (the statement engine finds no table on a receipt) and `item_tables: 6` rows (Amount, Bottled Water ×2, Coffee, Georgia Peach Stack, Better Than No Y'all Biscuits (3)). The contract asks for a non-empty list of engine rows whose cell texts are known SP-1 texts: it holds, so no STOP. I did not tune the engines; note that the item engine reads "Amount: $52.76" as an item row, as it would on a PDF.
- **P6:** `parse_reply(format, attempt, text) -> ParsedReply` is today's shape check for each format and attempt, moved verbatim: v7 main `{"lines"}` / `{"lines","tables"}` and rescue `{"lines"}`; v6-text and layout-text main `{"full_text"}` / `{"full_text","tables"}` and rescue `{"full_text"}` (`table_issue` True); spans main and rescue `{"spans"}`. It raises today's exception types, so `transcribe`'s two `try` blocks are unchanged in behaviour. `models/vision.py` re-exports every moved name (tests and evals import them from there). `VisionText` has `reply` and `attempt` (`exclude=True`, `repr=False`), set to the string of the attempt that parsed.
- **FORMAT_PARSERS:** `FormatParser` objects with `NAME`/`VERSION` (`v7-lines-parser-1`, `spans-parser-1`, `v6-text-parser-1`, `layout-text-parser-1`), callable `(reply, *, attempt, line_prefix, start, page, frame, table_start)`. `ImageFrame.of(size, clockwise_rotation, scale, offset)` builds the affine. P-SP's geometry is checked against Pillow (a box drawn in a blank image of SP-1's size, the image rotated and resized with `transpose`/`resize`, bounds read back) for rotations 0/90/180/270 at scale 1.0 and 0.5: all within 1 px.

## Judgement calls (differences from the plan's wording, none changing a contract)

1. **`table_start` keyword.** The plan's signature has no way to number model tables after a previous region's; I added an optional `table_start=1` (transcribe_preview passes `len(tables)+1` today). Table ids take their prefix from `line_prefix` (`page-3-line-` gives `page-3-table-N`). SL-06's wiring can ignore it.
2. **Positioned lines and pieces of `spans`.** One positioned line per built row, with the id of the saved line of that row; one piece per answered piece with a usable box (`piece-N`, N = its place in the answer after blank pieces are dropped); one text block `block-1`. The row of a piece is found from the cell boxes (`build_rows` does not return membership and `vision_layout.py` is not mine to edit): the smallest cell of the same handwriting flag whose box holds the piece's box and whose text holds the piece's text. An unplaced piece (no usable box) has no `Piece`; its row's positioned line has no `piece_ids`. `Piece.size` and `baseline` are None; `text_size` is the median answered box height.
3. **Untrusted and absent boxes.** If no piece has a usable box, or no `frame` is given, the page has no positions (`no_positions`). If `build_rows` reports its "most pieces have no usable position" note, the page keeps its pieces but its verdict is `untrusted_positions` and `position_review` is `other`. The plan says only `eligible`; this case could not be `eligible` honestly. Only `eligible` pages are engine-ready by the engines' own gate; the shadow entry point itself needs only `coordinate_system`.
4. **Shadow entry point returns `{"table_engine": [EngineRow...], "item_tables": [ItemRow...]}`** (the rows of each engine's tables), as P7 says "rows"; a page without positions, or anything that is not a `SharedPage`, raises `ValueError`.
5. **Test files.** `tests/test_shared_page.py` is a file the row lists and was added in SL-02 (not an existing file at a445ff1); I changed one existing line in it: the `current` versions dict of `test_pins_hold_for_the_real_producers...` became `{producer: version() for ... in rsf.PIN_PRODUCERS.items()}` so it covers the parser pins. `tests/reading_stages_fixtures.py` changes are additions plus two lines inside `pin_cases` (extend with the parser cases) and a `PIN_PRODUCERS.update(...)` line after the dict. The parsers' pin goldens are new files under `tests/reading_stages_data/pins/`; the existing 21 pin files are byte-unchanged (checked after `write_pins()`).
6. **Blank and too-long replies.** `check_lines` (in `format_parsers`) is the single rule; `VisionText`'s validator calls it, and `parse_reply` calls it at the point `VisionText(...)` was built, so the order of checks is today's. A blank reply to a `FormatParser` raises `FormatError` with the fixed text "Model response was blank. (<parser>)".
7. **P-ERR.** `FormatError` is a `ValueError`, not a pydantic `ValidationError`; its text is fixed and carries only the parser name; raised `from None`.

## Open issues

- The docs (P13: `docs/documents.md "Reading documents"`, `docs/evals.md "Reading formats"`) are not updated here; the code comments cite those headings, which exist. The docs slice should describe the parsers, the shadow engine and the `reply`/`attempt` fields.
- The record's `format_parser` stage (SL-06) should read `FORMAT_PARSERS["v7-lines"].NAME` / `.VERSION`; nothing in the app calls a `FormatParser` yet (D2: the app reads through `parse_reply` only).
- `plans/reading-stages/progress.yaml` shows as modified in the working tree: not mine, left unstaged.
