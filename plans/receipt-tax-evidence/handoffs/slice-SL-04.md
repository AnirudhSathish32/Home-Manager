```yaml
slice: SL-04
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 77cd0acb2c5b332f70df8dd0c1dab06f7dd58647
end_head: 4f877eeda35179644e79d95ca4399eea7565d4fa
commit: 4f877eeda35179644e79d95ca4399eea7565d4fa
changed_files:
  - src/home_manager/app/api.py
  - src/home_manager/finance/family_routing.py
  - src/home_manager/finance/ledger.py
  - tests/test_receipt_tax_evidence.py
checks:
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k 'sc17 or sc23' --tb=short"
    exit_code: 0
    passed: 5
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
    passed: 40
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k 'sc17 or sc23' --tb=short"
    exit_code: 0
    passed: 6
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_splits_coverage.py tests/test_receipt_tax_codes.py tests/test_add_missed_line.py tests/test_family_routing.py"
    exit_code: 0
    passed: 248
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
    passed: 40
  - command: "git diff --check -- src/home_manager/app/api.py src/home_manager/finance/family_routing.py src/home_manager/finance/ledger.py tests/test_receipt_tax_evidence.py"
    exit_code: 0
  - command: "git diff --cached --check -- src/home_manager/app/api.py src/home_manager/finance/family_routing.py src/home_manager/finance/ledger.py tests/test_receipt_tax_evidence.py"
    exit_code: 0
escalations: []
open_issues: []
```

Added tax lines use the existing 32-character lowercase hex form key and an added:<key> reference. Each chain retains its original position after the read rows. Removing a read line preserves its locator and corrections. Coverage holds and releases as the live set changes. Family payloads exclude removed rows.

Six focused cases passed, including mixed lines and restoration of the reading's flags. Both migration runs passed all 40 checks. The requested five-file run passed 248 tests under Node 24.21.0 with two dependency deprecation warnings. Synthetic data only. Full suite and browser checks omitted per scope. Local checkpoint only.
