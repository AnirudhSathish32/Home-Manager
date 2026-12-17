```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: f2d75c1
end_head: 68f7ebc
commit: 68f7ebc
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py -q -k \"encoding or writer or index or request_body\""
    exit_code: 0          # 100 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k boundary"
    exit_code: 0          # 27 passed, 7 deselected
  - command: ".venv/bin/python -m pytest tests/test_sampling.py tests/test_reading_stages_unchanged.py tests/test_reading_stages_leaks.py -q"
    exit_code: 0          # 59 passed, 2 warnings, 288 s (run after the last code edit)
  - command: ".venv/bin/python -m ruff check evals/stages tests/test_stage_replay_capture.py tests/test_stage_replay_privacy.py src/home_manager/models/model_client.py"
    exit_code: 0
escalations: []
```

## What changed
- **H1** `src/home_manager/models/model_client.py`: `_record_attempt(..., body=None)` adds `"request_body": body` (the exact bytes `_exchange` wrote to the socket) to the attempt dict; `_exchange` passes `body`. Three lines, nothing persisted. `test_reading_stages_unchanged.py` and `test_sampling.py` pass unedited.
- `evals/stages/paths.py`: `enc`/`dec` (strict inverse: `dec` refuses any name `enc` would not make, e.g. lower-case hex, `v-a.b`), `MAX_ENCODED = 120`, `check_variants(variants)` (ValueError, names no variant), `artifact_json` (sorted keys, compact, UTF-8), `under`, `repository_root()`, `check_placement(corpus, run_folder, repo_root=None)` (P10 steps 1-4, one `ValueError` message from `PLACEMENT_MESSAGE`; path rules are evaluated before `corpus.synthetic` is read, so an in-checkout corpus without `corpus.json` is refused on the path alone), `Written(status, reason, bytes, file)` and `ArtifactWriter(run_folder, prefix="")` with `write`, `write_json`, `scoped(prefix)`.
- `evals/stages/index.py`: pydantic `StageIndex` (P4, `extra="forbid"`; alias `schema` and `from`), `STAGES`, `STATUSES`, `NOT_RUN_REASONS`, `MISSING_REASONS`, `MODES`, `combine(units)`, `dumps`, `load`, `statuses(path)`.
- Tests: `tests/test_stage_replay_capture.py` (new: `encoding`, `writer`, `index`, `request_body`) and `tests/test_stage_replay_privacy.py` (`test_boundary_*`: placement table incl. `.runtime` symlink, symlink variants, `results/` symlink both ways, repo-inside-corpus, default checkout, and the writer refusing a `stages/` symlink).

## Interface notes for SL-04 and later (what actually exists)
- `ArtifactWriter.write(rel, bytes)` / `write_json(rel, value)` never raise. `rel` is relative to the run folder (or to the scope prefix); a `Written.file` is relative to the writer's scope, so `writer.scoped(f"stages/{enc(v)}/{case}/{i}")` gives index-relative `file` values directly. Oversize (`> 16 MiB`) is `missing/too_large` and nothing is written; exactly 16 MiB is saved. Rejected rel paths (absolute, `..`, `:`/`\` in a part, empty) and a folder that is or links outside the run folder are `missing/write_failed`; the run folder must already exist. It writes through `os.replace` looked up as `paths.os.replace` at call time, so `monkeypatch.setattr(paths.os, "replace", ...)` is the write-failure double. `PurePosixPath` normalises `a/./b` and `a//b` to in-folder paths (accepted).
- `stages.json` is written key-sorted (`artifact_json`), so file order is alphabetical. `StageIndex` therefore accepts `stages` in any order and re-orders to chain order; it requires all seven stages once. A stage entry's `units` may be empty (then status/reason are free but must agree: `ran` has no reason, `not_run`/`missing` have one from their own enum); with units, the stage's status/reason must equal `combine(units)` (missing first, else ran, else not_run, reason of the first unit with that status). Per-document stages use `unit: null`.
- `StageIndex.model_validate(...)`; write with `index.dumps(model)`; unit key `from` is `StageUnit.from_run` (alias `from`). `versions` has `reader, parser, shared_page, engine, handoff, extraction`.
- `statuses(path)` returns `None` for an absent file (the report treats that as `index_write_failed`), raises `ValueError("Not a stage index.")` for an unparsable file or a bad stage status/reason, and otherwise `{stage: {"status", "reason", "version"}}` (raw version string or None; `reasoning` and `final` take `versions.extraction`). It deliberately ignores units, sampling, identity and transforms (SC-15), so it does not validate them.
- `check_placement` takes `corpus.given` (already added in SL-02) and `corpus.synthetic`; `repo_root` may be a str or Path. Allowed in-checkout corpus: marked, really under `<repo>/.runtime`, and (when given under the checkout) given under `<repo>/.runtime`. A corpus that is exactly `<repo>/.runtime` counts as under it (spec "equal to X or a descendant").

## Notes
- `plans/stage-replay-evals/progress.yaml` is modified by the orchestrator and was left out of the commit.
- Pre-existing: nothing else touched. No change to `evals/run.py`, `evals/report.py`, or the CH files.
