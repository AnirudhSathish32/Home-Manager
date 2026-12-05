# Test contract: reading-stages
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature reading-stages --stage spec`.
It isn't copied here, because writing it in would change it.

Round 3. Written against spec round 3 (Revision log "Round 3 (2026-12-05)"); a targeted update of the round-2 contract. Every
expected value comes from `spec.md`, from the decisions it carries (D2 – D16, OD-1 – OD-9, R1 – R5 as FR-17 – FR-21), or, for
the requirements whose acceptance is "unchanged" (FR-05, FR-12, FR-15, FR-19, FR-21), from today's behaviour captured
**before any `src/` change** (the characterization baseline, CH below). None comes from running the changed code.

All decisions are made: OD-1 – OD-9 are decided (2026-12-05) and no open decision remains. Checkpoints that follow from
OD-6 – OD-9 keep a **(per OD-n)** tag for traceability only; nothing they assert is open:

| OD | Decision (spec round 3) | Checkpoints that follow from it |
|---|---|---|
| OD-6 | A failed or cancelled run has no stage record; record statuses are only `ran`, `eligible`, `not_run`. | C-REC (status set), SC-04.2, SC-04-V1, SC-04-V2, SC-04-V4, SC-07-V2, SC-21.6 |
| OD-7 | Failed/cancelled run: its own handler removes replies (and any record) in the step that sets the status. Leftovers (crashed runs, failed removals) are removed by the separate library-open sweep, after `recover()`, over every `failed`/`cancelled`/`interrupted` run, skipping runs active in this process. | SC-04.3, SC-04-V1, SC-04-V2, SC-04-V4, SC-07-V2, SC-21.5 – SC-21.7, SC-21-V1 – V3 |
| OD-8 | `receipt-ocr-v1` readings convert from saved lines only: source `ocr`, no boxes, eligibility `no_positions`; OCR block boxes not carried. | SC-09.6 (row OCR), SC-18 (pair `saved-image converter × receipt-ocr-v1`) |
| OD-9 | Cleanup is a library-open-only sweep, separate from `recover()`; it skips runs active in this process; `recover()` removes nothing, at library open or mid-session. | SC-21.5, SC-21-V4, SC-22 (all), CK-STATIC.6 |

Where the spec leaves an outcome open or contradicts the code, the item is in "Gaps", not invented; the ones a human must
decide are marked **(human)**. No checkpoint is blocked in round 3.

## Amendments
### Amendment 2026-12-05 (E1)
- **Cause.** SL-01's baseline script failed CH-3's premise "R-HUGE's `result_json` equals R-MAIN's" at b98b017: R-HUGE and
  R-EDGE ended `failed` with `Model stream event line exceeded the size limit.`. `local_model` (`tests/model_server.py:133`)
  sends a reply as one SSE `data:` line, and the model client refuses any line over 65,536 bytes
  (`models/model_stream.py:74-76`). So no reply over about 64 KiB can pass through that double. The limit belongs to the
  test double, not to the app: real servers stream small deltas, `MAX_TEXT_BYTES` is 4 MiB, and a loopback server streaming the
  same bytes in 8,000-character events reads both replies at b98b017 with stripped `result_json` equal to R-MAIN's
  (`plans/reading-stages/handoffs/slice-SL-01.md` "E1").
- **Decision.** The human chose option B: a chunked-stream vision double in `tests/reading_stages_fixtures.py` (owned by
  SL-01), used only for R-HUGE and R-EDGE. No existing file changes, and `tests/model_server.py` stays untouched.
- **What changed in this contract** (nothing else, and no expected value):
  - Doubles: the `Vision model` row now says it covers every reply except R-HUGE and R-EDGE, and a new row defines
    `chunked_model` (where it lives, the chunking rule, the reassembled reply text, model metadata and request recording as
    `local_model`).
  - Conventions: "Test files" names the double in `tests/reading_stages_fixtures.py`; "Cleanup" stops it.
  - CH-3: R-HUGE and R-EDGE are delivered by `chunked_model`. New premise: R-MAIN delivered by `chunked_model` gives
    stripped `result_json` equal to R-MAIN through `local_model`, which proves the double neutral.
  - Fixtures (PH-1): R-HUGE and R-EDGE are always delivered by `chunked_model`.
  - SC-05: checkpoints 2 – 3 use `chunked_model`; Cleanup stops it.
  - SC-16 Initial state: the request bodies of SC-05.2 – .3 are recorded by `chunked_model`.
- No spec requirement changed. FR-11's 1 MiB limit, `too_large`, the inclusive edge and every expected value are as before.

## Conventions for every scenario
- **Environment.** A `tmp_path` library and database only (`Store(tmp_path / "managed")` as `tests/test_pdf.py` `pdf_store`,
  or `Manager(tmp_path / "control", ScanLimits(stability_seconds=0))` as `tests/test_document_groups.py`). Never
  `P:\Finances`, `%LOCALAPPDATA%\HomeManager`, `P:\EvalCorpus` or their Linux equivalents. The autouse fixture blocking
  non-loopback sockets stays on. Synthetic fixtures only.
- **Entry points (real, public).**
  - Reading: `ReceiptService.enqueue(document_id, vision=…, force=…)` + `ReceiptService.run(run_id, work)` (as
    `tests/test_pdf.py::test_mixed_pdf_uses_embedded_text_and_vision_only_for_scanned_pages`), or through the Manager
    (`manager.start_inbox()`, `manager.start_receipt`, `manager.change_group(…, "confirmed")`).
  - Library open: constructing `Manager` on an existing control folder (`app/manager.py:1138-1145` calls `recover()` on the
    receipt, reasoning, batch and extraction services). Unit variants call `ReceiptService(store).recover()` directly.
  - API: `GET /api/receipt-runs/{run_id}` (`ReceiptService.get`; `ValueError` → HTTP 400 `{"detail"}`, `api.py:717-719`),
    the document history response (`ReceiptService.history`), `GET /api/receipts/{id}/extractions`.
  - Record/Extract: `ExtractionService.enqueue` + `run` with `ReasoningConfig(base_url=local_model…, model="synthetic-reasoning")`
    as the table-finder contract's record tests.
  - Trash: the Empty trash path of `tests/test_trash.py`. Backup: `BackupService.begin` + `run`, then
    `restore_backup(folder, target)` (`library/backup.py:203`). Share: `export_share` / `open_share` (`library/share.py:155,192`).
    Family copy: `manager.start_family_publish()` with the `family` fixture of `tests/test_family_hub.py`.
  - In user terms: the document page's **Read**, **Read again**, **Record/Extract**, the Text and Tables tabs, search,
    History, Trash → **Empty trash**, Settings → Backups → back up / restore, Share, the family push, and reopening the app.
- **Placeholder names** the plan fixes (checkpoints assert behaviour, not spellings): `stages.record(run_id)` (FR-15 read
  function: the record, or the value "none"), `stages.raw_replies(run_id)` (list of `{page, region, attempt, status, bytes}`),
  `SharedPage` (FR-01), `convert_layout(pdf_page) → SharedPage` (FR-02), `convert_saved_image(reading) → [SharedPage]` (FR-22),
  `FORMAT_PARSERS[name](reply) → SharedPage` (FR-03), `shadow_engine_rows(page)` (FR-07), `check_pins()` (FR-20).
- **Doubles**

| Component | Real or double | Specification |
|---|---|---|
| PDF reader child, image preparation child, regions | Real | `pdf_reader.worker`, `receipt_worker`, `regions.find_regions` on the synthetic inputs below. |
| Vision model | `local_model` (`tests/model_server.py`) | Every vision reply except R-HUGE and R-EDGE (those use `chunked_model`, next row). Fixed replies: `by_schema` keyed by schema name (`document_transcription` main, `document_text_fallback` rescue; the eval formats' names for SC-03-P/SC-11) or `outputs` in call order; exact bytes through `raw_outputs`. The **reply text** a checkpoint compares is the string `request_completion` returns for that request (exactly the `raw_outputs` entry, or `json.dumps(output)`). `response_gate` holds replies where a scenario needs overlap or a cancel. |
| Vision model, R-HUGE and R-EDGE only | `chunked_model` (`tests/reading_stages_fixtures.py`; Amendment 2026-12-05 (E1)) | A loopback stub server used **only** to deliver R-HUGE and R-EDGE (CH-3, SC-05.2 – .3 and SC-16's runs of them) and, once, R-MAIN for CH-3's neutrality premise; every other reply keeps `local_model`. It serves replies from its own `raw_outputs` list in call order, and sends each one as several SSE content-delta events (`data: {"choices": [{"delta": {"content": <chunk>}, "finish_reason": …}]}`), then `data: [DONE]`. The exact reply string is split on character boundaries into consecutive chunks of at most 8,000 characters. Only the last event carries `finish_reason` `stop`. Even with full JSON escaping (at most 6 bytes a character), each event line stays under 50,000 bytes, well below the client's 65,536-byte line limit. The chunks joined in order are the reply string itself, so the **reply text** a checkpoint compares is that reassembled string, identical to the raw R-HUGE/R-EDGE bytes (UTF-8 length 1,048,577 / 1,048,576). In every other respect it answers as `local_model` does: `GET /v1/models` returns the same `models` list and `model_meta` (so model identity, and therefore the reuse key, is the same as under `local_model`); it records every request body in `requests`; it exposes a `config` (`VisionConfig`, model `synthetic-vision`) on its own loopback port (masked like `local_model`'s); and it stops in teardown. `tests/model_server.py` is unchanged. |
| Reasoning model | `local_model` by schema | Fixed answers per case; never a live model. |
| Reply-write failure (FR-11) | `monkeypatch` | The raw-reply write raises `OSError(28, "No space left on device")` for raw-reply paths only; every other `write_atomic` is real. |
| Record-write failure (FR-17) | `monkeypatch` | The stage-record write raises `OSError(28, …)` for the record path only. |
| Removal failure (OD-7) | `monkeypatch` | Deleting a raw-reply path raises `PermissionError(13, "file locked")` on the first attempt only (Windows lock stand-in). |
| Crash (FR-24) | In-process double | A `Crash(BaseException)` raised from a chosen write (not caught by `run`'s `except Exception`), so the row stays `running` and the folder keeps exactly what was written; then the library is reopened (new `Manager`, which runs `recover()` and then the sweep) or `ReceiptService(store).recover()` is called alone (no sweep). |
| Hold (SC-22) | `monkeypatch` + `threading.Event` | The reading thread blocks just before its `result.json` write (after its raw reply is written) until the test sets the event; other threads are unaffected. |
| Batch error (SC-22) | `monkeypatch` | Path E (`receipt_batch.py:53-56`): `ReceiptService.enqueue` raises `RuntimeError("synthetic batch error")` for the batch's document only, so `ReceiptBatches.enqueue` calls `recover()`. Path R (`:81-84`): `ReceiptService.run` is wrapped to raise the same, before reading, for B's run id only, inside `ReceiptBatches.run`'s loop. Neither touches reading A's code path. |
| Library open | Real | Constructing a new `Manager` on the control folder (or `open_library` on a different root); reopening the *same* root (`previous.root == managed`, `app/manager.py:1134-1135`) runs neither `recover()` nor the sweep today and is not a library open for FR-24. The sweep is the placeholder `stages.sweep(store, active)`. |
| Artifact cap (FR-21) | `monkeypatch` | `receipt_service.PDF_RUN_RESERVATION` set to `2 GiB − T`, so the existing check `artifact_bytes > 2 GiB − PDF_RUN_RESERVATION` refuses above `T` bytes; the check itself is not touched. |
| Clock, run ids | Real | Not compared. Golden comparisons key by case id and strip `run_id`, `created_at`, `updated_at` and the model server port (`reading_format_fixtures.mask_port`). The plan lists every stripped field (spec "Nondeterministic outputs"). |

- **Markers (FR-18, the spec's two kinds).** So a leak is greppable without confusing it with the reading's own text:
  - **Line marker** `ZQX-LINE-<case>`: the first line text of a valid stub reply. It is the reading's own text, so it
    appears exactly where today's same reading text appears (`result.json`, `parse_runs.result_json`, `GET` lines, search,
    the reasoning handoff); C-SAME governs those places. It never appears in a log line, `parse_runs.error`, `model_runs`,
    a status or progress message, or the stage record.
  - **Reply-only marker** `ZQX-RAW-<case>`: text that is in the reply bytes but never in the reading: (a) every
    failed-attempt reply (R-BAD), and (b) in a valid main/rescue reply, a duplicate leading `"lines"` key holding it,
    shadowed by the real `"lines"` key that follows (`json.loads` keeps the last; today's code and the FR-03 parsers must
    agree, SC-03-P row P-V7f). It appears **only** in the kept raw-reply file of that attempt, when that attempt is the
    one kept, and in no log, `parse_runs` column, `model_runs` row, stage record, API response, search index row or model
    request payload.
  - The FR-12 characterization stubs carry no markers (they are the cases' lines, G13).
- **Shared checks**
  - **C-REC (stage record shape).** `stages.record(run_id)` names its run id, and per page (and per region where a page has
    regions) lists stages in path order with `name` and `status` ∈ {`ran`, `eligible`, `not_run`} — never `failed`
    **(per OD-6)** — `not_run` always with a `reason`; and the page's path (`pdf` or `photo`; spelling is the plan's).
    - PDF path: `pdf_extraction`, `converter`, `shared_page`, `table_engine`, `handoff`, `reasoning`.
    - Photo path: `image_reader`, `format_parser`, `shared_page`, `table_engine`, `handoff`, `reasoning`.
    - Every `ran` stage and an `eligible` `table_engine` carry a non-empty `version`; `eligible` carries the engine version.
      A `not_run` stage carries **no** `version` (the key is absent or null; the plan picks one and the test asserts it).
    - `table_engine` is `eligible` exactly when the page's shared-page verdict is `eligible`; otherwise `not_run` with the
      verdict's reason: `no_positions` (every photo-path page, FR-08), `untrusted_positions` (a text page whose layout
      carries an untrusted-layout issue code) or `model_tables_preferred` (a text page with no layout tables but vision
      tables) (FR-13, N3).
    - `reasoning` is `not_run`, reason `runs_at_extraction`, with no version (FR-13); the record names no reasoning or
      extraction version.
    - Image stages also carry `model_id` = the configured vision model, `prompt_version` = `receipt-vision-v7-indent`,
      `attempt` ∈ {`main`, `rescue`}, `raw_reply` ∈ {`kept`, `missing`} (`missing` with `reason` ∈ {`write_failed`, `too_large`}).
  - **C-NOTEXT.** The record file contains none of the page's line texts, no `ZQX-LINE-` and no `ZQX-RAW-` marker.
  - **C-OUTSIDE.** Record and replies live only as files directly inside `extracted/<run_id>/` (FR-21: where the cap's
    `glob("*/*")` looks; never in `page-N/`): `PRAGMA table_info(parse_runs)` equals the pre-feature column list, `result_json`
    and `result.json` contain no stage or raw-reply key, no `model_runs` row contains `ZQX-`, and
    `git diff b98b017 -- src/home_manager/library/migrations` is empty.
  - **C-FOLDER.** The exact set of file names in the run folder is listed per scenario against CH-3's listing of the same
    input plus the new files; "raw reply files" are the files `stages.raw_replies` reports, counted both through it and by
    listing the folder.
  - **C-SAME.** `result_json` (stripped), line ids, vision request payloads, reasoning request payloads, `viewer_context`,
    `saved_lines`, `citation_lines`, engine rows and recorded fields equal the CH golden for the same input, byte for byte.
  - **C-GONE.** After a non-publishing run: `stages.raw_replies` = [], `stages.record` = "none", no file anywhere under the run
    folder contains `ZQX-RAW-` or `ZQX-LINE-` except `prepared.json`/preview images that today's code already leaves, and the
    files today's code leaves (CH-3 listing) are all still present.
- **Test files (new unless stated):** `tests/reading_stages_fixtures.py` (inputs, stub replies, markers, expected values, the
  `chunked_model` double),
  `tests/reading_stages_baseline.py` (CH script, run once at b98b017), `tests/reading_stages_data/` (golden JSON, CH stubs,
  pinned shared pages), `tests/test_shared_page.py` (CK-TYPE, SC-03-P, SC-18), `tests/test_reading_stages_static.py`
  (CK-STATIC, SC-11.4), `tests/test_reading_stages.py` (SC-01 – SC-08, SC-12, SC-15), `tests/test_reading_stages_saved.py`
  (SC-09, SC-10), `tests/test_reading_stages_shadow.py` (SC-11), `tests/test_reading_stages_retention.py` (SC-13, SC-17),
  `tests/test_reading_stages_leaks.py` (SC-16), `tests/test_reading_stages_storage.py` (SC-19),
  `tests/test_reading_stages_concurrency.py` (SC-20), `tests/test_reading_stages_recovery.py` (SC-21, SC-22),
  `tests/test_reading_stages_unchanged.py` (SC-14, CK-API). The plan may rename them; the traceability table moves with them.
- **Cleanup.** pytest removes `tmp_path`; the `local_model` fixture and `chunked_model` stop their servers and any `response_gate` is set before
  teardown; the baseline script uses a temporary folder and removes it; every opened `Manager` is closed; threads are joined.

## Characterization first (FR-05, FR-12, FR-15, FR-19, FR-21, FR-24)
The first slice changes no `src/` file. It adds `tests/reading_stages_baseline.py` and the CH-2 stub replies, runs the script at
b98b017 (the working tree's uncommitted `docs/open-work.md` edit touches no `src/`), and commits the JSON it writes. That JSON is
the "unchanged" oracle; it is never regenerated by changed code. The script exits 1 and writes nothing if a **premise** fails;
the plan then stops and asks the human.

| ID | Captured today, per case | Premise |
|---|---|---|
| CH-1 | Every case of every PDF generator (`tests/table_engine_generator.py`, `paystub_engine_generator.py`, `bill_engine_generator.py`, `receipt_engine_generator.py`, `investment_engine_generator.py`, each with its committed seed and case count) and `python -m evals.synthetic` PDF cases: stripped `result_json`, line ids, `native_page` per page, `project_page`, `viewer_context`, `saved_lines`, `evidence_lines`/`evidence_tables`/`context_tables` ids, every reasoning request payload of Record (stub reasoning by schema), engine rows of each engine, `PageView(layout)`'s visual rows, per-word baselines and `size` per page (CK-STATIC.1a), finance-layer rows (`pdf_import`, `statement_rows`, `statement_tables`, `receipt_tables`, `bill_tables`, `paystub_tables`, `investment_tables`), recorded fields/rows/ledger. | every page of every case is `embedded_text` (no vision request was made). |
| CH-2 | Every synthetic image eval case (`evals/synthetic.py` images, `evals/receipt_layouts.py` receipts) read as `v7-lines` with its committed stub reply (FR-12: the case's known lines and indents in the `v7-lines` main shape; every generator and eval case uses a main-shape stub only), plus the three captures in `tests/reading_format_data/` (image, scanned PDF, group): stripped `result_json`, vision request payloads (port masked, image hashed as `dump_vision_requests` does), reasoning payloads, recorded fields. **Plus exactly three rescue cases (FR-12, N7):** CH-2-RS-IMG `inputs/receipt.png`, CH-2-RS-SCAN `inputs/scan.pdf`, CH-2-RS-GRP `inputs/page1.png` + `page2.png` as a combined document; each read with an invalid first stub reply (R-BAD shape, no marker) followed by a `document_text_fallback` rescue-shape stub of the case's lines; for CH-2-RS-GRP only page 2 gets the invalid-then-rescue pair, page 1 a main-shape stub. Captured: the same items, and the two-request sequence (`document_transcription` then `document_text_fallback`) per rescued page. | the new capture of the three `reading_format_data` inputs equals the committed `v7_*` files (the capture method is today's); each rescue case makes exactly two vision requests for its rescued page (`scan.pdf` has one page) and succeeds; the stubs are fixed at b98b017. |
| CH-3 | Inputs of SC-02 – SC-08, SC-15, SC-20 under today's code: stripped `result_json`, line ids, `status`, `error`, issue codes, sorted run-folder file listing (top level and `page-N/`). R-HUGE and R-EDGE read under today's code too, delivered by `chunked_model` (Doubles); every other CH-3 reply goes through `local_model`. | SC-03's result has issue `vision_table_invalid`; SC-04's run is `failed` with `Model output did not contain valid full text after a text-only retry.`; PH-1 with R-MAIN delivered by `chunked_model` is `succeeded` with stripped `result_json` equal to PH-1 with R-MAIN read through `local_model` (the chunked double is neutral); R-HUGE's `result_json` (through `chunked_model`) equals R-MAIN's (through `local_model`). |
| CH-4 | One synthetic saved reading per loadable version (SC-09 table): `ReceiptService.get` response, `viewer_context` (PDF), `saved_lines`, `citation_lines`, search hits for one known word, extraction outcome with a fixed stub. | each loads under today's code (one that doesn't is not "loadable": listed in Gaps, not tested). |
| CH-5 | `GET /api/receipt-runs/{id}` JSON for one reading of each kind (text PDF, photo, mixed PDF, two-region photo, group); the history response for each document; the Settings responses (`GET /api/vision-settings` and any other Settings `GET` the plan lists). | none |
| CH-6 | The five version constants: `PDF_VERSION` `pdf-pages-v4-indent`, `GROUP_VERSION` `receipt-images-v3-indent`, `VISION_VERSION` `receipt-vision-v7-indent`, `REASONING_VERSION`, `EXTRACTION_VERSION` (values read at b98b017). | none |
| CH-7 | Cap and recovery today: for a library whose `extracted/*/*` files total `T − 1` and `T + 1` bytes (with `PDF_RUN_RESERVATION` patched as in Doubles, plus 10 MiB in a `page-N/` subfolder): admitted / refused, and the refusal `error`. For a run crashed (Crash double) after `result.json` vs before it: status and `error` after `recover()`. | refusal text is `Receipt extraction storage limit reached (2 GiB). No new parsing run was started.`; `page-N/` bytes don't change the outcome; the crash-before case ends `interrupted` with `Parsing was interrupted. Previous completed runs remain available; select Parse receipt to retry.` |

## Fixtures
- **TP-1 text PDF statement:** case 0 of `tests/table_engine_generator.py` (`build(path, 0)`), one `embedded_text` page,
  native layout with at least one table block.
- **TP-U untrusted PDFs:** three one-page PDFs whose layout carries exactly one of `overlapping_text`, `unicode_mapping`,
  `degenerate_glyph` (via `tests/test_pdf.py` `make_pdf(…, unicode_map=…)`, `type3_scale=…`, and overlapping draws; the plan
  names each), and **TP-V** a text page with no layout tables but `vision_tables` (`native_page` false today). Each premise:
  today's `native_page` is false and the issue is present (CH-1 captures them).
- **PH-1 receipt photo:** `tests/reading_format_data/inputs/receipt.png` (hash in `reading_format_fixtures.INPUT_HASHES`),
  one region. Stub replies:
  - **R-MAIN** = the `v7-lines` main shape (`{"lines": […], "tables": […]}`) of the breakfast receipt's lines with
    `ZQX-LINE-PH1` as first line text, preceded by a shadowed `"lines": [{"text": "ZQX-RAW-PH1", "indent": 0}]` key.
  - **R-BAD** = raw bytes `{"lines": [{"text": "ZQX-RAW-BAD"` (truncated JSON).
  - **R-RESCUE** = the `document_text_fallback` shape `{"lines": […]}` of the same lines, with its own shadowed
    `ZQX-RAW-RESCUE` key.
  - **R-HUGE** = R-MAIN with insignificant JSON whitespace inserted after the first `{` so its UTF-8 length is exactly
    1,048,577 bytes (1 MiB + 1); it parses to R-MAIN's lines (no change to `VisionText`'s 1,000,001-character line cap).
  - **R-EDGE** = the same padded to exactly 1,048,576 bytes.
  - R-HUGE and R-EDGE are always delivered by `chunked_model` (Doubles), never by `local_model`, whose single SSE line
    cannot carry a reply over 64 KiB (Amendment 2026-12-05 (E1)).
- **MX-1 mixed PDF:** `make_pdf(path, [STATEMENT, None])`: page 1 text, page 2 image-only (`vision_model`); one stub
  `v7-lines` reply with `ZQX-LINE-MX1` and `ZQX-RAW-MX1`.
- **SC3-PDF scanned PDF:** `make_pdf(path, [None, None, None])`; replies valid, valid, then R-BAD for main and rescue of page 3.
- **RG-1 two-receipt photo:** an image drawn with `tests/test_regions.py` `receipt(draw, …)` at two lefts on a dark
  background (as `test_three_receipts_on_a_dark_flatbed`, two pieces); replies in call order carry `ZQX-LINE-RG1-A` /
  `ZQX-RAW-RG1-A` and `…-B`. Premise: `prepared.json` has two regions.
- **GR-1 combined image document:** `tests/reading_format_data/inputs/page1.png`, `page2.png` confirmed as a group as
  `test_a_combined_document_reads_as_pages`; replies with `ZQX-LINE-GR1-P1`/`-P2` and `ZQX-RAW-GR1-P1`/`-P2`.
- **PH-2 second photo:** a second synthetic receipt (`evals/receipt_layouts.py`, drawn) with replies carrying `ZQX-LINE-PH2`
  and `ZQX-RAW-PH2` (SC-20).
- **TP-NL saved text pages without a layout:** synthetic `pdf-pages-v1` and `pdf-pages-v2-tables` readings (SC-09) whose
  `embedded_text` pages have `layout` `None`, one of them holding a pipe-separated table with recognisable headings (so
  today's load path, `read_result` → `restore_text_tables`, gives it `vision_tables` with `origin: "text_separators"`),
  and one with saved model-claimed tables (`origin: "reported"`). Premise (CH-4): `native_page` is false for every page.
- **SV-n saved readings:** SC-09.
- **SP-1 spans page:** one receipt from `evals/receipt_layouts.py` (`draw(receipt)` → image and per-row cell boxes), a stub
  `spans_answer` whose `bbox_2d` are those boxes, and that receipt's known rows (`answers(receipt, boxes, image.size)`).

---

## SC-01 — a text PDF statement read and recorded (TP-1)
Requirement IDs: FR-01, FR-02, FR-04, FR-12, FR-13
Environment: tmp library; real PDF reader; stub reasoning. No vision model configured.
Nondeterministic components: reasoning stubbed by schema from CH-1 case 0; run ids stripped.
Initial state: empty library; TP-1 captured into the Inbox.
Actions/checkpoints:
1. **Read** → run `succeeded`; zero vision requests; C-SAME for `result_json`, line ids, `viewer_context`, `saved_lines`
   against CH-1 case 0.
2. **Record** → reasoning request payload byte-equal to CH-1's; engine rows and recorded fields equal CH-1's; the extraction
   run's version is `EXTRACTION_VERSION` (CH-6).
3. `stages.record(run_id)` → one page, path `pdf`, stages exactly `pdf_extraction` `ran`, `converter` `ran` (the converter's
   version string), `shared_page` `ran` (the type's version), `table_engine` `eligible` (engine version), `handoff` `ran`
   (projection version), `reasoning` `not_run` `runs_at_extraction` without version. C-REC, C-NOTEXT.
4. Folder → CH-3's files for TP-1 plus exactly one stage record file; `stages.raw_replies` = [] and no other new file.
Expected final state:
- Database: one `parse_runs` row `succeeded`, `result_json` = golden; one extraction run; C-OUTSIDE.
- Filesystem: checkpoint 4.
- UI: the Text and Tables tabs show what CH-5 captured (same API JSON, CK-API.1).
Failure/retry/restart variants:
- **SC-01-V1 a text page that isn't engine-eligible** (FR-13, N3). Each of the three TP-U PDFs and TP-V, read in its own tmp
  library → run `succeeded`; `result_json`, line ids, `viewer_context` and the Record reasoning payload equal CH-1 (C-SAME);
  `stages.record` page 1 path `pdf`: `pdf_extraction` `ran`, `converter` `ran`, `shared_page` `ran`, `handoff` `ran` (each
  with a version), `table_engine` `not_run` with reason `untrusted_positions` (each TP-U PDF) or `model_tables_preferred`
  (TP-V) and **no version**, `reasoning` per C-REC; no raw reply file. The shared-page verdict itself is CK-TYPE.5.
- Record-write failure is SC-15.
Evidence: pytest node ids; diff of stripped JSON against `tests/reading_stages_data/`.
Cleanup: tmp_path.

## SC-02 — a photo read on the first try (PH-1, R-MAIN)
Requirement IDs: FR-03, FR-08, FR-10, FR-12, FR-13, FR-18
Environment: tmp library; `local_model` with R-MAIN as `raw_outputs`.
Nondeterministic components: vision and reasoning stubbed.
Initial state: PH-1 captured; vision model `synthetic-vision` configured.
Actions/checkpoints:
1. **Read** → `succeeded`; exactly one vision request, payload equal to CH-2's `v7_image_requests` (port masked, image hashed);
   `result.json` `engine.prompt_version` = `receipt-vision-v7-indent`; C-SAME against CH-3.
2. `stages.raw_replies` → exactly one `{page: 1, region: none, attempt: main, status: kept}`, bytes = R-MAIN byte for byte;
   the folder has exactly one raw reply file, directly inside the run folder.
3. **Record** with the stub reasoning reply → reasoning payload and recorded fields equal golden; the reasoning payload
   contains no `ZQX-RAW-PH1`.
4. `stages.record` → path `photo`; `image_reader` `ran` (`attempt: main`, `raw_reply: kept`, model id `synthetic-vision`,
   prompt version `receipt-vision-v7-indent`), `format_parser` `ran` (the `v7-lines` parser version), `shared_page` `ran`,
   `table_engine` `not_run` reason `no_positions`, `handoff` `ran`, `reasoning` per C-REC. C-REC, C-NOTEXT.
Expected final state:
- Database: one `parse_runs` row `succeeded`; C-OUTSIDE; `ZQX-RAW-PH1` in no table.
- Filesystem: CH-3's listing for PH-1 plus one raw reply file and one record file.
- UI: unchanged (CK-API).
Failure/retry/restart variants: SC-03, SC-04, SC-05, SC-15, SC-21.
Evidence: pytest; byte comparison of the kept reply.
Cleanup: tmp_path.

## SC-03 — the rescue reply is the one kept (PH-1, R-BAD then R-RESCUE)
Requirement IDs: FR-10, FR-13, FR-18
Environment / doubles: as SC-02; `raw_outputs = [R-BAD, R-RESCUE]`.
Initial state: PH-1 captured, no earlier reading.
Actions/checkpoints:
1. **Read** → `succeeded`; two vision requests (`document_transcription`, `document_text_fallback`); `result_json` has issue
   `vision_table_invalid` and equals CH-3's.
2. `stages.raw_replies` → exactly one entry, `attempt: rescue`, bytes = R-RESCUE; no file in the run folder contains
   `ZQX-RAW-BAD`.
3. `stages.record` → `image_reader` `attempt: rescue`, `raw_reply: kept`. C-REC.
Expected final state: one raw reply file; `ZQX-RAW-BAD` in no file, table, log record (caplog) or `model_runs` row.
Failure variants: **SC-03-V1** main reply valid JSON but `tables` invalid (no rescue today, `table_issue` only) → one reply
kept, `attempt: main`, issue `vision_table_invalid` as CH-3 captured.
Evidence: pytest; grep of the folder for `ZQX-RAW-BAD`.
Cleanup: tmp_path.

### SC-03-P — format parser equivalence (FR-03), unit level, no store
For each row the parser's shared-page lines (text, id, indent) and model-claimed tables equal what today's code builds from the
same reply (`transcribe_preview` numbering `line-N`; `complete_pdf` numbering `page-N-line-M`), computed at b98b017 into
`tests/reading_stages_data/parsers.json`:

| Row | Parser | Reply | Expected |
|---|---|---|---|
| P-V7a | `v7-lines` | main shape with tables | lines and tables equal; no boxes; `source` names `v7-lines`; verdict `no_positions`. |
| P-V7b | `v7-lines` | rescue shape `document_text_fallback` | lines equal; no tables; no boxes. |
| P-V7c | `v7-lines` | a text `"A\nB"` with indent 1 | two lines `A`, `B`, both indent 1 (`parse_lines`). |
| P-V7d | `v7-lines` | indent 3 / `true` / missing | indent unknown (`None`), never an error. |
| P-V7e | `v7-lines` | old `{"full_text"}` shape | rejected as the main shape (today it triggers rescue). |
| P-V7f | `v7-lines` | R-MAIN (duplicate `"lines"` key) | lines equal today's (`json.loads` keeps the last); no `ZQX-RAW-` text in the page. |
| P-SP | `spans` | SP-1 reply, main shape | lines equal `_spans_reading` rows; every piece has a box and the page names its coordinate system; after mapping, each box lies within 1 preview pixel of SP-1's drawn box, for rotations 0, 90, 180, 270 and a preview scaled to half size. |
| P-SPr | `spans` | `document_text_spans_fallback` shape | lines equal today's rescue output. |
| P-V6 | `v6-text` | `v6_answer` with a table | lines equal `v6_lines`; no boxes. |
| P-V6r | `v6-text` | `document_text_fallback` (`{"full_text"}`) | lines equal today's rescue output. |
| P-LT | `layout-text` | `layout_text_answer` | lines equal `parse_layout_text`; no boxes. |
| P-LTr | `layout-text` | `document_layout_text_fallback` | lines equal today's rescue output. |
| P-ERR | each | invalid shape containing `ZQX-RAW-ERR` | raises a validation error whose message and `repr` contain no reply text. |
| P-PURE | each | same reply twice | equal output; with `socket.socket`, `open`, `time.time`, `time.monotonic` and `random.random` patched to raise, the parser still succeeds. |

## SC-04 — both attempts fail (PH-1, R-BAD, R-BAD)
Requirement IDs: FR-10, FR-13
Initial state: PH-1 captured.
Actions/checkpoints:
1. **Read** → run `failed`, `error` = `Model output did not contain valid full text after a text-only retry.` (CH-3).
2. `stages.record` → "none"; no record file in the folder **(per OD-6)**.
3. C-GONE, checked immediately after `run` returns, before any library reopen: the run's own handler removed them **(per OD-7)**.
Expected final state: `parse_runs` row `failed`, `result_json` NULL, `error` as CH-3; no reply or record anywhere.
Failure/retry/restart variants (all: status and `error` equal CH-3/today's; C-GONE right after `run` returns;
`stages.record` = "none" **(per OD-6, OD-7)**):
- **SC-04-V1 scanned PDF failing on page 3.** SC3-PDF → `failed`; no reply of pages 1 and 2 either (FR-10, OD-3).
- **SC-04-V2 cancelled.** GR-1 with `response_gate` holding page 2's request; cancel the `Work` while it waits → `cancelled`;
  page 1's reply removed.
- **SC-04-V3 publish fails.** PH-1 with R-MAIN; `result.json` made to fail `publish`'s check (input hash altered after the
  child writes it, via a monkeypatched `transcribe_preview` wrapper) → `failed` with `Parser output does not match the
  requested evidence/version.`; C-GONE.
- **SC-04-V4 timeout.** Stub server holds the reply past a lowered child `timeout` → `failed` with `Receipt parsing exceeded
  180 seconds…`; no reply.
Evidence: pytest; folder listings.
Cleanup: tmp_path; gate set.

## SC-05 — the raw reply can't be saved (PH-1)
Requirement IDs: FR-11, FR-21
Doubles: checkpoint 1 uses `local_model` with R-MAIN, as SC-02; checkpoints 2 – 3 deliver R-HUGE / R-EDGE through
`chunked_model` (Doubles), not `local_model`.
Actions/checkpoints:
1. Raw-reply write forced to raise `OSError` → run `succeeded`; stripped `result_json` and status equal SC-02's (same input,
   same reply); `stages.record` image stage `raw_reply: missing`, `reason: write_failed`; no raw reply file and no partial
   or temporary leftover in the folder.
2. R-HUGE (fresh library) → `succeeded`; `result_json` equal to SC-02's (CH-3 premise); `raw_reply: missing`,
   `reason: too_large`; no reply file.
3. R-EDGE (fresh library) → `succeeded`; reply kept, byte length 1,048,576, bytes equal R-EDGE (the limit is inclusive of
   1 MiB, FR-11 "larger than … 1 MiB").
4. In 1 – 3, no log record contains `ZQX-` (caplog), and no error or reason text quotes reply text.
Expected final state: one `succeeded` row each; a record present each; zero reply files in 1 – 2, one in 3.
Evidence: pytest with `monkeypatch` and caplog.
Cleanup: tmp_path; `chunked_model` stopped.

## SC-06 — a mixed PDF takes two paths (MX-1)
Requirement IDs: FR-09, FR-10, FR-13
Actions/checkpoints:
1. **Read** → `succeeded`; pages' `method` = [`embedded_text`, `vision_model`] (today's choice); exactly one vision request;
   C-SAME against CH-3.
2. `stages.raw_replies` → one entry `{page: 2, attempt: main, status: kept}`, bytes = the stub reply.
3. `stages.record` → page 1 path `pdf`: `pdf_extraction`, `converter`, `shared_page`, `table_engine` `eligible`, `handoff`,
   `reasoning`; page 2 path `photo`: `image_reader`, `format_parser`, `shared_page`, `table_engine` `not_run: no_positions`,
   `handoff`, `reasoning`. C-REC.
Expected final state: one raw reply file (page 2), directly in the run folder; `result_json` = golden.
Failure variants: SC-04-V1 covers a failing scanned page.
Cleanup: tmp_path.

## SC-07 — two receipts in one photo (RG-1)
Requirement IDs: FR-10, FR-13
Actions/checkpoints:
1. **Read** → `succeeded`; two vision requests (`region-1.png`, `region-2.png`); line ids `line-1` … continuous across regions,
   regions' `first_line`/`last_line` as CH-3; C-SAME.
2. `stages.raw_replies` → `{page 1, region 1, main}` and `{page 1, region 2, main}`, bytes equal to the two stubs in order.
3. `stages.record` → one set of image stages per region. C-REC.
Failure variants: **SC-07-V1** region 2's main R-BAD, rescue valid → region 1 kept `main`, region 2 kept `rescue`.
**SC-07-V2** region 2 fails both → `failed`, `stages.record` "none", C-GONE (region 1's reply removed)
**(per OD-6, OD-7)**.
Cleanup: tmp_path.

## SC-08 — a combined image document (GR-1)
Requirement IDs: FR-10, FR-13, FR-21
Actions/checkpoints:
1. Confirm the group (reads from the first page) → `receipt-images-v3-indent` run `succeeded`; line ids `page-1-line-*`,
   `page-2-line-*`; `result_json` equals `tests/reading_format_data/v7_group_result.json` (stripped) when read with that
   capture's replies.
2. `stages.raw_replies` → `{page 1, main}`, `{page 2, main}`; both files directly inside `extracted/<run_id>/` (not in
   `page-N/`, FR-21); `page-N/` contents equal CH-3's listing.
3. `stages.record` → two pages, both path `photo`; one record file at the run folder's top level. C-REC.
Failure variants: SC-04-V2 (cancel mid-group).
Cleanup: Manager closed; tmp_path.

## SC-09 — saved readings of every loadable version open as today
Requirement IDs: FR-02, FR-05, FR-14, FR-22
Initial state: per version below, a synthetic saved reading written straight into a tmp library (a `parse_runs` row and its run
folder, in the shape the old code wrote; the plan builds each from `git log -S` on the version constants and existing legacy
fixtures such as `tests/test_pdf.py::test_legacy_pdf_recovery…`). No stage record, no raw reply.

| Version | Kind | Saved geometry | Shared page expected |
|---|---|---|---|
| `pdf-pages-v1`, `pdf-pages-v2-tables` (TP-NL) | PDF | none | FR-02 PDF converter, no-layout branch: saved lines and `vision_tables` only, no pieces or boxes, tables tagged by origin, verdict `no_positions` |
| `pdf-pages-v3-layout`, `pdf-pages-v4-indent` | PDF | `PDFLayout` v1 | FR-02 converter; verdict = CH's `native_page` |
| `receipt-images-v1`, `-v2-tables`, `-v3-indent` | group | none | FR-22: saved lines and tables, no boxes, `no_positions` |
| `receipt-vision-v4`, `-v5-text`, `-v6-tables`, `-v7-indent` | image | none | FR-22: as above |
| image pages inside a `PDFResult` (`vision_model` pages) | PDF page | none | FR-22: as above |
| `receipt-ocr-v1` | image | OCR `blocks` with boxes | source `ocr`, no boxes, `no_positions` **(per OD-8)** |

Actions/checkpoints, per version:
1. Open (`GET /api/receipt-runs/{id}`) → 200, JSON equal to CH-4's.
2. Text and Tables tabs (`viewer_context` for PDFs), `saved_lines`, `citation_lines`, search for one known word → equal CH-4
   (`receipt-ocr-v1` stays out of search, as today).
3. Extract with the fixed stub → same outcome as CH-4.
4. `stages.record` → "none"; `stages.raw_replies` → []; nothing written into the folder (sha256 of every file unchanged; no new
   file); the row's `status`, `result_json` and `updated_at` unchanged.
5. The saved-reading converter's shared pages: lines, ids and model-claimed tables equal the saved ones; `source` names the
   saved version; eligibility as the table's last column (FR-22).
6. OCR row: `source` = `ocr`, no piece has a box, verdict `no_positions`; the shared page carries no field from OCR `blocks`
   **(per OD-8)**.
6a. TP-NL rows (FR-02, N5): the shared page comes from the PDF converter (its `source`/version names the PDF converter, not
   the FR-22 one); its lines and ids equal the saved `lines`; no piece, no box; verdict `no_positions` (CH-4's `native_page`
   false); its tables equal the loaded `vision_tables`, the pipe-rebuilt table tagged `text_separators` and the model-claimed
   one `vision_model` (Gap N8 on the saved tag `reported`); `evidence_lines`, `evidence_tables`, `context_tables` and
   `viewer_context` built from it equal CH-4's (so the `text_separators` table reaches `evidence_tables`/`context_tables` as
   today and not `viewer_context`'s tables).
7. Repo: no file added under `src/home_manager/library/migrations/`.
Expected final state: DB rows unchanged except the extraction runs checkpoint 3 adds.
Cleanup: tmp_path.

## SC-10 — a saved reading that cannot be converted
Requirement IDs: FR-06
Initial state: two saved `pdf-pages-v4-indent` readings A and B of different documents. A's saved `result_json` (and
`result.json`) is altered so `PDFResult` still validates but the converter cannot convert it (the plan names the exact
corruption, e.g. a block citing a line id that doesn't exist); A's page text contains `ZQX-SECRET-A`.
Actions/checkpoints:
1. Extract A → extraction run `failed`; its message names the reading (run id) and the stage `converter`, and contains no
   `ZQX-SECRET-A` and no other page text.
2. `GET /api/receipt-runs/{A}` → HTTP 400; body is `{"detail": …}` only; `detail` says the reading cannot be shown and names
   `converter`; contains no `ZQX-SECRET-A` and no line text; no `result`, `lines` or `layout_context` key in the body.
3. History for A's document → lists A with its row as before (`status`, `parser_version`, `error` unchanged).
4. `GET /api/receipt-runs/{B}` → 200, equal to B's CH-4 golden; search B's text and extract B → succeed, equal to an
   unaltered control.
5. Logs (caplog) during 1 – 4 → no `ZQX-SECRET-A`; at least one record names A's run id and the stage.
6. UI (validate-feature, synthetic instance): opening A's document page shows an error state and no text of A (the page's
   handling of a 400 is a spec Unknown; this checkpoint records what is seen, it doesn't define it).
Expected final state: A's row and files unchanged (sha256; no rewrite, no repair); B unaffected.
Checkpoint 5 also requires the log record to name which converter failed and its version string: for A, the PDF converter
(FR-02) and its version.
Failure variants: **SC-10-V1 (FR-22 converter).** A saved `receipt-vision-v7-indent` reading C altered so `ReceiptResult`
validates but the saved-image converter rejects it (the plan names the corruption, e.g. a saved table cell citing a line id
that doesn't exist; C's text contains `ZQX-SECRET-C`), beside an unaltered reading D → 1 – 5 hold with C for A and D for B:
extraction `failed` naming the run and stage `converter`; `GET` → 400 whose `detail` names `converter` (never
`format_parser`, N6) and holds no text of C; History lists C; D opens as its CH-4 golden; the log line names C's run id, stage
`converter`, the saved-image converter (FR-22) and its version string (distinct from the PDF converter's), and no
`ZQX-SECRET-C`.
Cleanup: tmp_path.

## SC-11 — the shadow engine on a photo page with boxes (SP-1)
Requirement IDs: FR-07
Actions/checkpoints:
1. `FORMAT_PARSERS["spans"](reply)` → a shared page with boxes and verdict `eligible`.
2. `shadow_engine_rows(page)` → a non-empty list of engine rows; every row's cell texts are texts of SP-1's known rows.
3. Snapshot a tmp library around the call: sha256 of the DB file and a recursive listing (names, sizes, hashes) of the library
   root identical before and after; no file written in the cwd or the temp dir.
4. Static: an AST scan of `src/home_manager` finds no reference to the shadow entry point outside its own module.
5. Money: nothing records an amount from these rows (follows from 3 and 4).
Cleanup: tmp_path.

## SC-12 — reuse and Read again (PH-1)
Requirement IDs: FR-13
Initial state: SC-02 completed (run R1 `succeeded`, one record, one reply).
Actions/checkpoints:
1. Read the same bytes again, same options and model identity (`enqueue` without `force`) → R1's id, `created = False`; no
   new vision request; R1's record and reply files byte-unchanged (sha256); no second record.
2. **Read again** (`force=True`) with R-MAIN → new run R2 with its own folder, its own record naming R2, one raw reply.
3. R1's folder still byte-unchanged.
4. Both records satisfy C-REC.
Failure variants: **SC-12-V1** model weights changed (`local_model["model_meta"]` changed) → no reuse, new run with its own
record (today's identity rule).
Cleanup: tmp_path.

## SC-13 — deletion, backups, shares and family copies
Requirement IDs: Invariants (privacy, retention), FR-19 (with SC-17)
Initial state: PH-1 read as SC-02 (reply and record kept) and recorded; a second, untouched document as control.
Actions/checkpoints:
1. Database scan: no TEXT/BLOB column of any table holds `ZQX-RAW-PH1` or the record's unique version strings.
2. Back up → the manifest's files under `extracted/` are only `extracted/<run_id>/preview.png` entries; no raw reply or record
   file in the backup folder.
3. `export_share` → `open_share` into tmp → no raw reply or record files; the restored reading's `stages.record` = "none"; it
   opens, searches and extracts as SC-17.3.
4. Family push → the sealed DB copy and the uploaded blobs contain no `ZQX-RAW-PH1` and no record or reply file; the set of
   sealed original blobs equals the set the same push sends at b98b017 (CH-captured for this fixture).
5. Move the document to Trash, Empty trash → `extracted/<run_id>` and everything below it is gone; the control document's run
   folder is byte-unchanged.
Expected final state: no raw reply or record exists anywhere for the trashed document.
Cleanup: Managers closed; tmp_path.

## SC-14 — nothing changes for documents read today (characterization)
Requirement IDs: FR-12, FR-04 ("all existing … tests pass unchanged")
Actions/checkpoints:
1. Re-run every CH-1 and CH-2 case on the changed code with the committed stubs → zero differences against the golden JSON for
   every captured item, including finance-layer rows (OD-4, `investment_tables.py` included).
2. The five CH-6 version constants equal the captured values.
3. The full existing suite passes with no test file edited except those the plan lists one by one with a reason.
4. `git diff b98b017 -- tests/reading_stages_data/` after the baseline commit touches only files the plan adds for new
   scenarios (the CH goldens and CH-2 stubs are never regenerated).
Evidence: the comparison report (case id, item, first differing path).
Cleanup: temporary folders.

## SC-15 — the stage record can't be saved (PH-1, TP-1)
Requirement IDs: FR-17, FR-18
Actions/checkpoints:
1. PH-1 with R-MAIN, record write forced to raise `OSError` → run `succeeded`; stripped `result_json` and status equal SC-02's;
   the raw reply is kept (bytes = R-MAIN); `stages.record` = "none"; no record file or temporary leftover.
2. Exactly one log record about it: contains the run id and the error type (`OSError`), no `ZQX-` marker, no line text.
3. TP-1 with the same fault → `succeeded`, `result_json` = SC-01's, `stages.record` = "none", one such log record.
4. Extraction on both readings works as SC-01.2 / SC-02.3.
Cleanup: tmp_path.

## SC-16 — raw replies never leak (markers)
Requirement IDs: FR-18
Initial state: SC-02, SC-03, SC-04, SC-05 (1 – 3) and SC-15 each run in its own tmp library with the marker stubs; caplog at
DEBUG on the root logger; the stub server records every request body (`chunked_model` for SC-05.2 – .3, `local_model`
otherwise).
Actions/checkpoints, per scenario:
1. Read; `GET` the run; list History; for published readings, Record.
2. **Reply-only marker** `ZQX-RAW-`: appears in no log record, no `parse_runs` column (`error`, `result_json`, any other), no
   `model_runs` row, no stage record, no `GET`/History response body, no search index row (`library/text_index.py` tables),
   no exception message raised to the test, no request body sent to the stub server (vision or reasoning), and no Work
   status/progress message. Its only occurrences are inside the kept raw-reply file of the attempt that carried it, when
   that attempt is the one kept (SC-02: main; SC-03: rescue, so `ZQX-RAW-BAD` nowhere; SC-04: nowhere; SC-05.1 – .2: nowhere;
   SC-05.3 and SC-15: the kept file).
3. **Line marker** `ZQX-LINE-`: present exactly where today's reading text is: `result.json`, `parse_runs.result_json`, `GET`
   lines, search hits and the reasoning handoff, each equal to CH-3's golden for that input (C-SAME); absent from every log
   record, `parse_runs.error`, `model_runs`, status and progress messages, and the stage record. (SC-04 publishes nothing:
   it appears in no table.)
4. Static: no file under `src/home_manager/app/static/` references the reply file name or the FR-15 read function; no module
   other than the format parsers and the FR-15 function opens a raw-reply file (AST scan for the file-name constant).
Cleanup: tmp_path.

## SC-17 — a restored library behaves as pre-feature (backup and share)
Requirement IDs: FR-19, FR-14
Initial state: a Manager library with PH-1 read (reply and record kept) and TP-1 read; both recorded.
Actions/checkpoints:
1. Back up; `restore_backup` into a new folder; open a `Manager` on it.
2. In the restored library, for both readings: no raw reply or record file under `extracted/`; `stages.record` = "none";
   `stages.raw_replies` = [].
3. `GET`, `viewer_context`, `saved_lines`, `citation_lines` and search hits equal the source library's; Record gives the same
   recorded fields as in the source library.
4. Same 2 – 3 for a `.hmshare` export opened with `open_share`.
Expected final state: source library untouched (record and reply still present there).
Cleanup: Managers closed; tmp_path.

## SC-18 — conversion output is pinned to its version string
Requirement IDs: FR-20
Initial state: committed golden shared pages, one per (producer, saved version) pair: FR-02 converter × `pdf-pages-v3-layout`,
`-v4-indent` (one per PDF generator); saved-reading converter × every FR-22 version and `receipt-ocr-v1`
**(per OD-8 for the OCR pair)**; FR-02 converter × `pdf-pages-v1`, `pdf-pages-v2-tables` (no-layout branch, N5); each format
parser × main and rescue shape.
Each golden names the producer's version string.
Actions/checkpoints:
1. `check_pins()` on the real producers → passes; every golden file names a version equal to its producer's current version.
2. Producer patched to change its output (e.g. drop the last line) with the version string unchanged → `check_pins()` fails,
   naming the (producer, saved version) pair.
3. Same patch plus a new version string and a regenerated golden naming it → passes.
4. Version string changed without regenerating the golden → fails (the golden names a different version).
Cleanup: none (in-memory patches via `monkeypatch`).

## SC-19 — replies and records count toward the 2 GiB cap (GR-1)
Requirement IDs: FR-21
Actions/checkpoints:
1. Read GR-1 → `succeeded`; every raw reply and the record are paths matched by `extracted/*/*` (directly in the run folder).
2. Set `T` = (bytes of `extracted/*/*` before GR-1's replies and record were written, measured from CH-3's listing sizes)
   + 1, via the reservation double; start a new run → refused with CH-7's message, because the replies and record push the
   total over `T`. With `T` = full total → admitted.
3. CH-7 replay: the `T − 1` / `T + 1` library and the 10 MiB `page-N/` file → admitted / refused exactly as CH-7; `page-N/`
   bytes still don't count.
4. The cap check runs once per run, before the run starts (patch the sum to count its calls → 1 per `run`).
5. No new setting: the Settings responses equal CH-5's capture.
Cleanup: tmp_path.

## SC-20 — two readings at the same time (PH-1, PH-2)
Requirement IDs: FR-23
Environment: one `local_model`; `response_gate` holds replies until both vision requests have arrived.
Actions/checkpoints:
1. Enqueue both; run both on two threads; release the gate after both requests are seen; join → both `succeeded`.
2. Each folder holds exactly one raw reply and one record; each record names its own run id; each reply's bytes are one of the
   two served stubs, the two folders hold different stubs, and each folder's reply carries the `ZQX-LINE-` marker that its own
   `result_json` line 1 carries (replies are served in arrival order, so the pairing is checked, not assumed).
3. Both `result_json` equal their CH-3 goldens; neither folder contains the other's markers.
Failure variants: **SC-20-V1** run 1 fails both attempts while run 2 succeeds → run 1 C-GONE, run 2's reply and record intact
**(per OD-6, OD-7)**. Run 1's removal is done by its own handler; run 2's files are never touched (FR-23).
Cleanup: gate set; threads joined; tmp_path.

## SC-21 — crash recovery and the library-open sweep (PH-1)
Requirement IDs: FR-24, FR-10, FR-13, FR-14
Environment: Manager library; Crash and removal-failure doubles; library reopened by constructing a new `Manager` on the
same control folder (Doubles "Library open": that runs `recover()` and then the sweep). Nothing else runs in the process.
Actions/checkpoints:
1. **(a1)** Crash raised right after `result.json` is written, with reply and record already written → row `running`.
2. Reopen → run `succeeded` (today's `recover` publishes, CH-7); reply kept, bytes = R-MAIN; `stages.record` returns the record
   written before the crash; `result_json` = SC-02's.
3. **(a2)** Crash after `result.json` but with the record write skipped (plan's order decides which write precedes; if the record
   is written after `result.json`, crash at the record write) → reopen → `succeeded`, reply kept, `stages.record` = "none";
   `recover()` wrote no record file.
4. **(b)** Crash at the `result.json` write, after the reply is written (premise: a raw-reply file exists at crash time) → row
   `running`.
5. `ReceiptService(store).recover()` alone (no sweep) on (b)'s library → run `interrupted`, `error` = `Parsing was interrupted.
   Previous completed runs remain available; select Parse receipt to retry.` (CH-7); the raw reply is **still present**
   (byte-equal) — `recover()` removes nothing **(per OD-9)**.
6. Reopen (library open: `recover()` then the sweep) → status and `error` unchanged from 5; C-GONE: raw reply and any record
   removed by the sweep **(per OD-7, OD-9)**; every file today's code leaves (CH-3 listing) still there; `stages.record` =
   "none" **(per OD-6)**.
7. A second reopen changes nothing (idempotent: same statuses, messages and file listing).
8. **(c) Removal fails once, retried at the next open** **(per OD-7)**. PH-1 with R-BAD, R-BAD (SC-04's failing input) and the
   removal double, in a fresh library → run `failed` with SC-04's message (the removal error changes neither status nor
   message); exactly one log record notes it, carrying the run id and the error type (`PermissionError`) and no `ZQX-`
   marker or line text; the run folder still holds the raw reply the handler failed to remove (premise of the variant: the
   failing attempt's reply was written before removal — if the plan keeps no file for a failed attempt at all, (c) uses
   SC-04-V1's scanned PDF, whose pages 1 – 2 replies exist); no record. Reopen → the sweep removes it: C-GONE; status and
   `error` unchanged; the double's second attempt succeeded (call count 2). A further reopen changes nothing.
Failure/retry/restart variants:
- **SC-21-V1 removal fails in the sweep** **(per OD-7)**. (b) with the removal double active at the first reopen: after it the
  run is `interrupted` with today's message and the reply is still present; one text-free log line with run id and error
  type; after a second reopen it is gone; status and message unchanged.
- **SC-21-V2 sweep scope** **(per OD-7, OD-9)**. In one library, leave a raw reply (via the removal double) in a `failed`
  run (SC-04), a `cancelled` run (SC-04-V2) and an `interrupted` run ((b)); also a published reading (SC-02, `succeeded`)
  and a pre-feature `failed` run with today's files. Reopen → raw replies and records in the three non-published runs gone;
  every other file in those folders (CH-3 listing) still there; the published reading's reply and record and the
  pre-feature run's files byte-unchanged. Unit part: `stages.sweep(store, active=∅)` called directly on a library holding a
  `queued` and a `running` row (not active), each with a hand-placed raw-reply file → both files untouched, since the sweep
  never touches `queued`/`running` runs (at a real library open `recover()` has already moved such rows on, Gap N9).
- **SC-21-V3 failed run, removal fails at the status step** — now checkpoint 8 (spec SC-21 (c)); kept as an ID for
  traceability. Also run for SC-04-V2 (cancelled): `cancelled` with today's message, removal deferred to the next open.
- **SC-21-V4 `recover()` mid-session removes nothing** **(per OD-9)**. In an open Manager, PH-1 crashed at (b) (row
  `running`, reply on disk) and a second, published reading R; trigger a batch error (Batch-error double, path E then,
  in a fresh library, path R) → `recover()` runs mid-session: the crashed run becomes `interrupted` with today's message,
  its raw reply is still present and byte-equal, R's files are byte-unchanged; no file anywhere in `extracted/` was removed
  (listing before = after, apart from what `recover()`'s publish attempt writes today: nothing). Then reopen → the sweep
  removes the crashed run's reply (C-GONE). SC-22 covers the same call while a reading is still running.
Expected final state: (a) published with reply; (b) and (c) after the next open: no reply or record, statuses and messages as
today; before that open their replies are still there.
Cleanup: Managers closed; removal double restored; tmp_path.

## SC-22 — a batch error during a running reading (PH-1)
Requirement IDs: FR-10, FR-13, FR-23, FR-24 (OD-9)
Environment: one Manager library; `local_model` serving R-MAIN for reading A; the Hold double on A's thread; the Batch-error
double on a second document B (another synthetic photo, PH-2) enqueued through `ReceiptBatches`; a second thread for the
batch. Every wait has a timeout (10 s) so a hang fails rather than blocks.
Fixtures: PH-1 (A) and PH-2 (B) captured into the Inbox; vision model `synthetic-vision`.
Entry points: `ReceiptService.enqueue` + `run` for A on thread 1 (as a manual **Read**); `ReceiptBatches.enqueue` (path E) or
`ReceiptBatches.enqueue` + `run` (path R) on thread 2; library open by constructing a new `Manager`; `stages.record`,
`stages.raw_replies`.
Actions/checkpoints:
1. Start A on thread 1; wait until the Hold double reports A is blocked (A's raw reply file exists, byte-equal to R-MAIN;
   `result.json` absent; row `running`).
2. On thread 2, trigger the batch error (path E) → `ReceiptBatches` calls `recover()`; join thread 2 (it re-raises the
   synthetic error, as today).
3. Right after that `recover()`: A's row is `interrupted` with today's message (today's race, `publish` failed because
   `result.json` is missing); A's raw reply file is **still present** and byte-equal; no record file written by `recover()`;
   no file in A's folder removed (listing equal to step 1's).
4. Release the Hold; join thread 1 → A publishes: row `succeeded` (`publish` does not check the prior status,
   `receipt_service.py:115-160`), `error` NULL, `result_json` equal to SC-02's golden (stripped).
5. `stages.raw_replies(A)` → exactly one `{page 1, main, kept}`, bytes = R-MAIN; `stages.record(A)` present, names A, image
   stage `raw_reply: kept`, C-REC; the reply file the record says is kept exists (record and files agree, FR-10, FR-13).
6. Reopen the library → A untouched by the sweep (it is `succeeded`): reply and record byte-unchanged.
End state: A `succeeded` with one kept reply and one record; B has no parse run (its enqueue raised, path E) and the
`receipt_batches` row is `interrupted` as today; no `ZQX-RAW-PH1` outside A's reply file (SC-16 rule); no file of A was ever
removed.
Variants:
- **SC-22-V1 path R.** Same, with the error raised inside `ReceiptBatches.run` (`receipt_batch.py:81-84`) while A is held →
  checkpoints 3 – 6 hold; B's run, which never started reading, is `interrupted` by that `recover()` with today's message
  and its folder listing is unchanged.
- **SC-22-V2 A stops without publishing.** After step 3, A ends by a Crash raised at its `result.json` write (so no handler
  sets a status) → A stays `interrupted` with today's message; its raw reply is still present (mid-session nothing removes
  it); reopen → the sweep removes A's reply and any record (C-GONE); status and message unchanged.
- **SC-22-V3 A fails in its own handler instead.** After step 3, release the Hold with `result.json` made invalid (as
  SC-04-V3) → A's own handler sets `failed` and removes its replies in that step (FR-10: the handler is allowed to): C-GONE
  right after thread 1 joins, before any reopen.
- **SC-22-V4 the sweep skips a run active in this process.** While A is held (step 1), run the library-open sweep
  (`stages.sweep(store, active)` with this process's active-run set; or a second `Manager` opened on the same control folder
  in this process, if the plan's active-run registry is process-wide) with A's row set `interrupted` by step 2's
  `recover()` → A's files untouched (listing and bytes equal); a non-active `interrupted` run with a leftover reply in the
  same library is cleaned (proves the sweep ran). Release A → checkpoints 4 – 5 hold. (Gap N9: via the real Manager the
  sweep normally runs with no work running, so this variant may be unit-level.)
- **SC-22-V5 static.** No removal of raw replies or records is reachable from `ReceiptService.recover`,
  `ReceiptBatches.enqueue`'s or `run`'s handlers (CK-STATIC.6); the sweep is called only from the library-open path.
Cleanup: Hold released and Batch-error double restored in `finally`; threads joined; `local_model` stopped; Managers closed;
tmp_path.

---

## CK-API — FR-15 checkpoints: no page or existing response shows the record
1. `GET /api/receipt-runs/{id}` for each CH-5 reading → byte-equal to CH-5 (stripped); no key naming stages or raw replies.
2. History and `GET /api/receipts/{id}/extractions` responses → equal CH-5's keys and values (stripped).
3. Static: no file in `src/home_manager/app/static/` references the record or reply (grep for the record and reply file names
   and the read function's name); the UI selector snapshot (`scripts/ui_shots.py` / `tests/test_ui_parity.py`) unchanged.
4. The FR-15 read function returns SC-02's record and reply (bytes = R-MAIN) from Python, and "none" for a pre-feature run.

## CK-STATIC — FR-04 checkpoints: only the allowed code reads `PDFLayout`
1. AST scan of `src/home_manager/**/*.py` for (i) every reference to the name `PDFLayout` (import, annotation, call,
   `isinstance`), and (ii) every read of a `PDFLayout` through an attribute: a `PDFPage`'s `layout` (`page.layout`,
   `item.layout`, any `<expr>.layout` whose object is a `PDFPage`) and a view's stored layout (`view.layout`, any
   `<PageView-or-successor>.layout`). In practice the scan flags every `.layout` attribute access and resolves each one
   against two lists:
   - **Allowed readers** (FR-04): `documents/pdf_reader.py` (worker, `complete_pdf`, `read_result`),
     `documents/pdf_layout.py`, the converter module, and inside `ReceiptService.publish` in `documents/receipt_service.py`
     (the preview-size check: `page.layout is None`, `page.layout.preview_width`, `page.layout.preview_height`).
   - **Exemptions** — `layout` attributes that hold no `PDFLayout`, each listed in the test by file and exact expression
     with a one-line reason: `documents/table_engine.py` `opened.layout` (`:800`, and its other uses at `:834`,
     `:978-981` as the plan's line numbers then stand: the engines' column layout of an open table). The plan adds any
     other such attribute it finds, with its reason; an exemption whose expression no longer exists fails the test (no
     stale entries).
   Any other hit fails, naming file, line and expression. Today's 17 files (spec "Existing behavior", including
   `finance/investment_tables.py`) are the scan's baseline: all but the allowed ones must be clean. A `PageView(...)` call
   whose argument is a `PDFLayout` or a `.layout` read is caught by rule (ii); `PageView(` and `: PageView` themselves are
   allowed anywhere (N4).
1a. `PageView` is built only from a shared page: (i) static — every `PageView(...)` call (or the plan's renamed class) in
   `src/home_manager` passes an expression the scan can trace to a `SharedPage` (a parameter annotated `SharedPage`, a
   `convert_*`/`FORMAT_PARSERS` result, or a shared page attribute), and the class's constructor annotation is `SharedPage`;
   (ii) runtime — constructing it from a `PDFLayout` raises `TypeError` (or fails type validation); (iii) unit — for every
   page of every CH-1 case, the view built from the converter's shared page gives rows, per-word baselines and `size` equal
   to CH-1's view built at b98b017 from the `PDFLayout` (captured by CH-1: `PageView(layout)` rows, baselines, `size`).
2. Pass-through code (`ReceiptService.get` serialising `result`, `documents/donations.py`) has no `.layout` access.
3. Browser: a regex scan of `src/home_manager/app/static/**/*.{js,html}` for `\.layout\b` (so `.layout_context` and `-layout-`
   don't match) finds hits only in `trace.js`. (Note: `grep -w '\.layout'` finds nothing today, because `-w` needs a non-word
   character before the dot; the test uses the regex.)
4. The engines (`table_engine`, `charge_tables`, `pay_tables`, `item_tables`, `holding_tables`), `layout_context`,
   `library/text_index.py`, `documents/extraction.py` and the seven finance modules (OD-4) import the shared page type and not
   `PDFLayout`.
5. All existing engine, extraction and viewer tests pass unchanged (SC-14.3).
6. Cleanup reachability (FR-24, OD-9): an AST call-graph scan from `ReceiptService.recover` and from the `except` handlers of
   `ReceiptBatches.enqueue`/`run` finds no call to the raw-reply/record removal function or to `stages.sweep`; the sweep's
   only caller is the library-open path in `app/manager.py` (`open_library`, after the services' `recover()` calls); the
   only other caller of the removal function is `ReceiptService.run`'s failure/cancel handling.

## CK-TYPE — FR-01, FR-02 checkpoints: shared page type and converter, unit level
1. A shared page without boxes (from P-V7a) and one with boxes (from P-SP) both validate; the one with boxes names a coordinate
   system and its mapping to the preview; a page with boxes and no coordinate system fails validation.
2. The type has an explicit version field; its schema (field names and enum values, recursively) contains none of
   `characters`, `coverage`, `overlapping_text`, `unicode_mapping`, `degenerate_glyph`, and it references no `PDFTable`,
   `PDFCell` or `PDFLayout` type.
3. Table grid: every table is one neutral form (cells with id, text, row, column, `row_span`, `column_span`, covered line ids
   and piece ids, header rows) tagged with exactly one origin of three: `pdf_text` (reader grid), `vision_model` (cells a
   model claimed) or `text_separators` (rows rebuilt from pipe-separated saved text). A TP-1 page has a `pdf_text` table; a
   page whose loaded `vision_tables` has `origin: "reported"` gives `vision_model` tables equal to them; a TP-NL page (and a
   saved image reading without tables whose lines carry a pipe table) whose loaded `vision_tables` has
   `origin: "text_separators"` gives `text_separators` tables equal to them. Routing: `text_separators` and `vision_model`
   tables reach `evidence_tables`/`context_tables` exactly as today's `vision_tables` (equal to CH-1/CH-4), and only
   `pdf_text` tables appear in `viewer_context`'s `tables` (a page with a `text_separators` table has none there). The
   schema's origin enum is exactly these three values.
4. Pieces: PDF word ids are piece ids verbatim; every PDF piece has a box, baseline and text size; `v7-lines` pieces and TP-NL
   pages have none (TP-NL pages have no pieces at all).
5. Eligibility verdict, for every page of every CH-1 case plus TP-U, TP-V and TP-NL: `eligible` exactly when CH's
   `native_page` is true; TP-U pages → `untrusted_positions` (one per issue code); TP-V → `model_tables_preferred`; TP-NL
   pages (no layout) → `no_positions`; `vision_model` pages, saved image readings and every parser without boxes →
   `no_positions`.
6. Byte-identity: `project_page`, `evidence_lines`, `evidence_tables`, `context_tables`, `viewer_context` and `saved_lines`
   built from the shared page equal CH-1's for every page, including `{table.id}-row-{n}` ids, `word_ids`, `source_line_ids`,
   `row_span`/`column_span` and `header_rows`.
7. `convert_layout` on a layout from every PDF generator (one case each) and on a TP-NL page without a layout → valid page;
   twice → equal; carries its own version string, distinct from the saved-image converter's; P-PURE holds for it and for the
   saved-image converter. A `vision_model` page of a `PDFResult` is not accepted by the PDF converter (FR-02: rejected or
   routed to FR-22; the plan says which, the test asserts it never yields PDF-converter output).

---

## Failure, retry and duplicate variants (summary)
| Variant | Where | Expected |
|---|---|---|
| Main invalid, rescue valid | SC-03, SC-07-V1 | only rescue kept, marked `rescue` |
| Main tables invalid (no rescue today) | SC-03-V1 | main kept |
| All attempts fail | SC-04 | `failed`, no reply, no record (OD-6, OD-7) |
| Partial multi-page failure | SC-04-V1, SC-07-V2 | no reply of any page (OD-3, OD-7) |
| Cancel | SC-04-V2 | `cancelled`, no reply, no record (OD-6, OD-7) |
| Publish check fails | SC-04-V3 | `failed`, no reply, no record |
| Timeout | SC-04-V4 | `failed`, no reply (OD-7) |
| Reply write fails / too large / exactly 1 MiB | SC-05 | reading unchanged; `missing` / `missing` / kept |
| Record write fails | SC-15 | reading unchanged; record "none"; one text-free log line |
| Duplicate submission (reuse) | SC-12.1 | same run, one record |
| Read again | SC-12.2 | new run, own record and reply |
| Corrupt saved reading | SC-10, SC-10-V1 | 400 naming stage `converter`; log names which converter and its version; others fine |
| Text page not engine-eligible | SC-01-V1 | `table_engine` `not_run` with the verdict's reason, no version |
| Concurrent readings | SC-20, SC-20-V1 | each folder only its own files |
| Crash after `result.json` | SC-21.1 – .3 | published; reply kept; record if written |
| Crash before `result.json` | SC-21.4 – .7 | `interrupted`; `recover()` alone removes nothing; the library-open sweep removes reply and record (OD-7, OD-9) |
| Removal fails | SC-21.8 (c), SC-21-V1, SC-21-V3 | logged without text; swept at next library open (OD-7) |
| `recover()` mid-session, no reading running | SC-21-V4 | run `interrupted`; nothing removed until next library open (OD-9) |
| `recover()` mid-session while a reading runs | SC-22, SC-22-V1 | reading set `interrupted`, then publishes `succeeded`; reply and record intact |
| Reading stops without publishing after that | SC-22-V2 | stays `interrupted`; reply removed only by the next library-open sweep |
| Reading fails in its own handler after that | SC-22-V3 | `failed`; handler removes its replies |
| Sweep while a run is active | SC-22-V4 | active run untouched |
| Restored / shared library | SC-13.3, SC-17 | record "none"; behaves as pre-feature |

## Traceability
Commands run from the repo root with the project's virtualenv (`python -m pytest …`).

| Req | Scenario / checkpoints | Test file (planned) | Command |
|---|---|---|---|
| FR-01 | CK-TYPE.1 – .6 (origin enum incl. `text_separators`, .3), SC-03-P, SC-09.6a | `tests/test_shared_page.py` | `python -m pytest tests/test_shared_page.py` |
| FR-02 | CK-TYPE.3, .5 – .7, SC-01.3, SC-01-V1, SC-09.6a (no layout), SC-18 | `tests/test_shared_page.py`, `tests/test_reading_stages.py`, `tests/test_reading_stages_saved.py` | `python -m pytest tests/test_shared_page.py tests/test_reading_stages.py tests/test_reading_stages_saved.py` |
| FR-03 | SC-03-P (all rows), SC-02 | `tests/test_shared_page.py` | `python -m pytest tests/test_shared_page.py` |
| FR-04 | CK-STATIC.1, .1a, .2 – .5, CK-TYPE.6, SC-14.1, SC-14.3 | `tests/test_reading_stages_static.py`, whole suite | `python -m pytest tests/test_reading_stages_static.py && python -m pytest tests` |
| FR-05 | SC-09.1 – .4, .6a, .7 | `tests/test_reading_stages_saved.py` | `python -m pytest tests/test_reading_stages_saved.py` |
| FR-06 | SC-10 (PDF converter), SC-10-V1 (FR-22 converter) | `tests/test_reading_stages_saved.py` | `python -m pytest tests/test_reading_stages_saved.py` |
| FR-07 | SC-11 | `tests/test_reading_stages_shadow.py`, `tests/test_reading_stages_static.py` | `python -m pytest tests/test_reading_stages_shadow.py tests/test_reading_stages_static.py` |
| FR-08 | SC-02.1, SC-02.4, SC-06.3 | `tests/test_reading_stages.py` | `python -m pytest tests/test_reading_stages.py` |
| FR-09 | SC-06 | `tests/test_reading_stages.py` | `python -m pytest tests/test_reading_stages.py` |
| FR-10 | SC-02 – SC-04, SC-06 – SC-08, SC-04-V1 – V4, SC-07-V2, SC-22 | `tests/test_reading_stages.py`, `tests/test_reading_stages_recovery.py` | `python -m pytest tests/test_reading_stages.py tests/test_reading_stages_recovery.py` |
| FR-11 | SC-05 | `tests/test_reading_stages.py` | `python -m pytest tests/test_reading_stages.py` |
| FR-12 | SC-14, CH-1 – CH-6 (CH-2 rescue cases RS-IMG, RS-SCAN, RS-GRP), SC-01.1 – .2, SC-02.1 – .3 | `tests/reading_stages_baseline.py`, `tests/test_reading_stages_unchanged.py` | `python -I tests/reading_stages_baseline.py` (once, at b98b017); `python -m pytest tests/test_reading_stages_unchanged.py` |
| FR-13 | C-REC; SC-01, SC-01-V1, SC-02 – SC-04, SC-06 – SC-08, SC-12, SC-22.5 | `tests/test_reading_stages.py`, `tests/test_reading_stages_recovery.py` | `python -m pytest tests/test_reading_stages.py tests/test_reading_stages_recovery.py` |
| FR-14 | SC-09.4, SC-17, SC-21.3 | `tests/test_reading_stages_saved.py`, `tests/test_reading_stages_retention.py`, `tests/test_reading_stages_recovery.py` | `python -m pytest tests/test_reading_stages_saved.py tests/test_reading_stages_retention.py tests/test_reading_stages_recovery.py` |
| FR-15 | CK-API.1 – .4 | `tests/test_reading_stages_unchanged.py` | `python -m pytest tests/test_reading_stages_unchanged.py` |
| FR-16 | Review | none (doc review) | Review the diff; every `docs/<doc>.md "Heading"` citation in `src/` and `tests/` still names a heading (`docs/documents.md` "Reading documents", "Images (vision transcription)", "PDFs", "Several receipts in one file", "Several images as one document" stay); `docs/open-work.md` drops feature 1, keeps features 2 – 4, gains the `trace.js` follow-up; `git diff docs/open-work.md` keeps the user's pre-existing uncommitted hunks. |
| FR-17 | SC-15 | `tests/test_reading_stages.py` | `python -m pytest tests/test_reading_stages.py` |
| FR-18 | SC-16 (reply-only and line markers), SC-03.2, SC-05.4, SC-15.2, SC-21.8, P-ERR | `tests/test_reading_stages_leaks.py` | `python -m pytest tests/test_reading_stages_leaks.py` |
| FR-19 | SC-17, SC-13.2 – .4 | `tests/test_reading_stages_retention.py` | `python -m pytest tests/test_reading_stages_retention.py` |
| FR-20 | SC-18 | `tests/test_shared_page.py` | `python -m pytest tests/test_shared_page.py` |
| FR-21 | SC-19, SC-05.2 – .3, SC-08.2, CH-7 | `tests/test_reading_stages_storage.py` | `python -m pytest tests/test_reading_stages_storage.py` |
| FR-22 | SC-09.5 – .6, SC-10-V1, SC-18, CK-TYPE.7 | `tests/test_reading_stages_saved.py`, `tests/test_shared_page.py` | `python -m pytest tests/test_reading_stages_saved.py tests/test_shared_page.py` |
| FR-23 | SC-20, SC-20-V1, SC-22, SC-22-V4 | `tests/test_reading_stages_concurrency.py`, `tests/test_reading_stages_recovery.py` | `python -m pytest tests/test_reading_stages_concurrency.py tests/test_reading_stages_recovery.py` |
| FR-24 | SC-21 (a), (b), (c), SC-21-V1 – V4, SC-22, SC-22-V1 – V5, CK-STATIC.6 | `tests/test_reading_stages_recovery.py`, `tests/test_reading_stages_static.py` | `python -m pytest tests/test_reading_stages_recovery.py tests/test_reading_stages_static.py` |
| Invariants | SC-13, C-NOTEXT, C-OUTSIDE, SC-11.3 – .5 | `tests/test_reading_stages_retention.py` | `python -m pytest tests/test_reading_stages_retention.py` |

Scenario coverage (every SC-01 – SC-22 has a test file): SC-01 – SC-08, SC-12, SC-15 → `tests/test_reading_stages.py`;
SC-03-P, SC-18 → `tests/test_shared_page.py`; SC-09, SC-10 → `tests/test_reading_stages_saved.py`; SC-11 →
`tests/test_reading_stages_shadow.py`; SC-13, SC-17 → `tests/test_reading_stages_retention.py`; SC-14 →
`tests/test_reading_stages_unchanged.py`; SC-16 → `tests/test_reading_stages_leaks.py`; SC-19 →
`tests/test_reading_stages_storage.py`; SC-20 → `tests/test_reading_stages_concurrency.py`; SC-21, SC-22 →
`tests/test_reading_stages_recovery.py`. FR-01 – FR-24 all appear in the table above.

Untestable as written: FR-16's acceptance is a review. FR-13's record for a `partial` reading has no reachable input among
today's paths (see "Could not verify"). SC-10.6 records UI behaviour the spec leaves unknown.

## Gaps
### Round-1 gaps, status against spec round 3
| Gap | Status | Reference |
|---|---|---|
| G1 shared page vs handoff/gate needs | Closed | FR-01 (blocks, neutral grid, verdict, three origins), FR-02, FR-04; CK-TYPE.3 – .6. |
| G2 FR-04 allowlist | Closed | FR-04 allowlist and exemptions; non-goal on `trace.js`; FR-16 follow-up; CK-STATIC.1 – .3. |
| G3 crash recovery | Closed | FR-24 (round 3), OD-7, OD-9; SC-21, SC-22. |
| G4 cap one level deep | Closed | FR-21; SC-08.2, SC-19. |
| G5 loadable set / saved image converter | Closed | FR-22, OD-8, FR-02 no-layout branch; SC-09. |
| G6 family copies carry blobs | Closed | Existing behavior, Invariants; SC-13.4. |
| G7 rescue shapes per format | Closed | FR-03; SC-03-P rows P-V7b, P-SPr, P-V6r, P-LTr. |
| G8 record for a failed run | Closed (OD-6 decided) | FR-13; C-REC, SC-04.2. |
| G9 per-reply limit | Closed | FR-11; SC-05.2 – .3. |
| G10 API status for an unconvertible reading | Closed for the API | FR-06, SC-10. The page's display of the 400 stays a spec Unknown (SC-10.6 observes it). |
| G11 `reasoning` status | Closed | FR-13; C-REC. |
| G12 R2 behaviour | Closed | FR-17, SC-15. |
| G13 photo stub replies | Closed | FR-12, SC-14; CH-2. |
| G14 concurrency | Closed | FR-23, SC-20, SC-22. |

### Round-2 gaps, status against spec round 3
| Gap | Status | Where it landed |
|---|---|---|
| N1 `recover()` runs mid-session | Closed (OD-9 decided: "Library open only") | FR-10, FR-13, FR-23, FR-24, Errors section; SC-21.5 (`recover()` alone removes nothing), SC-21-V4 (unblocked), SC-22 and variants, CK-STATIC.6. |
| N2 marker placement | Closed | FR-18 reply-only vs line markers; Conventions "Markers", SC-16.2 – .3. |
| N3 record for a non-eligible text page; version on `not_run` | Closed | FR-13, OD-1; C-REC, SC-01-V1. |
| N4 `PageView(` check | Closed | FR-04 (name `PDFLayout`, `page.layout`/`view.layout` reads, `opened.layout` exemption; `PageView` built only from a shared page); CK-STATIC.1, .1a. |
| N5 saved text pages without a layout | Closed | FR-02 no-layout branch, FR-01 `text_separators`; TP-NL, SC-09.6a, CK-TYPE.3/.5/.7, SC-18. |
| N6 stage named for a saved reading | Closed | FR-06, FR-22 (`converter`, separate versions, log names which converter); SC-10, SC-10-V1. |
| N7 rescue-shape characterization cases | Closed | FR-12 (exactly three: `receipt.png`, `scan.pdf`, `page1.png` + `page2.png` with page 2 rescued); CH-2 RS-IMG/RS-SCAN/RS-GRP. |

### New gaps (round 3)
None needs a human decision, and none blocks a checkpoint. They are wording or reachability notes for the spec author.
- **N8 (contradicts spec wording, not behaviour) The saved origin of pipe-rebuilt PDF tables.** The spec's Existing
  behaviour says an `embedded_text` page's `vision_tables` are rows rebuilt from pipe-separated text with
  `origin: "text_separators"`, and FR-02 says no-layout tables are "tagged by their saved origin (`text_separators` or
  `vision_model`)". In the code, `VisionTables.origin` is `Literal["reported", "text_separators"]`
  (`receipt_schema.py:62`). `complete_pdf` rebuilds pipe tables with `embedded_tables` and then saves only `.tables` into
  a fresh `VisionTables(tables=…)` (`pdf_reader.py:109,114`), so a page saved today stores `origin: "reported"`. Only
  `read_result` → `restore_text_tables` (`vision_tables.py:103-121`), on load and only when the saved tables are empty,
  sets `text_separators`. No Python code reads `origin` today (repo-wide grep), so routing never depends on it. Only the browser's `trace.js:393`
  labels a table with it ("From text separators" when `origin == "text_separators"` or the page is `embedded_text`), through
  the `GET` response that FR-15 keeps byte-identical. This contract
  maps the **loaded** origin (`reported` → `vision_model`, `text_separators` → `text_separators`) and asserts byte-equal
  routing (CK-TYPE.3, SC-09.6a). So a pipe-rebuilt table on a v3/v4 page, or one saved by an old reader into
  `vision_tables`, is tagged `vision_model`. That has no output effect. The spec should say "loaded origin" and name the
  `reported` → `vision_model` mapping. If the author instead wants every pipe-rebuilt table tagged `text_separators`
  whatever was saved, that is a behaviour choice the converter can't make from saved data alone, and it would need a
  **(human)** decision.
- **N9 (reachability, no decision) Two FR-24 sweep clauses can't be reached through the real library-open path.** (a) "Never
  touches a `queued` or `running` run": at library open `recover()` runs first and moves every `queued`/`running` row to
  published or `interrupted` (`receipt_service.py:254-263`), so none remains when the sweep runs. (b) "Skipping any run
  active in this process": `Manager.open_library` runs "under self.mutex with no work running" (`app/manager.py:1131`), and
  reopening the same root runs neither `recover()` nor the sweep (`:1134-1135`). So both clauses are asserted at unit level
  by calling the sweep directly (SC-21-V2 unit part, SC-22-V4). The plan must expose the sweep and the process's active-run
  set so that they can be tested. "Library open" in tests means a new `Manager`, or `open_library` on a different root.
- **N10 (reachability, no decision) SC-21 (c) needs a reply on disk at the moment of failure.** OD-3 and D4 keep no
  failed-attempt reply, and SC-04's input (R-BAD, R-BAD) fails on its only page. Whether a reply file exists when the
  handler's removal runs depends on whether the plan writes replies before publish or only at publish. If it writes them
  only at publish, a failing single-page photo has nothing to remove, and (c) uses SC-04-V1 (pages 1 – 2 of the scanned
  PDF were read successfully before page 3 failed). SC-21.8 says this. The plan states its write order.

### Could not verify
- Whether the app lets a manual **Read** run while a batch is running (relevant to how often SC-22's race happens in
  use). SC-22 builds the overlap directly with threads, so the test doesn't depend on it.
- The exact `PageView` argument tracing in CK-STATIC.1a(i) depends on how the plan names the shared-page parameters. A
  call the AST can't trace must be listed in the test with a reason, not silently accepted.
- Whether a real library holds `receipt-vision-v4`, `receipt-images-v1` or `receipt-ocr-v1` readings. The live library is off
  limits, so SC-09 covers them synthetically. The old shapes of `receipt-vision-v4` and `receipt-images-v1` must be rebuilt
  from git history (the plan's job). CH-4's premise will reject any that doesn't load today.
- A `partial` new reading: `publish` marks an image `partial` only with no text or an OCR-only issue code, and `VisionText`
  rejects blank lines. So no current vision or PDF path seems to produce `partial`. FR-13's `partial` case may be unreachable,
  and no checkpoint asserts it.
- How the document page (`document_v2.js`) shows a 400 from `GET /api/receipt-runs/{id}` (spec Unknown). SC-10.6 only
  observes it.
- Whether TP-U's three issue codes can each be produced alone with the `make_pdf` options. The plan names the fixtures and
  CH-1 checks the premise.
