```yaml
slice: SL-15
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 6c495d3
end_head: COMMIT_PLACEHOLDER
commit: COMMIT_PLACEHOLDER   # the commit holding this handoff; its own hash is in `git log`
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k sc15"
    exit_code: 0   # 8 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q -k sc08"
    exit_code: 0   # 5 passed (sc08_9 fails with the original_absent check removed: status `error`, not `not_scored`)
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 18 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_measures.py -q"
    exit_code: 0   # 224 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q"
    exit_code: 0   # 77 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 79 passed; tests/test_evals.py unchanged
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py tests/test_table_finder_sites.py -q"
    exit_code: 0   # 121 passed
  - command: "grep -rhoE 'docs/[a-z-]+\\.md \"[^\"]+\"' evals | sort -u (each heading looked up in its doc)"
    exit_code: 0   # none missing
  - command: ".venv/bin/ruff check evals/report.py evals/stages/report.py evals/replay.py evals/stages/seed.py tests/test_stage_replay_*.py"
    exit_code: 0
escalations: []
```

# SL-15: complementary suppression (FR-25) and the reasoning replay's second exception (FR-09), E3

No spec, contract or plan change was needed. Synthetic data only; the full suite was not run. `plans/stage-replay-evals/progress.yaml` was modified by
the orchestrator and is not in the commit. The test files were run split by file (the combined capture + replay + measures run takes about 10 minutes).

## What was built

- **Group suppression, where each group is made** (`evals/stages/report.py` holds `holds_suppressed` and `whole_group`; nothing walks a whole summary):
  - `evals.report.stage_summary`: each stage's object.
  - `stages.report.ab_summary`: each measure's object (`better`/`worse`/`same`/`not_comparable`/`of`).
  - `stages.report.scorecard_summary`: each measure's object, then the whole `shadow` stage object (its measures split one denominator).
  - `stages.report.replay_summary`: the `replay` object is one group (so outside a replay run `replay` alone is the group).
  - `evals.report.summary`, replay run (`ab is not None`): every `status` cell is a count cell (before, only `replayed`/`not_scored` were); if `status` or `replay` holds a
    suppressed cell both become `{"suppressed": true}`. A capture or plain run keeps today's exact `status` counts and per-cell rule (`tests/test_evals.py` passes unchanged).
  - `check_summary` calls the new `new_groups(data)`: a shown stage/ab-measure/scorecard-measure/`shadow`/`replay` object that holds a suppressed cell fails; in a replay run
    `status` and `replay` must be both `{"suppressed": true}` once either holds a suppressed cell.
- **Reasoning replay, gone original** (`evals/stages/seed.py`, `evals/replay.py`): new `seed.OriginalAbsent` (`reason original_absent`, `at reasoning`) and
  `seed.check_original(case)`, called in `reasoning_case` after `reasoning_check` and before `run_case` (where the temporary workspace is made), so no request and no workspace.
  Same guard as the `pdf` replay: no original, or one that is a link out of the case's own folder, counts as absent. `reasoning_dry` calls it too, so a dry run counts that case
  as missing. `evals/run.py` needed no change.
- **Docs** (`docs/evals.md` "Stage capture and replay"): the FR-09 table row says "one of the two exceptions"; the `reasoning` row's Reads adds the case's original (a read-only copy in a
  temporary workspace); the gone-original sentence; the summary paragraph states the group rule per key (and replaces "the total beside it still shows"); the `cells_omitted`/`cells_changed`
  handoff measures; a stage's version as a sorted list in `run.json`, the A/B "Stage versions" line and `summary.json`. `docs/open-work.md` item 2 gains three leftovers
  (pre-existing groups' complementary suppression; new cells derivable from `runs`, `cases`, a capture's `status`, `failures`; differencing across runs). No other hunk touched.

## Tests

- `tests/test_stage_replay_privacy.py`: `test_sc15_4_…` rewritten (exact values: `{"incompatible": {"engine": 3}, "missing": {"not_in_chain": 2}}` → `{"suppressed": true}`; 4/3 with `status`
  `{"replayed": 5, "not_scored": 7}` unchanged); new `test_sc15_6_…` (A/B measure 1/3/4, stage ran 5 + write_failed 2, scorecard measure n 2 of 7, `shadow` n 2 of 20, replay-run
  `status` 2/5 with `replay` 5, a reasoning replay's `{"ok": 6, "error": 1}`, shown-unchanged cases, plain-run `status` unchanged, `check_summary` rejecting each shown group holding a
  suppressed cell); `test_sc15_3_…` allows `suppressed` as the only key of a stage or an A/B measure.
- `tests/test_stage_replay_replay.py`: new `test_sc08_9_…` (one original deleted: `missing: original_absent` in that case's index, no `run_case`, no request holding a line only that case's handoff has,
  the others scored, every remaining original byte-identical with mtime unchanged, nothing outside `results/` changed); summary-shape assertions at the old lines 458, 506, 846-847, 1021, 1387-1394 now expect the whole group suppressed
  (one extra case shows a replay with no small cell unchanged).
- `tests/test_stage_replay_capture.py` (old :916, :931, :1090-1091) and `tests/test_stage_replay_measures.py` (:444): the stage/measure objects are `{"suppressed": true}`.
- `tests/test_stage_replay_docs.py` needed no change (it pins no changed text).

## Open issues

None known. Baseline runs captured before SL-14 still make reasoning replays of indented lines incompatible (SL-14's note).
