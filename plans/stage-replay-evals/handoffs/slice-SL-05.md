```yaml
slice: SL-05
attempt: 2
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 84b9a9e
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py -q -k 'sc04 or sc18 or vision_only or case_error or dry_run'"
    exit_code: 0     # 22 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q -k 'sc25 and capture'"
    exit_code: 0     # 5 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q"
    exit_code: 0     # 61 passed (116 s); tests/test_evals.py:1338/:1345 pass unchanged
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 1     # extra check, not in the SL-05 row: 196 passed, 1 failed (test_sc02_5, an SL-04 test comparing captured and plain summaries,
                     # which now differ by the new `stages` block); fixed in the test, `-k sc02` rerun: 4 passed, exit 0
escalations: []
```

## Attempt 1 (blocked, `6a648cc`)
Stopped before editing: capture dry-run lines on an implied (synthetic) capture would have broken `tests/test_evals.py:1338/:1345`. Resolved by amendment E2 (lines print only when `capture_stages` or `vision_only` is set), which this attempt follows.

## What attempt 2 built
- `evals/run.py`: `run(..., vision_only=False)` and CLI `--vision-only`; `load_config(path, vision_only=False)` (an empty `reasoning` is accepted only then; the name falls back to the vision id). With `vision_only` every candidate's `reasoning` is set to `""`, so the model lists (`check_server`, `check_connection`, `load_models`, `identity` -> `{}`) leave it out, `pipeline` configures `ReasoningConfig(model="")` (the app's `extract_batch` then returns at once) and each result line gets `details["vision_only"] = True` (status `not_extracted`). `run.json["capture"]["mode"]` is `vision_only`; `CaseCapture(mode=...)`. `vision_only` without capture (an unmarked corpus without `capture_stages`) is a `ValueError` before the guard and before anything is written. The capture dry-run lines print only when `capture_stages or vision_only`, after the existing lines; an unflagged dry run is byte-for-byte what it was (CH-3, `sc18_1a`).
- `evals/stages/estimate.py` (P11): `capture_lines` (stages, "artifact units" = variants x cases x repeats x pages x stages, estimated size or "unknown", model calls: vision about = pages of non-native-PDF cases, reasoning one per variant x case x repeat, 0 when vision-only), `estimate`, `stage_mean` (per stage, the most recent **finished** run that has files of that stage; any stage without one -> "estimated size unknown"; exact `Fraction` arithmetic rounded once).
- `evals/stages/capture.py`: in a `vision_only` capture `reasoning` and `final` with no unit are `not_run: vision_only`; `finish("error", ...)` no longer writes `final` (a case that raised returned no record, so `final` is `missing: not_produced`, per SC-01-V2 "stages after the failure"). Everything else of the failure machinery (write_failed, too_large, index_write_failed, load_fail index, RAW_REPLY_LIMIT) was already SL-04's and is now tested.
- `evals/report.py`: `stage_counts` (reads each result line's `stages.json` only through `stage_index.statuses`; a line with no index, or an unreadable one, counts every stage `missing: index_write_failed`), `summary()` gains per-candidate `stages: {stage: {"ran": c, "not_run": {reason: c}, "missing": {reason: c}}}` (count cells under `MIN_CELL` are `{"suppressed": true}`, zeros left out), `allowed_keys` gets `stages`, `ran`, `not_run`, `missing`, the stage names and every reason; `reasoning` is `null` for a vision-only candidate; `report.md` gets a "**Stage capture**" table per captured candidate; `previous_run` skips `vision_only`/`known_good` runs and a vision-only run has no previous run; a vision-only report prints "Vision-only capture: no model is ranked." instead of `decide()` (a small addition: ranking an all-`not_extracted` run is meaningless; `evals/decision.py` untouched).

## Decisions a reviewer may want to check
- Reasoning/final of an `error` case: `final` is `missing: not_produced`; reader to reasoning stay `ran` because the library already held them when `pipeline` raised (the inbox runs extraction first).
- `stage_counts` treats an unreadable `stages.json` like an absent one (`index_write_failed`); the plan only names the absent case.
- Echo `Stages captured: N folders, M missing (reason: k)` still counts stages, not folders (SL-04 behaviour, now asserted in the SC-04 tests).
- A later replay counting an `index_write_failed` case `missing` (SC-04-V5's last sentence) is not tested here: it needs the replay (SL-08).
- SC-25.3 (parser replay dry run) is SL-08's; only the capture half (`sc25 ... capture`) is here.
- The SL-04 test `test_sc02_5_...` now compares summaries with `without_stages` (the only existing test I changed; it lives in a file SL-05 owns).

## Tests added
`tests/test_stage_replay_capture.py`: `sc04_*` (baseline, write failure for one case, index write failure, V1 x2, V2/V3 at exactly 16 MiB via a patched handoff, V4 raw reply at 1 MiB / +1 via the chunked double), `case_error_*` (a stage that raises; a model that cannot load), `vision_only_*` (stages and zero chat requests, summary/report, `load_config`, config reasoning ignored, unmarked corpus, CLI, diff skipping), `sc18_*`/`dry_run_*` (1a exact CH-3 lines, 1 flagged lines, variants, 2 vision-only, donated corpus). `tests/test_stage_replay_replay.py` (new): `sc25_*` capture tests (formula and "size unknown", size from an earlier run's per-stage means, vision-only 5 stages, most recent finished run per stage, unknown when a stage has no files). No fixture file changed.

## Open issues
None blocking. `docs/evals.md` documents none of this yet (SL-12).
