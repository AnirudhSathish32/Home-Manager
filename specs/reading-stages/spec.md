# Reading stages: a shared page, per-reading stage records and kept raw replies, with identical output
Feature: reading-stages

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: nothing approved. This is the first of four features decided in `specs/reading-stages/interview.md` (D13). It
restructures how a reading flows into the engines, the handoff and the viewer, and adds two kinds of stored content.
The behaviour it must preserve is described in `docs/documents.md` "Reading documents", "Images (vision transcription)",
"PDFs", "Several receipts in one file" and "Several images as one document"; the engines' behaviour is fixed by the
approved specs `specs/pdf-table-engine*` and is not changed here.

## Decisions already made (interview 2026-12-05; not to be re-asked)
Carried from `specs/reading-stages/interview.md`. Numbers are the interview's.
- **D2 Photo reader.** The app reads every image and scanned page with `v7-lines` (`receipt-vision-v7-indent`) only.
  `spans` and the later `spotting` are eval-only. Choosing the app's reader stays the open-work item "Choose how the
  app reads images".
- **D3 Shared page type.** A new, small, versioned shared page type: lines with stable ids, text pieces with boxes
  when known, reading order, source and coordinate system. Each reader's own output (`PDFLayout` for text PDFs, the raw
  reply for photos) is turned into it by a pure, versioned converter or format parser. Engines, handoff and viewer read
  only the shared type. Saved readings are converted on load; no database migration. First version minimal (only what
  engines, handoff and viewer use); fields are added later with a version bump. Not `PDFLayout` extended.
- **D4 Raw replies.** Only the raw reply of a successful reading is kept: the reply the reading was parsed from. Failed
  attempts (e.g. a first try before the rescue prompt) are not kept. Stored in the reading's own run folder beside
  `result.json`; deleted with the reading or document; never sent anywhere except as D5 allows.
- **D5 (part in scope).** Raw replies are never in `.hmshare` files or family copies. Their inclusion in donations is
  feature 4 (`donate-raw-replies`); until then they are in no donation.
  *Amended by `specs/donate-raw-replies/spec.md`: the donation file and its download are the one allowed carrier of raw replies.*
- **D6 Photo engine is shadow only.** The app's photo path has an engine stage that records "not run: no positions".
  The code that runs the engines on a photo page with boxes is built and tested, but only the eval suite will call it.
  No saved shadow rows and no UI.
- **D7 Nothing changes for documents read today.** For text PDFs and `v7-lines` photos the handoff to the reasoning
  model, the line ids, the engine rows and the recorded fields stay byte-identical, proved on every existing synthetic
  generator and eval case before and after. Saved readings open, cite and extract again as now, with no Read again and
  no migration. New stored content is only the raw reply and each reading's stage record.
- **D14 Raw reply can't be saved.** The reading still succeeds; its stage record says the raw reply is missing.
- **D15 Converter fails on a saved reading.** A defect: tests cover every saved layout version; at run time the
  extraction fails with a clear error rather than guessing.
- **D16 Scanned PDF pages.** Pages read by vision take the photo path; text pages in the same file take the PDF path
  (today's per-page `method`).

## Goal / users / scope / non-goals
**Goal.** Every reading becomes a chain of named, versioned stages with a defined output, without changing anything a
user sees or anything recorded for documents read today. This gives the later eval features (2–4) fixed points to
capture, replay and compare, and lets a new image reader plug in by adding only a format parser.

**Users.** The app's owner (nothing visible changes for them); the developer, who will use the stage outputs in the
evals and when adding readers.

**Stages.**
- Text-PDF page: `pdf_extraction` → `converter` (PDFLayout → shared page) → `shared_page` → `table_engine` → `handoff`
  → `reasoning`.
- Photo, scanned PDF page, or page of a combined image document: `image_reader` → `format_parser` (raw reply → shared
  page) → `shared_page` → `table_engine` → `handoff` → `reasoning`.

**Scope.**
1. The shared page type, versioned, minimal.
2. A pure, versioned converter from `PDFLayout` (every saved layout version) to the shared page.
3. Pure, versioned format parsers from a raw reply to the shared page: `v7-lines` (the app's), and the eval-only
   formats that exist today (`spans` with boxes; `v6-text` and `layout-text` without boxes; see OD-5).
4. A load-time conversion of every saved reading the app can open into shared pages, including a pure, versioned
   converter for saved image readings, which have no raw reply (FR-22; OCR readings per OD-8).
5. The engines, the handoff projection, the viewer context, search indexing and the finance table layers that read
   page geometry today, all reading the shared page instead of `PDFLayout`.
6. A shadow entry point that runs the engines on a shared page with boxes (from a photo), called by nothing in the app.
7. Raw replies of successful image readings kept in the run folder.
8. A stage record per published reading (FR-13, OD-6), and removal of raw replies from runs that do not publish,
   including after a crash, by a sweep that runs only when the library opens (FR-24, OD-7, OD-9).
9. A characterization proof that output for documents read today is byte-identical.
10. Doc updates: `docs/documents.md` (what is built), `docs/open-work.md` (feature 1 removed from the plan item,
    follow-ups kept).

**Non-goals and follow-ups** (each is its own later spec, or stays in open work):
- Feature 2 `stage-replay-evals`: capturing stage outputs in eval runs, replay, one-stage A/B, the synthetic per-stage
  scorecard, the where-to-look list, comparing vision and reasoning candidates on saved inputs, new `summary.json` counts.
- Feature 3 `eval-model-servers`: per-candidate servers and providers, `spotting` format and its parser, PaddleOCR-VL
  on `llama-server`.
- Feature 4 `donate-raw-replies`: raw replies in unredacted donations, the Donate page wording, the
  `docs/donation-consent.md` line.
- Engine amounts recorded on photos (D1), changing the app's photo reader or a Settings choice of reader (D2), saved
  shadow rows or any UI for them (D6), app support for other model servers (D12), tilt or perspective correction for
  engines on photos, raw replies in `.hmshare` or family copies (D5), corpus selection or intake changes (D11).
- Showing the stage record or raw reply on any page or in any existing API response (see OD-1).
- Moving the browser's source viewer (`app/static/trace.js`) from the saved `PDFLayout` in `GET /api/receipt-runs/{id}`
  to the shared page (FR-04): it needs that response to change, which D7 rules out here. Added to open work by FR-16.
- Re-deriving saved readings from their raw replies (a later parser rebuilding a layout): enabled by this feature,
  used by feature 2.

## Existing behavior (verified paths, assumptions, unknowns)
Verified:
- **Text-PDF layout.** `src/home_manager/documents/pdf_layout.py:106` `PDFLayout` (`version: Literal[1]`,
  `source="pdf_text"`, `coordinate_system="pdf_canvas"`, `page_to_preview` affine, `characters` with `font_size` and
  `origin`, `words`, `lines`, `blocks`, the reader's own `tables`, `coverage`, `issues`). Saved inside `PDFPage.layout`
  (`documents/pdf_reader.py:23`) for `LAYOUT_PDF_VERSIONS` = `pdf-pages-v3-layout`, `pdf-pages-v4-indent`
  (`pdf_reader.py:17`). Older PDF readings (`pdf-pages-v1`, `-v2-tables`) and image pages have no layout.
- **Per-page path.** `PDFPage.method` is `embedded_text` or `vision_model`; `pdf_reader.worker` chooses per page
  (fallback when under 40 non-space characters, a replacement character, or no layout words), and `complete_pdf` reads
  vision pages with `models/vision.transcribe`, per region when a page holds several receipts.
- **Engines read `PDFLayout` directly.** `table_engine.PageView(layout)` (`documents/table_engine.py:50`) uses
  `characters` (median `font_size`, first character `origin` for baselines), `words`, `lines`, `page_to_preview`.
  `charge_tables`, `pay_tables`, `item_tables`, `holding_tables` each read only `page.method == "embedded_text"` pages
  with a layout (e.g. `charge_tables.py:700`, `item_tables.py:715`). `PageView(page.layout)` is also built in
  `finance/pdf_import.py:343,695`, `finance/statement_rows.py:72`, `finance/statement_tables.py:1157`; `native_page`
  gates `finance/receipt_tables.py:442`, `finance/bill_tables.py:318`, `finance/paystub_tables.py:500,546,611` and
  `documents/extraction.py` (`:1540`, `:1805`, `:2125`, `:2792`). 17 modules reference `.layout`/`PDFLayout`/`PageView(`
  (round 2 recount: the engine modules, `layout_context`, `extraction`, `pdf_layout`, `pdf_reader`, `receipt_service`,
  and `finance/` `bill_tables`, `investment_tables`, `paystub_tables`, `pdf_import`, `receipt_tables`, `statement_rows`,
  `statement_tables`; `investment_tables.py` was missing from the list above). `PageView` is also named as a type and
  constructed in the engine modules themselves (`charge_tables.py:704`, `pay_tables.py:877`, `item_tables.py:718`,
  `holding_tables.py:493`, `table_engine.py:967`), its constructor reads the `PDFLayout` it is given
  (`table_engine.py:55-73`) and keeps it as `view.layout`, which `item_tables.py:237-239` and `finance/pdf_import.py:701`
  read. Not every `.layout` is a `PDFLayout`: the engines' own column layout of an open table is `opened.layout`
  (`table_engine.py:800,834,978-981`).
- **Saved text pages without a layout.** Every page of `pdf-pages-v1` and `pdf-pages-v2-tables` has `layout` `None`
  (`PDFPage.layout` is optional, `pdf_reader.py:28`; `complete_pdf` sets it only when the manifest has one,
  `pdf_reader.py:79`), so `native_page` is false and the handoff uses its saved `lines` and `vision_tables`
  (`layout_context.py:12-15,43-68`). An `embedded_text` page's `vision_tables` are rows rebuilt from pipe-separated text
  with `origin: "text_separators"` (`vision_tables.py:79-100`, `receipt_schema.py:62`), not cells a model claimed.
- **Engine gate and handoff depend on more than geometry.** `native_page` (`layout_context.py:12-15`) is true only for an
  `embedded_text` page with a layout whose `issues` contain none of `overlapping_text`, `unicode_mapping`,
  `degenerate_glyph`, and which does not have (no layout tables but some `vision_tables`). `project_page` (`:18-39`) walks
  `layout.blocks` in order, emits text lines with `block_ids`, and turns each `kind == "table"` block's `layout.tables`
  entry into row lines `{table.id}-row-{n}` and cells carrying `id`, `text`, `line_ids`, `word_ids`, `row_span`,
  `column_span` and `header_rows`. `viewer_context` (`:76-86`) returns those cell fields for `source == "pdf_text"` tables.
  Model-claimed tables (`vision_tables`, `receipt_schema.py:42-60`) reach the handoff through `context_tables` (`:58-68`).
- **Other readers of the saved layout.** `receipt_service.publish` checks each page preview's size against
  `page.layout.preview_width/height` (`receipt_service.py:136-139`). The browser's `app/static/trace.js:468-498` reads
  `pages[].layout` (`lines`, `blocks`, `tables`, `words`, `page_to_preview`, `preview_width/height`) from
  `GET /api/receipt-runs/{id}`, whose body is `receipt_service.get` (`api.py:2131-2134`, `receipt_service.py:83-100`).
- **A saved reading that fails to load today.** `get` calls `read_result` (`receipt_service.py:93`), and any `ValueError`
  becomes HTTP 400 `{"detail": <message>}` (`api.py:717-719`).
- **Handoff today.** `documents/layout_context.py`: `native_page` (`:12`), `project_page` (`:18`, lines
  `{id, text, block_ids}` and table rows `table-…-row-N` with cells), `evidence_lines`, `evidence_tables`,
  `context_tables`, `citation_lines`, `viewer_context` (used by `receipt_service.get`, `:97`), `saved_lines` (used by
  `library/text_index.py:73,177`). Reasoning consumes `context_tables` and `evidence_lines` (`documents/reasoning.py:106,209`).
- **Image reading today.** `models/vision.py` `transcribe` makes one call; on an unparsable answer it makes one rescue
  call (`document_text_fallback`). `request_completion` (`models/model_client.py:264`) returns the reply text; the reply itself is
  not kept anywhere. `transcribe_preview` writes `result.json` (`ReceiptResult`, `parser_version=VISION_VERSION`) with an
  `engine` dict recording the prompt version from `READING_FORMATS[active_format()]`. Eval-only formats are switched
  process-wide by `reading_format()`; `VisionText` keeps their extras with `exclude=True` (`vision.py:127`).
- **Combined image documents** (`GROUP_VERSION = "receipt-images-v3-indent"`): each page image is read in its own
  `page-N/` subfolder of the run folder, then `combine_pages` writes one `PDFResult` (`pdf_reader.py:131`,
  `receipt_service.py:192-206`).
- **Run folders.** `extracted/<run_id>/` (`receipt_service.py:37-42`). `publish` copies the validated `result.json`
  into `parse_runs.result_json`. The 2 GiB artifact cap counts only files directly inside a run folder
  (`self.root.glob("*/*")`, `receipt_service.py:166`), so a combined document's `page-N/` subfolders
  (`receipt_service.py:197-199`) are not counted; and it is checked once, before a run starts (`:165-168`), not per write.
- **Failure and crash today.** A failing run is set `failed` (or `cancelled`) in `run`'s handlers
  (`receipt_service.py:224-233`); its folder is left as is. `recover()` (`receipt_service.py:254-263`) runs when a library
  is opened (`app/manager.py:1145`, only when a new `Store` is opened, `:1139-1145`) and also mid-session: the `except
  Exception` handlers of `ReceiptBatches.enqueue` and `ReceiptBatches.run` call it on a batch error
  (`documents/receipt_batch.py:53-56`, `:81-84`). For each run still `queued`/`running` (every such row, including one
  another thread is running at that moment) it first tries `publish` ("the completed worker result is the durable commit
  intent"), and only if that fails sets the run `interrupted`, not `failed`. A published run is `succeeded` or `partial`
  (`receipt_service.py:150-157`).
- **Deletion.** Emptying Trash queues the whole `extracted/<run_id>` folder and removes every descendant
  (`library/trash.py:46-60,210-211`). No other action deletes a single reading.
- **Backups and `.hmshare`.** Backups copy the database, originals, managed Library files and only
  `extracted/<run_id>/preview.png` (`library/backup.py:35,155-163`); `.hmshare` is an encrypted backup
  (`library/share.py:1-12`). Family copies carry the database and, despite the `app/family_sync.py:1-6` docstring
  ("no documents"), the sealed original files the copy's records cite (`app/manager.py:723-726`,
  `app/family_client.py:152` `seal_blob`; `tests/test_family_hub.py:226`). No run-folder file is sent. So anything kept
  only in run-folder files other than `preview.png` is in none of them today; anything put in the database is in all of
  them.
- **Donations** build from `parse_runs.result_json`, not run folders (`documents/donations.py:139-147`).
- **`model_runs`** holds timings and tokens only (`library/migrations/010_model_runs.sql`, `050_strict_tables.sql`).
- **Versions.** `PDF_VERSION`, `GROUP_VERSION`, `VISION_VERSION`, `REASONING_VERSION`
  (`documents/reasoning.py:21`), `EXTRACTION_VERSION` (`documents/extraction.py:68`) exist. The engines, the handoff
  projection and the format parsing have no version constant today.
- **Saved image versions seen in tests:** `receipt-ocr-v1`, `receipt-vision-v5-text`, `-v6-tables`, `-v7-indent`,
  `receipt-images-v2-tables`, `-v3-indent`; PDF: the four in `PDFResult.parser_version`. Git history adds
  `receipt-vision-v4` and `receipt-images-v1` (`git log -S'VISION_VERSION ='`, `-S'GROUP_VERSION ='`).
  `ReceiptResult.parser_version` is a free `str` defaulting to `receipt-ocr-v1` (`receipt_schema.py:11,118`), so any saved
  image version validates and loads. `receipt-ocr-v1` readings carry OCR `blocks` with geometry
  (`receipt_schema.py:135`) and are already excluded from search indexing and ledger lookups
  (`library/text_index.py:22`, `library/storage.py:645`, `finance/ledger.py:1960`).
- **Rescue shapes per format.** Each format has its own fallback schema: `v7-lines` and `v6-text`
  `document_text_fallback`, `layout-text` `document_layout_text_fallback`, `spans` `document_text_spans_fallback`
  (`models/vision.py:313-318,330,337,375-378,443-451`). Every request sets `max_tokens` 8192 (`vision.py:303,369,414`).
- **Rule already in code:** model output is never copied into logs or status (`vision.py` `transcribe_preview`
  comment: "Validation errors may quote private model output; never copy them into logs/status").
- **Evals** run the app's real reading in a throwaway library (`evals/run.py:542` `pipeline`, temporary directory), so
  raw replies written there are discarded with it.

Assumptions:
- The shared page can carry, in a source-neutral form, everything the engines' outputs depend on (word boxes, a
  per-word baseline and text size, the page-to-preview mapping, line and block membership), so engine rows can stay
  byte-identical. This is the plan's to prove; FR-04 makes failure visible.
- A raw reply is bounded by the 8,192 output tokens of every vision request (`vision.py`).

Unknowns:
- Whether a real library holds readings saved under `receipt-vision-v4`, `receipt-images-v1` or `receipt-ocr-v1`
  (not checked: the live library is off limits). Because `parser_version` is a free string, the spec treats every
  version in git history as loadable. The plan must enumerate them (from `git log -S` on every version constant) and
  give each a synthetic saved-reading test (FR-05, FR-22).
- How the document page displays a 400 from `GET /api/receipt-runs/{id}` (not traced through `document_v2.js`); FR-06
  fixes the API response, and the page must show no partial text.

## Functional requirements
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | A shared page type exists with an explicit version, carrying per page: lines with stable ids (the ids saved readings cite today); text pieces with ids and, when known, boxes plus a per-piece baseline and text size (none for `v7-lines`); blocks in reading order, each a text block (its line ids) or a table block; tables in one source-neutral grid form (cells with id, text, row, column, `row_span`, `column_span`, the line ids and piece ids they cover, and which rows are headers), each tagged with its origin (`pdf_text` for a grid the PDF reader found in the layout, `vision_model` for cells a model claimed, `text_separators` for rows rebuilt from pipe-separated saved text, today's `VisionTables.origin == "text_separators"`; the last two reach the handoff as today's `vision_tables` do, and only `pdf_text` reaches `viewer_context`'s tables); an engine-eligibility verdict (`eligible`, or not eligible with a neutral reason: `no_positions`, `untrusted_positions`, `model_tables_preferred`) computed by the converter or parser; source (which reader and path); and a named coordinate system with its mapping to the saved preview. Ids are copied verbatim from the saved reading (PDF word ids become piece ids). It holds nothing only one reader understands. (Resolves G1.) | Schema test: a shared page validates with and without boxes; a page with boxes names its coordinate system; the type has no PDF-only fields (`characters`, `coverage`, PDF issue codes such as `overlapping_text`, `PDFTable`/`PDFCell` types). For every synthetic PDF page the converter's verdict is `eligible` exactly when today's `native_page` is true, and `project_page`/`viewer_context` built from the shared page equal today's output byte for byte, including `{table.id}-row-{n}` ids, `word_ids`, `source_line_ids` and spans. |
| FR-02 | A pure, versioned converter (the PDF converter; stage name `converter`) turns each `embedded_text` `PDFPage` into a shared page. With a layout (every saved layout version), it uses the `PDFLayout` together with the page's method, lines and `vision_tables`, mapping today's untrusted-layout issue codes to `untrusted_positions` and the "no layout tables but vision tables" case to `model_tables_preferred` (FR-01). Without a layout (every `embedded_text` page of `pdf-pages-v1` and `pdf-pages-v2-tables`, and any `embedded_text` page saved with none), it builds the page from the saved `lines` and `vision_tables` only, with no pieces or boxes, tables tagged by their saved origin (`text_separators` or `vision_model`), and verdict `no_positions`, which matches today's `native_page` being false for a page without a layout. `vision_model` pages of a `PDFResult` are not this converter's (FR-22 for saved ones, a format parser for new ones). Pure: no store, file, clock, network or model access. (No-layout pages: N5.) | Converter tests on synthetic layouts from every PDF generator, including pages carrying each of the three issue codes and a page with only vision tables; on synthetic `pdf-pages-v1` and `pdf-pages-v2-tables` text pages (one with a pipe-separated table): lines and tables equal the saved ones, verdict `no_positions`, and `evidence_lines`/`evidence_tables`/`context_tables`/`viewer_context` from the shared page equal today's; running it twice gives equal output; it carries its own version string. |
| FR-03 | Pure, versioned format parsers turn a raw reply into a shared page: `v7-lines` without boxes, `spans` with boxes in a named coordinate system, and `v6-text`/`layout-text` without boxes (OD-5). Every parser accepts both its format's main reply shape and its own rescue shape (`document_text_fallback` for `v7-lines` and `v6-text`, `document_layout_text_fallback`, `document_text_spans_fallback`). Each parser's line texts, ids, indents and model-claimed tables equal what `transcribe`/`transcribe_preview` produce today for the same reply. (Rescue shapes: G7.) | Parser tests on fixed stub replies for each format in both shapes (including a reply with a line break inside a text); output lines equal today's `VisionText.lines`-derived `TextLine`s; a `spans` box maps onto the right preview pixels within 1 px after rotation and preview scaling. |
| FR-04 | The table engines, the handoff projection (today's `native_page` / `project_page` / `evidence_lines` / `evidence_tables` / `context_tables`), the viewer context, search indexing (`saved_lines`) and the finance table layers (including `finance/investment_tables.py`) read page content, geometry and engine eligibility only from the shared page. The only Python code that may read `PDFLayout` or `page.layout` is: the PDF reader (`pdf_reader.py`, including its worker, `complete_pdf` and `read_result`), `pdf_layout.py`, the converter, and storage validation in `receipt_service.publish` (preview size against the saved layout). Code that passes a saved result through whole without reading its layout (serialising `get`, donations) is not a reader. The browser's `trace.js` keeps reading `pages[].layout` from `GET /api/receipt-runs/{id}`, because D7/FR-15 keep that response byte-identical; moving the browser to the shared page is a later change, listed in open work. `vision_tables` is not `PDFLayout`; its other readers are unchanged. (Resolves G2.) | A static test lists every reference in `src/home_manager/**/*.py` to the name `PDFLayout` and every read of a `PDFLayout` through an attribute (a `PDFPage`'s `layout`, e.g. `page.layout`, `item.layout`, and a view's stored layout, e.g. `view.layout`), and fails on any outside the allowed list. Attributes named `layout` that hold no `PDFLayout` (the engines' open-table column layout, `opened.layout`, `table_engine.py:800`) are listed in the test as exemptions by file and expression, each with a one-line reason. `PageView` itself is not banned: the engines may keep a class of that name (or rename it) as their visual-row view, but it is built only from a shared page; so `PageView(` and `: PageView` are allowed anywhere, a `PageView(...)` whose argument is a `PDFLayout` or a `.layout` read fails the first rule, and a unit test shows the view built from a shared page gives today's rows, baselines and size for every synthetic PDF page (N4); a second check confirms the only file under `app/static/` with a `.layout` property access (whole word, so not `.layout_context`) is `trace.js`; all existing engine, extraction and viewer tests pass unchanged. |
| FR-05 | Every saved reading the app can open today (every `parser_version` it accepts, PDF and image, with or without layout) converts into shared pages on load, with no database migration and no Read again. | One synthetic saved-reading test per loadable version: it opens, its viewer context, search lines and citations equal today's, and extraction runs on it. No migration file is added. |
| FR-06 | Conversion failure is never guessed around: when a saved reading cannot be converted, extraction of that reading fails with a clear error naming the reading and stage, and other readings are unaffected. `GET /api/receipt-runs/{id}` for that reading returns HTTP 400 with a `detail` that says the reading cannot be shown and names the failing stage, which for a saved reading is always `converter` (the PDF converter of FR-02 or the saved-image converter of FR-22; saved readings are never re-parsed from raw replies, so `format_parser` cannot fail on load), through today's `ValueError` → 400 mapping, never a 200 with partial lines; `history` still lists the reading. The error text quotes no document or model text, and is written to the log without it; the log line also names which converter and its version string. (Resolves G10; stage name: N6.) | Tests with a corrupted synthetic saved layout and with a saved image reading the FR-22 converter rejects: each extraction run ends failed with the stage-naming message; `GET` on it returns 400 whose `detail` names the stage `converter` and contains none of the page's text; `history` lists it; `GET` of another reading returns 200 equal to its golden. |
| FR-07 | The engines accept a shared page from a photo when it has boxes. A shadow entry point runs the engines on such a page and returns their rows without saving anything. Nothing in the app calls it. | Test: a synthetic shared page with boxes (from a stub `spans` reply of a synthetic receipt from `evals/receipt_layouts.py`) yields engine rows; no row, file or database change results; a static test finds no caller under `src/home_manager` other than its own module. |
| FR-08 | The app's photo and scanned-page path still reads only with `v7-lines`; its engine stage is recorded as not run with the reason `no_positions` (D6's "no positions"). | Reading a synthetic photo with a stub reply: stage record engine status `not_run`, reason `no_positions`; `result.json` prompt version is `receipt-vision-v7-indent`. |
| FR-09 | Each page takes its own path (D16): in a mixed PDF, `embedded_text` pages go PDF extraction → converter, `vision_model` pages go image reader → format parser, with today's per-page choice unchanged. | Mixed synthetic PDF (text page + image-only page, stub reply): stage record lists the PDF path for page 1 and the photo path for page 2; result identical to today's (FR-12). |
| FR-10 | For each successful vision call whose reply a saved reading was parsed from (per image, per page image of a combined document, per scanned PDF page, per region when a page holds several receipts), the exact reply text is kept as a file in that reading's run folder, identified by page and region and by which attempt it was (main or rescue). A failed attempt's reply is never kept. Replies are kept only for a published run (`succeeded` or `partial`); when the run fails or is cancelled, its raw replies are removed in the same step that sets its status (OD-3, OD-7). Only the run's own handler and the library-open sweep of FR-24 ever remove raw replies; the mid-session `recover()` never does (OD-9), so a reply of a run still being read is never removed and a published run's replies are always all present. Crash cases, a failed removal and runs set `interrupted` mid-session: FR-24. | Tests with stub replies: main reply valid → kept, byte-equal to the reply; first reply invalid and rescue valid → only the rescue reply kept, marked rescue; both invalid → reading fails, no reply file; a 3-page scanned PDF failing on page 3 → no reply files; a two-region image → two replies. |
| FR-11 | Raw reply missing (D14): when a reply cannot be written (write error, or larger than the per-reply limit of 1 MiB, encoded as UTF-8), the reading succeeds exactly as it would have, and its stage record marks that reply `missing` with a reason (`write_failed` or `too_large`). A conforming server cannot reach the limit (every vision request is capped at 8,192 output tokens); it guards against a non-conforming one. (Limit: G9.) | Fault-injection test on the write and an oversized stub reply: run status and `result_json` equal the no-fault run's; stage record shows `missing`. |
| FR-12 | Strictly identical output (D7). For every existing synthetic generator and eval case, text PDF and `v7-lines` photo (with fixed stub vision and reasoning replies): `result.json`/`parse_runs.result_json`, line ids, the handoff sent to the reasoning model (exact request payload), engine rows, viewer context, search lines and recorded fields are byte-identical before and after this feature. `PDF_VERSION`, `GROUP_VERSION`, `VISION_VERSION`, `REASONING_VERSION` and `EXTRACTION_VERSION` are unchanged, so no reading is re-run or marked stale. The stub vision reply for each photo case is a fixture written once at the pre-feature commit: the case's known lines and indents serialised in the `v7-lines` main reply shape, committed beside the golden files and never regenerated after the feature lands. Every generator and eval case uses a main-shape stub only. Exactly three rescue cases are added, the three inputs of `tests/reading_format_data/inputs` (the photo `receipt.png`, the scanned PDF `scan.pdf`, the combined document `page1.png` + `page2.png`), each read with an invalid first stub reply followed by a `document_text_fallback` rescue-shape stub (for the combined document, on page 2 only); their golden files are captured at the same commit. (Stub replies: G13; rescue cases: N7.) | A characterization suite generated at the pre-feature commit (b98b017) and committed as golden files with its stub replies, re-run after: zero differences across all cases, the three rescue cases included. Version constants asserted equal. |
| FR-13 | A stage record is written for every published reading (`succeeded` or `partial`) made after this feature; a failed or cancelled run has none (OD-6), removed with its raw replies and by the same rules (FR-10, FR-24); the mid-session `recover()` never removes one (OD-9). Per page (and region) it lists each stage's name, status (`ran`, `eligible`, or `not_run` with a reason; OD-1) and version, the path taken, and for image stages the model id, prompt version, attempt used and raw reply status (`kept`/`missing`). Every `ran` stage and an `eligible` `table_engine` carry their version (the engine version for `table_engine`); a `not_run` stage carries no version. The `table_engine` stage is `eligible` when the page's shared-page verdict is `eligible`, and otherwise `not_run` with the verdict's reason: `no_positions` (every photo-path page, FR-08), `untrusted_positions` (a text page whose layout carries an untrusted-layout issue code) or `model_tables_preferred` (a text page with no layout tables but vision tables) (N3). The `reasoning` stage is always `not_run` with reason `runs_at_extraction` and no version: reasoning runs at extraction time and its versions stay in the extraction run's records (OD-1; resolves G11). It lives in the run folder, not in the database or `result.json`. A reused reading (same bytes, options and model identity) keeps the original's record; **Read again** writes a new reading with its own record. | Tests per path (text PDF, photo, two-region photo, mixed PDF, combined image document): record present with the expected stages and versions; `parse_runs` and `result_json` unchanged by it; reuse writes no second record; Read again makes a second run folder with its own record; a text page of each untrusted kind and a page with only vision tables give `table_engine` `not_run` with `untrusted_positions` / `model_tables_preferred` and no version. |
| FR-14 | Readings made before this feature have no stage record and no raw reply; that is a valid state, reported as "no stage record" by the reader of records, never back-filled and never an error. | Loading a synthetic pre-feature run folder: record lookup returns "none"; viewing and extraction work as today. |
| FR-15 | A public read function returns a reading's stage record and raw replies for code and tests (feature 2 will use it). No page, Settings entry or existing API response shows or returns them (OD-1). | API response snapshot of `GET` on a reading is byte-identical before and after (FR-12 suite); UI selector snapshot unchanged. |
| FR-16 | `docs/documents.md` describes the stages, the shared page, the raw reply and the stage record under the existing "Reading documents" headings (no heading renamed); `docs/open-work.md` drops feature 1 from the plan item and keeps features 2–4 and the follow-ups, and gains the follow-up "move the browser's source viewer (`trace.js`) to the shared page" (FR-04), without reverting the user's uncommitted edits. | Review of the diff; existing doc citations (`docs/<doc>.md "Heading"`) still resolve. |
| FR-17 | Stage record write fails (R2, accepted): the reading still publishes exactly as it would have; the missing record reads as "no stage record" (FR-14); one log line notes it, carrying the run id and error type only, no document or model text. Its raw replies are kept as usual. (Resolves G12.) | Fault-injection test on the record write: run status and `result_json` equal the no-fault run's; record lookup returns "none"; the log line names the run and contains none of the stub reply's marker text. |
| FR-18 | Raw replies never leak (R3, accepted): a raw reply's text never appears in a log line, a run's `status`/`error`, an exception message, `model_runs`, the stage record, any API response or page, or any model request. *(Amended by `specs/donate-raw-replies/spec.md`: the donation file and its download are the one allowed carrier of raw replies.)* The app never renders a raw reply and parses one only through a format parser. The text a reading is parsed from a reply into is the reading's own text, not the raw reply: it goes wherever today's reading text goes (`result.json`, `parse_runs.result_json`, `GET` lines, search, the reasoning handoff), unchanged (FR-12), and, as today, never into a log line, a run's `status`/`error`, `model_runs` or the stage record. Tests use two kinds of marker (N2): a **reply-only marker**, text that is in the reply bytes but never in the reading (a failed attempt's whole reply; in a valid reply, a duplicate `"lines"` key shadowed by the real one that follows); and a **line marker**, the first line text of a valid reply. | In SC-02 – SC-05 and SC-15 the stub replies carry both kinds of marker. A reply-only marker appears only in that attempt's kept raw-reply file (when the attempt is the one kept), and in no log, `parse_runs` column, `model_runs` row, stage record, API response, search index row or model request payload. A line marker appears only where today's same reading text appears (checked equal by FR-12), and in no log, `parse_runs.error`, `model_runs` row, status or progress message, or stage record. |
| FR-19 | Restored or shared libraries (R1, accepted with OD-2): a library restored from a backup or opened from a `.hmshare` has no raw replies and no stage records; its readings behave as pre-feature readings (FR-14): they open, cite and extract as before the backup. | Back up a synthetic library holding a reading with a kept reply and record; restore it into a new folder: record lookup returns "none" and no raw reply file exists; viewer context, search lines and extraction equal the source library's. |
| FR-20 | Version pinning (R4, accepted): the shared page produced from each saved reading version, by each converter and format parser, is pinned by committed golden outputs. Any change to that output must come with a new converter or parser version string; a change without one fails the tests. | Golden test per (converter or parser, saved version) pair; a test asserts each golden file names the version that produced it and fails when the produced output differs while the version string is unchanged. |
| FR-21 | Storage (R5, accepted; G4, G9): raw replies and stage records are counted by the existing 2 GiB extraction-artifact check, for every path including combined image documents, without changing what that check counts for files that exist today (so the stored files sit where that check already looks, directly inside the run folder). Each raw reply is at most 1 MiB (FR-11). No new setting. The check stays where it is today: once, before a run starts. | A combined two-page document's raw replies and record are among the files the cap check sums (test that the computed total grows by their size); a library whose existing files total just under the cap is refused or admitted exactly as before the feature. |
| FR-22 | Saved image readings (G5): a pure, versioned converter (the saved-image converter; stage name `converter`, with its own version string, separate from FR-02's) turns each saved image reading (`ReceiptResult` of every vision and image-group version in git history, `receipt-vision-v4` to `-v7-indent`, `receipt-images-v1` to `-v3-indent`, and image pages inside a `PDFResult`) into shared pages from its saved lines and saved model-claimed tables, without boxes, with eligibility `no_positions`. It does not need the raw reply. `receipt-ocr-v1` readings convert as in OD-8. It runs only on load, so it never appears in a stage record; its failure is reported as stage `converter` (FR-06). | One synthetic saved reading per version (FR-05 / SC-09): converts; lines, ids and tables equal the saved ones; eligibility `no_positions`; the shared page's `source` names the saved version. |
| FR-23 | Concurrency (G14): two readings running at the same time (for example a batch and a manual read, or two documents) each write raw replies and a stage record only inside their own run folder; neither sees, overwrites or removes the other's files. No recovery or sweep removes the files of a run active in this process: the mid-session `recover()` removes nothing (OD-9), and the library-open sweep skips such runs (FR-24). | Two runs with distinct stub replies started together on threads: each folder holds exactly its own replies (byte-equal to its stubs) and one record naming its own run; both `result_json` equal their goldens; SC-22 covers a batch error during a concurrent reading. |
| FR-24 | Crash recovery and cleanup (G3, N1, OD-7, OD-9). `recover()` behaves as today wherever it is called: for each run left `queued`/`running` it first tries to publish; if publish succeeds, the reading is a published reading whose raw replies stay (D4), with any stage record written before the crash (none written → "no stage record", FR-14); if publish fails, the run is set `interrupted` with today's message. `recover()` never writes a record and never removes a raw reply or record, whether it runs at library open or mid-session from a batch error (`receipt_batch.py:53-56,81-84`). Removal of leftover material is a separate sweep that runs only when a library opens (where `app/manager.py:1145` calls `recover()` for a newly opened store), after `recover()`: it removes raw replies and stage records from every run whose status is `failed`, `cancelled` or `interrupted`, skipping any run active in this process (a reading being read on any thread of this process). It never touches a `queued`, `running`, `succeeded` or `partial` run, never removes any other file, and a removal that fails (file locked) is logged with the run id and error type only and retried at the next library open. Run statuses and messages are unchanged. So a run set `interrupted` mid-session keeps its replies until the next library open; if it is still being read and then publishes, its replies and record are intact. | Crash simulated after the reply and `result.json` are written but before publish: on library open the run publishes and its reply is kept; record lookup returns the record if one was written, else "none". Crash simulated before `result.json` is complete: on library open the run is `interrupted` with today's message, and no raw reply or record remains in its folder. A failed or cancelled run whose removal failed once: its replies are gone after the next library open. A batch error calling `recover()` while another reading runs: no file of that reading is removed (SC-22). A static test finds no removal of raw replies or records reachable from `recover()`. |

## Invariants, privacy, security and data retention
- **No new data leaves the machine.** Nothing is sent to any model, server or service that is not sent today.
- **Raw replies contain the document's text**, with the same sensitivity as `result.json`. They are kept only as files
  in the reading's run folder: never in the database (so never in family copies or the copy inside a `.hmshare`
  backup), never in backups or `.hmshare` (OD-2), never in family copies (which carry the database and cited original
  files, never run-folder files), never in donations (feature 4 decides that; *amended by `specs/donate-raw-replies/spec.md`: the donation file and its download are the one allowed carrier of raw replies*), never in logs, status messages, error
  texts, API responses or `model_runs` (FR-18).
- **Raw replies are untrusted model text.** The app never renders one, never puts one in a prompt, and never parses one
  except through a format parser's validated path. Errors from parsing never quote it (existing rule, `vision.py`).
- **Deletion.** Emptying Trash for a document removes its run folders entirely, so its raw replies and stage records go
  with it (existing behaviour, `library/trash.py`); no other copy exists.
- **Stage records** contain versions, statuses, reasons, page/region numbers, model id and prompt version; no document
  text. They follow the same retention and deletion as raw replies.
- **Storage.** Raw replies and stage records count toward the existing 2 GiB extraction-artifact cap, for combined
  documents too; each raw reply is at most 1 MiB (FR-11, FR-21).
- **Converters and parsers are pure** (no store, clock, randomness, network or model), so the same input always gives
  the same shared page.
- **Engines are the same code for both paths**; photo-specific handling (boxes reported by a model, tilt) belongs to the
  format parser and `build_rows`, never the engines.
- **Money**: no amount is recorded from a photo's engine rows (D1, D6).

## Errors, recovery, duplicates, restart behavior
- **Raw reply write fails or is too large** → reading succeeds unchanged; stage record says `missing` (FR-11).
- **Stage record write fails** → the reading still succeeds and publishes unchanged; the missing record reads as "no
  stage record" (FR-14) and a log line without document text notes it (FR-17; R2 accepted).
- **Rescue prompt** → only the reply that parsed is kept, marked `rescue` (FR-10).
- **All attempts fail, run fails or is cancelled** → the run's own handler removes its raw replies and any stage record
  in the same step that sets its status; today's failure behaviour and messages are unchanged (FR-10, FR-13, OD-3, OD-6,
  OD-7). If that removal fails (file locked), the library-open sweep removes them later (FR-24).
- **Crash before publish** → at the next library open `recover()` first tries to publish, as today. Publish succeeds →
  a published reading; its replies stay (FR-24). Publish fails → the run is `interrupted` with today's message; then the
  library-open sweep removes its replies and any record (FR-24, OD-7, OD-9). (Round 1 said "marks the run failed"; the
  code sets `interrupted`, and only after a failed publish: `receipt_service.py:254-263`.)
- **Batch error mid-session** → `ReceiptBatches` calls `recover()` as today (`receipt_batch.py:53-56,81-84`), which may
  publish or set `interrupted` any `queued`/`running` run, including one still being read on another thread (an existing
  race this feature does not change). `recover()` removes no raw reply and no record (OD-9). A run it sets `interrupted`
  keeps its files until the next library open; if that run is still being read and later publishes, its replies and
  record are all present and match (FR-10, FR-13, FR-23; SC-22).
- **Library-open sweep** → runs only when a library opens, after `recover()`; removes raw replies and records from
  `failed`, `cancelled` and `interrupted` runs, skipping any run active in this process; a failed removal is logged
  without document text and retried at the next open (FR-24).
- **Concurrent readings** → each writes only in its own run folder (FR-23).
- **Converter or parser failure on a saved reading** → clear, text-free error for that reading only (FR-06).
- **Duplicates.** Reading identical bytes with the same options and model identity reuses the run and its folder, so
  no second raw reply or record is written (FR-13). Read again creates a new run.
- **Restart.** Raw reply and record writes are atomic (`write_atomic`), so a crash leaves either the whole file or none.

## Nondeterministic outputs and how they are verified
- **Vision and reasoning replies** are never asserted from a live model. Every test and the FR-12 characterization use
  fixed stub replies (main, invalid-then-rescue, blank, oversized).
- **Run ids and timestamps** are not compared; golden comparisons key cases by case id and strip run ids where today's
  payloads contain them (the plan lists each stripped field and why).
- **Box mapping** onto the preview is checked within 1 preview pixel (FR-03); everything else is exact.

## Scenarios (expand into test-contract.md with design-tests for stateful features)
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-02, FR-04, FR-12, FR-13 | Synthetic library; a text PDF statement from `tests/table_engine_generator.py` (variant: a text page carrying an untrusted-layout issue code, and one with no layout tables but vision tables) | Read, then Record | `result_json`, engine rows, handoff payload and recorded fields equal the golden files; run folder has a stage record: `pdf_extraction`, `converter`, `shared_page`, `table_engine` (`eligible`), `handoff` with versions; no raw reply file. Variant: `table_engine` `not_run` with `untrusted_positions` / `model_tables_preferred` and no version; `result_json` equal to golden. |
| SC-02 | FR-03, FR-08, FR-10, FR-12, FR-13 | Synthetic receipt photo; stub vision reply valid on first try | Read, then Record with a stub reasoning reply | `result_json` and record equal golden; one raw reply file byte-equal to the stub, marked main; stage record engine `not_run: no_positions`, raw reply `kept`. |
| SC-03 | FR-10, FR-13 | Same photo; first stub reply invalid JSON, rescue reply valid | Read | Only the rescue reply kept, marked rescue; `result_json` has `vision_table_invalid` as today. |
| SC-04 | FR-10, FR-13 | Same photo; both stub replies invalid | Read | Run `failed` with today's message; run folder has no raw reply and no stage record (OD-6). |
| SC-05 | FR-11 | Same photo; reply write forced to fail (and separately an oversized reply) | Read | Run `succeeded`, `result_json` equal to SC-02's; stage record raw reply `missing` with `write_failed` / `too_large`. |
| SC-06 | FR-09, FR-10, FR-13 | Mixed synthetic PDF: page 1 text, page 2 image-only; stub reply for page 2 | Read | Page 1 on the PDF path, page 2 on the photo path in the stage record; one raw reply for page 2; `result_json` equal to golden. |
| SC-07 | FR-10, FR-13 | Synthetic image holding two receipts (two regions); two stub replies | Read | Two raw replies, by region; line ids `line-N` continuous across regions as today. |
| SC-08 | FR-10, FR-13 | Combined image document of two page images; stub replies | Read from the first page | One raw reply per page image under the run folder; `receipt-images-v3-indent` `result_json` equal to golden. |
| SC-09 | FR-02, FR-05, FR-14, FR-22 | Synthetic saved readings of every loadable version in git history (PDF `pdf-pages-v1` to `-v4-indent`; image `receipt-vision-v4` to `-v7-indent`, `receipt-images-v1` to `-v3-indent`, `receipt-ocr-v1`), with no stage record or raw reply | Open each, view Text/Tables, search, extract | Viewer context, search lines, citations and extraction equal today's; image and OCR readings, and `pdf-pages-v1`/`-v2-tables` text pages, convert to shared pages without boxes with verdict `no_positions` (FR-02, FR-22, OD-8); record lookup returns "none"; no migration. |
| SC-10 | FR-06 | Saved `pdf-pages-v4-indent` reading whose layout fails conversion (and separately a saved `receipt-vision-v7-indent` reading the FR-22 converter rejects) | Extract; `GET` it; list History; open another reading | Extraction `failed` with a text-free message naming stage `converter`; `GET` returns 400 naming stage `converter`, no lines; History lists it; the other reading opens normally. |
| SC-11 | FR-07 | Synthetic shared page with boxes built by the `spans` parser from a stub reply of an `evals/receipt_layouts.py` receipt | Call the shadow entry point | Engine rows returned; database and files unchanged. |
| SC-12 | FR-13 | A succeeded reading exists | Read the same bytes again with the same model (reuse), then **Read again** | Reuse: same run, one record. Read again: new run folder with its own record and raw reply. |
| SC-13 | Invariants, FR-19 | A document with a kept raw reply | Move to Trash and Empty trash; separately make a backup and a `.hmshare`; push a family copy | Run folder gone; backup, share and family copy contain no raw reply or stage record file (OD-2) and the database holds none; the family copy's sealed original blobs are the same set as before the feature. |
| SC-14 | FR-12 | Pre-feature commit b98b017 | Generate golden outputs for every synthetic generator and eval case (photo cases with their committed stub `v7-lines` replies); apply the feature; compare | Zero byte differences; version constants unchanged. |
| SC-15 | FR-17 | Synthetic photo; stub reply with a marker string; stage record write forced to fail | Read | Run `succeeded`, `result_json` equal to SC-02's; raw reply kept; record lookup "none"; one log line with run id, without the marker. |
| SC-16 | FR-18 | SC-02 – SC-05 and SC-15 run with stub replies carrying a reply-only marker and a line marker | Read; `GET` the run; list History; Record with a stub reasoning reply | Reply-only marker: only in the kept raw-reply file of the attempt that carried it, absent from logs, `parse_runs`, `model_runs`, the stage record, every API response, the search index and every model request payload. Line marker: present exactly where today's reading text is (`result_json`, `GET` lines, search, the reasoning handoff, equal to golden) and absent from logs, `parse_runs.error`, `model_runs`, status messages and the stage record. |
| SC-17 | FR-19 | Synthetic library with a reading that has a kept reply and a record | Back up; restore into a new library folder; open the reading; extract | Restored folder has no raw reply or record; lookup "none"; viewer context, search lines and extraction equal the source library's. |
| SC-18 | FR-20 | Golden shared pages for each (converter or parser, saved version) | Change a converter's output without changing its version string | The pinning test fails; with a new version string and new golden file it passes. |
| SC-19 | FR-21 | Combined two-page image document with stub replies; separately a library whose files total just under the cap | Read the combined document; start a new run in the near-full library | Its raw replies and record are in the cap's summed total; the near-full library is admitted or refused exactly as at b98b017. |
| SC-20 | FR-23 | Two synthetic photos, distinct marker stub replies | Start both readings together | Each run folder holds only its own replies and one record naming its run; both `result_json` equal their goldens. |
| SC-21 | FR-24, OD-7 | Photo run killed (a) after its reply and `result.json` are written, before publish; (b) before `result.json` is complete; (c) a photo run fails with its reply removal forced to fail once | Reopen the library | (a) run published, reply kept, record present if written else "none". (b) run `interrupted` with today's message; no raw reply or record in its folder. (c) A failed run whose reply removal failed once (file locked): replies present until the next library open, gone after it. |
| SC-22 | FR-10, FR-13, FR-23, FR-24, OD-9 | Photo reading A in progress on one thread, its main reply already written, `result.json` not yet; a batch on another thread hits an error so `ReceiptBatches` calls `recover()` | Let A finish; then reopen the library | Right after the mid-session `recover()`: A is `interrupted` (today's race) and its raw reply is still in its folder. A then publishes: `succeeded`, reply kept, record `raw_reply: kept`, file present and byte-equal to the stub. Variant: A instead stops without publishing (stays `interrupted`): reply still present until reopen, gone after the library-open sweep. Variant: the sweep runs while a reading is active in this process: that run's files untouched. |

**design-tests: required.** This feature persists new data (raw replies and stage records in run folders), spans several
paths (text PDF, photo, regions, mixed PDF, combined images, saved readings) and has failure variants with specific file
end states (SC-03 – SC-05, SC-10, SC-13, SC-15, SC-19 – SC-22). Run `design-tests` to produce `test-contract.md` before approval.

## Out of scope / product decisions requiring approval
Decided round 1 (2026-12-05). The user wrote: "I accept all defaults then approve the spec after design tests". Each
decision below keeps its ID and its round-1 default.
- **OD-1 What the reading's stage record covers, and where it is seen.** Decided 2026-12-05 by user: default. Engines
  and reasoning run at extraction time (the engine is chosen by document kind, after reasoning), not when a document is
  read. The reading's record covers `image_reader`/`pdf_extraction` through `handoff`, with the engine stage stating
  eligibility (`eligible` with the engine version, or `not_run` with the shared page's reason: `no_positions`,
  `untrusted_positions` or `model_tables_preferred`, no version; wording completed round 3, N3) and `reasoning` as `not_run:
  runs_at_extraction` (FR-13), whose existing extraction records already hold the reasoning and extraction versions. No
  page or existing API response shows it (D7 "nothing a user sees"). *Why:* keeps extraction records byte-identical;
  feature 2 links the two.
- **OD-2 Backups.** Decided 2026-12-05 by user: default. Raw replies and stage records stay out of backups and
  `.hmshare`; a restored library's readings behave like pre-feature readings (FR-14, FR-19). *Why:* D5 bars `.hmshare`,
  which is a backup, and a reading without them still works fully.
- **OD-3 Failed or cancelled runs.** Decided 2026-12-05 by user: default. A run that does not publish keeps no raw
  replies, even of pages that read successfully before the failure (FR-10). *Why:* D4 keeps replies of a successful
  reading only, and a failed run is never shown or extracted.
- **OD-4 Finance table layers in scope.** Decided 2026-12-05 by user: default. `finance/pdf_import.py`,
  `statement_rows.py`, `statement_tables.py`, `receipt_tables.py`, `bill_tables.py`, `paystub_tables.py`,
  `investment_tables.py` (added round 2) and `documents/extraction.py` all move to the shared page in this feature
  (FR-04). *Why:* D3 says engines read only the shared type; leaving these would keep a second, PDF-only path that a
  photo page could never enter. This makes the feature larger than the engine modules alone.
- **OD-5 Parsers for every eval-only format.** Decided 2026-12-05 by user: default. `v7-lines`, `spans`, `v6-text` and
  `layout-text` all get parsers now (the last two without boxes), each accepting its own rescue shape (FR-03);
  `spotting` is feature 3. *Why:* feature 2 can then capture every format the suite compares in one form, at small cost.

Domain risk pass, decided round 1. All five accepted 2026-12-05 by user with their defaults; per the risk-pass rule each
now has an FR and SC:
- **R1 Restored or shared libraries lose replay material.** Accepted 2026-12-05 by user: default (OD-2) → FR-19, SC-17
  (and SC-13).
- **R2 Stage record write fails.** Accepted 2026-12-05 by user: default (reading succeeds, record reads as "none", a
  text-free log line) → FR-17, SC-15.
- **R3 Raw reply as an injection or leak vector.** Accepted 2026-12-05 by user: default (never rendered, prompted,
  logged or quoted; marker grep) → FR-18, SC-16.
- **R4 Version drift without staleness.** Accepted 2026-12-05 by user: default (pinned conversion output; a change needs
  a new version string and an approved spec) → FR-20, SC-18.
- **R5 Storage growth.** Accepted 2026-12-05 by user: default (counted in the 2 GiB cap, per-reply limit, no setting)
  → FR-21, SC-19.

## Decisions from the design-tests gaps (rounds 2 – 3)
Raised by the design-tests gaps, not settled by the interview or the round-1 defaults. All decided 2026-12-05; no open
decision remains.
- **OD-6 Does a failed or cancelled run get a stage record? (G8)** Decided 2026-12-05 by user: default. *Default:* no. Only published runs (`succeeded`,
  `partial`) have a record; FR-13's statuses are `ran`, `eligible` and `not_run`, with no `failed`. *Why:* `parse_runs`
  already records the failure and its message, and one rule ("a run that does not publish leaves no reading material",
  as OD-3) is simpler to keep and test; feature 2's eval capture, not the app, is where failed stages are studied.
- **OD-7 When are raw replies of a run that does not publish removed? (G3)** Decided 2026-12-05 by user: default
  (wording aligned with OD-9 in round 3). *Default:* a run that fails or is cancelled removes them in the same step that
  sets its status; a crashed run's, and any whose removal failed (file locked), are removed by the separate sweep that
  runs only when a library opens, after `recover()`, from every run whose status is `failed`, `cancelled` or
  `interrupted`, skipping runs active in this process. `recover()` itself removes nothing (OD-9). *Why:* library open
  is the only point that already handles crashed runs, and repeating the sweep there makes a leftover reply short-lived
  without adding a background job.
- **OD-8 Saved OCR readings (`receipt-ocr-v1`). (G5)** Decided 2026-12-05 by user: default. *Default:* they convert to shared pages from their saved lines
  only, with source `ocr`, no boxes and eligibility `no_positions`; their OCR block boxes are not carried. Saved vision
  readings of every version likewise convert without boxes (FR-22; that part follows from D3 and is not a decision).
  *Why:* OCR is retired ("OCR is no longer supported", `receipt_service.py` `enqueue`) and its readings are already kept
  out of search and ledger lookups, so boxes would add a second geometry source used by nothing, against D3's "minimal
  first version".
- **OD-9 Where does cleanup run, given `recover()` also runs mid-session? (N1)** Decided 2026-12-05 by user: "Library
  open only". `recover()` is also called from `ReceiptBatches.enqueue` and `ReceiptBatches.run` on a batch error
  (`receipt_batch.py:53-56,81-84`) and touches every `queued`/`running` row, including a reading another thread is still
  running. Removal of raw replies and records from runs that never published is therefore a separate sweep, not part of
  `recover()`: it runs only when a library opens and skips any run active in this process. The in-session `recover()`
  call on a batch failure never removes raw replies or records. A run set `interrupted` mid-session keeps its files until
  the next library open. Written into FR-10, FR-13, FR-23, FR-24, the Errors section and SC-22.

Not blocking: the retention date in `docs/donation-consent.md` is still unfilled (existing open-work item); it matters
for feature 4, not this one.

## Revision log
- **Round 1 (2026-12-05).** Spec written from the interview: FR-01 – FR-16, SC-01 – SC-14, OD-1 – OD-5, R1 – R5.
- **Round 2 (2026-12-05).** User accepted every default ("I accept all defaults then approve the spec after design
  tests"). No ID renumbered.
  - OD-1 – OD-5 marked decided; R1 – R5 marked accepted and given FR-17 – FR-21 and SC-15 – SC-19.
  - G1: FR-01 now carries blocks, a source-neutral table grid (cells, spans, line and piece ids, header rows, origin)
    and an engine-eligibility verdict with neutral reasons; FR-02 maps today's issue codes and the vision-tables case to
    it; FR-04 lists `native_page` and `evidence_tables`. Existing behaviour records how `native_page`, `project_page` and
    `viewer_context` use them.
  - G2: FR-04 names every allowed `PDFLayout` reader (PDF reader, `pdf_layout.py`, converter, `publish`'s preview check),
    keeps `trace.js` reading the saved layout because the API must stay byte-identical, adds `investment_tables.py`, and
    a non-goal moves the browser later.
  - G3: Errors section corrected (`recover()` publishes first, sets `interrupted` on failure); FR-24 and SC-21 added;
    cleanup trigger is OD-7.
  - G4: Existing behaviour states the cap's one-level count and when it runs; FR-21 requires replies and records,
    combined documents included, to be counted without changing the count for existing files.
  - G5: Existing behaviour lists `receipt-vision-v4`, `receipt-images-v1` and the free `parser_version`; FR-22 adds the
    saved-image-reading converter; scope item 4 and SC-09 widened; OCR boxes are OD-8.
  - G6: family copies corrected (database plus cited original blobs, no run-folder files); invariant and SC-13 updated.
  - G7: FR-03 requires each parser to accept its own rescue shape, named per format.
  - G8: OD-6; FR-13 now covers published readings only and drops `failed`; SC-04 updated.
  - G9: FR-11 states the 1 MiB per-reply limit; Invariants updated.
  - G10: FR-06 and SC-10 state the 400 response, History listing and text-free detail.
  - G11: FR-13 gives `reasoning` the status `not_run` with reason `runs_at_extraction`; OD-1 aligned.
  - G12: R2 accepted → FR-17, SC-15; Errors section cites it.
  - G13: FR-12 and SC-14 define the committed stub `v7-lines` reply per photo case.
  - G14: FR-23 and SC-20 added for concurrent readings.
  - Wording: the engine's "no positions" reason is written `no_positions` throughout.
- **Round 3 (2026-12-05).** Gaps N1 – N7 from test-contract round 2. No ID renumbered; SC-22 added.
  - Decisions: OD-6, OD-7, OD-8 decided by user ("Defaults ok"); OD-9 added and decided ("Library open only"). OD-7's
    wording now puts all removal of leftovers in a library-open sweep, separate from `recover()`. No open decision remains.
  - N1: Existing behaviour records the mid-session `recover()` calls (`receipt_batch.py:53-56,81-84`). FR-24 rewritten
    (`recover()` removes nothing anywhere; separate library-open sweep, skipping runs active in this process, retrying a
    failed removal); FR-10, FR-13 and FR-23 state that only the run's own handler and that sweep remove files; Errors
    section gains "Batch error mid-session" and "Library-open sweep"; SC-21 variant (c) and SC-22 added; scope item 8.
  - N2: FR-18 separates reply-only markers from line markers and states where each may and may not appear; SC-16
    rewritten to match.
  - N3: FR-13 states that `table_engine` is `not_run` with the verdict's reason (`no_positions`, `untrusted_positions`,
    `model_tables_preferred`) when not eligible, and that a `not_run` stage carries no version; OD-1 wording completed;
    SC-01 variant added.
  - N4: FR-04's static check targets the name `PDFLayout` and reads of a `PDFLayout` through `page.layout`/`view.layout`,
    with listed exemptions for unrelated `layout` attributes (`opened.layout`); `PageView` may stay as the engines' view
    but is built only from a shared page. Existing behaviour lists the engine-module `PageView` uses.
  - N5: FR-02 now covers `embedded_text` pages without a layout (`pdf-pages-v1`, `-v2-tables`): PDF converter, saved
    lines and tables, verdict `no_positions`. FR-01 gains the table origin `text_separators` so those pipe-rebuilt
    tables keep today's routing. Existing behaviour and SC-09 updated.
  - N6: FR-02 and FR-22 converters both have stage name `converter`, with separate version strings; FR-06 names only
    `converter` for a saved reading and requires the log to name which converter; SC-10 gains the FR-22 case.
  - N7: FR-12 says every generator and eval case uses a main-shape stub, and adds exactly three rescue cases (the three
    `tests/reading_format_data/inputs` documents, invalid first reply then `document_text_fallback`).
