---
slice: fix-guard-leak-r2
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9e25db2
end_head: COMMIT_PLACEHOLDER
commit: COMMIT_PLACEHOLDER
changed_files:
  - tests/test_eval_model_servers_run.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_eval_model_servers_run.py tests/test_items.py   # BEFORE the fix"
    exit_code: 1
    result: "1 failed (test_items::test_fetch_refuses_plain_http_and_non_public_addresses, GuardError), 113 passed"
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -p no:cacheprovider -k 'sc03_documents_1 or sc03_tasks_6'"
    exit_code: 0
    result: "4 passed, 94 deselected (the -k also matches the sibling sc03_documents_1 and sc03_tasks_6 tests)"
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_eval_model_servers_run.py tests/test_items.py   # AFTER the fix"
    exit_code: 0
    result: "114 passed"
escalations: []
---

# fix-guard-leak-r2

Round 1 (e12bc79) stubbed the guard in the config dry-run test. The orchestrator's probe found two more tests that install the process-wide network guard, both in
`tests/test_eval_model_servers_run.py`:

- `test_sc03_documents_1_the_cli_refuses_the_same_config_with_a_nonzero_exit_and_no_run_folder` calls `evals.run.main`.
- `test_sc03_tasks_6_the_cli_refuses_the_same_config_with_a_nonzero_exit_and_no_output_folder` calls `task_runner.main`.

Fix: each test takes `monkeypatch` and replaces `install_network_guard` with a no-op on the module whose `main` it calls. The documents test patches `"evals.run.install_network_guard"` by
string, because that file imports only `main` from `evals.run`, not the module. The tasks test patches `task_runner`, which the file already imports. Assertions are unchanged, so both
tests still prove the CLI refuses the relay-port vision URL with exit 1 and creates no run or output folder. No application code and no other test changed.
