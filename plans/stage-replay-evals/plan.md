# Stage replay evals — implementation plan
Spec: specs/stage-replay-evals/spec.md (+ specs/stage-replay-evals/test-contract.md)
Spec sha256: 54bef5b9b4e0599f063b738eb8938a65041134068c6047d64ecf2671917a5dbd
Review-Risk: HIGH
Review-Risk-Rationale: it adds a destructive, retry-safe change to donor withdrawal (deletes files across every run), a privacy
boundary (what reaches `summary.json`, the terminal and the repo from donated documents) and a one-line hook in the app's model
transport; any of these wrong leaks or keeps a donor's data.

<!-- Approval lives in approvals/stage-replay-evals.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/stage-replay-evals/progress.yaml, never in this file. -->

## Decisions for the human at plan approval
- **Size.** The spec has 36 FRs and this plan has 12 slices, well over the plan-feature guide (~10 FRs / ~5 slices). The
  spec is approved as one feature, so the plan keeps it as one, but the slices fall into four groups the human can approve
  and build as separate milestones: **A** storage and capture (SL-01 – SL-05), **B** measures (SL-06, SL-07), **C** replay
  (SL-08, SL-09), **D** privacy, withdrawal and docs (SL-10 – SL-12). Each group leaves the suite green. If the human would
  rather split the spec, this plan's group boundaries are the proposed split.
- **One app hook (H1).** `src/home_manager/models/model_client.py` `_exchange`/`_record_attempt` passes the exact request
  bytes (`body`) to in-process recorders as `attempt["request_body"]`. No other `src/` change. P2 gives the reasoning.
- **Names the spec left open** (P1): `python -m evals.replay`; `--capture-stages`; `--vision-only`; `--private`;
  `--known-good`; variant encoding `v-` + percent-encoding; `stages.json` schema `home-manager-stage-index/1`.
- **The synthetic corpus stays at `.runtime\synthetic-corpus` (FR-36 as re-approved).** The spec now allows a corpus
  inside the checkout only when it carries the synthetic marker and resolves to the git-ignored `.runtime/` folder or
  below (a fixed path check, not `git`; `.gitignore:11` lists `.runtime/`). So the README's documented workflow
  (`evals/README.md:13-15`) keeps working unchanged; SL-12 only adds one sentence saying why that location is allowed. A
  donated (unmarked) corpus anywhere in the checkout, and a marked one anywhere in the checkout outside `.runtime/`, are
  refused before writing (P10).

- **Printed truth kept (route-back E1 from SL-02, decided 2026-12-06: "Keep printed truth").** Truth stays the printed
  lines; the one text-PDF page whose text layer differs (`f2ecd79187d36774`) is a reported `pdf_extraction` reader error,
  pinned in a fixture so drift shows; known-good runs read such pages from truth (P6, P9a, R-4). No spec or contract change.

- **Code review round 1 amendments (E3, decided 2026-12-13: "Amend spec now", "Amend FR-09").** (a) FR-25 gains
  complementary suppression for the new summary groups: a group with any suppressed cell is written suppressed whole
  (P8 summary bullet). (b) FR-09 names the reasoning replay's read-only copy of the original (P9.4, as built) as a second
  exception; a gone original is `missing: original_absent`. Built by SL-15, after the review-fix slices SL-13 and SL-14
  (recorded in progress.yaml, no requirement change).

## Verified repository integration points
Read at `df6a714`; HEAD is now `d20e91e` (a `docs/open-work.md`-only commit; `git diff df6a714 d20e91e -- evals src tests` is empty):
- `evals/run.py` `run()` (643 – 747): variants are built by `format_variants`/`schema_variants` (132, 111); `run_id` and
  folder at 691 – 693; one `results.jsonl` line per variant × repeat × case at 726 – 733; the per-case echo at 739 prints
  the case id; `main()` 772 prints the report path. `run_case` (199 – 220) wraps `pipeline` in `recording(attempts.append)`.
  `pipeline` (542 – 621) runs the case in `tempfile.TemporaryDirectory` with a `Manager`; the reading is
  `manager.receipts.get(readings[0]["id"])` (575), so the reading's run id is known while the library exists (the spec's
  first assumption holds: capture copies from the library inside `pipeline` before the `with` exits). Dry run 676 – 689
  (`said[0]` / `said[2]` order is asserted by `tests/test_evals.py:454-463`, and `tests/test_evals.py:1338`/`:1345` assert the
  exact lines with `formats`; capture lines go after all existing lines and only when capture is explicitly requested —
  route-back E2).
- `src/home_manager/models/model_client.py` `_exchange` 319 – 397: `body = json.dumps(payload).encode()` (322) is the exact
  bytes sent; `_record_attempt(work, payload, …, metrics)` (394) is called after the reply; `_record_attempt` (220 – 237)
  builds the attempt dict without the body. Recorders are eval-only (`_recorders`, line 39). Existing recorder tests
  (`tests/test_sampling.py:62-94`) assert named keys only, so a new key is additive.
- Extraction is skipped when no reasoning model is set (`app/manager.py` `extract_batch` 1373 – 1378), so a vision-only
  pipeline is the same pipeline with `ReasoningConfig(model="")`; `pipeline` then returns `not_extracted`.
- `documents/receipt_service.py`: `ReceiptService.child` (266, a static method running the bounded reader child, no model)
  and `publish` (136) validate and publish a run folder's `result.json`; `run` (182 – 241) shows the order child →
  transcribe → `write_record` → `publish`. `reading_stages.raw_replies(store, run_id)` and `record(store, run_id)` read
  the kept replies and stage record (FR-15 of reading-stages).
- `models/vision.py` `transcribe` (317) sends the preview/region PNG unscaled; `transcribe_preview` (381) numbers lines
  across regions; `receipt_worker.py` 60 – 76 rotates the preview by `clockwise_rotation` and crops regions by `bbox`.
  So for a photo the preprocessing is: rotation = `clockwise_rotation`, scale 1.0, image size sent = preview or region
  size; the reader-frame → preview transform is `ImageFrame.of(size, 0, 1.0, offset=bbox[:2])`
  (`format_parsers.py:186-200`).
- `documents/format_parsers.py`: `parse_reply` (172), `FormatParser.__call__`/`.page` (210 – 230), `FORMAT_PARSERS` (264).
  The app's saved photo reading converts through the saved-image converter to a `no_positions` page
  (`page_converters.py:123-148`); a positioned `spans` page exists only from `FORMAT_PARSERS["spans"](reply, frame=…)`.
- `documents/layout_context.py` `evidence_lines`/`context_tables`/`project_page` accept any object with `pages` whose pages are
  `SharedPage`s (`pages_of` → `shared_of` returns a `SharedPage` as is), so the handoff is computable from shared-page
  artifacts with the app's own functions (and a test's monkeypatch of `project_page` reaches it).
- `documents/shadow_engine.py` `shadow_engine_rows(page)`; `table_engine.ENGINES_VERSION = "table-engines-1"`;
  `shared_page.Verdict` = `eligible | no_positions | untrusted_positions | model_tables_preferred`.
- `documents/reading_stages.py` `RAW_REPLY_LIMIT = 1024**2`; `extraction.EXTRACTION_VERSION`; `pdf_reader.PDF_VERSION`;
  `page_converters.PDF_CONVERTER_VERSION`, `SAVED_IMAGE_CONVERTER_VERSION`; `vision.READING_FORMATS`, `VISION_VERSION`.
- `evals/report.py`: `STATUSES` (26), `LABEL`/`PATHLIKE` (50 – 51), `previous_run` (221), `summary` (355), `LABEL_KEYS`,
  `ENUM_VALUES`, `allowed_keys` (429 – 449), `check_summary` (452), `rebuild` (507).
- `evals/intake.py` `add` (44), `tuned` (119), `withdraw` (127 – 147: deletes the donor folder first, then lines, then
  rebuild, then records withdrawn), `main` (150).
- `evals/corpus.py` `Corpus.create` (98) keeps an existing `corpus.json`; `write_json` is atomic (tmp + replace).
- `evals/synthetic.py` `create` (574), `write_case` (548), `pages` (476), `draw` (485 – 500, fixed 48 px margin, 52 px line
  pitch, 34 pt font, `faded` rotates by 1.2°), `documents()` (lines per document).
- `evals/layout_grading.py` `grade_reading(expected, output)` (287); `evals/tasks/transcription.py` `grade` (76).
- `tests/model_server.py` keeps `json.loads(body)` only (86) — the byte-exact double is a wrapper (contract "Doubles").
- `tests/conftest.py` `local_model` (125). `tests/test_evals.py` `donation_bundle` (255), `config_for` (384).

## Architecture, contracts, data flow and decisions

### P1 Names and CLI (the open names)
- **Capture:** `evals.run.run(..., capture_stages=False, vision_only=False, known_good=False, repo_root=None)`;
  CLI `python -m evals.run … [--capture-stages] [--vision-only] [--known-good]`. On a marked synthetic corpus capture is
  always on (`capture_stages` does not change what is captured); on an unmarked corpus only with the flag. The capture
  dry-run lines (FR-28, FR-33) are printed only when `capture_stages` or `vision_only` is true, on any corpus; an
  unflagged synthetic dry run prints exactly CH-3's lines (route-back E2).
- **Vision-only:** `--vision-only` / `vision_only=True` (capture option; on an unmarked corpus it needs
  `--capture-stages`, else `ValueError` before anything is written). `load_config(path, vision_only=False)` accepts a
  candidate with an empty `reasoning` only when `vision_only` is true; `run()` refuses partial candidates unless
  `vision_only`.
- **Known-good:** `--known-good` / `known_good=True`, marked synthetic corpus only (FR-20).
- **Replay:** module `evals/replay.py`, API
  `replay(corpus, run_folder, stage, config=None, *, split="all", case_ids=None, private=False, dry_run=False,
  network_guard=True, probe=True, echo=print, repo_root=None) -> Path | None`; CLI
  `python -m evals.replay --corpus C --run <run folder path or run id> --stage {parser,pdf,shared_page,engine,handoff,reasoning}
  [--config models.toml] [--split test|dev|all] [--case ID …] [--private] [--dry-run]`.
- **Private-run acknowledgement:** `--private` / `private=True`, required for any replay on an unmarked corpus (FR-31).
- **Run/replay variant names:** capture variants as `evals.run` names them; a replay keeps each baseline variant's name
  for code stages; a replay that runs reasoning names each pair `<baseline variant>+<reasoning candidate name>` (`+` is in
  `LABEL`). Known-good variants are `<candidate>@known-good`.

### P2 The request-body hook (H1, the only `src/` change)
`_exchange` passes `body` to `_record_attempt(work, payload, text, metrics, body)`; the attempt gains
`"request_body": body` (the `bytes` object written to the socket). Nothing persists it in the app; only recorders see it.
Why not avoid it: recomputing `json.dumps(payload)` in the eval would need the payload, which `_record_attempt` does not
expose either, and wrapping `http.client` from the eval is fragile. The hook is guarded by
`tests/test_reading_stages_unchanged.py` (must pass unchanged, Non-goals) and a new test in
`tests/test_stage_replay_capture.py` that the attempt's `request_body` equals the bytes the recording wrapper received.
`run_case` drops `request_body` from everything except the capture (outputs.jsonl and `details` never get it).

### P3 Storage layout (FR-01, FR-02, G-7)
```
results/<run_id>/
  run.json  results.jsonl  report.md  summary.json  [outputs.jsonl]
  stages/<enc(variant)>/<case_id>/<run_index>/
    stages.json                                       index (P4), always last
    reader/page-<p>[-region-<r>]-<main|rescue>.txt    photo: the raw reply, exact bytes (rescue too when it happened)
    reader/page-<p>.json                              text-PDF page: the PDF extraction output (the `PDFResult` page)
    parser/page-<p>[-region-<r>].json                 photo: `ParsedReply` (lines, tables, table_issue, rows, spans, notes);
                                                      text-PDF page: the converter's `SharedPage`
    parser/reading.json                               the run folder's `result.json` bytes as the app wrote them (P5); seeds replays
    shared_page/page-<p>[-region-<r>].json            {"app": SharedPage the later stages read, "positioned": SharedPage | null}
    engine/page-<p>[-region-<r>].json                 {"engine": "table-engines-1", "rows": {"table_engine": […], "item_tables": […]}}
    handoff/handoff.json                              {"version", "lines": [{id, text, page}], "tables": [...], "characters", "prompt_tokens"}
    reasoning/attempt-<n>.request.json                exact request bytes of attempt n (1-based, in order)
    reasoning/attempt-<n>.reply.txt                   that attempt's reply text (UTF-8; absent when the attempt failed)
    final/final.json                                  {"status", "records", "review_status", "review_reasons"}
```
- A page with regions has `reader`, `parser`, `shared_page`, `engine` per region and no page-level file for those stages
  (SC-01-V3: exactly one per region). A region unit's `app` page is
  `page_converters.saved_image_page(p, <the reading's lines from the region's first_line to last_line>, <the reading's vision
  tables whose cells cite only those lines>, "vision_model", parser_version)` — the saved-image converter on the region's
  slice of the saved reading; a page without regions has `app = pages_of(reading)[p-1]`. So `app` is always what the app's
  converter makes of the **saved reading** (including the tables `restore_text_tables` rebuilds on load), never the
  `FormatParser` page. Handoff, reasoning and final are per document and are always computed from the whole saved reading.
  `positioned` is the `spans` page built with the frame of P5 (null for other formats and PDFs).
- **Measures file:** `results/<run_id>/stage-measures.jsonl`, one line per variant × repeat × case
  `{"run_id", "candidate", "run_index", "case_id", "measures": {…}}` (counts and enums only, P7). It is written only by
  capture/replay runs, filtered by `withdraw` like `outputs.jsonl`, and read by `rebuild`. `results.jsonl` lines are
  unchanged by capture (FR-05, SC-02.4).
- **Variant encoding `enc`:** `"v-" + ''.join(c if c in "abcdefghijklmnopqrstuvwxyz0123456789_-" else "%%%02X" % b for each UTF-8 byte)`;
  `dec` reverses it (`v-` prefix stripped, `%XX` decoded). Upper-case letters and `.` are encoded, so names differing only
  in case never collide on Windows and no folder is `.`/`..`/a reserved device name (`v-` prefix). A variant whose encoded
  name exceeds 120 characters is refused (`ValueError` before the run folder is made) when capture is on. Unit-tested:
  round trip for every candidate shape in `tests/test_evals.py`, case collision, `..`, `con`.
- **JSON determinism:** every artifact is `json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`
  encoded UTF-8; code stages are pure functions of their inputs, so replays are byte-equal (SC-20.1).

### P4 `stages.json` schema (`evals/stages/index.py`, pydantic, `extra="forbid"`)
```
{"schema": "home-manager-stage-index/1",
 "variant": "<unencoded variant name>", "case_id": "<16 hex>", "run_index": 0,
 "split": "test|dev", "used_for_tuning": false,                      # case.json at capture (FR-02, FR-27)
 "source_kind": <CaseInfo enum>, "document_type": <CaseInfo enum>,
 "identity": {"vision": {...}, "reasoning": {...} | null},            # copied from run.json candidates[i].identity
 "sampling": {"temperature", "seed", "schema_enforced"},             # run.json sampling with the variant's override
 "mode": "capture|vision_only|known_good|replay",
 "versions": {"reader": "<VISION/prompt version or PDF_VERSION>", "parser": "<parser or converter version>",
              "shared_page": "1", "engine": "table-engines-1", "handoff": "handoff-1", "extraction": "<EXTRACTION_VERSION>"},
 "units": [{"page": 1, "region": null|1.., "path": "photo|pdf", "attempt": "main|rescue"|null,
            "preprocessing": {"clockwise_rotation": 0, "scale": 1.0, "image_size": [w, h]} | null,
            "transform": [a, b, c, d, e, f] | null}],
 "stages": {"<stage>": {"status": "ran|not_run|missing", "reason": <enum>|null,
                        "units": [{"unit": <index into units>|null, "status", "reason", "file": "<relative path>"|null,
                                   "bytes": n|null, "from": "<run id>"|null}]}}}
```
- Stage keys in chain order: `reader, parser, shared_page, engine, handoff, reasoning, final`. The stage's own status is
  `missing` if any unit is missing, else `ran` if any unit ran, else `not_run`; its reason is the first unit reason.
- Reasons (enums, `evals/stages/index.py`): `not_run`: `no_positions`, `untrusted_positions`, `model_tables_preferred`,
  `engine_unsupported`, `vision_only`, `no_reasoning_candidates`, `not_applicable` (a replay unit for which the replayed
  stage does not exist, e.g. a text-PDF page in a parser replay); `missing`: `write_failed`, `too_large`, `not_produced`,
  `not_in_chain`, `original_absent`, `index_write_failed`, `incompatible`. An incompatible unit is `missing: incompatible`
  in the replay's index **and** the case is `not_scored` with `not_comparable: incompatible` in the replay's measures.
  `from` (replay indexes only) names the run along the chain that holds a stage the replay did not recompute.
- No document text: the index holds names, enums, numbers and relative file names only. The FR-02 test seeds markers in every
  artifact and scans `stages.json` bytes (C-NOTEXT).

### P5 Capture (`evals/stages/capture.py`, called from `evals/run.py`)
- `run()` decides `capture = corpus.synthetic or capture_stages` and, when on, checks P10's placement rule (corpus and
  the resolved run folder) **before** `folder.mkdir`, and writes `run.json["capture"] = {"stages": true, "mode": "capture|vision_only|known_good"}`.
- `run_case` gains `capture=None` (a `CaseCapture` for this variant/case/repeat). `pipeline` calls
  `capture.from_library(manager, document, reading_row, attempts, status, record, details)` in its `try` **before**
  `manager.close()` and before the temporary directory is removed; every return path of `pipeline` goes through one
  `finally`-guarded call, so a failure at any stage still writes the index with `missing: not_produced` for what did not run
  (SC-01-V2, SC-04-V1). On `error` (the exception path in `run()` 722) the capture writes the index from what it holds.
- **`parser/reading.json`** is the exact bytes of `folder_of(store, run_id) / "result.json"` — the evidence file the app's
  `publish` validated — **not** `manager.receipts.get(...)["result"]`: `get()` returns `read_result(...).model_dump()`
  (tables already restored) plus `lines` and, for PDFs, `layout_context` keys (`receipt_service.py:95-103`) that the
  strict `PDFResult` (`extra="forbid"`) rejects, and `publish` stores an extra `lines` key for PDFs
  (`receipt_service.py:162-163`). Everything that needs the loaded reading calls `read_result(json.loads(bytes))`, as the
  app does on load. Seeding (P9.4) writes these bytes back as `result.json`, which `publish` accepts as it did at capture.
- What each stage's artifact is computed from (all in-process, no model):
  - reader: photo → the kept reply files read **directly** from the reading's run folder
    (`reading_stages.folder_of(store, run_id)`, names matching `reading_stages.REPLY_FILE`, which carry page, region and
    attempt). `reading_stages.raw_replies`/`record` are **not** used: `write_record` re-parses kept replies with the
    `v7-lines` parser (`reading_stages.py:117`) and skips the record for every other format, so `raw_replies` returns `[]`
    for `@spans`/`@v6-text`/`@layout-text` variants. A unit (page/region from the saved reading's regions) with no file
    takes its reason from the app's stage record when one exists (`record(store, run_id)` → that unit's
    `image_reader.raw_reply.status/reason`); otherwise it is `missing: too_large` when a recorded `transcription` attempt's
    text exceeds `RAW_REPLY_LIMIT` bytes (UTF-8), else `missing: not_produced`. The format comes from the variant (`candidate_format`). Text-PDF page → the `PDFResult` page of
    the reading (`read_result(reading["result"])`). Image pages inside a PDF are photo units. SL-04 tests reader bytes for
    `@spans`, `@v6-text` and `@layout-text` variants, not only `v7-lines`.
  - parser: photo → `parse_reply(format, attempt, reply)` as a dict; text-PDF → `page_converters.convert_layout(page)`.
  - shared_page: `app` per P3 (the app's converter on the saved reading); `positioned`
    for `spans` = `FORMAT_PARSERS["spans"](reply, attempt=…, line_prefix=…, start=…, page=p, frame=ImageFrame.of(size, 0,
    1.0, offset))` where `size` is the answered image's size — `preview.png` for an image reading, `page-N.png` for a
    scanned PDF page (no `prepared.json` there), or the region's bbox size — and `offset` the region bbox origin;
    `units[i].preprocessing`/`transform` record these, and replays take the frame from the index, never from files.
  - engine: the engines run once over **all** of the document's `eligible` `app` pages together, with the case currency,
    as the app reads a document (`table_engine.read_pages(pages, currency)`, `item_tables.read_pages(pages)`), and the rows
    are split into per-page artifacts by the page of their first cited line id (`page-N-…`); `positioned` page present
    (photo `spans`) → `shadow_engine_rows(positioned)`;
    otherwise `not_run` with the page's verdict (`no_positions`, `untrusted_positions`, `model_tables_preferred`); an engine
    that raises → `not_run: engine_unsupported`. Rows serialised with `model_dump()` (pydantic) or `dataclasses.asdict`.
  - handoff: `evidence_lines(reading)`, `context_tables(reading)` (FR-01 acceptance compares with these), `characters` =
    `len("\n".join(line.text for line in lines))`, `prompt_tokens` = first extraction attempt's
    `metrics["prompt_tokens"]` or null.
  - reasoning: the run's attempts with `task == "extraction"` in order: `request_body` bytes and `text`.
  - final: `status`, the normalized record(s) `pipeline` returned, and the extraction's `publication` review status and
    reasons (`extraction.get("publication")`, as `review_count` reads it).
- **Vision-only (FR-30):** `pipeline(..., vision_only=True)` configures `ReasoningConfig(base_url, model="")`; the app then
  publishes the reading and skips extraction (`extract_batch`). `reasoning` and `final` are `not_run: vision_only`; the
  result line's status is `not_extracted` with `details["vision_only"] = true`. The empty reasoning model is filtered out
  of every place `run()` lists models: `check_server(base_url, models)`, the `check_connection` loop, `identity()` (the
  candidate's `identity.reasoning` is `{}` in `run.json`, which `report.markdown` already reads with `.get`), and
  `load_models` (vision only). `summary()` writes `"reasoning": null` for such a candidate (`check_summary` accepts null;
  `safe_label("")` would fail, `report.py:383, 456-457`). `previous_run` skips runs whose `run.json["capture"]["mode"]` is
  `vision_only` or `known_good`, and such a run's own regression diff is empty, so no run is diffed against an
  all-`not_extracted` or a known-good run.
- **Cases that never reach `run_case`** (`load_fail`, `run.py:714-715`) still get a `CaseCapture` and an index with
  every stage `missing: not_produced`, so they are never counted `index_write_failed` (that reason means only "the index
  write itself failed").
- **Capture failures (FR-05):** P10's writer returns `missing` with `write_failed`/`too_large`; no partial file (tmp
  file + `os.replace`, tmp removed on failure). `stages.json` is written last; if that write fails the whole
  `stages/<enc(v)>/<case>/<i>/` folder is removed (`shutil.rmtree`, errors ignored) and the case is counted
  `missing: index_write_failed` at report time (P8: a results line with no index). Nothing in capture can raise into
  `run()`: `CaseCapture` catches `Exception` per artifact and per index, so grades, statuses and the result line are as
  without capture (SC-04).
- **Limits:** 16 MiB per artifact file (`len(bytes) > 16 * 1024**2` → `too_large`; exactly 16 MiB saved); a raw reply
  over `RAW_REPLY_LIMIT` is already `missing: too_large` in the app's stage record → the reader unit is `missing:
  too_large` (exactly 1 MiB saved, SC-04-V4).
- **Echo:** synthetic and flagged runs append one line after the existing ones: `Stages captured: <n> variant/case/repeat
  folders, <m> missing (<reason>: k, …).` On an unmarked corpus with capture on, the per-case line is
  `[i/N] <status>` (no candidate, no case id) and `main()` prints `Done. Run <run_id>; report and summary are in the corpus's
  results folder.` (no path) — FR-31's "counts, stage names, reasons and run ids only", applied to the whole capture
  output (SC-23.1 checks all of it). Without capture on an unmarked corpus nothing changes (FR-03, CH-1).

### P6 Synthetic marker and truth (FR-04, FR-15) — `evals/corpus.py`, `evals/synthetic.py`, `evals/intake.py`
- Marker: `corpus.json["synthetic"] = true`. `Corpus.synthetic` is `manifest().get("synthetic") is True`. Only
  `evals/synthetic.py` writes it (CK-MARK.2 greps `evals/` for `"synthetic"` key writes).
- `synthetic.create(root)`: if `root/corpus.json` exists without the marker → `ValueError("… is not a synthetic corpus …")`
  before any write; if it does not exist → `Corpus.create` then add the marker; if marked → as today.
- `intake.add` refuses a marked corpus (`ValueError("This is the synthetic corpus; donations go into their own corpus.")`)
  and donor id `synthetic` from `--donor` or the bundle, before any write.
- Truth file `donors/synthetic/cases/<id>/truth.json`, written by `write_case` after the existing files (originals,
  answers, case ids untouched; `documents()` untouched, so CH-4 pins hold):
  `{"schema": "home-manager-truth/1", "pages": [{"page": n, "lines": [{"text", "indent": 0, "amounts": [minor…],
  "box": [x0, y0, x1, y1] | null}]}], "boxes": "known|unknown"}`. Pages from `pages(document)` (layout PDFs: the layout's
  item texts in order). Boxes are known only for non-faded PNG cases: `ImageDraw.textbbox((48, 48 + 52·i), text, font)`
  with the same font `draw` used, in preview pixels; faded PNGs and PDFs say `unknown`. Truth lines of a layout PDF are its
  **printed lines**: the page's items grouped by equal `y` (descending), each group's texts in `x` order joined by one
  space — not the bare item list `document["lines"]` holds. `truth.json` is written with no use of the generator's
  `rng`, so every other byte of the corpus is unchanged (`tests/reading_stages_baseline.py` calls `write_case` directly
  on an unmarked corpus, which stays valid). `rows` for `grade_reading` are derived from the lines
  (`{"cells": [{"text"}], "indent": 0, "align": None, "amounts": …}`) by `evals/stages/truth.py` `expected_rows(page)`.
- **Truth stays what is printed (human decision at the SL-02 route-back, 2026-12-06).** The app's text-layer extraction
  does not always give the printed lines: on case `f2ecd79187d36774` (an aligned bank statement, third in case order, `heading="known2"`,
  a two-line column heading at y=708 and y=696) pdfium's `get_text_bounded` returns the heading per cell, 7 lines where 2
  are printed (`grade_reading` of that page: missing 2, extra 7, out of order 0, split 0, merged 0); the other 29 text-PDF
  cases equal truth line for line. Truth is not bent to match the extraction, and the case and generator are unchanged
  (CH-4). That split is a real `pdf_extraction` reader error and every synthetic capture reports it as one.
- **Text-PDF truth mismatch report (replaces the former SL-02 STOP check).** `evals/stages/truth.py`
  `text_layer_mismatches(corpus)` runs `pdf_reader.worker` on every synthetic text-PDF case in a temp folder and, per page
  whose `text.splitlines()` differs from the truth lines (the same comparison P9a substitutes on; a page listed even when
  every count is 0, e.g. a whitespace-only difference), returns `{case_id: {page: {missing, extra, out_of_order, split,
  merged}}}` (counts from `grade_reading({"rows": expected_rows(truth page)}, {"format": "v7-lines", "lines": [[line, None]
  for line in text.splitlines()]})`, `evals/layout_grading.py:287`; no text). It is a report, not a gate. SL-02's
  `truth` test pins the current set in `tests/stage_replay_data/truth/text_pdf_mismatches.json`, exactly
  `{"f2ecd79187d36774": {"1": {"missing": 2, "extra": 7, "out_of_order": 0, "split": 0, "merged": 0}}}`, and asserts
  equality, so new drift (a new mismatching case or page, a changed count) or a fix (the case starts matching) fails the
  test and must be looked at; the pin is updated only on purpose with the reason in the commit. CER is not pinned (a
  float). The pin is read by later tests that need the expected reader counts of a mismatching page (P7, P9a, SL-07).
- **What depends on it.** FR-19's boundary counts are per truth line *with an amount*; both printed heading lines and
  all 7 extracted pieces have none (`layout_grading.parse_amounts` → `[]`, checked), so the known mismatch adds no
  boundary count anywhere. FX-SUB and FX-PDF-E do not contain this case: `Corpus.cases` sorts by case id
  (`evals/corpus.py:132-140`), so their "first aligned bank statement" is `676b7e8b027d200b` (whose text layer equals
  truth); SC-11's "one count each" is unaffected either way. The reader measure of a
  text-PDF page (P7) does show it. SC-13.2 is met by P9a's truth substitution, not by the text layer matching.
- `receipt_layout` task cases are not documents-corpus cases, so they get no truth file (CK-TRUTH.2).

### P7 Measures (`evals/stages/measures.py`), per variant/case/repeat, counts only
Computed at capture and replay time and stored in `stage-measures.jsonl` (P3; counts and enums only, never text), never
in `results.jsonl`; `rebuild` aggregates them. Each measure is `{"n": int, "of": int}` or `"not_checked"`/`"unsupported"`/`"not_applicable"`.
- **reader** (synthetic, FR-14): photo units → `grade_reading({"rows": expected_rows(truth page)}, {"format", "lines", "rows", "spans"})`
  counts (missing, extra, out of order, split, merged, money on own row, indent, cells; boxes via `box_overlap` when truth
  boxes are known) and `transcription.grade` CER/key lines; text-PDF → missing/extra lines of the extraction vs truth. No
  truth (unmarked corpus) → `not_checked`. The scorecard's reader table keeps photo and text-PDF rows apart, so SC-10.4's
  planted photo counts are not mixed with the pinned text-PDF mismatch (P6); a test expecting text-PDF reader counts on
  FX-SYN adds the pinned counts for `f2ecd79187d36774` rather than zero; FX-SUB expects zero and FX-PDF-E exactly its one
  dropped line (neither contains the pinned case).
- **parser fidelity** (FR-13): `fidelity(reply, attempt, format, parsed, frame=None, expected_frame=None)` → text missing
  (reply text tokens absent from the parsed lines), text added, order (inversions), boxes usable (spans with a box that
  `usable()` rejects), boxes transformed (piece box mapped by the shared page's `to_preview` vs the frame the fixture
  states), rows split / merged (parsed rows vs the reply's own row grouping for `spans`/`layout-text`). Measured against
  the reply, never the source. Fixtures under `tests/stage_replay_data/fidelity/<parser>/<name>.json`
  `{"format", "attempt", "reply", "frame", "expected": {measure: count}}`.
- **shared page / handoff** (FR-16): preserved / omitted / changed lines, text, indent and cells of the stage vs its input
  (shared page vs parser output or extraction; handoff vs shared pages); citations: every handoff line id and table cell
  `line_id` must be a line of a shared page → `citation_failures: {n, of}`; sizes (characters, tokens).
- **engine** (FR-17): rows placed, amounts placed right vs `answers.json` rows (minor units), unplaced lines, `not_run` by
  reason; the existing `table_readers` … `investment_table_readers` details are kept untouched (CH-2).
- **shadow** (FR-18): on `positioned` pages: amounts of the shadow rows vs the final record's amounts vs answers →
  `engine_only_right`, `model_only_right`, `both_right`, `both_wrong`, `not_placed`; without a final record →
  `not_checked`.
- **boundary** (FR-19, text-PDF, synthetic): per truth line with an amount: counted at `pdf_extraction` if absent from the
  extraction, at `converter` if present there but absent/changed on the shared page, at `engine` if on the shared page
  but not placed (eligible page) or misplaced, at `handoff_reasoning` if the handoff omits it or the final value is wrong;
  a value diverging at several boundaries is counted at each.
- **final** (FR-22): the existing grades (checked fields and rows, missing/extra items, wrong-column and wrong money values
  from `grades`), citation failures, review flags (`review_count`), processing failures (status), latency (`wall_seconds`).
- **where-to-look** (FR-23): for each failing case (`case_pass` false, or a stage diverges on an unmarked corpus without
  grades), the stages whose measure shows any divergence, with their counts. Wording: "Stages where this case differs:",
  "counted at"; a test scans for `caused|cause|root cause|because of|due to|attributed` (case-insensitive) in the
  section and the scorecard. Because the reader measure of `f2ecd79187d36774` always diverges (P6), a failing
  run of that case lists `reader` too; SC-14's named one- and two-stage cases are chosen outside P6's pinned mismatch set
  (the test reads the pin), so their expected stage lists are exactly the planted ones.

### P8 Reports (`evals/stages/report.py`, called by `evals/report.rebuild`)
- `report.md` gains, when the run has `stages/` or `replay_of`: **Per-stage scorecard** (one table per stage with
  denominators; `not checked`, `unsupported`, `not applicable`, `missing`/`incompatible` by reason shown apart from wrong),
  **Vision candidates at the reading boundary** (per-variant reader/parser tables when there are several variants, with
  "No model is ranked."), **Where to look** (private), and for a replay **One-stage A/B against <baseline run id>** and the
  test-split sentence (FR-34). Section names are fixed strings so CK-DOCS can cite them.
- `previous_run` additionally skips folders whose `run.json` has `replay_of` (a capture is never diffed against a
  replay) or a vision-only or known-good capture; a replay run's regression diff is replaced by its A/B (regressions = {}).
- **No ranking for replays or known-good variants (FR-20, FR-24, SC-06.3, SC-13.3).** `report.markdown` today calls
  `decide()` and prints a ranked decision unless `format_run(manifest)` (`report.py:561-564`, `:744`). It gains
  `stage_run(manifest)` = the run has `replay_of`; for such runs it prints `stage_decision()` ("**One-stage replay: no model
  is ranked.**" and the A/B pointer) instead of `decide()`. `decision_rows` leaves out every candidate whose name ends with
  `@known-good`; a run whose candidates are all known-good prints the same "no model is ranked" note. `evals/decision.py`
  is not changed.
- `index_write_failed`: a results line whose `stages/<enc>/<case>/<i>/stages.json` is absent in a run with capture → every
  stage counted `missing: index_write_failed`. `rebuild` reads `stages.json` only through `index.statuses(path)` (stage →
  status, reason, version labels; FR-35) — never `units`, `sampling`, `identity`, transforms.
- **summary.json** (FR-25, FR-35), per candidate (variant): `stages: {<stage>: {"ran": c, "not_run": {<reason>: c},
  "missing": {<reason>: c}}}`, `replay: {"incompatible": {...}, "not_applicable": c, "missing": {...}}`, and for replays
  `ab: {<stage>: {<measure>: {"better": c, "worse": c, "same": c, "not_comparable": {<reason>: c}, "of": c}}}`; top level
  `replay_of` (run id, `LABEL_KEYS`), `replay_stage` (enum), `stage_versions: {<stage>: <label>}`. A count cell `c` is an
  int ≥ `MIN_CELL`, or `{"suppressed": true}` for 1 – 2, and absent for 0. **Complementary suppression (E3, FR-25):** after the cells are
  built, each group is replaced with `{"suppressed": true}` when any cell in it, nested reason cells included, is
  suppressed, a group of only shown cells being unchanged. The groups are built where they are made, not by a generic walk
  (scorecard measures sit at two depths and `not_applicable` is a key in three places): `stage_summary` (each stage's
  object), `ab_summary` (each measure's object), `scorecard_summary` (each measure's object; the whole `shadow` object, its
  measures splitting one denominator), and `summary` for a replay run (the candidate's `status`, every cell a count cell
  there, and `replay` together: if either holds a suppressed cell, both are suppressed; outside a replay run `replay`
  alone is its group, via `replay_summary`). Pre-existing groups (`status` of a capture or plain run, `strata`, `fields`,
  …) keep the per-cell rule, so plain-run summaries are unchanged; `check_summary` already accepts `{"suppressed": true}`
  for an object and gains a check that a shown new-group object holds no suppressed cell. Version labels come from a fixed set of the
  code constants (`STAGE_VERSION_LABELS`); anything else → `"unlabelled"`. Model identities in the summary stay the
  candidate's `vision`/`reasoning` as today; a value read from `stages.json` is used only if `safe_label`, else
  `"unlabelled"`. New keys added to `allowed_keys()`; `ENUM_VALUES` gains `replay_stage`; `stage_versions` values are
  checked against `STAGE_VERSION_LABELS | {"unlabelled"}`. New statuses `replayed`, `not_scored` appended to `STATUSES` (SL-08).
  `check_summary`'s walk handles a dict under `stage_versions` **before** its generic rules (its keys `reasoning`,
  `engine` … otherwise hit `LABEL_KEYS` and nested-object rules, `report.py:426, 466-479`): keys must be stage names and
  values in `STAGE_VERSION_LABELS | {"unlabelled"}`.
- **Who adds which summary keys:** every slice that writes a new summary key adds it to `allowed_keys()`/`ENUM_VALUES` in
  the same slice (SL-05: `stages`, `ran`, `not_run`, `missing` and the reason enums, needed for SC-04-V5, and the
  vision-only `reasoning: null`; SL-06: scorecard counts; SL-08: `replay_of`, `replay_stage`, `stage_versions` with its
  `check_summary` walk rule and `STAGE_VERSION_LABELS`, `replay`, `ab`, `better`, `worse`, `same`, `not_comparable`,
  `incompatible`, `not_applicable`, and the statuses `replayed`, `not_scored`), because `summary()` always runs
  `check_summary` (`report.py:422`) and an unlisted key or a string under a non-label key makes `rebuild` raise. SL-10
  adds only the FR-35 `unlabelled` rule for values read from `stages.json`/`run.json` and the leak tests.

### P9 Replay (`evals/replay.py`, `evals/stages/chain.py`, `evals/stages/recompute.py`, `evals/stages/seed.py`)
1. **Refusals, before writing (FR-09, FR-27, FR-31, FR-36):** resolve `run_folder` (a bare run id resolves to
   `corpus.root/results/<id>`); refuse unless its real path's parent is the real `corpus.root/results`, `run.json` exists
   with `format == RUN_FORMAT`, `finished_at` set, `stages/` a directory. Refuse an unmarked corpus without `private`
   (message names `--private`). Refuse, as a whole run, when any decoded `stages/<enc>/<case_id>` names a case not in the
   corpus or of a donor in `pending_withdrawals` ("Run `python -m evals.intake withdraw` again …", no case id). Refuse
   per FR-27 with `evals.run`'s message prefix "Test cases were used to tune prompts, so they no longer measure anything";
   on an unmarked corpus the ids are replaced by their count (FR-31). Apply P10's placement rule to the corpus and the
   resolved run folder.
   Reasoning: `check_server(config["base_url"], models)` and `check_connection` as `run()` does; `install_network_guard()`
   when `network_guard`.
2. **Chain lookup (FR-11):** `chain(run_folder)` = [direct baseline, its `replay_of`, …, original capture] (cycle and
   depth guard: 32). `find(variant, case, index, relpath)` returns the first existing file along the chain; the index of
   the run that holds it says `missing` → keep looking; none → `missing: not_in_chain`. A reasoning replay's pair variant
   maps back to its baseline variant only through `run.json` `candidates[i]["baseline_variant"]` (never by splitting the
   name: `+` is allowed in capture names, `run.py:62`).
3. **Recompute (pure, current code, `evals/stages/recompute.py`):**
   `parser` (photo units): each kept reply → `parse_reply(fmt, attempt, reply)` (the parser artifact); then the saved
   reading is **rebuilt** from the chain's `parser/reading.json` by the rule of its reading type, each a line-for-line
   mirror of the app function that built it:
   - image reading (`ReceiptResult`): as `vision.transcribe_preview` (`vision.py:381-433`): lines `line-<n>` numbered
     across regions, `validate_tables(..., index_offset=start, table_start=…)`, `model_text`, `region.first_line`/
     `last_line`, `extracted_text`, the `unreadable_text`/`vision_table_invalid`/`vision_positions_unusable` issues;
   - scanned pages of a PDF reading (`PDFResult`, `method == "vision_model"`): as `complete_pdf`'s vision branch
     (`pdf_reader.py:84-117`): `page-N-line-<n>` ids, `validate_tables(..., prefix=f"page-{N}-", index_offset=start,
     table_start=…)`, region line ranges, the page-numbered issues; `embedded_text` pages and every other issue are taken
     unchanged from the saved reading;
   - combined-image readings (`GROUP_VERSIONS`) cannot occur in an eval (one original per case, never grouped); if one is
     found its units are `missing: incompatible`.
   The rebuilt value is validated by its pydantic model, loaded with `read_result` (so `restore_text_tables` runs as on
   load), and the `app` shared pages come from P3's converter rule on it; `positioned` from
   `FORMAT_PARSERS["spans"](reply, frame=<the index's recorded frame>)`. Text-PDF units are `not_run: not_applicable`.
   `pdf`: the case original, read-only, → `pdf_reader.worker(original, <temp dir>)` **in-process** (so a test's
   `monkeypatch` reaches it; no subprocess), which writes `pages.json` and previews (`pdf_reader.py:156-240`), not
   `result.json`. The eval then calls the app's own `pdf_reader.complete_pdf(temp, config, digest)` on the **full**
   manifest, with `digest = home_manager.library.storage.digest_file(<case original>)` (the hash `worker` stamps on each
   layout, `pdf_reader.py:161,184`, and the value the app passes as `run["blob_hash"]`, `receipt_service.py:237`; any other
   value fails `PDFResult.page_order`'s `source_hash` check, `pdf_reader.py:50`), inside a context manager (`recompute.replayed_vision`) that swaps `home_manager.models.vision.transcribe`
   (looked up by `complete_pdf` at call time, `pdf_reader.py:72`) for the duration of that call only, restoring it in
   `finally`. The stand-in never contacts a server: for page N (and region R) it returns
   `vision._reading(parse_reply(fmt, attempt, reply), reply, attempt)` built from the chain's kept reply for that unit
   (`reader/page-N[-region-R]-<attempt>.txt`, rescue preferred when the capture used it), and raises `ValueError` when the
   chain holds none, which becomes that case's `missing: not_in_chain` (nothing written for it). So page numbering, line
   ids, regions, tables and issues are made by the app code itself, for any order of text and scanned pages and for
   all-scanned PDFs (`PDFResult.page_order`, `pdf_reader.py:43-48`, and `min_length=1` hold). Scanned pages count
   `not_applicable` in the `pdf` replay's measures (their content is the captured reading, not recomputed); text pages are
   recomputed. A case whose original is not a PDF (`case.original.suffix != ".pdf"`) is `not_applicable` without calling
   `worker`; original gone → `missing: original_absent`; the temp dir is removed. SC-11.4's E patch wraps
   `home_manager.documents.pdf_reader.worker` (looked up as a module attribute at call time) so that, after it runs, the
   named case's `pages.json` entry loses one truth line from its `text` and its layout lines. `shared_page`: photo →
   P3's converter rule on the chain's `reading.json` (and `positioned` from the reader artifact's reply via
   `FormatParser`); PDF → reader artifact page → `convert_layout`. `engine`: shared page artifact → P5's engine call.
   `handoff`: always `evidence_lines(reading)` / `context_tables(reading)` on the run's current reading (the chain's
   `reading.json`, or the reading rebuilt by this replay's parser/pdf step), so a patched converter or `project_page`
   reaches it exactly as it reaches the app.
   Every later code stage is recomputed from the one before. **Identity checkpoint (SL-08, STOP on failure):** a parser,
   `pdf`, `shared_page`, `engine` and `handoff` replay with unpatched code reproduces the baseline's `parser`,
   `shared_page`, `engine` and `handoff` artifacts byte for byte for every case of FX-CAP-F (FX-SUB + FX-REG + FX-MX, a
   hand-added case whose PDF has a text page and a scanned page, written by `tests/reading_stages_fixtures.py`
   `write_mx1` with `mx1_reply()` as its stub reply, and FX-SC3, an all-scanned PDF (page 1 scanned) written by `write_sc3`, captured with three valid stub replies
   `valid_reply("SC3-P<n>", ["Row <n> <n>.00"])` for n = 1..3 — **not** `sc3_replies()`, whose page 3 is R-BAD on purpose
   (`tests/reading_stages_fixtures.py:247-249`) and would publish no reading; FX-SUB and
   FX-REG captured with `formats=["v7-lines","spans","v6-text","layout-text"]`, FX-MX and FX-SC3 with `v7-lines` only,
   because `mx1_reply()` is a v7-lines reply), and its A/B reads `same` for every measure. FX-SC3 is also SC-11.8's
   scanned-page case.
   A shared page whose `version` is not `SHARED_PAGE_VERSION`, a handoff whose `version` ≠ `HANDOFF_VERSION`, or an
   artifact pydantic rejects → `incompatible` (no conversion by guessing; nothing written for later stages).
4. **Reasoning (FR-06 – FR-08):** only when the stage is `reasoning` (config required) or a code-stage replay passes a
   config. Per baseline variant × case × repeat × reasoning candidate: compute the handoff from the reading with current
   code; if it differs from the handoff in use (captured for `reasoning`, recomputed for code stages) or its version
   differs → `incompatible`, no request. Else `seed.extract(case, reading_json, reasoning_config)`: a throwaway `Manager`
   (as `pipeline`) with `VisionConfig(base_url, model="", organize_after_scan=False)` (the inbox captures and queues no
   reading; `manager.py` `capture` sets `not_configured`), the original copied to the inbox,
   `start_inbox` (capture only; a case whose original is gone → `missing: original_absent`, no request, before
   any workspace is made, in `reasoning_case` — FR-09 second exception, E3; today `FileNotFoundError` is caught as `error`), `ReceiptService.enqueue(doc, rotation=<captured>, vision=VisionConfig(base_url,
   model=<captured vision label>), identity=None)` (creates the parse row; never run; `identity=None` so `enqueue` does
   not call `resolve_identity`, which would query the server about the vision model, `receipt_service.py:66-67`), `ReceiptService.child(<receipt_worker or
   pdf_reader>, …)` (no model) to make the previews `publish` checks, write the `reading.json` bytes (P5) as the run
   folder's `result.json`, `ReceiptService.publish(run_id)`, then `manager.start_extraction(doc, run_id)` and wait. Recorded
   attempts give the request bodies (P2). No vision model is configured, so no image request can be made (FR-07, asserted
   by C-REQ).
5. **Output (FR-11, FR-12, FR-21):** a new run id and folder (never reused, never appended); `run.json` holds every key
   `rebuild` reads today (`report.py` `summary`/`markdown`: `format` = RUN_FORMAT, `run_id`, `started_at`, `finished_at`,
   `split`, `repeat`, `cases`, `git`, `extraction_version`, `vision_version`, `sampling`, `decision`, `candidates`) and
   `replay_of`, `stage`, `stage_versions` (current versions of each recomputed stage), `baseline_stage_versions`, `git`,
   `split`, `repeat` (the baseline's), `candidates` (baseline variants, or
   `+` pairs with identities and `baseline_variant`; a pair name that fails `LABEL`, e.g. over 80 characters, is refused
   before anything is written), `started_at`,
   `finished_at` (set last). `stages/` holds only recomputed artifacts + one `stages.json` per variant/case/repeat
   (`mode: "replay"`, not-recomputed stages `ran` with `file: null` and `"from": "<run id>"`). One results line per
   variant × repeat × case: status `ok`/`split`/… when reasoning ran, else `replayed`; `not_scored` for a missing /
   incompatible / not-applicable / error case, its `stage-measures.jsonl` line carrying `measures.not_comparable`; `error` with
   `{"error": "<ExceptionClass>"}` only (SC-21). A/B (`evals/stages/abtest.py`): per variant, case, repeat and measure of
   the replayed stage and every later stage: baseline measure (from the baseline's `stage-measures.jsonl` line, or
   recomputed from chain artifacts if absent) vs replay measure → `better` (fewer errors), `worse`, `same`, `not comparable (<reason>)`;
   denominators; regressions by case id (report only); breakdowns by `document_type`, `source_kind`, tags; groups < 3
   cases marked "few"; dev and test shown apart (current split).
6. **Dry run (FR-28, FR-33):** all refusals run; code stages recomputed in memory (nothing written) to count missing /
   incompatible / not applicable; prints cases, repeats, variants, stages to recompute, those counts, model calls (`0`
   vision; code stages `0`; reasoning `(cases − incompatible) × repeats × candidates × variants`), and P11's estimate.
7. **Echo:** counts, stage names, reasons and run ids only on an unmarked corpus (C-OUT); "N test cases included" when
   N > 0 (FR-34). `main()` prints `Done. Replay run <id>.` and no path on an unmarked corpus.

### P9a Known-good inputs (FR-20) — `evals/run.py`, `evals/stages/truth.py`, `evals/stages/seed.py`
`run(..., known_good=True)` on a marked synthetic corpus (refused otherwise, before any write) runs **only** known-good
variants, one per configured candidate, named `<candidate>@known-good`; the real vision candidates are not run in that
invocation. No vision model is configured anywhere in it (`VisionConfig(model="", organize_after_scan=False)`), and
`check_server`/`check_connection`/`load_models` see the reasoning models only, so zero vision requests are possible.
Per case: photo pages → a `v7-lines` reply built from `truth.json` (`{"lines": [{"text", "indent": 0}]}`, serialised
with `json.dumps`) is the reader artifact; the reading is made by the app's own `vision.transcribe_preview` on the
folder the no-model `receipt_worker` child prepared (`prepared.json`, `preview.png`, regions), inside P9.3's
`replayed_vision` swap with the truth reply as the stand-in's answer (no `parser/reading.json` exists for known-good); for a non-faded PNG with known boxes a `spans` reply from the truth
boxes gives the `positioned` page (shadow engine). Text-PDF pages → `pdf_reader.worker` in-process (no model) into a
temp folder, then per page: if the page's `text.splitlines()` equals its truth lines, the text-layer reading is kept as
is; otherwise (today only `f2ecd79187d36774` page 1, P6) the **truth lines are the reading**: that `pages.json` entry's
`text` and its `layout.raw_text` are both replaced by the truth lines joined with `\n` before the app's `complete_pdf`
runs, so `lines` and `embedded_tables` come from truth and the converter's shared-page `text` (= `layout.raw_text`,
`page_converters.py:110`) equals its input; the layout's words, positioned lines, blocks and printed tables stay the
PDF's (the engine still reads real positions). `complete_pdf` and `convert_layout` are the app's, unchanged; its shared
pages are the converter's. The known-good report section gives "Text-PDF pages read from truth: n of m" (a count). So the known-good reader and converter measures read zero
errors on every text-PDF page (SC-13.2), while capture runs keep reporting the real extraction error (P6). The reading then goes through `seed.extract` with the candidate's reasoning model,
and every later stage is captured and measured as in P5. The report labels the variant "Known-good input (not ranked)"
and `decision_rows` leaves it out (P8).

### P10 Write boundary (FR-36) — `evals/stages/paths.py`
- **Placement rule** `check_placement(corpus, run_folder, repo_root=None)`, called by capture (P5) and replay (P9.1)
  before anything is written (before `results/` or the run folder is created). `repo_root` defaults to
  `os.path.abspath(Path(evals.__file__).parent.parent)`, **unresolved**, so `A` below keeps the checkout as the user
  reaches it (e.g. a Windows mapped or `subst` drive) and `R = realpath(A)` is its resolved form; tests pass a
  `tmp_path` folder (contract SC-28 Environment).
  Paths compared with `os.path.normcase` on both sides; "under X" means equal to X or a descendant (`commonpath`), so a
  repo inside the corpus is not refused. Let `R = realpath(repo_root)`, `A = abspath(repo_root)`, `RT = R / ".runtime"`
  and `AT = A / ".runtime"` (the literal folder name, not resolved: if `.runtime` is itself a symlink, nothing resolves
  under `RT` and every in-checkout corpus is refused — the safe side).
  1. `given` = the corpus path as the user gave it, made absolute with `os.path.abspath`, not resolved (kept as
     `Corpus.given`; `Corpus.__init__` resolves `root`, `corpus.py:95`). `real` = `realpath(given)`.
  2. `inside` = `given` under `A` or `real` under `R`. Not `inside` → the corpus is allowed.
  3. `inside` → allowed only when **all** hold: `corpus.synthetic` is true (FR-04 marker, read from `corpus.json`);
     `real` is under `RT`; and, when `given` is under `A`, `given` is under `AT`. Otherwise refused. This refuses an
     unmarked corpus at any in-checkout path including `.runtime/` (SC-28.6), a marked corpus outside `.runtime/`
     (SC-28.5), and a symlink inside the repo whether it points outside the repo (SC-28.1) or into `.runtime/` from
     elsewhere in the tree.
  4. The same rule on the **resolved run folder** `realpath(corpus.root / "results" / run_id)` (`realpath` resolves the
     existing prefix, so it works before the folder exists; for replay the folder exists): outside `R` → allowed; under
     `R` → allowed only when the corpus is marked and the path is under `RT`. A `results/` symlinked from an allowed
     corpus into another part of the checkout is refused before writing (SC-28.7). A `results/` symlinked out of the
     checkout from an allowed corpus is allowed (outside the checkout); every write is then judged against that
     resolved run folder by `ArtifactWriter` below.
  - Refusal: `ValueError` (CLI exit 1) before any write, message "This corpus is inside the repository checkout. Only a
    corpus made by `python -m evals.synthetic` may live there, under `.runtime/` (for example `.runtime/synthetic-corpus`);
    keep any other corpus outside the checkout." It names no path inside the corpus.
  - Non-capture runs of `evals.run` keep today's behaviour (FR-03): the rule is checked only when capture is on, and every
    replay. A marked corpus always captures, so it is always checked.
- Throwaway libraries and temporary extraction folders are created by `tempfile` outside both, as `pipeline` does today
  (the Invariants allow them; they are deleted after each case).
- `ArtifactWriter(run_folder)`: for each write, `target = run_folder / rel`; `os.path.realpath(target.parent)` (after
  `mkdir(parents=True, exist_ok=True)` of the in-folder parents, refusing to create through a symlink that leaves) must be
  under `realpath(run_folder)` by `normcase` comparison, else `missing: write_failed` and no write. Tmp name
  `<name>.tmp-<token>` in the same directory, `os.replace`, tmp unlinked on any failure.

### P11 Disk estimate (FR-33)
Count = Σ over variants × cases × repeats × pages(case) × stages written (capture: 7, vision-only 5; replay: the recomputed
stages, +2 when reasoning runs). The spec's formula multiplies every stage by pages, although `handoff`, `reasoning` and
`final` are per document; the plan keeps the spec's formula exactly (it is an estimate, and SC-25 tests that formula) and
says so in the dry-run line ("artifact units"). The capture estimate line is printed only in a flagged capture dry run
(`capture_stages` or `vision_only`); replay dry runs always print theirs. Size = Σ over stages (mean file size of that stage's files in the most recent finished
run in the corpus whose `stages/` has files of that stage — `results/*/stages/*/*/*/<stage>/**`, sorted by run id —
× that stage's count); a stage without such a run → the whole line reads "size unknown". Exact arithmetic; nothing pruned.

### P12 Withdrawal (FR-26, FR-32) — `evals/intake.py`
1. Refuse (no write) while any `results/*/run.json` has `finished_at` null and `now() - started_at < 1 h`
   (`intake.now()` returns aware UTC, patchable; boundary: exactly 60 min proceeds).
2. `case_ids` = the pending entry's ids if `corpus.json["pending_withdrawals"][donor]` exists, else the donor's case folders.
   Write `pending_withdrawals[donor] = {"case_ids": sorted ids, "started_at": …}` (atomic `write_json`).
3. For every run folder (capture and replay, finished or abandoned): `shutil.rmtree` every
   `stages/*/<case_id>` directory of those ids; filter `results.jsonl`, `outputs.jsonl` and `stage-measures.jsonl` lines;
   `rebuild`.
4. `shutil.rmtree(donors/<donor>)` last (if present).
5. Append donor to `withdrawn`, delete the pending entry, save. Any `OSError` in 3 – 4 propagates: the command exits 1
   with the donor pending, not withdrawn; a retry resumes from step 2 with the recorded ids. Returns the count as today.

### P13 Docs (FR-29)
`docs/evals.md` new section `## Stage capture and replay` with subsections `### Capture`, `### Replay`,
`### Per-stage scorecard`, `### Where to look`, `### Summary keys for stages`, `### The synthetic marker`,
`### Private runs`, `### One run at a time per corpus`. `evals/README.md` gains `## Capture and replay` with the
commands; its "Try it on synthetic documents first" examples keep `.runtime\synthetic-corpus` unchanged, with one
sentence: a synthetic corpus may live under the git-ignored `.runtime\` folder, and any other corpus inside the checkout is
refused (FR-36). `docs/evals.md` `### The synthetic marker` says the same. Code comments cite these headings. `docs/open-work.md`:
SL-12 removes "Models and evals" item 2 and keeps there whatever this feature did not build (FR-29). The user's edits to
that file were committed in `d20e91e`; if the file has uncommitted user hunks when SL-12 runs, SL-12 edits on top with
`Edit` and commits only its own hunks (`git apply --cached` of a patch of just those hunks), or, if they overlap, leaves
the file uncommitted and tells the human. Never `git checkout`/`restore` of that file.

## Error handling, idempotency and recovery
- Capture never changes a grade: every capture call is inside `try/except Exception` that records `missing` (P5).
- Replay per case: an exception → `error` line with the class only, later stages `missing: not_produced`; the run continues.
- Interrupted capture/replay: `finished_at` stays null; `previous_run` already skips it; replay refuses it as a baseline;
  withdrawal treats it per FR-32. A new replay always makes a new folder.
- Withdrawal is resumable through `pending_withdrawals` (P12).
- `KeyboardInterrupt` is not caught (SC-20.2 relies on it leaving `finished_at` null).
- Run ids keep `evals.run`'s format (`%Y%m%dT%H%M%S%fZ-<6 hex>`), so replay folders sort after their baselines.

## Privacy/security and migration impact
- No schema or app data migration. `corpus.json` gains optional `synthetic` and `pending_withdrawals`; older corpora read
  as unmarked with no pending entries. `run.json` gains optional `capture`, `replay_of`, `stage`, `stage_versions`.
- Content-bearing artifacts only under `<corpus>/results/<run_id>/stages/`; `summary.json` gains counts/enums only;
  terminal output on unmarked corpora counts-only; the placement rule (P10) and write boundary keep artifacts out of Git:
  the only in-checkout location allowed is a marked synthetic corpus under the git-ignored `.runtime/` (SC-28.8 pins the ignore).
- The network guard and `check_server` cover replay exactly as `run()`.
- `request_body` is held in memory by eval recorders only; the app never persists it.
- Agents never run any of this against `P:\EvalCorpus`; every test uses `tmp_path`.

## Vertical slices
Python is `.venv/bin/python` (written `PY` below). Each command carries at most one `-k` (pytest keeps only the last).
"Regression" commands name the existing files whose code the slice touches. START_HEAD is `d20e91e`.

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | CH-1 – CH-4 (oracles for FR-03, FR-17, Invariants); fixtures FX-SYN/SUB/DON/NOMARK/REG/STUB/MARK, FX-PDF-E (P-E below), FX-MX and FX-SC3 (P9.3) and the byte-recording wrapper | none (precondition: `git diff --quiet d20e91e HEAD -- evals src tests`) | `tests/stage_replay_fixtures.py` (fixtures; `recording_model`: a `local_model` variant built in this module whose handler keeps each POST body's raw bytes before `json.loads`; `tests/model_server.py` untouched); `tests/stage_replay_baseline.py` (script writing CH-1 – CH-3 to `tests/stage_replay_data/ch/` with the contract's strip/mask rules); `tests/stage_replay_data/ch/*` committed. **No `evals/` or `src/` change.** STOP if CH capture fails | `PY -I tests/stage_replay_baseline.py` (exit 0); `git diff --quiet d20e91e -- evals src`; `PY -m pytest tests/test_evals.py -q -k "dry_run or synthetic_corpus"` |
| SL-02 | FR-04, FR-15; SC-03 (+V1, V2), SC-10.1 – .2, CK-MARK, CK-TRUTH; P6's text-PDF truth mismatch report (pinned set, not a gate) | SL-01 | `evals/corpus.py` (`Corpus.synthetic`, `Corpus.given`); `evals/synthetic.py` (marker, refusal, `truth.json`); `evals/intake.py` `add` refusals; `evals/stages/__init__.py`, `evals/stages/truth.py` (`read_truth`, `expected_rows`, printed lines of layout PDFs, `text_layer_mismatches`); `tests/stage_replay_data/truth/text_pdf_mismatches.json` (the pin, P6); tests in `tests/test_stage_replay_privacy.py` (`marker`, `intake`) and `tests/test_stage_replay_measures.py` (`truth`, incl. the mismatch-set equality test) | `PY -m pytest tests/test_stage_replay_privacy.py -q -k "marker or intake"`; `PY -m pytest tests/test_stage_replay_measures.py -q -k truth`; regression `PY -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py -q` |
| SL-03 | FR-01 (encoding), FR-02 (schema), FR-05 (writer limits), FR-36 (writer, `check_placement` incl. `Corpus.given`); H1; SC-28 unit level (placement table below), SC-01-V5 encoding | SL-02 | `src/home_manager/models/model_client.py` (H1 only); `evals/stages/paths.py` (`enc`/`dec`, `ArtifactWriter`, `check_placement`); `evals/stages/index.py` (schema, enums, `statuses`); tests in `tests/test_stage_replay_capture.py` (`encoding`, `writer`, `index`, `request_body`) and `tests/test_stage_replay_privacy.py` (`boundary`) | `PY -m pytest tests/test_stage_replay_capture.py -q -k "encoding or writer or index or request_body"`; `PY -m pytest tests/test_stage_replay_privacy.py -q -k boundary`; regression `PY -m pytest tests/test_sampling.py tests/test_reading_stages_unchanged.py tests/test_reading_stages_leaks.py -q` |
| SL-04 | FR-01, FR-02, FR-03, FR-12, FR-31 (capture echo), FR-36 (capture refusal); SC-01.1 – .9, SC-01-V1, V3, V5 (reader bytes for every format), SC-02, SC-23.1, SC-28.1, .2, .4 – .7 (capture half), SC-28.8 | SL-03 | `evals/run.py` (`capture_stages`, capture decision, `run.json["capture"]`, `run_case`/`pipeline` capture call, counts-only echo, CLI flag, `stage-measures.jsonl` stub lines); `evals/stages/capture.py`; tests in `tests/test_stage_replay_capture.py` (`sc01`, `sc02`) and `tests/test_stage_replay_privacy.py` (`sc28 and capture`, `sc23 and capture`, `sc28_8_runtime_ignored`) | `PY -m pytest tests/test_stage_replay_capture.py -q -k "sc01 or sc02"`; `PY -m pytest tests/test_stage_replay_privacy.py -q -k "(capture and (sc28 or sc23)) or sc28_8"`; regression `PY -m pytest tests/test_evals.py tests/test_reading_stages_unchanged.py -q` |
| SL-05 | FR-05, FR-30, FR-28/FR-33 (capture dry run); SC-04 (+V1 – V5 capture half), SC-01-V2, SC-01-V4, SC-18.1, .1a, .2, SC-25.1 – .2; summary keys `stages`/`ran`/`not_run`/`missing` + reasons (allowlisted here) | SL-04 | `evals/run.py` (`vision_only`, `load_config(vision_only)`, model filtering, dry-run capture lines after CH-3's, printed only when `capture_stages` or `vision_only` is true — an unflagged synthetic dry run prints exactly CH-3's lines); `evals/stages/capture.py` failure paths and the `load_fail` index; `evals/stages/estimate.py` (P11); `evals/report.py` (stage status counts in `summary`/`report.md`, `allowed_keys`, `previous_run` skips vision-only); tests in `tests/test_stage_replay_capture.py` (`sc04`, `vision_only`, `case_error`, `dry_run`) and `tests/test_stage_replay_replay.py` (`sc25 and capture`) | `PY -m pytest tests/test_stage_replay_capture.py -q -k "sc04 or sc18 or vision_only or case_error or dry_run"` (SC-18.1/.1a/.2 test names contain `sc18`); `PY -m pytest tests/test_stage_replay_replay.py -q -k "sc25 and capture"`; regression `PY -m pytest tests/test_evals.py -q` |
| SL-06 | FR-13, FR-14, FR-22, FR-24 (capture half); SC-09, SC-10.3 – .6, SC-06-V3; scorecard summary keys | SL-05 | `evals/stages/measures.py` (reader, fidelity, final); `evals/stages/report.py` (scorecard, vision-candidate tables); `evals/report.py` (`rebuild` hook reading `stage-measures.jsonl`, scorecard allowlist entries); `tests/stage_replay_data/fidelity/**` (≥1 good + ≥1 defect per parser; spans with 90°/180° and scale); `tests/test_stage_replay_measures.py` (`sc09`, `sc10`, `vision_candidates`) | `PY -m pytest tests/test_stage_replay_measures.py -q -k "sc09 or sc10 or vision_candidates"`; regression `PY -m pytest tests/test_evals.py tests/test_eval_tasks.py -q` |
| SL-07 | FR-16, FR-17, FR-18, FR-19 (capture half), FR-23; SC-11.1 – .3, .7, SC-11-V1, SC-12 (+V1), SC-14 | SL-06 | `evals/stages/measures.py` (shared page/handoff, engine, shadow, boundary, where-to-look); `evals/stages/report.py` (where-to-look); `tests/test_stage_replay_measures.py` (`sc11_capture`, `sc12`, `sc14`) | `PY -m pytest tests/test_stage_replay_measures.py -q -k "sc11_capture or sc12 or sc14"`; regression `PY -m pytest tests/test_evals.py tests/test_reading_stages_shadow.py -q` |
| SL-08 | FR-06 (code stages), FR-07 (code), FR-09, FR-10, FR-11, FR-12, FR-21, FR-27, FR-28/FR-33 (replay), FR-31 (replay ack), FR-34, FR-36 (replay); SC-05, SC-07 (+V1), SC-08, SC-10.7, SC-11.4 – .6, .8, SC-17, SC-18.3 (code stages), SC-20, SC-21, SC-25.3, SC-26, SC-28.1, .2, .4 – .7 (replay half); P9.3 identity checkpoint (first test, STOP on failure); replay summary keys | SL-07 | `evals/replay.py`; `evals/stages/chain.py`, `recompute.py`, `abtest.py`; `evals/stages/report.py` (A/B, FR-34 sentence, `stage_decision`); `evals/report.py` (`previous_run` skips replays and known-good runs, `stage_run`, `STATUSES` += `replayed`, `not_scored`, allowlist/`ENUM_VALUES` for replay keys, `STAGE_VERSION_LABELS` and the `stage_versions` walk rule in `check_summary`); `tests/test_stage_replay_replay.py` (all but `reasoning`, `sc22`); `tests/test_stage_replay_measures.py` (`sc11_replay`); `tests/test_stage_replay_privacy.py` (`replay and sc28`) | `PY -m pytest tests/test_stage_replay_replay.py -q -k "not reasoning and not sc22"`; `PY -m pytest tests/test_stage_replay_measures.py -q -k sc11_replay`; `PY -m pytest tests/test_stage_replay_privacy.py -q -k "replay and sc28"`; regression `PY -m pytest tests/test_evals.py tests/test_stage_replay_capture.py -q` |
| SL-09 | FR-06 (reasoning), FR-07, FR-08, FR-20, FR-24 (reasoning half); SC-06 (+V1, V2), SC-13, SC-18.3 (reasoning), SC-22. First checkpoint (STOP on failure, R-1): a seeded extraction of FX-SUB cases with the same stub replies gives the capture's `final` and byte-equal request bodies | SL-08 | `evals/stages/seed.py`; `evals/replay.py` (reasoning path, guard); `evals/run.py` (`known_good`, P9a); `evals/stages/truth.py` (known-good replies, text-PDF truth substitution for pages in the mismatch set; `sc13` runs on FX-SUB plus every case in P6's pin file (today `f2ecd79187d36774`, which FX-SUB does not contain; ids read from the pin, not hard-coded) and asserts the pinned pages are read from truth, the other text-PDF pages from the text layer, and zero extraction/converter errors on all, so the substitution branch is exercised); `evals/report.py` (`decision_rows` drops `@known-good`); `tests/test_stage_replay_replay.py` (`reasoning`, `sc22`); `tests/test_stage_replay_measures.py` (`sc13`) | `PY -m pytest tests/test_stage_replay_replay.py -q -k "reasoning or sc22"`; `PY -m pytest tests/test_stage_replay_measures.py -q -k sc13`; regression `PY -m pytest tests/test_evals.py tests/test_extraction.py -q` |
| SL-10 | FR-25, FR-31, FR-35; SC-15, SC-23, SC-27, CK-PRIV | SL-09 | `evals/stages/report.py` and `evals/report.py` (the `unlabelled` rule for values read from `stages.json`/`run.json`; no new keys); `tests/test_stage_replay_privacy.py` (`sc15`, `sc23`, `sc27`, `ck_priv`) | `PY -m pytest tests/test_stage_replay_privacy.py -q -k "sc15 or sc23 or sc27 or ck_priv"`; regression `PY -m pytest tests/test_evals.py -q -k summary` |
| SL-11 | FR-26, FR-32; SC-16 (+V1 – V3), SC-24, SC-08.5/.8 end to end | SL-10 | `evals/intake.py` `withdraw` (P12), `now()`; `tests/test_stage_replay_privacy.py` (`sc16`, `sc24`) | `PY -m pytest tests/test_stage_replay_privacy.py -q -k "sc16 or sc24"`; regression `PY -m pytest tests/test_evals.py -q -k "intake or withdraw"`; `PY -m pytest tests/test_stage_replay_replay.py -q -k sc08` |
| SL-12 | FR-29; CK-DOCS.1 – .4 | SL-11 | `docs/evals.md` (P13 section), `evals/README.md` (commands; `.runtime\synthetic-corpus` examples kept, one FR-36 sentence), `docs/open-work.md` (item 2 removed, unbuilt parts kept; hunk rule of P13); `tests/test_stage_replay_docs.py` | `PY -m pytest tests/test_stage_replay_docs.py -q`; `grep -rhoE 'docs/[a-z-]+\.md "[^"]+"' evals \| sort -u` — each heading exists; `git diff docs/open-work.md` shows only item 2's change (plus any pre-existing user hunks, untouched) |
| SL-15 | FR-25 (complementary suppression), FR-09 (second exception), FR-29 (doc lines); SC-15.4, SC-15.6, SC-08.9 (E3) | SL-14 (review fixes, progress.yaml) | `evals/report.py` (`summary` replay-run `status`+`replay` group, `check_summary` shown-group check), `evals/stages/report.py` (`stage_summary`, `ab_summary`, `scorecard_summary` incl. whole `shadow`, `replay_summary` groups); `evals/replay.py`/`evals/stages/seed.py`/`evals/run.py` (reasoning replay: gone original → `missing: original_absent`); `docs/evals.md` ("Stage capture and replay": the FR-09 table row's "the one exception" → two, the `reasoning` row's Reads gains "and the case's original (a read-only copy in a temporary workspace)", and the summary paragraph's "the total beside it still shows" → the group rule), `docs/open-work.md` (item 2's leftovers gain: complementary suppression of the pre-existing summary groups, new cells derivable from the pre-existing exact counts `runs`, `cases`, a capture's `status`, `failures`, and differencing across runs); `tests/test_stage_replay_privacy.py` (`sc15`), `tests/test_stage_replay_replay.py` (`sc08`), and the summary-shape assertions in `tests/test_stage_replay_capture.py`, `tests/test_stage_replay_measures.py`, `tests/test_stage_replay_replay.py` | `PY -m pytest tests/test_stage_replay_privacy.py -q -k sc15`; `PY -m pytest tests/test_stage_replay_replay.py -q -k sc08`; `PY -m pytest tests/test_stage_replay_docs.py -q`; regression `PY -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py -q`; regression `PY -m pytest tests/test_evals.py -q` |

Slice notes:
- Every slice's tests use `tmp_path` corpora only; markers per FX-MARK; `local_model`/`recording_model` stubs only.
- SL-04 keeps the existing tests' expectations: capture dry-run lines (SL-05) are appended after every existing echo line,
  and only in a flagged dry run (route-back E2); existing
  synthetic-corpus tests now capture (marked corpus), which adds files under `results/<id>/stages/` and
  `stage-measures.jsonl` only.
- SL-08 – SL-09 patch stage functions with `monkeypatch` only inside the replay call (contract "Doubles"); the `pdf`
  replay calls `pdf_reader.worker` in-process, so the extractor patch reaches it.
- **SC-28 tests (`tests/test_stage_replay_privacy.py`).** A fake checkout `repo = tmp_path / "repo"` (with `tests/` and
  `.runtime/` folders) is passed as `repo_root` to `run`/`replay`/`check_placement`; nothing touches the real checkout
  except SC-28.8. Every "refused" check is C-REFUSE plus C-TREE of `repo` unchanged. Names carry the step and the half:
  - SL-03 unit level, `test_boundary_placement_*`: a table over (given path, real path, marked) covering outside;
    `.runtime/` marked (allowed); `.runtime/` unmarked; `tests/` marked; repo-inside symlink → outside corpus; symlink
    elsewhere in the repo → `.runtime/` corpus; `results/` → `repo/tests/out`; a `.runtime` that is itself a symlink;
    and `ArtifactWriter` refusing a `stages/` symlink that leaves the run folder.
  - SL-04 / SL-08 (one test per half, `test_sc28_<n>_capture_*` / `test_sc28_<n>_replay_*`): **.1** FX-SUB through a
    symlink `repo/link-corpus`; **.2** `stages/<enc(v)>/<case>` → `tmp_path/outside` (stays empty, artifact
    `missing: write_failed`, grades unchanged); **.4** `shutil.copytree` of FX-SYN to `repo/.runtime/synthetic-corpus`,
    run with `case_ids` = FX-SUB's ids (the step needs the marked corpus at that path, not all 68 cases): capture and
    replay succeed, every new file is under `results/<run_id>/`, C-TREE of `repo` minus that folder unchanged; **.5** the
    same copy at `repo/tests/synthetic-corpus` refused; **.6** FX-DON copied to `repo/tests/donated-corpus` and
    `repo/.runtime/donated-corpus`, both refused (replay half with `private=True`, so the refusal is the placement's);
    **.7** the step-4 copy with `results/` replaced by a symlink to `repo/tests/out`: capture refused with
    `repo/tests/out` left empty; replay half with the baseline run moved into `repo/tests/out` first (P9.1 needs the
    run's real parent to be the real `corpus.root/results`), refused, C-TREE of `repo/tests/out` unchanged. Replay halves
    use a baseline captured outside the fake repo and copied in (`copytree(symlinks=True)`) before the link or move.
    Every refusal in .1 and .4 – .7 also asserts the P10 placement message, so a refusal for another reason (no
    `run.json`, missing `--private`) cannot pass the test. Symlink tests skip where the OS refuses symlinks.
  - SL-04 `test_sc28_8_runtime_ignored`: in the real checkout (`Path(evals.__file__).resolve().parent.parent`),
    `git check-ignore -q .runtime/synthetic-corpus` exits 0; skipped when `git` is missing or the tree is not a work tree.
    It reads only `.gitignore` rules; no corpus is created there.
  - .3 (Windows letter case) runs only on Windows, checked at validation.
- **P-E, planting SC-11's extraction defect at capture.** The app reads a PDF in a child process, which no
  `monkeypatch` reaches. FX-PDF-E is therefore a fixture, not a patch: a copy of one synthetic aligned text-PDF case whose
  `original.pdf` is rewritten by `evals.synthetic.write_layout_pdf` without one item (its `truth.json` keeps that line),
  so the truth line is absent from the extraction. Converter (C), engine (G) and handoff (H) defects run in the parent
  process and are planted by `monkeypatch` of `page_converters.convert_layout`, the table engine and
  `layout_context.project_page` as the contract says. In SC-11.4 (`pdf` replay, E only) the patch is on the in-process
  `pdf_reader.worker`'s text extraction.

## Final verification
After SL-15, once, on the final tree:
```
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py tests/test_stage_replay_privacy.py tests/test_stage_replay_docs.py tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py -q
```
Before SL-01 the implement orchestrator runs the first command on START_HEAD `d20e91e` and records failing test ids in
`plans/stage-replay-evals/baseline-failures.txt`; those are the only accepted failures. SC-19 checks:
`git diff --stat d20e91e -- tests/test_reading_stages_unchanged.py tests/reading_stages_baseline.py tests/reading_stages_data/`
empty; `git diff d20e91e -- evals/decision.py` empty; `git diff d20e91e -- src` touches only `models/model_client.py`
(H1); `git diff d20e91e -- tests/test_evals.py tests/test_eval_tasks.py` has no removed or changed `assert` line;
`git diff <SL-01 commit> -- tests/stage_replay_data/ch` is empty. CK-DOCS.4 and SC-28.3 (Windows) are
checked at validation (CK-DOCS.4 also reviews SL-12's `docs/open-work.md` diff).

## Requirements & scenarios coverage matrix
| Req | Slices | Scenarios / checks |
|---|---|---|
| FR-01 | SL-03, SL-04 | SC-01.2 – .7, V1, V3, V5 |
| FR-02 | SL-03, SL-04 | SC-01.2, .8, SC-17-V1 (index split), SC-15 |
| FR-03 | SL-04 | SC-01.1, SC-02, CH-1 |
| FR-04 | SL-02 | SC-02.5, SC-03 (+V1, V2), CK-MARK |
| FR-05 | SL-03, SL-05 | SC-04 (+V1 – V5), SC-28.2 |
| FR-06 | SL-08, SL-09 | SC-05, SC-06, SC-11.4 – .6, .8 |
| FR-07 | SL-08, SL-09 | SC-05.4, SC-06.1, SC-11.4, SC-22 |
| FR-08 | SL-09 | SC-06.2, V1, V2, SC-07 |
| FR-09 | SL-08, SL-11, SL-15 | SC-08 (.9: SL-15), SC-11.8, SC-20.5, .6 |
| FR-10 | SL-08 | SC-05.3, SC-07, SC-11.8 |
| FR-11 | SL-08 | SC-05.2, .3, .6, SC-06.5, SC-20 |
| FR-12 | SL-04, SL-08 | SC-01.2, .9; replay run indexes (SC-20) |
| FR-13 | SL-06 | SC-09 |
| FR-14 | SL-06 | SC-10.3 – .5 |
| FR-15 | SL-02 | SC-10.1 – .2, CK-TRUTH, CH-4; P6 mismatch pin |
| FR-16 | SL-07 | SC-11.2, .3, .7 |
| FR-17 | SL-07 | SC-12.1, .3, .4, CH-2 |
| FR-18 | SL-07 | SC-12.2, .5, V1 |
| FR-19 | SL-07, SL-08 | SC-11.1, .4 – .6, V1 (amount lines only; P6 known mismatch adds none) |
| FR-20 | SL-09 | SC-13 (text-PDF truth substitution, P9a) |
| FR-21 | SL-08 | SC-05.3, .5, SC-17.3 |
| FR-22 | SL-06, SL-08 | SC-10.3, .5 – .7 |
| FR-23 | SL-07 | SC-14, SC-11-V1 |
| FR-24 | SL-06, SL-09 | SC-06.3, SC-06-V3 |
| FR-25 | SL-06 – SL-10, SL-15 | SC-15 (.4, .6: SL-15), SC-07.2, SC-14.5, SC-21 |
| FR-26 | SL-11 | SC-16 |
| FR-27 | SL-08 | SC-17 |
| FR-28 | SL-05, SL-08, SL-09 | SC-18 |
| FR-29 | SL-12, SL-15 | CK-DOCS.1 – .4 |
| FR-30 | SL-05 | SC-01-V4, SC-12-V1, SC-18.2 |
| FR-31 | SL-04, SL-08, SL-10 | SC-23, CK-PRIV.3 |
| FR-32 | SL-11 | SC-24 |
| FR-33 | SL-05, SL-08 | SC-25 |
| FR-34 | SL-08 | SC-26 |
| FR-35 | SL-10 | SC-27 |
| FR-36 | SL-03, SL-04, SL-08 | SC-28.1 – .8 (.3 at validation), CK-PRIV.1 |
| Invariants / SC-19 | all; Final verification | SC-19, SC-22, SC-28 |
| Errors section | SL-05, SL-08, SL-11 | SC-20, SC-21, SC-24 |

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Unit** (no store, no model): encoding, writer, index schema, fidelity fixtures (SC-09), measures on hand-built inputs,
  summary rules (SC-15.4 – .5, SC-27).
- **Integration** (real `evals.run`/`evals.replay` over `tmp_path` corpora through the real app pipeline, `local_model`
  or `recording_model` stubs): SC-01 – SC-08, SC-10 – SC-14, SC-16 – SC-26, SC-28. FX-CAP is made once per module with
  `repeat=2` on FX-SUB and copied into each test's `tmp_path` (`shutil.copytree(symlinks=True)`). FX-CAP-F (P9.3's
  identity checkpoint) is FX-SUB + FX-REG (all four `formats`) + FX-MX + FX-SC3 (`v7-lines`), `repeat=1`.
- **Nondeterminism:** models stubbed; run ids/timestamps shape-only; latency non-negative; FR-32 boundary via
  `intake.now` patch; tokens only where the stub reports `timings`.
- **Final-state oracle:** C-TREE (sorted path + sha256 of every file) before/after for every "nothing written" and
  "baseline unchanged" claim; `stages.json` validated by the schema model; summary by `check_summary` plus marker scans;
  request logs (C-REQ) from the stub; result lines compared after the contract's strip rules against CH-1 or a no-capture
  run.
- **Characterization:** CH files written by SL-01 before any `evals/` change and never regenerated.
- No UI and no browser tests (the app is unchanged).

## Risks, unresolved decisions, alternatives
- **R-1 Seeding extraction from a saved reading (P9.4).** `publish` checks previews and hashes; the plan runs the
  no-model reader child to make them. If `publish` still refuses a captured reading for a case kind (e.g. image PDFs),
  SL-09's first checkpoint fails and the implementer STOPs; the fallback (to bring to the human, not to take silently) is
  writing the parse row as test fixtures do (`UPDATE parse_runs SET status='succeeded', result_json=?`).
- **R-2 Test time.** Every synthetic run now captures; FX-CAP is module-scoped and FX-SUB is small. If `test_evals.py`
  slows by more than ~30%, SL-04 reports it; no test is skipped for speed.
- **R-3 Measure definitions** (P7) are plan-level choices where the spec names a measure but not its formula (e.g. text
  missing = reply tokens absent from the parse; boundary per truth line with an amount). Fixtures state expected counts
  from the planted defect, not from a run.
- **R-4 Known-good text-PDF pages** use the case's own text-layer reading where it equals truth and the truth lines
  where it does not (P9a; human decision "Keep printed truth"). A substituted page keeps the PDF's layout (positions,
  layout lines, printed tables), so its engine input mixes truth lines with pdfium's positioned lines; the engine and
  later counts on that page measure the stages after a known-good reading, not pdfium's line grouping. The text-layer
  difference is never hidden: capture runs report it as a `pdf_extraction` reader error, and P6's pinned mismatch set
  fails SL-02's `truth` test on any drift (exact equality, so a different pypdfium2 build, e.g. on Windows, may need a
  deliberate pin update). If the substitution reveals a page whose truth lines `complete_pdf` cannot turn into a valid
  `PDFResult`, or on which `embedded_tables` raises (`pdf_table_ambiguous`) where the text-layer reading did not, SL-09
  STOPs and reports it rather than counting the changed tables as later-stage errors.
- **R-5 Interpretation of FR-31 + FR-27:** on an unmarked corpus the tuned-case refusal keeps `evals.run`'s wording but
  gives a count instead of case ids; on a marked corpus the message is exactly `evals.run`'s.
- **R-6 `+` in replay variant names.** `LABEL` allows `+` in capture names, so a pair name is never parsed: the mapping
  to its baseline variant is always `run.json` `candidates[i]["baseline_variant"]` (P9.2).
- **Alternatives rejected:** a separate capture command (the spec puts capture in `evals.run`); storing measures only in
  `stages.json` (withdrawal and rebuild already work on `results.jsonl`); a registry of stage variants (out of scope, OD-2).
- **New dependencies:** none.
