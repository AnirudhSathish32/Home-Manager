```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 2227cca
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k 'sc15 or sc23 or sc27 or ck_priv'"
    exit_code: 0   # 16 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q -k summary"
    exit_code: 0   # 6 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0   # 351 passed
  - command: ".venv/bin/python -m ruff check evals/report.py evals/stages/report.py tests/test_stage_replay_privacy.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/report.py` (FR-35, no new summary keys): `plain_label(value)` writes a string read from `run.json` only when it is a plain label (`LABEL`, not `PATHLIKE`), else `unlabelled`; None and numbers pass through. `summary()` applies it to the candidate's `vision`, `reasoning` and `quantization` values, to `run_id`, `git`, `extraction_version`, `vision_version`, `started_at`, `finished_at` and `replay_of`. `candidate_keys(manifest)` maps a candidate name that is not a plain label to `unlabelled` (`unlabelled-2`, ... when several), only as the key in the summary; internal lookups still use the real name. Before this, such a value made `check_summary` raise and `rebuild` fail. A run whose labels are plain gets the same bytes (tested on all three runs). `stage_versions` already used `version_label` (SL-08). `rebuild` still reads `stages.json` only through `index.statuses`, so identity, sampling, preprocessing and transform values never reach the summary (SC-27.2 edits them and the summary bytes do not change).
- `evals/stages/report.py`: unchanged (its summary functions already pass counts through `count_cell`).
- `tests/test_stage_replay_privacy.py` (new tests; no existing test touched): a module fixture builds a marked FX-SUB corpus under `corpus-PRIVATE-PATH-7`, with a marker on every photo line, a patched table reader raising a marked message with the corpus path, a capture, a parser replay and a reasoning replay (and what each printed).
  - `sc15`: fixture control (markers are in the artifacts; the one error line holds only `RuntimeError`), then per run: rebuild → `check_summary`, no marker (UTF-8 or JSON-escaped), corpus folder, path, case id, truth line, no hash-like id but a run id/commit label, every string a plain label or allowlisted key, no listed case id; new keys: counts ≥ 3 or `{"suppressed": true}`, only stage names/statuses/reasons/better-worse-same, `replay_of` the baseline's run id, `stage_versions` values in `STAGE_VERSION_LABELS | {unlabelled}`; SC-15.4 (2 suppressed, 3 shown: `replay_summary`, `stage_summary`, `ab_summary`); SC-15.5 (seven injected keys/values each make `check_summary` raise).
  - `sc27`: SC-27.1 (`C:\PRIVATE-PATH\model x`, a spaced model id, a transform list and a path-like quantization put in `stages.json`/`run.json` → `check_summary` passes, none of them in the file, `unlabelled` in their place, every count unchanged), a non-plain candidate name and git label, SC-27.2 (byte-identical summary after bogus sampling/preprocessing/transform edits), and a plain run's summary unchanged by `rebuild`.
  - `ck_priv`: .1 a capture and two replays on a fresh corpus add files only under `results/<run>/`, change nothing that was there, and leave `git status --porcelain` of the checkout as before; .3 the terminal lines of the capture and both replays hold no marker, corpus path, truth line or private text. .2 is SC-28 (SL-05/SL-08). SC-23 tests already existed (SL-05/SL-08) and pass.
- Verified the SC-27 tests fail on the original `evals/report.py` (rebuild raised `not a plain label`).

## Reading of the orchestrator's note (complementary disclosure) — behaviour NOT changed
FR-25 says "every count cell below `MIN_CELL` is suppressed"; SC-15.4 pins a cell of 2 suppressed beside a cell of 3 shown; SC-15 in the spec says "cells under 3 suppressed". Neither FR-25, FR-35, CK-PRIV nor the contract asks for a total, `same` count or any other cell to be hidden when a sibling is suppressed (the existing `table_readers`, `stages` and `strata` groups already show totals beside suppressed cells, and the plan P8 describes `of` as a count cell). So a suppressed `better` of 1 or 2 can be inferred from `of` minus the shown cells. I left it, per the instruction. If the human wants complementary suppression it is a spec change (a new FR) that touches `ab_summary`, `stage_summary` and `replay_summary` together.

## Things a reviewer may want to check
- `plain_label` applies to `run_id` and `replay_of` too: a run id is `YYYYMMDDTHHMMSSffffffZ-xxxxxx` (plain), so nothing changes today.
- A candidate whose real name is not a plain label cannot occur from a normal run (`load_config` and the replay's variant check refuse it); this covers a hand-edited `run.json`, as the spec's SC-27 does.
- `progress.yaml` has an uncommitted orchestrator change that this slice does not touch or stage.
