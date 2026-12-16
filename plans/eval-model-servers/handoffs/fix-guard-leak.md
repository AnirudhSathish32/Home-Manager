---
slice: fix-guard-leak
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9983985
end_head: COMMIT_PLACEHOLDER
commit: COMMIT_PLACEHOLDER
changed_files:
  - tests/test_eval_model_servers_config.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_eval_model_servers_config.py tests/test_items.py   # BEFORE the fix"
    exit_code: 1
    result: "1 failed (test_items::test_fetch_refuses_plain_http_and_non_public_addresses, GuardError), 100 passed"
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py -q"
    exit_code: 0
    result: "85 passed"
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_eval_model_servers_config.py tests/test_items.py   # AFTER the fix"
    exit_code: 0
    result: "101 passed"
  - command: "one-off scratch pytest plugin (-p guardprobe, not committed) printing evals.guard._guard['installed'] at sessionfinish after test_eval_model_servers_config.py"
    exit_code: 0
    result: "GUARD_INSTALLED= False; 85 passed"
escalations: []
---

# fix-guard-leak

`test_sc01_5_and_sc19_4_todays_example_config_dry_runs_print_exactly_ch3_in_both_runners` called `eval_run.main` and `task_runner.main` with `--dry-run`. Both install the
process-wide network guard (an unremovable audit hook), so every later test in the process ran under it (`tests/test_items.py` failed with `GuardError`).

Fix: the test takes `monkeypatch` and replaces `install_network_guard` on `evals.run` and `evals.tasks.runner` with a no-op, as `contacts` and `test_stage_replay_capture.py` do.
Assertions are unchanged, so the test still proves both dry runs print exactly CH-3 and write nothing. No application code changed. The scratch probe plugin was deleted.
