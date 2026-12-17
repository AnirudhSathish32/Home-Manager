slice: SL-08b
fix: E2
result: ready_for_verification
provider: claudeAgent
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: c3f449f
end_head: 302473b (code); handoff committed after
commit: 302473b
changed_files:
  - tests/test_eval_model_servers_report.py   # one assertion (test_sc23_4)
  - evals/stages/estimate.py                  # capture_lines(..., donated_readings=False)
  - evals/run.py                              # passes donated_readings=donated_readings to capture_lines (one line)
  - tests/test_donate_raw_replies_eval.py     # new test_run_the_dry_run_estimate_counts_no_vision_calls_...
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_report.py tests/test_donate_raw_replies_eval.py tests/test_reading_stages_static.py -q"
    exit_code: 0   # 102 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py -q -k 'estimate or dry or sc18 or sc17 or capture_lines or units'"
    exit_code: 0   # 22 passed (the existing estimate/dry-run tests)
escalations: []

## What changed
1. `test_sc23_4`: `sorted(allowed_keys()) == sorted([*CH6["allowed_keys"], "no_donated_reading"])`, with a comment citing HD-3/E2. Still strict; nothing else in the file touched.
2. `capture_lines` takes `donated_readings` (default False). When true, the vision-call count is 0, so the line reads "about 0 vision calls, about N reasoning calls". Other lines and other modes are unchanged. `run.py` passes the flag through (one line, needed because the estimate had no way to know the mode).
3. New test runs the dry run on the synthetic `src` corpus (has photo cases) for `--donated-readings` (asserts 0 vision calls) and as a normal capture (asserts >0), and that the reasoning part of the line is identical.

No helpers used; no escalations. progress.yaml not staged.
