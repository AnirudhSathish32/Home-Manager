# Reading stages: a shared page, per-reading stage records and kept raw replies, with identical output — implementation plan
Spec: specs/reading-stages/spec.md (with specs/reading-stages/test-contract.md)
Spec sha256: cb98cf3fea19ac232a96256a0895cab0f8ef75eb3d90ea6ae76ff1330fa90090
Review-Risk: HIGH
Review-Risk-Rationale: Every engine, the reasoning handoff and the seven finance table layers move from `PDFLayout` to a new page type
on every text PDF (financial correctness), the app starts writing and deleting files in run folders, including a library-open sweep and
removal in failure handlers (destructive file operations, concurrency with batch recovery), and `GET /api/receipt-runs/{id}` gains a new
400 path (public contract).

<!-- Approval lives in approvals/reading-stages.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/reading-stages/progress.yaml, never in this file. -->

**Scope.** FR-01 – FR-24 and SC-01 – SC-22 of the approved spec and test contract, with OD-1 – OD-9 as decided. That is well over
plan-feature's guide of about 10 FRs and needs nine slices. The bundle is already the first of four features cut from one interview
(D13) and is approved as one, so it is planned as one, in four milestones:
- **M1, today's behaviour pinned** (no `src/` change): SL-01.
- **M2, the shared page and everything that reads a page**: SL-02 (type and converters, pure), SL-03 (handoff projection and load path),
  SL-04 (engines and finance layers), SL-05 (format parsers, the reader using them, shadow engine).
- **M3, new stored content**: SL-06 (raw replies, stage records, removal by the failing run's handler), SL-07 (active runs, library-open
  sweep, recovery, concurrency, leak markers), SL-08 (retention: trash, backups, shares, family copies).
- **M4, docs**: SL-09.

**Split recommendation (recorded, not acted on).** If smaller approvals are wanted, the natural cut is M1 + M2 (FR-01 – FR-07, FR-12,
FR-20, FR-22: a pure refactor with zero stored-content change) and M3 + M4 second (FR-08 – FR-11, FR-13 – FR-19, FR-21, FR-23, FR-24).
The second part depends only on `page_converters` (verdicts for the record) and `format_parsers` from the first.

**Base.** Line numbers are from HEAD `b98b017`. Paths are under `src/home_manager/` unless they start with `tests/`, `evals/`,
`scripts/`, `plans/`, `specs/` or `docs/`. **Precondition of SL-01:** `git diff --quiet b98b017 HEAD -- src tests evals scripts` (HEAD has since moved to `3e115d5`, which
changes only `plans/pdf-table-engine-table-finder/progress.yaml`), and the tracked tree has no change under `src/`, `tests/`, `evals/` or
`scripts/` and no untracked file under them (true at planning time: `git status --porcelain src tests evals scripts` is empty; the user's
uncommitted `docs/open-work.md` edit touches no code). The implement orchestrator re-checks every citation below against its START_HEAD.

**Plan path.** `plans/reading-stages/plan.md`, the path `gate.py` binds (`artifact(root, slug, "plan")` = `plans/<slug>/plan.md`).

**Amendment 2026-12-05 (E1).** SL-01's baseline found that R-HUGE and R-EDGE end `failed` with `Model stream event line exceeded the
size limit.` at `b98b017`: `tests/model_server.py:133` sends a reply as one SSE `data:` line and the client refuses lines over 65,536
bytes (`models/model_stream.py:74-76`), a limit of the test double, not of the app (`plans/reading-stages/handoffs/slice-SL-01.md` "E1").
The human chose option B, and the test contract was amended and re-approved (contract "Amendment 2026-12-05 (E1)"; spec hash above).
What changed in this plan, and nothing else: a `chunked_model` vision double in `tests/reading_stages_fixtures.py` (owned by SL-01),
used only to deliver R-HUGE and R-EDGE (CH-3, SC-05.2 – .3, SC-16's runs of them) and once R-MAIN for CH-3's new neutrality premise
(P11, SL-01, SL-06, SL-07, the test-support row, "Doubles", traceability FR-11/FR-18/FR-21). No existing file changes for it
(`tests/model_server.py` untouched), so P12's edit list and SC-14.3 are unchanged; no slice, FR/SC mapping or expected value changed.
SL-01 resumes on its commits `89556d8` and `c5fa656`; on resume its precondition reads `git diff --quiet b98b017 HEAD -- src evals
scripts`, with `git diff --name-only b98b017 HEAD -- tests` listing only `tests/reading_stages_baseline.py` and
`tests/reading_stages_fixtures.py`. Because SL-01 now spans several commits, SC-14.4 ("Final verification") names the SL-01 commit that writes
`tests/reading_stages_data/`.

## Decisions for the human at plan approval
- **H1 (needs a yes at approval; default below). Existing tests that build engine views from a `PDFLayout`.** FR-04's acceptance says
  existing engine tests "pass unchanged", while CK-STATIC.1a(ii) requires `PageView(<PDFLayout>)` to raise `TypeError`, and SC-14.3
  allows "test files … the plan lists one by one with a reason". 25 existing test call sites construct `PageView` from a `PDFLayout`,
  three read `view.layout.words`, and one test builds a fake page with a fake layout (verified list, P12 "Existing tests edited"). **Default:** SL-04 edits exactly
  those call sites: the argument expression only (`PageView(fx.layout(result, 1))` → `PageView(shared_of(result.pages[0]))`; the fake
  page becomes a fake shared page), no assertion changed. Any other existing test that fails is a STOP. If the human prefers a
  compatibility constructor instead, CK-STATIC.1a(ii) would have to change, which is a spec/contract amendment.
- **H2 (needs a yes at approval; default below). The earlier feature's grid guard, `tests/test_table_finder_sites.py`.** It scans
  `src/`, `scripts/` and `evals/` for reads of the printed grid (`PATTERNS` `:24-36`) and fails on a hit outside `ALLOWED` (`:173-201`,
  `:212`) or on an allowlisted entry with no hit (`:221`). Moving the grid behind the shared page necessarily changes its hits, and it
  is not on the contract's edit allowance unless listed. **Default:** only its `PATTERNS` and `ALLOWED` are edited, each change in the
  slice whose code changes that hit (SL-02: items (1) pattern and (2); SL-03: the `native_page` removal; SL-04: the `pdf_import`
  removals), and SL-02 – SL-04 each run the test, so FR-209's
  guarantee (no grid read outside the listed places) still holds through the shared page:
  (1) code outside the converter reaches a `pdf_text` grid only through one helper, `shared_page.printed_grids(page)` (implemented with
  `grid.origin == "pdf_text"`), and `PATTERNS` gains `"printed_grids(": re.compile(r"\bprinted_grids\(")`, so every consumer site
  that read `layout.tables` still hits at the same (file, function);
  (2) `ALLOWED` gains `(documents/page_converters.py, "*")` and `(documents/shared_page.py, "*")` as READER (they build and filter the
  grid, as `pdf_layout.py` does);
  (3) an existing entry is removed only when its read moved into a READER file (`(layout_context.py, "native_page")`: the
  `layout.tables` emptiness test is now the converter's verdict) or its only hit was the `PDFTable` type name (`pdf_import.py`
  `<module>` import `:21`, `native_rows` annotation `:288`, now `Grid`; the read itself stays visible at `structure`); each removal is
  listed in the handoff of the slice that makes it, with the line that no longer hits;
  (4) no entry is added outside the two READER files, `FORBIDDEN_*` are unchanged, and a new hit at an unlisted consumer site is a STOP.
- No other decision is open. N8, N9 and N10 are settled in P2, P9 and P8 below as the contract asks.

## Verified repository integration points
| Area | Where (HEAD `b98b017`) | What this plan uses |
|---|---|---|
| Layout model | `documents/pdf_layout.py` `PDFLayout` `:106` (fields `:107-125`, validation `:127-237`), `PDFCharacter` `:28`, `PDFWord` `:41`, `PDFLayoutLine` `:48`, `PDFCell` `:55`, `PDFTable` `:66`, `PDFLayoutBlock` `:74`; helpers `point` `:88`, `visual_box` `:100`; the eight issue codes written by `capture_layout`/`reconstruct`: `unicode_mapping` `:299`, `degenerate_glyph` `:310`, `glyph_outside_page` `:312`, `unsupported_text_rotation` `:314`, `possible_image_content` `:332`, `insufficient_native_text` `:334`, `overlapping_text` `:376,383`, `unresolved_columns` `:570,587` | Read only by the converter (P2). Not edited |
| Saved reading | `documents/pdf_reader.py` `PDF_VERSION`/`PDF_VERSIONS`/`LAYOUT_PDF_VERSIONS`/`GROUP_VERSION`/`GROUP_VERSIONS` `:14-20`, `PDFPage` `:23` (`layout` `:28`), `PDFResult` `:33` (`parser_version` literal `:34`), `read_result` `:63`, `complete_pdf` `:69` (vision call `:89`, `embedded_tables` saved as a fresh `VisionTables` (origin `reported`) `:107-114`, `write_atomic` `:115`), `combine_pages` `:118`, `worker` `:153` (every page's manifest entry carries a layout, `:205-206`) | `complete_pdf` gains a `replies` argument (P8); nothing else changes |
| Saved image reading | `documents/receipt_schema.py` `PARSER_VERSION = "receipt-ocr-v1"` `:11`, `TextLine` `:24`, `VisionCell`/`VisionRow`/`VisionTable`/`VisionTables` `:42-63` (`origin: Literal["reported","text_separators"]` `:62`), `ReceiptResult` `:116` (`parser_version: str` `:118`); `documents/vision_tables.py` `embedded_tables` `:79`, `restore_text_tables` `:103` | Saved-image converter input (P3) |
| Handoff | `documents/layout_context.py` `native_page` `:12`, `project_page` `:18`, `evidence_lines` `:42`, `evidence_tables` `:48`, `context_tables` `:58`, `citation_lines` `:71`, `viewer_context` `:76`, `saved_lines` `:89` | Re-implemented over shared pages, same signatures and output (P5) |
| Run lifecycle | `documents/receipt_service.py` `get` `:83-100`, `history` `:102`, `state` `:111`, `publish` `:115-159` (preview check `:126-139`), `run` `:161-227` (cap `:166-168`, group loop `:192-209`, single path `:210-217`, handlers `:218-227`), `recover` `:254-263` | `get` converts (P4); `run` registers the run as active, passes a reply keeper, writes the record, removes on failure (P8, P9). `recover` and `publish` unchanged |
| Vision | `models/vision.py` `VISION_VERSION`/`READING_FORMATS` `:24-27`, `VisionText` `:119`, `parse_lines` `:157`, `_validated_tables` `:266`, `v6_lines` `:283`, `parse_layout_text` `:289`, `_transcribe_text` `:301`, `parse_spans` `:343`, `_spans_reading` `:360`, `_transcribe_spans` `:368`, `transcribe` `:388` (main `:430-436`, rescue `:437-457`, tables `:458-467`), `transcribe_preview` `:471` (per-region loop `:478-481`, `result.json` `:513`) | Parsing moves to `format_parsers` (P6); `VisionText` carries the reply and attempt as excluded fields; `transcribe_preview` gains `replies`/`page` |
| Engines | `documents/table_engine.py` `PageView` `:50-91`, `read_page` `:967` (native-cell map `:969`), `others` `:1045`, `read` `:1075` (gate `:1083-1086`); `charge_tables.read` `:696` (gate/view `:700-711`); `pay_tables.read` `:869` (`:873-877`); `item_tables.split_marks` `:233` (`view.layout` `:237-239`, glyph boxes `:252-257`), `prepare` `:709` (`:715-718`), `read` `:728` (`:741`); `holding_tables.split_marks` `:301` (`:304-319`), `prepare` `:485` (`:490-493`), `read` `:934` (`:947`) | `PageView(SharedPage)` (P5). Engine-internal `opened.layout` etc. exempt (P12) |
| Finance layers | `finance/pdf_import.py` (`:342-346`, `:443-452` `raw_text`, `:531`, `:643`, `:695-701`, `:741-745`, `:779`, `:854`, `:860`), `statement_rows.py` (`:72`, `:135`, `:209`), `statement_tables.py` (`:486-488`, `:1066`, `:1142`, `:1157-1158`), `receipt_tables.py:442`, `bill_tables.py:318`, `paystub_tables.py` (`PageMap` `:415-431`, `:500`, `:546-550`, `:611`), `investment_tables.py` (`:549`, `:558`) | P5 table |
| Extraction | `documents/extraction.py` `pay_layout_notes` `:1453` (`:1461` `issues == ["unresolved_columns"]`), `PageMap` gates `:1540`, `:1805`, `:2125`, `project_page` `:2792`, engine gates `:5914-5931`, page sets `:6093-6146`; `run` loads via `self.receipts.get` `:5897-5898`; failure message `str(exc)` for a `ValueError` `:6049` | P5 |
| Search | `library/text_index.py` `INDEXABLE` `:22` (excludes `receipt-ocr-v1`), `saved_lines` callers `:73`, `:177` | Unchanged call sites; `saved_lines` reads shared pages |
| Library open | `app/manager.py` `open_library` `:1130` (`recover()` loop `:1144-1145`, only when `store is not previous`; same root reused `:1133-1135`) | The sweep is called right after that loop (P9) |
| Batch recovery | `documents/receipt_batch.py` `enqueue` handler `:53-56`, `run` handler `:81-84` | Unchanged (OD-9); CK-STATIC.6 |
| API | `app/api.py` `ValueError` → 400 `{"detail": str(exc)}` `:717-719`; `GET /api/receipt-runs/{run_id}` `:2131-2134`; `GET /api/documents/{id}/receipt-runs` (history) `:2126-2129`; `GET /api/receipts/{id}/extractions` `:1090`; `GET /api/settings` `:748` | FR-06 detail through the existing mapping |
| Files | `core/paths.py` `write_atomic` `:91-101` (writes `<name>.pending` then `os.replace`; a failed write leaves the `.pending` file); `core/logs.py` `log_failure` `:69` (class and traceback only, never the message) | Reply/record writes; text-free logs |
| Backups etc. | `library/backup.py:35,155-163` (only `extracted/<run_id>/preview.png`), `library/share.py:155,192`, `library/trash.py:46-60,210-211`, family push `app/manager.py:723-726` | Unchanged; SL-08 proves the new files never leave the run folder |
| Evals | `evals/run.py` `pipeline` `:542` (a throwaway `Manager`); `evals/tasks/transcription.py:55`, `evals/tasks/receipt_layout.py:47` call `transcribe` directly | `transcribe`'s return value is unchanged for them |
| Test support | `tests/model_server.py` (`by_schema`, `raw_outputs` `:127`, `response_gate` `:115`, `model_meta` `:50`); `tests/conftest.py` `local_model` `:125`; `tests/reading_format_fixtures.py` (`INPUT_FILES`, `INPUT_HASHES`, `mask_port`, `dump_vision_requests`, `v7_answer`); `tests/test_pdf.py` `make_pdf`, `pdf_store`, legacy readings `:175`; generators `tests/table_engine_generator.py` (SEED 20261028, 200 cases), `paystub_`/`bill_`/`receipt_`/`investment_engine_generator.py` (120 each); `tests/table_finder_baseline.py` (shape of a once-run baseline script: `-I`, `sys.path` set-up); new `chunked_model` in `tests/reading_stages_fixtures.py`, used only for R-HUGE and R-EDGE (E1: `model_server.py:133` sends one SSE line, `models/model_stream.py:74-76` refuses lines over 65,536 bytes) | SL-01 |

**Every saved-version constant in git history (FR-05).** From `git log -p -G'^(VISION_VERSION|GROUP_VERSION|PDF_VERSION|PARSER_VERSION|GROUP_VERSIONS|PDF_VERSIONS) *=' -- src`
(the repository has many commits, but these five are the only ones that change a value):

| Constant | Value | Introduced | Replaced | Writer shape rebuilt from |
|---|---|---|---|---|
| `PARSER_VERSION` | `receipt-ocr-v1` | `78672c6` | (still the `ReceiptResult` default) | `git show 78672c6:src/home_manager/receipt_schema.py` (OCR `blocks` + `lines`) |
| `VISION_VERSION` | `receipt-vision-v4` | `78672c6` | `f787599` | `git show 78672c6:src/home_manager/vision.py:187-189` (title, no `vision_tables`, no indent) |
| | `receipt-vision-v5-text` | `f787599` | `cec4810` | `git show f787599:src/home_manager/…/vision.py` (no tables, no indent) |
| | `receipt-vision-v6-tables` | `cec4810` | `3128497` | `vision_tables`, no indent |
| | `receipt-vision-v7-indent` | `3128497` | current | today's `transcribe_preview` |
| `GROUP_VERSION` | `receipt-images-v1` | `1bc0e49` | `cec4810` | `PDFResult`, `vision_model` pages, no tables |
| | `receipt-images-v2-tables` | `cec4810` | `3128497` | with page `vision_tables`, no indent |
| | `receipt-images-v3-indent` | `3128497` | current | today's `combine_pages` |
| `PDF_VERSION` | `pdf-pages-v1` | `f787599` | `cec4810` | lines only, no layout, no tables |
| | `pdf-pages-v2-tables` | never a `PDF_VERSION` value; in `PDF_VERSIONS` and the `PDFResult` literal since `cec4810` | — | v1 + page `vision_tables`, no layout (`tests/test_pdf.py:175` already builds it) |
| | `pdf-pages-v3-layout` | `cec4810` | `3128497` | layout on every page, no indent |
| | `pdf-pages-v4-indent` | `3128497` | current | today's `complete_pdf` |

These twelve are the loadable set (SC-09). Image pages inside a `PDFResult` of any PDF version are a thirteenth row (FR-22).

## Architecture, contracts, data flow and decisions

### P1 The shared page type (FR-01) — `documents/shared_page.py` (new)
A pydantic `StrictModel` family, version field `version: Literal[1] = 1` (`SHARED_PAGE_VERSION = 1`). It holds exactly what the engines,
handoff, viewer, search and finance layers read today (field survey of every reader outside `pdf_layout.py`/`pdf_reader.py`; nothing
else), in neutral names:

```
SharedPage
  version: Literal[1]
  number: int                       # page number in the reading (1 for a single image)
  source: Source                    # reader: "pdf_text" | "vision_model" | "ocr"; path: "pdf" | "photo";
                                    # producer: converter/parser name; producer_version: str; saved_version: str | None
  text: str                         # the page's whole text as its reader produced it (PDF: layout.raw_text; others: "\n".join(lines))
  lines: list[TextLine]             # the transcript lines the reading saved, ids verbatim (page-N-line-M, line-N)
  layout_lines: list[PositionedLine]  # id, text, piece_ids — positioned lines (PDF: layout lines, ids verbatim); [] without positions
  pieces: list[Piece]               # id (PDF word id verbatim), text, box (in coordinate_system), baseline: (x, y) | None,
                                    # size: float | None, glyph_boxes: list[Box | None] | None (one per character of text)
  blocks: list[Block]               # id, kind: "text" | "table", line_ids (layout_lines ids), table_id | None, in reading order
  tables: list[Grid]                # one neutral form, see below
  coordinate_system: "pdf_canvas" | "image_pixels" | None   # None exactly when the reader produced no positions
  to_preview: tuple[6 floats] | None                        # affine to the saved preview, page_to_preview's convention
  text_size: float | None           # median text size of the page's glyphs in coordinate units (PageView.size before scaling)
  position_review: "none" | "columns_only" | "other"        # see P2; "none" without positions
  eligibility: "eligible" | "no_positions" | "untrusted_positions" | "model_tables_preferred"
Grid: id, origin: "pdf_text" | "vision_model" | "text_separators", row_count, column_count, header_rows: list[int],
      row_ids: list[str], cells: list[GridCell(id, text, row, column, row_span, column_span, line_ids, piece_ids)]
```
Validation: `coordinate_system` and `to_preview` are set together, exactly when the reader produced positions (a PDF text page with a
layout, a `spans` reply); such a page may have zero pieces (a layout with no words), so "has positions" never depends on a premise
about word counts. A page with pieces must have them; a page without positions has no pieces, `layout_lines`, `blocks` or `pdf_text`
grids; every id a block, line or cell cites exists; `glyph_boxes`, when set, has `len(text)` entries.
No field is named `characters` or `coverage`, no enum holds `overlapping_text`, `unicode_mapping` or `degenerate_glyph`, and nothing
references `PDFTable`, `PDFCell` or `PDFLayout` (CK-TYPE.2). `glyph_boxes` and `text_size` are what `item_tables`/`holding_tables`
mark splitting and `PageView.size` need; they are source-neutral (any reader with per-character boxes can fill them).

Why boxes stay in their own coordinates plus an affine, not pre-mapped preview boxes: the engines compute
`visual_box(to_preview, box)` and `point(to_preview, *baseline)` exactly as today, so every float is computed by the same
expression on the same inputs and engine rows stay byte-identical.

### P2 The PDF converter (FR-02, N5, N8) — `documents/page_converters.py` (new; an allowed `PDFLayout` reader)
`convert_layout(pdf_page) -> SharedPage`, `PDF_CONVERTER = "pdf-converter"`, `PDF_CONVERTER_VERSION = "pdf-converter-1"`. Pure:
attribute access only on its argument (duck-typed, so `SimpleNamespace` pages work), no store, file, clock, network, model.
- **Rejected input.** A `vision_model` page raises `ConversionError` ("not a text page", P4 routes those to the saved-image converter
  before ever calling this; CK-TYPE.7 asserts the rejection).
- **With a layout.** `pieces` from `layout.words` in order: `box = word.bbox`, `baseline = layout.characters[word.character_indexes[0]].origin`,
  `size = that character's font_size`, `glyph_boxes = [layout.characters[i].bbox for i in word.character_indexes]`. `layout_lines` from
  `layout.lines` (`word_ids` → `piece_ids`). `blocks` from `layout.blocks` (`kind == "table"` → `"table"`, every other kind → `"text"`).
  `pdf_text` grids from `layout.tables` (`rows`/`columns` → `row_count`/`column_count`, `row_ids = [f"{table.id}-row-{n}"]`,
  cells verbatim with `word_ids` → `piece_ids`). `text = layout.raw_text`. `coordinate_system = "pdf_canvas"`,
  `to_preview = layout.page_to_preview`. `text_size = median(c.font_size for c in layout.characters if c.bbox and not c.generated and
  c.text and not c.text.isspace())`, or `None` when no such glyph (today's `PageView` `:58-59`, same filter, same `statistics.median`).
- **Issue codes.** The converter accepts exactly the eight codes listed above; any other code raises `ConversionError` (D15: no
  guessing; this is SC-10's corruption, P4). `position_review = "none"` for no issues, `"columns_only"` when `issues ==
  ["unresolved_columns"]` (what `extraction.py:1461` and `pdf_import.py:408,779` test), else `"other"`.
- **Verdict** (equals `native_page` today, `layout_context.py:12-15`): `untrusted_positions` when the issues meet
  {`overlapping_text`, `unicode_mapping`, `degenerate_glyph`}; else `model_tables_preferred` when the layout has no tables and the page
  has `vision_tables.tables`; else `eligible`.
- **Without a layout** (`pdf-pages-v1`, `-v2-tables`, or any `embedded_text` page saved with none): `lines` only, no pieces, blocks,
  layout lines or `pdf_text` grids, `coordinate_system`/`to_preview`/`text_size` `None`, `position_review = "none"`, verdict
  `no_positions`.
- **Model-claimed and pipe-rebuilt tables (N8).** Every page's `vision_tables.tables` become grids. The origin is mapped from the
  **loaded** `VisionTables.origin` (after `read_result` → `restore_text_tables`): `reported` → `vision_model`, `text_separators` →
  `text_separators`. Saved data is never retagged: a v3/v4 page's pipe-rebuilt tables, saved with origin `reported` by
  `complete_pdf` `:107-114`, become `vision_model` grids; no Python code reads the origin today, routing is by grid origin
  (`pdf_text` vs the other two) exactly as today's routing is by layout-vs-`vision_tables`, and `GET` serialises the saved
  `PDFResult`, not the shared page, so its bytes are unchanged (CK-API.1). A vision grid: header rows first (`header_rows =
  range(len(table.header_rows))`), `row_ids` = the `VisionRow.id`s, one cell per `VisionCell` (`column` = its index, spans 1,
  `line_ids = [row.line_id]`, `piece_ids = []`).

### P3 The saved-image converter (FR-22, OD-8) — same module
`convert_saved_image(reading) -> list[SharedPage]` and `convert_saved_image_page(pdf_page, saved_version)`, `SAVED_IMAGE_CONVERTER =
"saved-image-converter"`, `SAVED_IMAGE_CONVERTER_VERSION = "saved-image-converter-1"`. Input: a `ReceiptResult` (one page, number 1)
or a `vision_model` page of a `PDFResult` (its number). Output: `lines` = saved lines verbatim, grids from saved `vision_tables` (P2's
vision-grid mapping), no pieces, verdict `no_positions`, `source.reader` = `ocr` for `transcription_method == "ocr"` else
`vision_model`, `source.saved_version` = the reading's `parser_version`. OCR `blocks` are never read (OD-8). It accepts the twelve
versions of the table above; any other `parser_version` raises `ConversionError` (SC-10-V1's corruption). It never needs a raw reply.

### P4 Load-time conversion and FR-06 — `page_converters.py`, `receipt_service.view`, the extraction run
- `shared_of(page_or_shared) -> SharedPage`: a `SharedPage` is returned as is; an `embedded_text` page → `convert_layout`; a
  `vision_model` page → `convert_saved_image_page`. `pages_of(evidence) -> list[SharedPage]`: one per `PDFResult` page, or
  `convert_saved_image(evidence)` for a `ReceiptResult`.
- **Cache.** Conversion runs often (every `native_page`, every engine). `shared_of` keeps a module dict keyed by `id(page)`. An entry
  holds the resulting `SharedPage` and strong references to the page's `layout`, `lines` and `vision_tables` objects and its `method`
  value, **never the page itself**; a hit requires each to be the identical object (`is`). `weakref.finalize(page, cache.pop, id(page),
  None)` evicts the entry when the page is collected (pydantic 2.13 models accept `weakref.finalize` but are unhashable, so no
  `WeakKeyDictionary`; verified). So a caller that reassigns `page.layout = None` (e.g. `tests/test_receipt_engine_record.py:610`) gets
  a fresh conversion, and a loaded reading is not kept alive by the cache (unit test: convert, drop the reading, `gc.collect()`, cache
  size back to 0). Never a pydantic private attribute: pydantic 2.13 compares private attributes in `==` (`ledger.py:1971` compares
  readings).
- **`ConversionError(ValueError)`** carries `converter` and `version`; its message is fixed text (no page text, no pydantic error
  text): every exception inside a converter is re-raised as `ConversionError` `from None`. `reading_unavailable(run_id, exc)` logs one
  line (`log.warning("reading conversion failed run=%s stage=converter converter=%s version=%s", …)`, no message, no text) and returns
  `ValueError(f"This reading can't be shown: stage converter failed for reading {run_id}.")`.
- **`ReceiptService.get` does not raise for a conversion failure.** It has ~30 internal callers (`publish` `:116`,
  `ExtractionService.enqueue` `extraction.py:5329`, `history` `:5376`, `receipt_batch.py:71`, `donations.py:194,316`, `reasoning.py:250,289,302`,
  `manager.py:1382,1607,2175,2189`, `page_image`, `preview`), so it keeps today's behaviour: for a `PDFResult` it builds
  `layout_context` as today (now through shared pages, byte-identical); if that conversion raises `ConversionError`, the key is left
  out (only an unconvertible reading, which no correct reading is, ever lacks it). Every other caller is therefore unaffected (FR-06
  "other readings are unaffected"; enqueue still creates the extraction run).
- **`ReceiptService.view(run_id)`** = `get(run_id)` plus `pages_of(read_result(result))` for every reading with a result (PDF and
  image); on `ConversionError` it raises `reading_unavailable(...)`. Only the route `GET /api/receipt-runs/{run_id}` (`api.py:2134`)
  changes from `get` to `view`, so it returns 400 `{"detail": …}` through `api.py:717-719` (SC-10.2) and, for every convertible reading,
  exactly `get`'s body (CK-API.1). History (`api.py:2126-2129`) never converts and still lists the reading.
- **Extraction run.** Right after `evidence = read_result(parse["result"])` (`extraction.py:5898`) the run calls `pages_of(evidence)`
  and turns a `ConversionError` into `reading_unavailable(parse_run_id, exc)`, which the run records as its `error` (`str(exc)` for a
  `ValueError`, `:6049`): the extraction run ends `failed` naming the reading and stage `converter` (SC-10.1). Other direct
  `read_result` callers (`pdf_import.py:885`, `statement_tables.py:1109`, `ledger.py:1971`, `reasoning.py`) see `ConversionError` as a
  `ValueError` through their existing handling; `index_quietly` keeps swallowing a failure of one reading.
- `saved_lines(value)` keeps its rule on the raw JSON (`page.get("layout")` is a dict key, not a `PDFLayout` read): old minimal
  payloads are indexed as before; layout payloads go through `read_result` → shared pages.

### P5 Consumers read the shared page (FR-04, OD-4)
Signatures that take a `PDFPage`, a `PDFResult` or a `ReceiptResult` keep taking them and call `shared_of`/`pages_of` first, so
callers and most tests are untouched. Every listed read becomes a shared-page read:

| Today | Becomes |
|---|---|
| `page.method == "embedded_text" and page.layout is not None` (engine gates: `table_engine:1083`, `charge:700`, `pay:873`, `item:715`, `holding:490`, `extraction:5914-6146`, `statement_rows:135`, `statement_tables:1066,1142`, `pdf_import:531,643,741`, `investment_tables:549`) | `shared.coordinate_system is not None` — set exactly for an `embedded_text` page with a layout, even one with no words (P1, P2); vision pages convert without positions (P3), so the set of pages read is today's |
| `page.layout is not None` without a method test (`statement_tables:488`, `extraction:1461`) | the same positions test. Equivalent: `cell_words` keys come only from cells of grids the engine reads (ids are page-prefixed, extra vision-page entries were never looked up), and `pdf_layout_review` issues exist only for `embedded_text` pages (`complete_pdf:80`), so `waived` is unchanged. MX-1 in SC-06 and CH-3 cover a mixed file |
| `native_page(page)` | `shared_of(page).eligibility == "eligible"` |
| `project_page(page)` | walk `shared.blocks`: text blocks emit `TextLine(id, text, block_ids=[block.id])` from `layout_lines`; table blocks emit row lines `{grid.id}-row-{n}` (= `row_ids[n]`) and the same `SimpleNamespace` cells, `source="pdf_text"` |
| `evidence_tables`/`context_tables` reading `page.vision_tables.tables` | rebuild `VisionTable` objects from `shared_page.model_grids(page)` (the `vision_model` and `text_separators` grids; a helper in a READER file, so no `"pdf_text"` comparison appears in `layout_context.py` outside the allowlisted functions, H2) (inverse of P2's mapping; equal to the saved models, so dumps are byte-identical) |
| `viewer_context` | unchanged code over the above (only `source == "pdf_text"` tables) |
| `PageView(layout)` (`table_engine:50-91`) | `PageView(page: SharedPage)`; `TypeError` for anything else; `self.page = page` replaces `self.layout`; `box`/`baseline`/`size`/`rows`/`row_of`/`line_of` computed from `pieces`, `to_preview`, `text_size`, `layout_lines` with today's expressions |
| `view.layout.characters`/`.page_to_preview`/`.words` + `characters[i].bbox` (`item_tables:237-257`, `holding_tables:304-319`) | `view.page.to_preview`, `{piece.id: piece}`, `piece.glyph_boxes[:cut]`/`[cut:]`; `len(word.character_indexes)` → `len(piece.glyph_boxes or ())` (a piece without glyph boxes is never split: only photo pages lack them) |
| `read_page(number, layout_page, previous)` (`table_engine:967`), `layout_page.tables` (`:969`, `:1045`) | `read_page(number, shared, previous)`, `printed_grids(shared)`, `piece_ids` |
| `page.layout.lines` (`charge:711`, `item:741`, `holding:947`, `statement_rows:209`, `statement_tables:486`, `paystub_tables:426,546-550`), `view.layout.lines` (`pdf_import:701`) | `shared.layout_lines` |
| `page.layout.words` (`paystub_tables:431`, `statement_tables:1158`), `view.layout.words` (`pdf_import:854`) | `shared.pieces` |
| `layout.tables`, `table.rows/.columns`, `cell.word_ids` (`pdf_import:280-308,345-346,357,369,402-404,743-745,860`, `statement_tables:488`) | `printed_grids(shared)` (the only way outside the converter to reach `pdf_text` grids, H2), `row_count`/`column_count`, `piece_ids`; `native_rows(table: PDFTable, …)` annotation becomes `Grid` |
| `layout.raw_text` (`pdf_import:444,452`) | `shared.text` |
| `layout.issues == ["unresolved_columns"]` (`extraction:1461`, `pdf_import:408,779`) | `shared.position_review == "columns_only"` |
| `PageMap(page)` (`paystub_tables:415-431`) | built from `shared_of(page)`; still accepts a `PDFPage` |

Engines and finance modules import `SharedPage`/`shared_of`/`pages_of` and never `PDFLayout` (CK-STATIC.4). `table_engine` keeps
importing the helper functions `point` and `visual_box` from `pdf_layout` (functions, not the type). New `ENGINES_VERSION =
"table-engines-1"` in `table_engine.py` (the record's `table_engine` version, P8) and `table_engine.read_pages(pages, currency=None,
amounts=True)`, with `read(result, …)` = `read_pages(pages_of(result), …)`. Same for `item_tables.read_pages` (the shadow path, P7).
New `HANDOFF_VERSION = "handoff-1"` in `layout_context.py`.

`app/static/trace.js` keeps reading `pages[].layout` from `GET` (FR-04; the response is unchanged). `scripts/statement_diagnose.py`
(not under `src/`, not in the suite) has its four `PageView(layout)` calls moved to `shared_of(page)`, and its `layout.tables` loop
(`:509-515`) moved to `printed_grids(shared_of(page))` with `row_count`, so it keeps running against the changed `native_spec`.

### P6 Format parsers and the reader (FR-03, FR-08, OD-5) — `documents/format_parsers.py` (new)
- The pure parse helpers move here unchanged: `parse_lines`, `v6_lines`, `parse_layout_text`, `parse_spans`, `_spans_reading`'s row
  building (with `vision_layout.build_rows`), `_validated_tables`' check. `models/vision.py` re-exports each moved name (tests and evals
  import them from `vision`).
- `parse_reply(format, attempt, text) -> ParsedReply` (lines, raw tables, `table_issue`, rows, spans, notes): `json.loads(text)` and
  exactly today's shape checks per format and attempt (`main`: v7 keys `{"lines"}`/`{"lines","tables"}` `:434`; rescue `{"lines"}`
  `:450`; v6/layout-text `:308`, `:317`; spans `:346`), raising today's exception types, so `transcribe`'s `try` blocks behave as
  now. `transcribe`, `_transcribe_text` and `_transcribe_spans` call it; they then build `VisionText` in the same `try` as today.
- `VisionText` gains `reply: str = Field(default="", exclude=True, repr=False)` and `attempt: Literal["main", "rescue"] =
  Field(default="main", exclude=True, repr=False)`: the exact string `request_completion` returned for the attempt that parsed (the
  rescue text is kept in a variable before `json.loads`). `exclude=True` keeps every dump unchanged; `repr=False` keeps it out of any
  repr or log.
- `FORMAT_PARSERS = {"v7-lines": …, "spans": …, "v6-text": …, "layout-text": …}`; each is a callable `(reply, *, attempt="main",
  line_prefix="line-", start=0, page=1, frame=None) -> SharedPage` with its own `NAME`/`VERSION` (`"v7-lines-parser-1"`,
  `"spans-parser-1"`, `"v6-text-parser-1"`, `"layout-text-parser-1"`). Line ids follow today's numbering (`line-N` from
  `transcribe_preview`, `page-N-line-M` from `complete_pdf` with `line_prefix="page-N-line-"`); grids from validated tables. Without
  boxes: verdict `no_positions`. `spans` with a `frame` (`ImageFrame(width, height, to_preview)`, built by `ImageFrame.of(size,
  clockwise_rotation, scale, offset)`): pieces carry the answered `bbox_2d` in `image_pixels`, `to_preview` maps them, `baseline None`,
  `glyph_boxes None`, `text_size` = median piece height, one `layout_line` per `build_rows` row (its pieces), one text block, verdict
  `eligible`. Any failure raises `FormatError(ValueError)` with fixed text `from None` (P-ERR: no reply text in message or repr).
- The app reads only with `v7-lines` (D2); the record's `format_parser` stage names the `v7-lines` parser and version.

### P7 Shadow engine (FR-07, D6) — `documents/shadow_engine.py` (new)
`shadow_engine_rows(page: SharedPage) -> dict[str, list]`: `{"table_engine": rows of table_engine.read_pages([page]),
"item_tables": rows of item_tables.read_pages([page])}`. Pure; requires `page.coordinate_system is not None` (else `ValueError`). Not
imported or called by any other `src/` module (SC-11.4 static test). No amount is recorded anywhere (D1).

### P8 Raw replies and stage records (FR-08 – FR-11, FR-13 – FR-15, FR-17, FR-21; N10) — `documents/reading_stages.py` (new)
- **Files**, directly inside `extracted/<run_id>/` (where the 2 GiB check's `glob("*/*")` looks, FR-21; never in `page-N/`):
  raw replies `raw-reply-page-{p}-{attempt}.txt` or `raw-reply-page-{p}-region-{r}-{attempt}.txt` (exact UTF-8 bytes of the reply
  string), and `stage-record.json`. The name patterns are constants only in this module (SC-16.4 static check).
- **`ReplyKeeper(folder, run_id, model_id)`**: `keep(page, region, reading)` is called right after each successful `transcribe`
  (per image, per region, per scanned page, per group page image). Bytes over 1 MiB (`len(reply.encode()) > 1_048_576`) → not written,
  entry `missing`/`too_large`; else `write_atomic`; any `Exception` → entry `missing`/`write_failed`, the `<name>.pending` leftover
  removed, one log line (run id, error type). It never raises. It records per (page, region): `attempt`, `prompt_version =
  READING_FORMATS[active_format()]`, `model_id`, raw reply status and file name, and keeps the reply text in memory (also when the file
  is `missing`) for the record builder's parser check. The kept bytes are always `reading.reply` encoded: a test that stubs
  `transcribe` with a bare `VisionText` (e.g. `tests/test_regions.py:102`) gets an empty file marked `kept`, which is the truth about
  that reply; the app's `transcribe` always sets it.
- **Write order (N10).** Each reply is written as soon as its attempt parses, **before** `result.json` (and before the next page or
  region is read). So SC-22's premise holds (a held reading has its reply on disk and no `result.json`). A failed attempt's reply is
  never written (D4), so SC-21 (c) uses the contract's stated variant: **SC-04-V1's scanned PDF** (pages 1 – 2 replies exist when page 3
  fails).
- **Wiring.** `transcribe_preview(folder, config, work=None, replies=None, page=1)` and `complete_pdf(folder, config, digest, work=None,
  replies=None)` call `replies.keep(…)` when given (`None` = today's behaviour, used by evals and existing tests). `ReceiptService.run`
  builds one keeper per run and passes it to the single path and to each group page (`page=number`, files still in the run folder).
- **Record** (`write_record(folder, run_id, parser_version, keeper)`), called in `run` after `result.json` is complete and
  `work.check()` has passed, **before** `publish`: it loads `result.json` through `read_result` (so `vision_tables` are restored exactly
  as every later load sees them, and the `model_tables_preferred` verdict equals today's `native_page`), builds per page (and per region
  for regions) the stage list below, and `write_atomic`s `stage-record.json`. What each `ran` attests: `converter` and `shared_page` —
  `convert_layout` produced a valid page; `format_parser` and `shared_page` — `FORMAT_PARSERS["v7-lines"]` run on the kept in-memory
  reply (with the attempt and the page's line numbering) produced a valid page whose lines and grids equal that page's (or region's)
  lines and tables in `result.json`; `handoff` — the handoff projection (`evidence_lines`/`context_tables` for that page) ran on it. A
  mismatch or error is a record-build failure (below), never a reading failure. Any failure (building or writing) → one log line `"stage record not written run=%s
  error=%s"` with the exception class only, no record file (`.pending` removed), and the run publishes as it would have (FR-17). So
  SC-21 (a1): a crash after the record and `result.json` → reopen publishes, record present; (a2): a crash at the record write → reopen
  publishes, record "none".
- **Record shape** (`schema: 1`): `{"schema": 1, "run_id", "parser_version", "pages": [{"page", "region" (null when none), "path":
  "pdf" | "photo", "stages": [...]}]}`. Stage entries `{"name", "status", "version"?, "reason"?}`; a `not_run` stage has **no
  `version` key** (C-REC: absent, asserted). PDF path: `pdf_extraction` `ran` `PDF_VERSION`; `converter` `ran` `pdf-converter-1`;
  `shared_page` `ran` `1`; `table_engine` `eligible` `ENGINES_VERSION` or `not_run` + the verdict's reason; `handoff` `ran`
  `HANDOFF_VERSION`; `reasoning` `not_run` `runs_at_extraction`. Photo path: `image_reader` `ran` `VISION_VERSION` with `model_id`,
  `prompt_version`, `attempt`, `raw_reply: {"status": "kept" | "missing", "reason"?}`; `format_parser` `ran` `v7-lines-parser-1`;
  `shared_page`; `table_engine` `not_run` `no_positions`; `handoff`; `reasoning`. The verdict of a PDF page comes from
  `convert_layout`; the builder also runs the handoff projection on the page (so `handoff: ran` is true). No text, no reasoning or
  extraction version (C-NOTEXT).
- **Read functions (FR-15):** `record(store, run_id) -> dict | None` (`None` = "no stage record": no file, or an unreadable one,
  logged) and `raw_replies(store, run_id) -> list[{page, region, attempt, status, bytes}]` (kept files listed by the record; `[]`
  without a record). Used by tests and feature 2; nothing in `app/` or `app/static/` references them (CK-API.3).
- **Reuse/Read again (FR-13):** `enqueue` reuse returns the existing run, so nothing is written; `force=True` makes a new run and folder.

### P9 Removal, active runs and the library-open sweep (FR-10, FR-13, FR-23, FR-24; OD-6, OD-7, OD-9; N9)
- **`discard(folder, run_id)`** removes the raw-reply files, `stage-record.json` and their `.pending` leftovers, nothing else. It
  tries every file even when one fails; if any removal fails (e.g. `PermissionError`) it logs exactly one line per call (run id, the
  first failure's error class) and returns; it never raises. With SC-21 (c)'s variant (SC-04-V1's scanned PDF: two reply files, the
  removal double failing only the first attempt on the page-1 reply's path), the handler leaves only the page-1 reply, logs once, and
  the next library open removes it: the double's call count on that path is 2, and on the page-2 path 1.
- **Handler removal (OD-7).** In `ReceiptService.run`, each of the three handlers (`Cancelled`, `TimeoutExpired`, `Exception`) calls
  `self.state(...)` then `discard(folder, run_id)`: the same step that sets the status. A run whose folder doesn't exist yet is a no-op.
- **`ACTIVE`** (module-level `ActiveRuns`: a set under a lock; `add`, `remove`, `snapshot`). `ReceiptService.run` wraps its whole body
  in `with reading_stages.active_run(run_id):`, so a run is active on whichever thread runs it, until its handler finishes.
- **`sweep(store, active=None)`** (`active` defaults to `ACTIVE.snapshot()`): for every `parse_runs` row with status `failed`,
  `cancelled` or `interrupted` and an id not in `active`, `discard(...)`. Never touches `queued`, `running`, `succeeded`, `partial`;
  idempotent; never raises (a database error is logged and the sweep ends). Exposed so tests call it directly (N9: at a real library
  open nothing is running and `recover()` has already moved every `queued`/`running` row).
- **Only caller:** `Manager.open_library`, right after `for service in (...): service.recover()` (`app/manager.py:1144-1145`), inside
  `if store is not previous`. Reopening the same root runs neither, as today. `ReceiptService.recover` and the `ReceiptBatches`
  handlers are not edited (OD-9; CK-STATIC.6 proves no removal is reachable from them).

### P10 Versions
Unchanged (asserted, CH-6): `PDF_VERSION`, `GROUP_VERSION`, `VISION_VERSION`, `REASONING_VERSION`, `EXTRACTION_VERSION`. New, each
pinned by FR-20 goldens or the record: `SHARED_PAGE_VERSION = 1`, `PDF_CONVERTER_VERSION`, `SAVED_IMAGE_CONVERTER_VERSION`, the four
parser versions, `ENGINES_VERSION`, `HANDOFF_VERSION`, record `schema: 1`.

### P11 Characterization (CH-1 – CH-7), run at `b98b017` before any `src/` change
`tests/reading_stages_baseline.py` (shape of `tests/table_finder_baseline.py`: `-I`, `sys.path` set-up, importable capture functions,
`main()` only as a script, temporary library, loopback stub servers (`local_model`'s `start_model_server`, and `chunked_model` for
R-HUGE, R-EDGE and the neutrality read below only), synthetic inputs only). It exits 1 and writes nothing when a
premise fails (the plan then stops and asks the human; no expected value is ever edited). It writes `tests/reading_stages_data/`:
- `ch1/<generator>.json.gz` per PDF generator and `ch1/evals_synthetic.json.gz` (canonical JSON, sorted keys): per case and page,
  stripped `result_json`, line ids, `native_page`, `project_page`, `viewer_context`, `saved_lines`, `citation_lines` ids,
  `evidence_lines`/`evidence_tables`/`context_tables` (ids and dumps), `PageView(layout)` rows (word ids), `baseline`, `box`, `size`,
  `row_baseline`, engine rows (`table_engine.read`, `charge_tables.read`, `pay_tables.read`, `item_tables.read`, `holding_tables.read`,
  dataclasses dumped with `Decimal` as `str`), finance-layer readings (`pdf_import.analyze`, `statement_rows.rebuild`,
  `statement_tables.read`, `receipt_tables.read`, `bill_tables.read`, `paystub_tables.read`, `investment_tables.read`, with the
  arguments the existing generator tests use), and per Record (stub reasoning by schema) every reasoning request payload, recorded
  fields, rows and ledger rows. Also TP-U ×3 and TP-V (native_page false, issue present: premise) and MX-1's text page.
- `ch2.json`: every synthetic image eval case (`evals/synthetic.py` images, `evals/receipt_layouts.py` receipts) and the three
  `tests/reading_format_data` inputs read with their committed `v7-lines` main-shape stubs (`ch2_stubs/<case>.json`, written once
  here from each case's known lines and indents with `reading_format_fixtures.v7_answer`): stripped `result_json`, vision request
  payloads (`dump_vision_requests`), reasoning payloads, recorded fields; plus CH-2-RS-IMG/-SCAN/-GRP (invalid first stub, then a
  `document_text_fallback` stub; page 2 only for the group). Premises as the contract states (the three new captures equal the
  committed `v7_*` files; two requests per rescued page).
- `ch3.json`: SC-02 – SC-08, SC-15, SC-20 inputs (PH-1 with R-MAIN, R-BAD/R-RESCUE, R-BAD/R-BAD, R-HUGE, R-EDGE; MX-1; SC3-PDF; RG-1;
  GR-1; PH-2): stripped `result_json`, line ids, status, error, issue codes, sorted run-folder listing (top level and `page-N/`, with
  sizes). R-HUGE and R-EDGE are delivered by `chunked_model` (contract Doubles; E1); every other reply by `local_model`. Premises as
  the contract states, including the E1 neutrality premise: PH-1 with R-MAIN delivered by `chunked_model` is `succeeded` with stripped
  `result_json` equal to PH-1 with R-MAIN through `local_model`; and R-HUGE's (through `chunked_model`) equals R-MAIN's (through
  `local_model`). The neutrality read is a premise check only, not a separate golden.
- `ch4.json`: the thirteen saved-reading rows of SC-09 (built by `reading_stages_fixtures.saved_reading(version)` from the shapes in
  the version table above; TP-NL with a pipe table and a model-claimed table): `GET` body, `viewer_context`, `saved_lines`,
  `citation_lines`, search hits for a known word, extraction outcome with a fixed stub. Premise: each loads today.
- `ch5.json`: `GET /api/receipt-runs/{id}` for one reading of each kind (text PDF, photo, mixed PDF, two-region photo, group), history
  for each document, `GET /api/settings`; and SC-13.4's family push of the PH-1 fixture: the set of sealed original blob hashes.
- `ch6.json`: the five version constants. `ch7.json`: cap admission at `T − 1`/`T + 1` with a 10 MiB `page-N/` file
  (`PDF_RUN_RESERVATION` patched), and status/error after `recover()` for a run crashed after vs before `result.json` (premises as
  stated in the contract).
- `parsers.json` (SC-03-P): today's `transcribe`/`transcribe_preview`/`complete_pdf` lines and tables for each parser row's reply.
- **Stripped fields** (spec "Nondeterministic outputs"; the test lists them): `id`, `run_id`, `parse_run_id`, `extraction_run_id`,
  `created_at`, `updated_at`, `recorded_at`, any `*_at` timestamp; `model_runs` timing and token fields; the model server port
  (`mask_port`); image data URLs (hashed by `dump_vision_requests`); temporary-folder paths. Each is stripped only where today's
  payload contains it.
- **TP-U and TP-V fixtures (named, as the contract asks).** Each premise (today's `native_page` false, the code present, the page
  `embedded_text`) is checked by CH-1.
  - **TP-U-OVL** `overlapping_text`: a real PDF, `make_pdf(path, [{"items": items + items}])` with TP-1's statement items drawn twice
    (the `tests/test_pdf_layout.py:266-268` precedent).
  - **TP-U-UNI** `unicode_mapping` and **TP-U-DEG** `degenerate_glyph`: a real glyph-level trigger is not reliable (a mapping error
    usually puts U+FFFD in the text, which sends the page to vision, `pdf_reader.py:185`). So both use the **issue-injection double**:
    TP-1 read through the real path with `ReceiptService.child` wrapped so that, after the real PDF child has written `pages.json`, the
    test adds exactly that code to page 1's `layout.issues` and sets `coverage` to `needs_review` (valid `PDFLayout`: the validator only
    requires codes for character errors, `pdf_layout.py:144-153`). Everything after the child (`complete_pdf`, conversion, record,
    publish, Record) is the real code. The same double is used at `b98b017` (CH-1) and after.
  - **TP-V** `model_tables_preferred`: a real one-page PDF `make_pdf(path, [PIPE_TEXT])` whose text prints a pipe-separated table
    with recognisable headings (`Description | Amount` over rows), so `complete_pdf`'s `embedded_tables` saves `vision_tables`
    (`pdf_reader.py:107-112`); if the reader also finds a layout table, the same injection double turns its table blocks into
    `paragraph` blocks with `table_id = None` (`pdf_layout.py:198`: only a table block may cite a table) and empties `tables` (still a
    valid layout, `pdf_layout.py:192-211`). Premise (CH-1): `vision_tables.tables`
    non-empty, layout tables empty, `native_page` false.

### P12 Tests, static checks and existing tests edited
- New files (the contract's names): `tests/reading_stages_fixtures.py`, `tests/reading_stages_baseline.py`, `tests/reading_stages_data/`,
  `tests/test_shared_page.py`, `tests/test_reading_stages_static.py`, `tests/test_reading_stages.py`, `tests/test_reading_stages_saved.py`,
  `tests/test_reading_stages_shadow.py`, `tests/test_reading_stages_retention.py`, `tests/test_reading_stages_leaks.py`,
  `tests/test_reading_stages_storage.py`, `tests/test_reading_stages_concurrency.py`, `tests/test_reading_stages_recovery.py`,
  `tests/test_reading_stages_unchanged.py`. `check_pins()` lives in `tests/reading_stages_fixtures.py`; goldens in
  `tests/reading_stages_data/pins/<producer>/<saved-version-or-shape>.json`, each naming `producer` and `version`.
- **CK-STATIC.1 allowlist:** `documents/pdf_reader.py`, `documents/pdf_layout.py`, `documents/page_converters.py`, and inside
  `ReceiptService.publish` the expressions `page.layout is None`, `page.layout.preview_width`, `page.layout.preview_height`.
  **Exemptions** (file, attribute expression, reason): `documents/table_engine.py` `opened.layout` (`:800`, `:834`, `:978`, `:979`,
  `:981`: the open table's column `Layout`) and `self.layout` inside `Open.relabel` (`:752-753`, the same `Layout`). Only `.layout`
  attribute reads are scanned, so plain names called `layout` (the engine's local variables and parameters of `read_line`,
  `reject_of`, `shifted`, … holding the column `Layout`) are never hits and are not listed. A stale exemption fails the test. CK-STATIC.1a(i): `PageView(...)`
  arguments are `shared_of(...)`/`pages_of(...)` results or parameters annotated `SharedPage`; any untraceable call is listed with a
  reason.
- **`tests/test_table_finder_sites.py` (H2), SL-02 – SL-04:** `PATTERNS` and `ALLOWED` only, exactly as H2 states, each change in the
  slice named there; no test function changes.
- **Existing tests edited (H1; argument expression or fake object only, no assertion changed), SL-04:** `tests/test_bill_engine.py:144,280`;
  `tests/test_statement_rebuild.py:72,80,99,169,188`; `tests/test_paystub_engine.py:110,154,171,344`; `tests/test_receipt_engine.py:164,548`;
  `tests/test_table_engine.py:109,119,129,171,181,190,465,777`; `tests/test_pdf_imports.py:833`; `tests/test_investment_engine.py:137,314,562`
  (each `PageView(<PDFLayout>)` → `PageView(shared_of(<the page>))`); `tests/test_table_engine.py:110,112,781` (`view.layout.words` →
  `view.page.pieces`; a piece has the `.id` and `.text` those lines read); SL-04 re-greps `tests/` for `\.layout\.` reads on a view
  before editing and adds any it finds to its handoff with this same rule; `tests/test_bill_engine_record.py:1009-1010` (the fake
  `SimpleNamespace(number=1, layout=SimpleNamespace(issues=["unresolved_columns"]))` page becomes a minimal valid `SharedPage` with
  `position_review="columns_only"`, built by a fixture helper). `tests/receipt_engine_baseline.py:53` is a once-run historical script,
  not collected by pytest, and is left as it was. Any other existing test failing is a STOP.

### P13 Docs (FR-16)
`docs/documents.md`: under the existing "Reading documents", "Images (vision transcription)", "PDFs", "Several receipts in one file"
and "Several images as one document" headings (none renamed), what is built: the stages per path, the shared page, the converters and
parsers with versions, raw replies (where, when written, when removed, never sent anywhere), the stage record, the library-open sweep.
`docs/open-work.md`: drop feature 1 from the reading-stages plan item, keep features 2 – 4 and their follow-ups, add "Move the
browser's source viewer (`trace.js`) to the shared page" — edited with `Edit` on top of the user's uncommitted hunks, never reverting them.

## Error handling, idempotency and recovery
- **Reply write fails / too large** → reading unchanged; `raw_reply: missing` with `write_failed`/`too_large`; no `.pending` left (FR-11).
- **Record build or write fails** → reading publishes unchanged; record "none"; one text-free log line (FR-17).
- **Run fails, is cancelled or times out** → today's status and message, then `discard` in the same handler (OD-7); a failed
  `discard` is logged and left for the next library open.
- **Crash** (`BaseException` outside `run`'s handlers) → row stays `running`; next library open: `recover()` as today (publish or
  `interrupted`), then `sweep` removes replies/record of `interrupted`/`failed`/`cancelled` runs not active in this process.
- **Batch error mid-session** → `recover()` exactly as today; it removes nothing; a run it sets `interrupted` that later publishes keeps
  its replies and record (SC-22).
- **Saved reading that can't convert** → `GET` 400 naming stage `converter` and the run; extraction fails with the same message; log names
  the converter and version; nothing is rewritten (FR-06).
- **Idempotency.** `sweep` and `discard` are idempotent; writes are `write_atomic`; reuse writes nothing; conversion is pure and cached
  only by object identity.

## Privacy/security and migration impact
- No migration, no new column, no new setting (C-OUTSIDE, CH-5). No new network destination; no request payload changes (CH-2).
- Raw replies are written only to run folders, which backups (only `preview.png`), `.hmshare`, family copies (database + cited originals)
  and donations (`parse_runs.result_json`) never include (SL-08 proves it). Trash removes the whole run folder.
- Reply text never enters a log, status, exception message, repr (`repr=False`), stage record, API response or prompt (SL-07 markers).
  Every new log line carries run ids, stage names, versions and exception class names only.
- File removal is confined to the two name patterns inside a validated run folder (`ReceiptService.folder` regex `:41`, `safe_path`).

## Vertical slices
| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-05, FR-12, FR-15, FR-19, FR-21, FR-24 oracles: CH-1 – CH-7; SC-03-P expectations; SC-13.4 blob set | none (precondition above: `git diff --quiet b98b017 HEAD -- src tests evals scripts`) | `tests/reading_stages_fixtures.py` (all fixtures: TP-1, TP-U-OVL (real overlapping draws), TP-U-UNI and TP-U-DEG (issue-injection double), TP-V (real pipe-table PDF, injection only if a layout table is found), as P11 names them, TP-NL, PH-1 + R-MAIN/R-BAD/R-RESCUE/R-HUGE/R-EDGE, the `chunked_model` double (contract Doubles, E1: R-HUGE/R-EDGE only, plus CH-3's R-MAIN neutrality read; stopped in teardown), MX-1, SC3-PDF, RG-1, GR-1, PH-2, SP-1, saved readings per version, markers, strip list); `tests/reading_stages_baseline.py` (P11); `tests/reading_stages_data/**` written by the script and committed. **No `src/` change. STOP** on any premise failure (exit 1) → ask the human | `.venv/bin/python -I tests/reading_stages_baseline.py` (exit 0, files written); `git diff --quiet b98b017 -- src evals scripts`; `.venv/bin/python -m pytest tests/test_pdf.py tests/test_document_groups.py tests/test_regions.py -q` (fixtures import cleanly; unchanged code) |
| SL-02 | FR-01, FR-02, FR-22 (unit), FR-20 (converter pairs); CK-TYPE.1 – .5, .7; SC-09.5, .6; SC-18 (converter pairs) | SL-01 | `documents/shared_page.py`, `documents/page_converters.py` (P1 – P3, `shared_of`/`pages_of` and cache of P4, `ConversionError`); `shared_page.printed_grids`; H2's SL-02 edits to `tests/test_table_finder_sites.py`; `tests/test_shared_page.py` (`-k "type or converter or pins"`); pins for FR-02 × v3/v4 (one per PDF generator) and v1/v2 (TP-NL), FR-22 × every image/group version and `receipt-ocr-v1` and a PDF vision page. No consumer changed yet | `.venv/bin/python -m pytest tests/test_shared_page.py -q`; `.venv/bin/python -m pytest tests/test_pdf.py tests/test_pdf_layout.py tests/test_vision_tables.py tests/test_table_finder_sites.py -q` |
| SL-03 | FR-04 (handoff, viewer, search), FR-05, FR-06, FR-14 (load), FR-15 (GET unchanged); CK-TYPE.6; SC-09.1 – .4, .6a, .7; SC-10 (+V1); CK-API.1 – .2; SC-14.1 for handoff items | SL-02 | `documents/layout_context.py` (P5 rows for `native_page` … `saved_lines`, `HANDOFF_VERSION`); H2's SL-03 edit (`native_page` entry); `documents/receipt_service.py` `get` (layout context through shared pages, key omitted on `ConversionError`) and new `view` (P4); `app/api.py:2134` (`get` → `view`); `documents/extraction.py:5898` (`pages_of` + `reading_unavailable`); `documents/page_converters.py` `reading_unavailable`; `tests/test_reading_stages_saved.py`; `tests/test_reading_stages_unchanged.py -k "handoff or api"` | `.venv/bin/python -m pytest tests/test_reading_stages_saved.py tests/test_shared_page.py -q`; `.venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k "handoff or api" -q`; `.venv/bin/python -m pytest tests/test_layout_consumers.py tests/test_text_index.py tests/test_pdf.py tests/test_api.py tests/test_document_groups.py tests/test_vision_indent.py tests/test_paystub_cleanup.py tests/test_extraction.py tests/test_table_finder_sites.py -q` |
| SL-04 | FR-04 (engines, finance layers, extraction), FR-12 (PDF side); CK-STATIC.1 – .5; SC-01.1 – .2, SC-01-V1 (C-SAME parts); SC-14.1 – .4 for every CH-1 case | SL-03 | `documents/table_engine.py` (`PageView(SharedPage)`, `read_pages`, `ENGINES_VERSION`), `charge_tables.py`, `pay_tables.py`, `item_tables.py` (`read_pages`), `holding_tables.py`, `extraction.py`, `finance/pdf_import.py`, `statement_rows.py`, `statement_tables.py`, `receipt_tables.py`, `bill_tables.py`, `paystub_tables.py`, `investment_tables.py` (P5 table); `scripts/statement_diagnose.py` call sites; the H1 and H2 test edits (P12 lists only); `shared_page.printed_grids`; `tests/test_reading_stages_static.py` (CK-STATIC.1 – .5); `tests/test_reading_stages_unchanged.py -k "pdf or pageview or versions"`. **STOP:** any CH-1 difference; any existing test outside the H1/H2 lists failing; a new grid-read hit at an unlisted consumer site | `.venv/bin/python -m pytest tests/test_reading_stages_static.py -q`; `.venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k "pdf or pageview or versions" -q`; `.venv/bin/python -m pytest tests/test_table_engine.py tests/test_table_engine_generator.py tests/test_table_engine_record.py tests/test_bill_engine.py tests/test_bill_engine_record.py tests/test_bill_engine_generator.py tests/test_paystub_engine.py tests/test_paystub_engine_generator.py tests/test_paystub_engine_record.py tests/test_receipt_engine.py tests/test_receipt_engine_generator.py tests/test_receipt_engine_record.py tests/test_investment_engine.py tests/test_investment_engine_generator.py tests/test_investment_engine_record.py tests/test_statement_rebuild.py tests/test_pdf_imports.py tests/test_layout_consumers.py tests/test_extraction.py tests/test_paystub_split.py tests/test_bill_split.py tests/test_invoice_engine.py tests/test_table_finder_record.py tests/test_table_finder_sites.py tests/test_table_finder_unchanged.py -q` |
| SL-05 | FR-03, FR-07, FR-08 (reader), FR-12 (photo side), FR-20 (parser pairs); SC-03-P (all rows); SC-11; SC-18 (parser pairs); SC-14.1 for CH-2 | SL-04 | `documents/format_parsers.py` (P6); `models/vision.py` (calls the parse layer; `VisionText.reply`/`attempt`; re-exports); `documents/shadow_engine.py` (P7); `tests/test_shared_page.py -k "parser or pins"`; `tests/test_reading_stages_shadow.py`; `tests/test_reading_stages_static.py -k shadow`; `tests/test_reading_stages_unchanged.py -k photo`. **STOP:** any CH-2 difference; SC-11 yielding no rows (raise to the human: D6's premise) | `.venv/bin/python -m pytest tests/test_shared_page.py tests/test_reading_stages_shadow.py tests/test_reading_stages_static.py -q`; `.venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k photo -q`; `.venv/bin/python -m pytest tests/test_vision_indent.py tests/test_vision_tables.py tests/test_eval_tasks.py tests/test_evals.py tests/test_document_groups.py tests/test_regions.py tests/test_pdf.py tests/test_table_finder_sites.py -q` |
| SL-06 | FR-08, FR-09, FR-10 (keep + handler removal), FR-11, FR-13, FR-14, FR-15, FR-17, FR-21; SC-01 – SC-08 (incl. SC-03-V1, SC-04-V1 – V4, SC-07-V1/V2), SC-12, SC-15, SC-19; CK-API.3 – .4; C-REC, C-NOTEXT, C-OUTSIDE, C-FOLDER, C-GONE | SL-05 | `documents/reading_stages.py` (`ReplyKeeper`, `write_record`, `record`, `raw_replies`, `discard`); `documents/receipt_service.py` `run` (keeper, record, handler `discard`); `models/vision.py` `transcribe_preview(replies, page)`; `documents/pdf_reader.py` `complete_pdf(replies)`; `tests/test_reading_stages.py` (plus the plan-level `partial` test of R-6; SC-04-V4 uses the timeout double below; SC-05.2 – .3 read R-HUGE/R-EDGE through `chunked_model`, SC-05.1 R-MAIN through `local_model`); `tests/test_reading_stages_storage.py`; `tests/test_reading_stages_unchanged.py -k "api or ck_api"` | `.venv/bin/python -m pytest tests/test_reading_stages.py tests/test_reading_stages_storage.py -q`; `.venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k "api or ck_api or photo or pdf" -q`; `.venv/bin/python -m pytest tests/test_pdf.py tests/test_document_groups.py tests/test_regions.py tests/test_vision_indent.py tests/test_jobs.py tests/test_reading_formats.py tests/test_reading_format_capture.py tests/test_api.py -q` |
| SL-07 | FR-10 (only handler and sweep remove), FR-18, FR-23, FR-24; SC-16, SC-20 (+V1), SC-21 (a1, a2, b, c via SC-04-V1, V1 – V4), SC-22 (+V1 – V5); CK-STATIC.6 | SL-06 | `documents/reading_stages.py` (`ACTIVE`, `active_run`, `sweep`); `documents/receipt_service.py` `run` wrapped in `active_run`; `app/manager.py` `open_library` calls `sweep(store)`; `tests/test_reading_stages_recovery.py`, `tests/test_reading_stages_concurrency.py`, `tests/test_reading_stages_leaks.py` (SC-16's SC-05.2 – .3 runs and their request bodies through `chunked_model`), `tests/test_reading_stages_static.py -k cleanup`. Every thread wait has a 10 s timeout | `.venv/bin/python -m pytest tests/test_reading_stages_recovery.py tests/test_reading_stages_concurrency.py tests/test_reading_stages_leaks.py tests/test_reading_stages_static.py -q`; `.venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k "photo or pdf" -q`; `.venv/bin/python -m pytest tests/test_jobs.py tests/test_reading_formats.py tests/test_reading_format_capture.py tests/test_document_groups.py tests/test_reading_stages.py tests/test_table_finder_sites.py -q` |
| SL-08 | FR-19, Invariants (retention); SC-13, SC-17 | SL-07 | `tests/test_reading_stages_retention.py` only. A `src/` change only if a new file is found leaving the run folder (brought to the orchestrator first) | `.venv/bin/python -m pytest tests/test_reading_stages_retention.py -q`; `.venv/bin/python -m pytest tests/test_backup.py tests/test_trash.py tests/test_family_hub.py -q` |
| SL-09 | FR-16 | SL-08 | `docs/documents.md`, `docs/open-work.md` (P13). `docs/open-work.md` carries the user's uncommitted hunks: the slice edits on top of them with `Edit` and commits **only its own hunks** (a patch of just those hunks, staged with `git apply --cached`); if a feature hunk overlaps a user hunk it leaves the file uncommitted and tells the human. Never `git checkout`/`restore` of that file | Review the diff; `grep -rhoE 'docs/[a-z-]+\.md "[^"]+"' src tests \| sort -u` — each heading still exists; `git diff docs/open-work.md` still contains the user's pre-existing hunks; headings of `docs/documents.md` unchanged (`git diff b98b017 -- docs/documents.md \| grep '^[-+]#'` empty) |

## Final verification
After SL-09, once, on the final tree:
```
.venv/bin/python -m pytest -q
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_document_v2_browser.py tests/test_document_search_browser.py \
  tests/test_table_finder_browser.py tests/test_paystub_engine_browser.py tests/test_bill_engine_browser.py -q
```
Before SL-01 the implement orchestrator runs the same two commands on START_HEAD and records failing test ids in
`plans/reading-stages/baseline-failures.txt` (referenced from `progress.yaml`); those are the only accepted failures. SC-14.3: no
existing test file differs from `b98b017` except the P12 H1 and H2 lists (`git diff --stat b98b017 -- tests` lists only new files and those).
SC-14.4: `git diff <the SL-01 commit that writes tests/reading_stages_data/> -- tests/reading_stages_data/ch* tests/reading_stages_data/ch2_stubs tests/reading_stages_data/parsers.json`
is empty. SC-10.6 (the document page's display of a 400) is observed by validate-feature on the synthetic instance, not asserted here.

## Requirements & scenarios coverage matrix
| Req | Slices | Scenarios / checkpoints |
|---|---|---|
| FR-01 | SL-02, SL-03 | CK-TYPE.1 – .6, SC-03-P, SC-09.6a |
| FR-02 | SL-02, SL-03, SL-06 | CK-TYPE.3, .5, .7, SC-01.3, SC-01-V1, SC-09.6a, SC-18 |
| FR-03 | SL-05 | SC-03-P, SC-02 |
| FR-04 | SL-03, SL-04 | CK-STATIC.1 – .5, CK-TYPE.6, SC-14.1, .3 |
| FR-05 | SL-01, SL-03 | SC-09.1 – .4, .6a, .7 |
| FR-06 | SL-03 | SC-10, SC-10-V1 |
| FR-07 | SL-05 | SC-11 |
| FR-08 | SL-05, SL-06 | SC-02.1, .4, SC-06.3 |
| FR-09 | SL-06 | SC-06 |
| FR-10 | SL-06, SL-07 | SC-02 – SC-04, SC-04-V1 – V4, SC-06 – SC-08, SC-07-V2, SC-22 |
| FR-11 | SL-06 | SC-05 (.2 – .3 through `chunked_model`) |
| FR-12 | SL-01, SL-04, SL-05 | SC-14, CH-1 – CH-6, SC-01.1 – .2, SC-02.1 – .3 |
| FR-13 | SL-06, SL-07 | C-REC, SC-01, SC-01-V1, SC-02 – SC-04, SC-06 – SC-08, SC-12, SC-22.5 |
| FR-14 | SL-03, SL-06, SL-07, SL-08 | SC-09.4, SC-17, SC-21.3 |
| FR-15 | SL-01, SL-03, SL-06 | CK-API.1 – .4 |
| FR-16 | SL-09 | review |
| FR-17 | SL-06 | SC-15 |
| FR-18 | SL-07 (and markers in SL-06 tests) | SC-16 (SC-05.2 – .3 runs through `chunked_model`), SC-03.2, SC-05.4, SC-15.2, SC-21.8, P-ERR |
| FR-19 | SL-08 | SC-17, SC-13.2 – .4 |
| FR-20 | SL-02, SL-05 | SC-18 |
| FR-21 | SL-01, SL-06 | SC-19, SC-05.2 – .3 (through `chunked_model`), SC-08.2, CH-7 |
| FR-22 | SL-02, SL-03 | SC-09.5 – .6, SC-10-V1, SC-18, CK-TYPE.7 |
| FR-23 | SL-07 | SC-20, SC-20-V1, SC-22, SC-22-V4 |
| FR-24 | SL-07 | SC-21, SC-21-V1 – V4, SC-22, SC-22-V1 – V5, CK-STATIC.6 |
| Invariants | SL-05, SL-06, SL-08 | SC-13, C-NOTEXT, C-OUTSIDE, SC-11.3 – .5 |

Every SC-01 – SC-22 has a slice: SC-01 – SC-08, SC-12, SC-15, SC-19 SL-06 (SC-01 C-SAME parts SL-04); SC-09, SC-10 SL-03;
SC-11 SL-05; SC-13, SC-17 SL-08; SC-14 SL-04/SL-05 (+ final); SC-16, SC-20 – SC-22 SL-07; SC-18 SL-02/SL-05.

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Environment.** `tmp_path` libraries only (`Store(tmp_path / "managed")` or `Manager(tmp_path / "control", ScanLimits(stability_seconds=0))`);
  the autouse non-loopback socket guard stays on; never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`, `P:\EvalCorpus` or their Linux
  equivalents. Unit tests (no store): CK-TYPE, SC-03-P, SC-18, SC-11.1 – .2. Integration: everything through `ReceiptService.enqueue`
  + `run`, `Manager`, `ExtractionService`, `create_app` + `TestClient`. Browser tests stay opt-in (`RUN_BROWSER_TESTS=1`).
- **Doubles** (the contract's table): `local_model` (`raw_outputs` for exact reply bytes, `by_schema`, `response_gate`, `model_meta`) for
  every vision reply except R-HUGE and R-EDGE; `chunked_model` (`tests/reading_stages_fixtures.py`, E1), used only for R-HUGE and R-EDGE
  (CH-3, SC-05.2 – .3, SC-16's runs of them) and once for R-MAIN in CH-3's neutrality premise: its own `raw_outputs` in call order, each
  reply split on character boundaries into SSE content-delta events of at most 8,000 characters (only the last with `finish_reason`
  `stop`), then `data: [DONE]`; the same `models`/`model_meta` as `local_model`, request bodies recorded in `requests`, a `config`
  (`VisionConfig`, model `synthetic-vision`) on its own masked loopback port, stopped in teardown;
  `monkeypatch` on `reading_stages.write_atomic` for reply-path or record-path faults and on `os.remove`/`Path.unlink` within
  `reading_stages` for the first removal; `Crash(BaseException)` from a chosen write; Hold (`threading.Event` before `result.json`,
  patched around `write_atomic` for that path on A's thread only); Batch-error doubles on `ReceiptService.enqueue`/`run` for B only;
  `PDF_RUN_RESERVATION` patched for the cap; the issue-injection double (P11, TP-U/TP-V); **timeout double (SC-04-V4)**: GR-1 with
  `ReceiptService.child` wrapped to raise `subprocess.TimeoutExpired` for page 2's child only, after page 1's reply was kept (the only
  source of `TimeoutExpired` is `child`, `receipt_service.py:220,240`; holding the stub server's reply would not trigger it) → `failed`
  with today's timeout message, C-GONE (page 1's reply removed).
- **Oracles.** Unchanged behaviour: the SL-01 JSON captured at `b98b017` (never regenerated). New behaviour: the contract's expected
  values (record shape, file sets, statuses, messages). Final state is asserted on `parse_runs` rows, `PRAGMA table_info`, run-folder
  listings with sha256, log records (caplog), and stub-server request bodies, never on the changed code's own output.

## Risks, unresolved decisions, alternatives
- **R-1 Byte-identity of engine rows (FR-04/FR-12).** Mitigation: boxes stay in canvas units with the same affine (P1), `text_size`
  uses the same filter and `median`, pieces keep the word order; CK-STATIC.1a(iii) and CH-1 compare `PageView` rows, baselines and
  size for every generator page before any engine is switched. A difference is a STOP in SL-04, never a baseline edit.
- **R-2 Conversion cost.** `get` converts a PDF reading (for `layout_context`, as today's `viewer_context` reads the layout), `view`
  converts every reading once more, and an extraction converts again on the dumped result. The
  identity cache (P4) makes repeated `native_page`/engine calls on one object free. Accepted: conversion is linear in the layout, already
  parsed by `read_result`.
- **R-3 Cache staleness.** In-place mutation of a page's lists after conversion would not be seen. No `src/` code mutates a loaded page
  after `read_result` (`restore_text_tables` runs inside it); SL-04's full regression list exercises the mutating tests
  (`page.layout = None`), which reassign and so miss the cache.
- **R-4 A new 400.** A saved reading with an unknown layout issue code or an unknown image `parser_version` used to open; it now fails
  (D15). The app has only ever written the eight codes and twelve versions (git history above), so no real reading is affected; CH-4
  proves every historical version still opens.
- **R-5 Shadow rows on a spans page (SC-11).** The engines were tuned on PDF geometry; a spans page might give no rows. SL-05 STOPs and
  asks rather than tuning engines (D6 keeps engines unchanged).
- **R-6 `partial` readings are reachable.** `transcribe_preview` adds `unreadable_text` when the text holds `[unreadable]` or `[no
  visible text]` (`vision.py:507-508`) and `publish` then sets `partial` (`receipt_service.py:155`). SL-06 adds a plan-level test: PH-1
  with an R-MAIN variant whose second line is `[unreadable]` → run `partial`, raw reply kept, record present (C-REC); SL-07 adds that
  the library-open sweep leaves that run's files untouched.
- **R-7 Test runtime.** CH-1 covers 760 generator cases plus evals; the unchanged suite re-reads each. Accepted for the final suite (the
  generator suites already do this); slice checks use `-k` subsets.
- **Alternatives rejected.** Extending `PDFLayout` (D3 forbids); pre-mapping boxes to preview pixels (float drift risk, R-1); writing
  replies only at publish (would leave SC-22 without its premise and lose replies of a run that later publishes after a mid-session
  `recover()`); a pydantic private-attribute cache (breaks `==`); a compatibility `PageView(PDFLayout)` (violates CK-STATIC.1a(ii), H1).
- **Open human decisions:** H1 and H2 (existing-test edits the contract's SC-14.3 allows only when listed).
