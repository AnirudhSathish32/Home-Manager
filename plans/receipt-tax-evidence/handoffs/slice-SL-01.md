```yaml
slice: SL-01
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 123270c3551041f10a5edfd31272dc336593a611
end_head: 8431ce325d92ce6e34ef1b7c35fe985b6cfa4724
commit: 8431ce325d92ce6e34ef1b7c35fe985b6cfa4724
changed_files:
  - src/home_manager/app/api.py
  - src/home_manager/documents/extraction.py
  - src/home_manager/finance/ledger.py
  - src/home_manager/library/migrations/087_receipt_tax_evidence.sql
  - tests/receipt_tax_evidence_fixtures.py
  - tests/test_receipt_tax_evidence.py
  - tests/test_migrations.py
  - tests/test_document_split.py
  - tests/test_paystub_split.py
  - tests/test_statement_accounts.py
  - tests/test_receipt_engine_record.py
  - tests/test_planned_bugfixes.py
checks:
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_migrations.py --tb=short"
    exit_code: 1
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_migrations.py::test_087_tax_evidence_preserves_lines_and_splits_before_first_reread --tb=short"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_planned_bugfixes.py::test_an_items_row_is_corrected_survives_reread_and_undoes"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_migrations.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_add_missed_line.py tests/test_receipt_corrections.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line"
    exit_code: 0
  - command: "git diff --cached --check"
    exit_code: 0
escalations: []
open_issues: []
```

Migration 087 preserves reading baselines and duplicate label ordinals. Item marks use the existing correction guard and added-item history. Publication refreshes flags after writing the new lines when a mark was applied or an added item carries one. Older legend receipts without saved meanings retain their flags until reread.

The first focused run had 39 passes and two test setup failures. Reusing consumed model replies and reading an Undo ID from the delete response were corrected with fresh replies and a history lookup. The focused rerun passed all nine tests. The requested command passed 275 tests. Four migration inventory and rewind checks and the item field list regression passed separately. Only dependency deprecation warnings appeared. Full suite and browser checks omitted per slice scope. No push.
