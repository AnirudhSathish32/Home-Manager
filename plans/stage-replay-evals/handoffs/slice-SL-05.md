```yaml
slice: SL-05
result: blocked_needs_decision
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9838fe5
end_head: <this handoff's commit>
commit: <this handoff's commit>   # handoff only, no code
checks: []                        # nothing was run: stopped before any edit
escalations:
  - id: SL05-E1
    kind: plan_vs_repo_contradiction
    summary: Capture dry-run lines on a marked synthetic corpus break two existing assertions in tests/test_evals.py that SL-05 may not edit.
```

## Stopped before implementing
No `evals/` or `tests/` file was changed. The plan and the repository contradict each other on one point that changes what SL-05's dry run may print, so I stopped as instructed.

## The contradiction
SL-05 (plan P5/P11, SC-18.1, SC-25.1) has `run(..., dry_run=True)` on a synthetic corpus print capture lines (stages to capture, artifact count, model calls, size) **after** the existing lines. A synthetic corpus always captures (FR-03), so "synthetic, so capture implied" (SC-18.1) applies with no flag. The plan says "capture lines go after all existing lines" and treats `tests/test_evals.py:454-463` (`said[0]`, `said[2]`, prefix checks) as the only dry-run ordering test. Those two checks survive appended lines. Two other existing tests do not:

- `tests/test_evals.py:1338` `test_a_documents_dry_run_with_formats_counts_vision_calls_without_native_pdf_pages`: `assert said[1:] == [<exactly four lines>]`. It runs on `create_synthetic(...)`, which is marked now (`evals/synthetic.py:600`).
- Same test, `tests/test_evals.py:1345`: `assert said[-1] == "  spans: 68 documents x 2 candidates x 1 repeat, about 76 vision calls"`. The last line would become a capture line.

Both would fail as soon as an implied capture dry run prints anything more. SL-05's regression command (`pytest tests/test_evals.py -q`) is the gate, and SC-19.2 plus my permissions forbid editing `tests/test_evals.py` (only additive new tests are allowed). Two rules of the approved package collide, and no local implementation choice satisfies both.

## Options (need a human or orchestrator decision)
1. **Print capture dry-run lines only when capture is explicit** (`capture_stages=True` or `vision_only=True`, i.e. the CLI flags). Existing tests stay green and no existing assertion changes. The cost is that an implied synthetic capture dry run (`python -m evals.run --corpus <synthetic> --dry-run`) prints nothing about capture, which departs from the letter of SC-18.1 and SC-25.1 ("synthetic, so capture implied"). SC-18/SC-25 tests would pass `capture_stages=True` (a synthetic corpus accepts the flag). **Recommended**: smallest change, keeps CH-3 and the existing tests exact, and the flagged dry run still reports everything FR-28 and FR-33 ask for.
2. **Print them for implied capture too, and amend those two assertions** (`said[1:5]` or `in`, and `said[-1]` becoming a search) in `tests/test_evals.py`. This follows SC-18.1 exactly but needs a plan or contract amendment of SC-19.2 and a permission change for the file.
3. **Print the capture lines but not when `formats` is given.** Arbitrary, so not recommended.

## What I verified (so the next worker does not redo it)
- START_HEAD `9838fe5`; the working tree had only the orchestrator's `plans/stage-replay-evals/progress.yaml` modified (not touched, not committed).
- SL-04's code already holds most of SL-05's failure machinery: `ArtifactWriter` (`write_failed`, `too_large` at 16 MiB), `CaseCapture.finish` (index-write failure removes the folder and returns `index_write_failed`), the `load_fail`/`error` captures in `run()`, and `RAW_REPLY_LIMIT` handling in `find_replies`/`missing_reason`. What is left for SL-05 is: `vision_only` (`load_config`, `run`, `pipeline` with `ReasoningConfig(model="")`, model filtering in `check_server`/`check_connection`/`identity`/`load_models`, `reasoning`/`final` as `not_run: vision_only`, `details["vision_only"]`), `evals/stages/estimate.py` (P11), the dry-run lines, `report.py` (stage counts read through `stage_index.statuses`, an absent `stages.json` counted `missing: index_write_failed`, `allowed_keys` entries for `stages`, `ran`, `not_run`, the stage names and every reason, `reasoning: null`, `previous_run` skipping `capture.mode` `vision_only`/`known_good`), and the tests.
- `app/manager.py` `extract_batch` returns at once when `reasoning_config.model` is empty, so the vision-only pipeline is the existing one with an empty reasoning model, as the plan says.
- `check_server` rejects an empty model (`evals/guard.py:38`), so the reasoning model must be dropped from every model list in vision-only runs.
- Test-design notes for SC-04: simulate a write failure by patching `os.replace` (filtered by destination path: under `stages/`, the case id, and `stages.json` excluded for write_failed or only `stages.json` for index failure). `tests/test_evals.py`'s SC-04 comparison must drop the new `stages` summary key and the new report block, because a failed write legitimately changes those counts.
- SC-01-V2 needs a patch point that raises inside `pipeline`; by then the app's inbox has already run extraction, so `reasoning` artifacts exist and only `final` can be `not_produced`. Decide (and say so in the test) whether `finish("error", None)` should skip `write_final`.
- Time: `tests/test_evals.py` plus `tests/test_reading_stages_unchanged.py` took 415 s in SL-04; expect the SL-05 regression to be similar.
