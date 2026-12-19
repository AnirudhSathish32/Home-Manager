```yaml
slice: SL-06
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 8bf32cafabf51c8a88849ade16f689e4b8beb4b9
end_head: c1c406e92fbe8017c16880c976c83935777fec38
commit: c1c406e92fbe8017c16880c976c83935777fec38
changed_files:
  - docs/money.md
  - docs/open-work.md
  - docs/ui.md
  - src/home_manager/finance/family_routing.py
  - src/home_manager/finance/ledger.py
  - tests/test_receipt_tax_evidence.py
checks:
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k family --tb=short"
    exit_code: 0
    outcome: "4 passed, 41 deselected"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
    outcome: "40 passed"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_family_routing.py tests/test_family_ledger.py tests/test_item_paid.py"
    exit_code: 0
    outcome: "69 passed"
  - command: "git diff --cached --check"
    exit_code: 0
    outcome: "Clean"
skipped_checks: ["Full suite excluded by worker scope"]
escalations: []
open_issues: []
```

SC-15 reproduced 1068, 534, 396 and 214 cents in both synthetic libraries. With C pinned at 400, the combined delivery reproduced 1066, 533, 400 and 213 cents. Coverage uses the copied reading as its baseline. No recipient correction history was created. Replacement, zero, missing keys, local rereading and copied legend behavior passed.

Node 24.21.0. Pytest reported two dependency deprecation warnings. The checkpoint removes the obsolete tax limitation from open work. The working copy retains the existing Loop B and research text with the completed Loop A section removed. No push or protected artifact edits.
