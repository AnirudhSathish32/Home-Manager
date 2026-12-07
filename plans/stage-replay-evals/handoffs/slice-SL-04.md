```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: d5ebc7c
end_head: a5f86b6
commit: a5f86b6
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py -q -k \"sc01 or sc02\""
    exit_code: 0          # 20 passed, 100 deselected, 122 s
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k \"(capture and (sc28 or sc23)) or sc28_8\""
    exit_code: 0          # 10 passed, 34 deselected, 28 s
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_reading_stages_unchanged.py -q"
    exit_code: 0          # 102 passed, 2 warnings, 415 s (run after the last code edit; only the handoff and the commit came after)
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_capture.py tests/test_stage_replay_privacy.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/stages/capture.py` (new): `CaseCapture(run_folder, variant, case, run_index, identity=, sampling=, reading_format=, mode="capture")`.
  `from_library(manager, attempts)` (called from `pipeline`'s `finally`, before `manager.close()`, never raises) copies reader, parser (+ `parser/reading.json`,
  the exact `result.json` bytes), shared_page, engine, handoff and reasoning artifacts out of the case's library, in-process and with no model.
  `finish(status, record)` writes `final/final.json` and then `stages.json` last, and returns `{stage: (status, reason)}` (all `missing: index_write_failed` when the
  index cannot be written; the case folder is then removed unless it lies outside the run folder). `plain(value)` turns models, dataclasses, enums and decimals into JSON data.
- `evals/run.py`: `run(..., capture_stages=False, repo_root=None)`; `capture = corpus.synthetic or capture_stages`; `check_variants` first, `check_placement(corpus, folder, repo_root)`
  right before the run folder is made (after the dry-run return, so dry runs are unchanged); `run.json["capture"] = {"stages": true, "mode": "capture"}`; one `CaseCapture` per
  variant x case x repeat (also for `load_fail` and `error`, so every result line has an index); `stage-measures.jsonl` gets a stub line `{"run_id","candidate","run_index","case_id","measures":{}}`
  per variant x case x repeat (SL-06 fills `measures`); `run_case(..., capture=None)` and `pipeline(..., attempts, capture=None)`; echo line
  `Stages captured: <n> variant/case/repeat folders, <m> missing (<reason>: k, ...).` after every existing line; on an unmarked corpus with capture the per-case line is `[i/N] <status>`
  and `main()` prints `Done. Run <id>; report and summary are in the corpus's results folder.` (no path); CLI `--capture-stages`. Without capture nothing changes (CH-1 equality tested).
- Tests: `tests/test_stage_replay_capture.py` (`sc01`: 1, 2, 3, 4, 5, 6, 7, 9, V1, V3 regions, V3 mixed/all-scanned PDFs, V5 formats and `compare_schema`, a spans page with boxes, a full 68-case run, a too-long variant name; `sc02`: CH-1 equality plain and
  keep-outputs, flag captures and changes no grade, CLI flag, FX-NOMARK) and `tests/test_stage_replay_privacy.py` (`sc28_1/2/4/5/6/7_capture`, `sc28_8_runtime_ignored`, `sc23_1_capture` x2).

## Decisions and deviations (all local; none changes a requirement)
- **FX-SYN scale.** SC-01.2 – .3 name the full 68 cases at `repeat=2`; the full corpus runs once at `repeat=1` (`test_sc01_a_full_synthetic_corpus_...`, ~70 s) and FX-CAP (`repeat=2`) is FX-SUB, as the plan's test environments say.
- **Stub limits.** FX-SUB's PDF cases have no scripted reasoning replies (the default reply is invalid for extraction), so their `final` is `extract_failed` with two recorded attempts. A successful `ok` capture with `final` and reasoning bytes is tested on the scan receipt with `fx.donated_outputs()` (SC-01.7, V1).
- **`final.json` `review_reasons`** is `result["issues"]` of the extraction (strings) when it is a list, else `[]`; `review_status` is the publication's `review_status`, or the list of its segments' statuses. The plan names no source for the reasons, so SL-06/07 may refine it.
- **Reader file naming.** One kept reply per unit (the app keeps only the successful attempt), so the file is `reader/page-<p>[-region-<r>]-<main|rescue>.txt` of that attempt; a unit with no file is `missing` with `too_large`/`write_failed` from the app's stage record, `too_large` when a transcription attempt's text exceeded `RAW_REPLY_LIMIT`, else `not_produced`.
- **Index shape.** Per-document stage files (`parser/reading.json`, handoff, reasoning, final) are stage units with `unit: null`; a failed reasoning attempt (no reply text) lists only its request file. Engine for a text-PDF runs `table_engine.read_pages(eligible pages, case.info.home_currency)` and `item_tables.read_pages(eligible pages)` once over the document and splits rows by `row.page`; a `spans` photo page with an `eligible` positioned page gets `shadow_engine_rows`.
- **Stage versions.** `versions.reader` is `READING_FORMATS[format]` when the reading has a photo unit, else `PDF_VERSION`; `versions.parser` is the format parser's `VERSION` when it has a photo unit, else `PDF_CONVERTER_VERSION`.
- **CH-1 mask gap (SL-01 baseline, not changed).** `ch1.json`'s `report` keeps the line `Time per document: median 0.5 s, 95th percentile 0.5 s`, which `fx.mask_report` does not mask, so a byte comparison is flaky (0.5 vs 0.6). The SC-02 test masks that one phrase on both sides (`unlatency` in the test module). `ch/*` and `tests/stage_replay_fixtures.py` are untouched. SL-08/SL-10 tests that compare against CH-1 need the same.
- **Pre-existing lint.** `ruff check tests/stage_replay_fixtures.py` reports an import-order error (I001, SL-01's file, not touched here).
- **Docs citation.** `run()`'s docstring cites `docs/evals.md "Stage capture and replay"`, the heading SL-12 creates (P13); until then the citation dangles.
- **R-2 test time.** `tests/test_evals.py` + `tests/test_reading_stages_unchanged.py` took 415 s together now (every synthetic run captures). I have no pre-slice figure for this combination, so I cannot say whether it slowed more than ~30%; the orchestrator can compare with its baseline timing.

## For SL-05 and later
- `CaseCapture.finish` is the single index writer; `from_library` is best effort. SL-05's `vision_only` can pass `mode="vision_only"` and mark `reasoning`/`final` as `not_run: vision_only` before `finish` (stage lists are `self.stages[stage]`, a list of unit dicts); `write_final` returns early when no extraction row exists.
- `run()` already creates a `CaseCapture` for `load_fail` (all stages `missing: not_produced`) and `error` (whatever `from_library` got before the exception).
- SC-01-V2/SC-04 failure tests are SL-05's; the write-failure paths exist (`Written` statuses become stage units; a failed index write counts `index_write_failed`; SC-28.2 tests it).
- `stage-measures.jsonl` lines carry `measures: {}` today; `rebuild` does not read the file yet.
- The photo unit's `image_size` for a region is its bbox size, for a whole image reading `(reading.width, reading.height)`, for a scanned PDF page it is read from `page-N.png`; `transform` is `ImageFrame.of(size, 0, 1.0, bbox origin).to_preview` and `preprocessing.clockwise_rotation` is the reading's own.
