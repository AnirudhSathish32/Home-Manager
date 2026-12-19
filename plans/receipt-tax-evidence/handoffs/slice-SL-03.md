```yaml
slice: SL-03
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 1be56bdaab54bc654579bf52614b1a17d214bc8a
end_head: 77cd0acb2c5b332f70df8dd0c1dab06f7dd58647
commit: 77cd0acb2c5b332f70df8dd0c1dab06f7dd58647
changed_files:
  - src/home_manager/app/api.py
  - src/home_manager/finance/ledger.py
  - tests/test_receipt_tax_evidence.py
checks:
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k 'sc08 or sc09 or sc10 or sc20 or sc21 or sc22 or tax_field' --tb=short"
    exit_code: 0
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k sc20 --tb=short"
    exit_code: 0
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_receipt_corrections.py tests/test_receipt_engine_record.py"
    exit_code: 0
  - command: "git diff --check -- src/home_manager/finance/ledger.py src/home_manager/app/api.py tests/test_receipt_tax_evidence.py"
    exit_code: 0
  - command: "git diff --cached --check -- src/home_manager/app/api.py src/home_manager/finance/ledger.py tests/test_receipt_tax_evidence.py"
    exit_code: 0
escalations: []
open_issues: []
```

PATCH validates all submitted fields before saving one history entry per changed field. Replay compares each change with the original reading before resolving coverage. Undo restores the prior applicable version or the current reading. Independent duplicate holds, punctuation, coverage after relabelling and restoration of a synthetic extraction are covered.

The focused checks passed 10 cases and one restore case. All 40 migration, inventory and rewind checks passed. The requested four-file run passed 207 tests under Node 24.21.0 with two dependency deprecation warnings. Full suite and browser checks omitted per scope. Local checkpoint only.
