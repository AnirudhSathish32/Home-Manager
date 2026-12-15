---
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 7a307ee
end_head: d54ee87
commit: d54ee87
checks:
  - command: ".venv/bin/python -m pytest tests/test_spotting_stages.py -q   # 23 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k sc08_run   # 5 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py tests/test_receipt_layout_task.py -q   # 611 passed, 543 s"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py tests/test_spotting.py -q   # 104 passed (other users of transcription, receipt_layout and the parser)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q   # 92 passed (SL-06 – SL-08's 87 unchanged + 5 new)"
    exit_code: 0
escalations:
  - "SC-16-V1's clause 'the `reader` artifact is saved' cannot hold: capture copies a case's stages out of the app's saved reading, and the app saves none when the reply fails to parse, so a no-loc case has every stage `missing` (`not_produced`). The test asserts what the code does and the rest of V1 (no positioned page, line `parse_fail`, no reply text). Contract and code disagree; the orchestrator decides (see Open issues)."
---

# SL-09 handoff: spotting through capture, replay, grading and the summary

Commit `d54ee87` (code and tests). `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. No existing test was edited. Spec, test contract, plan, `approvals/` and the SL-01 CH captures are untouched. No helper subagent was used. Only synthetic data and loopback doubles; nothing under `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`.

## Changed files
- `evals/stages/capture.py`
  - New optional `Unit.transform`.
  - `unit_entry` builds the P3 frame for `spotting`: `(Ws, Hs) = spotting_sent_size(Wp, Hp)`, `ImageFrame(Ws, Hs, (Wp/Ws, 0, 0, Hp/Hs, ox, oy))`. The index records `preprocessing = {clockwise_rotation, scale: Wp/Ws, image_size: [Ws, Hs]}` and `transform = frame.to_preview`. The unit's `image_size` becomes the sent size and `unit.transform` the frame's six numbers. `spans` and every other format are unchanged (scale 1.0, preview size).
  - `shared_pages` handles `self.reading_format in POSITIONED_FORMATS`. For `spotting` it uses `ImageFrame(*unit.image_size, tuple(unit.transform))` and `FORMAT_PARSERS["spotting"]`.
  - `POSITIONED_FORMATS` is imported from `format_parsers` (no second copy, as SL-02 noted).
- `evals/stages/recompute.py`
  - `unit_objects` sets `unit.transform` from the index entry.
  - `step_shared_page` re-parses for any `POSITIONED_FORMATS` format. The frame comes from the index (`image_size` and `transform`), never from recomputed sizes.
- `evals/layout_grading.py`
  - `CELL_FORMATS`, `POSITION_FORMATS` and `INDENT_FORMATS` gain `spotting`.
  - `HANDWRITING_FORMATS = ("spans",)` is new. `grade_reading` counts handwritten expected, reported and correct only for those formats, so the counts stay 0 for `spotting`. The check keys are unchanged.
- `evals/tasks/receipt_layout.py`
  - `run` maps every cell and piece box of a `spotting` reading from 0–1000 to the drawn image's pixels (`drawn_box`; an unusable box is left as it is), so the overlap compares like with like.
  - The report's handwriting cell is "not reported" unless the table's format is in `HANDWRITING_FORMATS`. The boxes and median-overlap cells are reported for every position format.
  - **Authorized fix:** `sums()` starts its `reported` counts from a fixed dict (`indent_reported`, `cells_reported`, `position_reported`, `passed`, `pieces`, `unusable` at 0) in place of a `defaultdict`, so an all-ungraded candidate (for example all `load_fail`) reports `0 of N` passed and no longer raises `KeyError: 'passed'`. Graded output is identical.
- `evals/tasks/transcription.py:88`: `format in ("spans", "spotting")`.
- `tests/test_spotting_stages.py` (new, 23 tests): `sc15_capture` (6, one of them a frame-mutation check), `sc16_1` – `sc16_8` and `sc16_v1`, `sc17_1` – `sc17_3`, `sc18_1` – `sc18_4`.
- `tests/test_eval_model_servers_run.py`: an `SL-09` section with `sc08_run_1`, `_2`, `_3`, `_5` and the all-ungraded `sums`/report test (5 tests).

## What the tests do
- **SC-15.3, .5 as capture builds the frame:** a drawn grocery receipt (760×1158, sent 1008×1540 after doubling) is run through the real `CaseCapture.unit_entry` and `shared_pages` on a stub `self`, whole and as region 2 at offset `(37, 412)`, and at a 3000 px long side. Each piece's preview box (the page's own `to_preview` applied) is within 1 px of the direct box from its tokens, and (under 1800 px) of the drawn box. The index entry holds the sent size, the scale and the transform. A frame with no scale between the sent image and the preview misses the direct box (mutation check).
- **SC-16:** one documents run of `P` (vision on B `openai`, `reading_format = "spotting"`, reasoning on A) over FX-SUB, `c1` answered with a marked spotting reply and `c2` with a marked no-loc reply, then a parser replay, a `shared_page` replay and an engine replay of it, all inside the server doubles. Checks: .1 versions, `image_size` equal to the PNG B actually received, a transform equal to preview/sent, and the run's identity; .2 the reader bytes; .3 the parser artifact; .4 the positioned page and its boxes; .5 the replayed page deep-equal and no new request on any server; .6 the engine `ran`; .7 the measures; .8 the labels.
- **SC-17:** `receipt_layout.run` with `transcribe` stubbed to return a parse of a spotting reply built from the drawn boxes. Counts for rows, money, indent, cells, alignment, positions; a spans page of the same boxes gives equal counts; the report's handwriting cell is "not reported" for `spotting` and a count for `spans`; a `transcription` table case is `NOT_PRODUCED` for `spotting` as for `spans`, and a `v7-lines` one is graded on tables.
- **SC-18:** `summary.json` passes `check_summary`, `P`'s `reading_format` is `spotting`, no marker or `PRIVATE` text in the summary or the run's terminal output, `allowed_keys()` equals CH-6's set, no list of four numbers anywhere in the summary, and `reading_format: "nope"` is still refused.
- **SC-08.1 – .3 (and the candidate half of .5):** `A` and `P` in a `receipt_layout` task run with `--formats v7-lines,spans`: variants `["A@v7-lines", "A@spans", "P"]`, P's one request a spotting request on B, the variants' requests the `document_transcription` and `document_text_spans` schemas on A, every line and `run.json` entry carrying its format and prompt version. Without `--formats` the candidates are `["A", "P"]`. The ranking half (.4, the rest of .5) is SL-10's.

## Decisions the plan did not settle
- **Where the sent size lives.** For a spotting unit `unit.image_size` is the sent size and `unit.transform` the frame, so `shared_pages` is the same code in capture and replay (replay's `image_size` and `transform` come from the index). The preview size is only used inside `unit_entry`.
- **Handwriting counts are gated in the grader too**, not only in the report cell. Otherwise `spotting` would show 0 reported against N expected in `checks`. For `spans` and every other format nothing changes.
- **SC-16.7 "handwriting `unsupported`":** the stage measures have no handwriting measure for any format, so there is no `HANDWRITING_FORMATS` use in `measures.py`. The test asserts no `handwrit*` key in a spotting unit's measures, and the task report's cell says "not reported". `measures.py` is unchanged (SL-02 did its part).
- **SC-16.8:** the capture's `report.md` says `Reading format: spotting (receipt-vision-spotting-1).` and the parser replay's `report.md` and `summary.json` say `spotting-parser-1`, never `unlabelled`. A capture's `summary.json` holds no reader or parser version (only replays do), so that half is checked on the replay's.
- **SC-18's "FX-MARK in B's model id":** a model id is a plain label, which `summary.json` copies by design (FR-35: `plain_label`, `vision` is in `LABEL_KEYS`), so a marker like `PRIVATE-B-model-1` would appear there. I seeded the id as `paddle-ocr-vl/../PRIVATE-B-model-1`, which `PATHLIKE` turns into `unlabelled`, so C-NOTEXT(`summary.json`) holds. If the orchestrator wants the contract's literal reading (a plain-label marker is refused), `plain_label` would have to change; that is a public contract, so I did not.

## Open issues
- **SC-16-V1 contradicts the code (the one escalation above).** The contract says that for a no-loc reply "`reader` is saved, `parser` failed with the location-token message". Capture reads the app's saved reading (`result.json`) and its kept raw replies; a reply that fails to parse leaves neither, so the case's index has no units and every stage is `missing`/`not_produced` (the same as today for a `v7-lines` or `spans` reply that fails to parse). Saving the raw reply of a failed read would need a change in `src/home_manager/documents/reading_stages.py` or the pipeline, outside this slice. The test (`sc16_v1`) asserts what holds: a `read_failed` line with `failure = "parse_fail"` and the location message (no reply text, no marker), no positioned page and no `shared_page` folder, and the all-`not_produced` index. The orchestrator should either relax SC-16-V1 or plan the change.
- `graders.failure_kind` already returns `parse_fail` for `SPOTTING_NO_LOCATION` (an earlier slice), after the failed-attempts check. The V1 line is `parse_fail` here, so I did not touch `graders.py` (not a SL-09 file).
- The regression run takes about 9 minutes (`test_stage_replay_replay.py` and `test_stage_replay_measures.py`); it is not a hang.
- Not run: the full suite and the `CH5_PORTS` files (`test_eval_model_servers_ch.py`, `_app.py`); nothing this slice touched is in them, and I ran none of those.
