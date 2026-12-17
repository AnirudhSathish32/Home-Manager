```yaml
slice: SL-16
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 6a2ab61
end_head: 0726dd5
commit: 0726dd5
changed_files:
  - evals/stages/chain.py
  - evals/replay.py
  - evals/report.py
  - tests/test_stage_replay_replay.py
  - tests/test_stage_replay_privacy.py
checks:
  - {command: "pytest tests/test_stage_replay_replay.py -q", exit_code: 0, note: "80 passed"}
  - {command: "pytest tests/test_stage_replay_privacy.py tests/test_stage_replay_docs.py -q", exit_code: 0, note: "115 passed (after the helper fix below)"}
  - {command: "pytest tests/test_stage_replay_capture.py -q", exit_code: 0, note: "142 passed"}
  - {command: "pytest tests/test_stage_replay_measures.py -q", exit_code: 0, note: "82 passed"}
  - {command: "pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_table_finder_sites.py -q", exit_code: 0, note: "113 passed"}
  - {command: "ruff check evals tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py", exit_code: 0}
escalations: []
```

# SL-16: fixes for code review round 2

| Finding | Change | Regression test |
|---|---|---|
| R2-1 (MAJOR) an ancestor's `run.json` was opened before the ancestor folder was validated; `run.json` itself was never leaf-checked | `evals/stages/chain.py`: new `contained_run(folder, results)` and `leaf_contained(path, folder)`. For every ancestor (runs after the first), `Chain.__init__` validates first (plain run id, folder not a link, resolved path exactly `<results>/<run id>` and under results, `run.json` not a link and resolving inside the run, a regular file) and only then opens `run.json`; format / `finished_at` / `stages/` are checked after the read as before. `evals/replay.py` `resolve_baseline`: the direct baseline's `run.json` gets the same `leaf_contained` check before it is opened. Messages stay fixed text. | `test_sl16_r2_1_an_ancestor_linked_outside_results_is_refused_before_its_run_json_is_opened` (a spy on `Path.read_text/open/read_bytes` proves the outside run.json is never opened; the outside run is a complete finished copy, so only the order of checks refuses it); `test_sl16_r2_1_an_ancestor_whose_run_json_is_a_link_to_a_file_outside_is_refused_and_never_opened`; `test_sl16_r2_1_a_baseline_whose_run_json_is_a_link_is_refused_and_never_opened` (tests/test_stage_replay_replay.py) |
| R2-2 (MINOR) `check_summary` ran the status+replay group check only `if "replay" in candidate` | `evals/report.py` `new_groups`: a replay run is identified from the summary's top-level `replay_of` / `replay_stage`; for such a run every candidate must hold `replay` (else ValueError) and its status/replay group is validated whole-or-suppressed-together. The old `"replay" in candidate` trigger is kept as well. Non-replay summaries are unchanged. | `test_sl16_r2_2_a_replay_summary_is_known_by_its_own_metadata_and_every_candidate_holds_a_whole_status_replay_group` (tests/test_stage_replay_privacy.py): the exact leak (status `{"replayed": {"suppressed": true}, "not_scored": 5}`, no `replay`) is rejected; a missing `replay`, a half-suppressed pair are rejected; the generated replay summary and a suppressed-together pair pass; a plain-run summary is unaffected |

Fails-before check: with `evals/` stashed back to START_HEAD, all 4 new tests fail; with the fix they pass.

Test-helper note: `summary_built(..., replayed=False)` (tests/test_stage_replay_privacy.py) built a "plain" summary from the replay run's manifest, which still carried `replay_of`, an
artificial state the producer never creates (`rebuild` always passes `ab`/`unscored` for a replay run). It now drops `replay_of` from the manifest copy when `replayed=False`,
so SC-15.6's "outside a replay run" assertions keep testing a real plain summary. No assertion was weakened.

Open issues: none.
