```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ec34d50
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests, fixtures and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k 'sc09 or sc10 or vision_candidates'"
    exit_code: 0     # 43 passed (95 s), run after the last code edit
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py -q"
    exit_code: 0     # 88 passed (130 s), run after the last code edit (an earlier run failed one test_evals assertion on "side by side" in my report intro; reworded, rerun green)
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_measures.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/stages/measures.py` (new): `fidelity(reply, attempt, format, parsed, frame=None, expected_frame=None)` (FR-13), the reader measures against truth (`photo_page`, text-PDF via `grade_reading` of the extraction's lines; FR-14), `final_measures` (FR-22) and `case_measures(case, stage_folder, line)` which reads a case's artifacts through its `stages.json` and never raises. `tidy` keeps only measure-shaped values.
- `evals/stages/report.py` (new): `read_measures`, `aggregate`, `scorecard_markdown` (`## Per-stage scorecard`: reader photo, reader text-PDF, parser fidelity, shared page / engine / handoff status tables, reasoning and final), `vision_candidates_markdown` (`## Vision candidates at the reading boundary`, only with 2+ variants, "No model is ranked."), `scorecard_summary`, `scorecard_keys`.
- `evals/run.py`: `stage-measures.jsonl` lines now carry `measures` (computed after the result line is built, from the files just written); `results.jsonl` lines untouched.
- `evals/report.py`: `rebuild` reads `stage-measures.jsonl` (capture runs); `summary(..., measures)` adds per-candidate `scorecard`; `markdown(..., measures)` adds the two sections; `allowed_keys` takes `scorecard_keys()`.
- `tests/stage_replay_data/fidelity/<parser>/*.json` (19 fixtures: good + planted defect per parser; spans good at 0/90/180/scale+offset/90+scale+offset, planted wrong rotation, wrong scale, unusable and inverted boxes); `tests/test_stage_replay_measures.py` gains `sc09`, `sc10`, `vision_candidates` (the `truth` tests untouched).

## Measure shapes (for SL-07/08)
Every measure is `{"n": errors, "of": denominator}` or a word `not_checked | unsupported | not_applicable`; `final.latency` is `{"seconds": x}`; `box_overlap` is `{"n": median percent, "of": 100}` (only `RIGHT_MEASURES`, larger is better). A line is `{"reader": {"photo": {...}, "text_pdf": {...}}, "parser": {...}, "final": {...}}`; a group the case has no pages for is absent (parser is absent for a text-PDF-only case). Summed over pages/units by `merged`: any unit `not_checked` makes the whole measure `not_checked`. SL-07 adds `shared_page`, `engine`, ... groups and should add their group keys to `report.GROUPS`, `STAGE_TABLES` and the summary walk (`scorecard_summary` handles `(stage, group)` keys already; it nests only `photo`/`text_pdf` under `reader`).

## Decisions a reviewer may want to check
- **Fixtures.** The plan's fixture shape is extended with optional `parsed` (a stated, planted-defect parse; absent = the current parser's output), `expected_to_preview` (hand-computed frame) and `note`. Defects of a parser that is faithful by construction can only be planted in the parse, so those fixtures carry `parsed`.
- **Fidelity definitions** (plan left them open): tokens are whitespace-split words (multiset); `order` = located reply units minus their longest increasing run; a "row of the reply" is a v7 entry / layout-text or v6 line, or for `spans` a group of usable-box pieces whose centres fall in the first piece's vertical extent; `rows_split` = reply rows whose units land on several parsed lines, `rows_merged` = parsed lines holding several reply rows minus one; `boxes_unusable` = spans pieces `usable()` rejects; `boxes_transformed` = usable pieces whose box differs (abs 1e-6) when mapped by the frame used vs the frame the capture states (the shared page's `positioned.to_preview` vs the index `transform`, which come from one `ImageFrame`, so a live capture reads 0 until a replay or a patched converter changes one).
- **Reader.** Names: `lines_missing/extra`, `out_of_order`, `rows_split/merged`, `money_off_row` (= `amounts_read - amounts_on_row`), `money_wrong/missing`, `text_characters_wrong` (grade_reading distance of characters), `key_lines_wrong` (via `transcription.grade`), `indent_wrong` (rows not right, unknown counts as not right), `cells_wrong`, `boxes_unusable`, `box_overlap` (only spans, truth boxes known, one unit, unrotated transform; else `not_checked`). Text-PDF keeps only the first nine. FX-SYN's text-PDF totals equal the pinned `f2ecd79187d36774` counts (tested).
- **Final.** `wrong_money_values` = checked money fields wrong; `wrong_column_values` = a wrong money field whose value equals another checked money field's answer (not for paystub/bill/investment files: `not_checked`); `citation_failures` = documents (of 1) whose extraction issues mention a citation (the plan names no richer source; SL-07's handoff citation check is separate); `review_flags` from `final.json` `review_status`; a vision-only case's final is `not_applicable`; a case that was not read/extracted counts one processing failure and its field/row measures are `not_checked`.
- **Summary.** `scorecard: {stage: {group?: {measure: {"n", "of", "not_checked", "unsupported", "not_applicable"}}}}`; zero is absent, 1–2 is `{"suppressed": true}` (`count_cell`); latency stays in `timing`. New allowed keys: `scorecard`, `photo`, `text_pdf`, `n`, the three words and the measure names.
- **Report wording.** No causal wording (tested against `caused|cause|root cause|because of|due to|attributed`). Avoided the phrase "side by side" (an existing test_evals assertion on the table-engine comparison).
- `evals.stages.measures` imports `evals.tasks.transcription` lazily (the tasks package imports `evals.report`, which imports the stage report: a cycle otherwise).

## Not done / for later
- Shared page, engine, handoff measures and where-to-look are SL-07; their report tables here show status counts only.
- A/B (`better/worse`) will need the error-versus-right direction: `RIGHT_MEASURES`.
- `docs/evals.md` documents none of this yet (SL-12); code cites `docs/evals.md "Stage capture and replay"`.

## Attempt 2 (fix)

```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e3249ae
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0     # 245 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py -q"
    exit_code: 0     # 88 passed
escalations: []
```

**Failing before the fix (3, all in `tests/test_stage_replay_capture.py`):** `test_sc02_5_…`, `test_sc04_2_…`, `test_sc04_v5_…`. The privacy and replay files were green.

**Cause.** The SL-04 comparison helpers `without_stages` (summary.json) and `without_stage_block` (report.md) removed only the capture-only `stages` counts and the `**Stage capture**` table. SL-06 added two more capture-only outputs built from `stage-measures.jsonl`: the per-candidate `scorecard` in summary.json and the `## Per-stage scorecard` (and, with 2+ variants, `## Vision candidates…`) sections in report.md. An un-captured run has no `stage-measures.jsonl`, so it has neither (SC-02.5). In SC-04 a failed artifact write leaves stages `missing`, so those stages' measures become `not_checked` and the counts differ, as the `stages` counts already legitimately do. The code is right; the test helpers were stale.

**Contract check.** SC-02.1 requires summary equality only for the donated, un-captured run (CH-1), which has no capture and is unaffected. SC-02.5 and SC-04 require unchanged result lines (`results.jsonl`, still compared exactly). SC-04-V5 says `report.md` and `summary.json` count X as `missing: index_write_failed`, i.e. capture counts are expected to change. Nothing requires scorecard equality, so no code change.

**Fix (tests only, `tests/test_stage_replay_capture.py`).** `without_stages` also pops `scorecard`. `without_stage_block` also skips the `## Per-stage scorecard` and `## Vision candidates` sections (to the next `## ` heading). Comments say why. Result lines, all other summary keys and all other report text are still compared exactly.
