```yaml
slice: SL-13
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 2eb8177
end_head: e9c73c5
commit: e9c73c5
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py -k sl13 -q"
    exit_code: 0   # 24 new regression tests; each failed on START_HEAD's evals/ (checked with the evals/ changes stashed), except the one that pins a fixed refusal text
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py -q"
    exit_code: 0   # 215 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 192 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py tests/test_table_finder_sites.py -q"
    exit_code: 0   # 154 passed
  - command: ".venv/bin/ruff check evals tests/test_stage_replay_*.py"
    exit_code: 0
escalations: []
```

# SL-13: fixes for code review round 1, part A (containment, withdrawal, privacy)

No spec, contract or plan change was needed. Synthetic data only; the full suite was not run.

| Finding | Change | Regression tests (all fail on START_HEAD) |
|---|---|---|
| F1 `Replayed.fail` rmtree without containment | `paths.remove_inside(target, root)`: the folder holding the target must resolve inside the run folder; a link is unlinked, never followed; `recompute.Replayed.fail` uses it. | `test_sl13_f1_a_missing_baseline_index_never_cleans_up_through_a_link_out_of_the_run`, `test_sl13_f1_a_stage_that_raises_never_cleans_up_through_a_link_out_of_the_run` (external non-empty sentinel dirs), `test_sl13_f1_a_stage_folder_that_is_a_link_is_unlinked_and_never_followed` |
| F2 `withdraw` with linked results / run dirs | `intake.results_root`: a `results/` link is resolved once and accepted only when `check_placement` accepts it (else fail, donor pending); deletions use `remove(root, path)` containment against that root. `intake.runs_of`: a linked run, `stages/` or variant folder fails before anything is deleted (`LINK_REFUSAL`, no case id or path), the donor stays pending. | `test_sl13_f2_a_results_folder_that_is_a_link_is_resolved_once_and_withdrawn_from`, `test_sl13_f2_a_results_link_that_placement_refuses_fails_with_the_donor_pending`, `test_sl13_f2_a_linked_run_stages_or_variant_folder_fails_with_the_donor_pending_and_a_retry_completes[run/stages/variant]` |
| F3 chain / unit file / original containment | `StageUnit.file` must match a plain relative name (≤3 parts of `[A-Za-z0-9_.-]`, no `.`/`..` part). `Run.contained` resolves every artifact and index read: a link anywhere on the path means missing (`not_in_chain`; an index that is a link is no index). `Chain.__init__` validates each ancestor like the baseline (id, resolved path is `<results>/<id>`, run format, finished, `stages/`), with a fixed `Refusal`; the first run of a chain is not required to be finished (a replay is measured while it runs). `Chain.resolve` writes only under the destination's resolved path (else `missing: not_in_chain`). `Replayed.step_read`: a PDF original that is a link or resolves outside the case folder is `original_absent`. | `test_sl13_f3_a_unit_file_name_must_be_a_plain_relative_name`, `..._an_index_naming_a_file_outside_its_folder_is_no_index_...`, `..._a_leaf_symlink_artifact_is_missing_...`, `..._an_ancestor_run_that_is_not_a_finished_run_of_this_corpus_refuses_the_replay_...` (format, unfinished, no stages, link out of results, link inside results), `..._a_copy_destination_that_would_leave_the_view_folder_is_never_written`, `..._a_pdf_original_that_is_a_link_out_of_the_case_folder_is_never_read` |
| F4 `add` during a pending withdrawal | `add` refuses a donor in `pending_withdrawals` (tells the user to finish `withdraw`). `withdraw` always unions the recorded ids with the donor's current cases (corpus cases and donor folder) and persists the union to the pending entry. | `test_sl13_f4_a_donor_with_a_pending_withdrawal_is_not_added_to`, `test_sl13_f4_a_case_created_while_the_withdrawal_is_pending_is_removed_by_the_retry` |
| F5 replay status cells | `report.REPLAY_STATUSES = ("replayed", "not_scored")`; `summary` passes those cells through `count_cell` (`{"suppressed": true}` below MIN_CELL). Other statuses and plain-run summaries are unchanged. | `test_sl13_f5_a_one_case_replay_suppresses_its_replay_status_cells_and_the_summary_still_passes` (complete summary `status`, `check_summary`, plain run keeps int counts) |
| F6 private output | `paths.Refusal` (a ValueError that holds only fixed words, counts, stage names, run ids) and `paths.private_message(exc)`: a `Refusal`'s text, else a fixed category message. `evals.run`: the tuned refusal with `--capture-stages` on an unmarked corpus gives the count (a `Refusal`); `main` prints `private_message` on an unmarked corpus with `--capture-stages` (a plain run prints exactly as before). `evals.replay.main` prints `private_message` on any unmarked corpus; its refusals and `Chain`'s are `Refusal`s so `--private` guidance, baseline refusals and placement text stay readable. | `test_sl13_f6_a_tuned_refusal_on_a_donated_corpus_with_capture_stages_gives_a_count_and_no_case_id` (plain run still lists ids), `..._an_error_of_a_run_on_a_donated_corpus_prints_a_fixed_message_...[ValueError/OSError]`, `..._an_error_of_a_replay_on_a_donated_corpus_prints_a_fixed_message_...[ValueError/OSError/GuardError]`, `..._a_replay_refusal_that_holds_only_fixed_words_is_still_printed_on_a_donated_corpus` (control, passes before and after) |

## Judgment calls

- A link at a case's own folder inside `stages/<variant>/` is still unlinked and never followed: the existing `test_sc16_withdrawal_touches_nothing_outside_the_corpus_through_a_link` asserts it, and the link is the only thing of the donor left under `results/`. Links at the run, `stages/` and variant levels fail with the donor pending, as asked.
- A `results/` link is accepted via `check_placement(corpus, resolved_results)`; a link it refuses fails with the donor pending.
- Files changed: `evals/intake.py`, `evals/replay.py`, `evals/report.py`, `evals/run.py`, `evals/stages/{chain,index,paths,recompute}.py`, `tests/test_stage_replay_replay.py`, `tests/test_stage_replay_privacy.py`, this handoff. `plans/stage-replay-evals/progress.yaml` was modified by someone else during the slice and is not in the commit.
