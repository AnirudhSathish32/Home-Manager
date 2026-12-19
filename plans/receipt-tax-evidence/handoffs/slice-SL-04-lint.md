```yaml
slice: SL-04-lint
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: c1c406e92fbe8017c16880c976c83935777fec38
end_head: 53bf7995bfe2d50a5a61f48f473dce29685b5dba
commit: 53bf7995bfe2d50a5a61f48f473dce29685b5dba
changed_files:
  - src/home_manager/finance/ledger.py
  - src/home_manager/finance/splits.py
  - tests/test_receipt_tax_evidence.py
  - tests/test_traces.py
checks:
  - command: ".venv/bin/ruff check --output-format concise src/home_manager/finance/ledger.py src/home_manager/finance/splits.py tests/test_receipt_tax_evidence.py tests/test_traces.py"
    exit_code: 1
    findings_before_fix: 7
  - command: ".venv/bin/ruff check --fix src/home_manager/finance/splits.py tests/test_receipt_tax_evidence.py tests/test_traces.py"
    exit_code: 0
  - command: "git diff --check -- src/home_manager/finance/ledger.py src/home_manager/finance/splits.py tests/test_receipt_tax_evidence.py tests/test_traces.py"
    exit_code: 0
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py src/home_manager/finance/splits.py tests/test_receipt_tax_evidence.py tests/test_traces.py"
    exit_code: 0
  - command: "HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\" .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_traces.py tests/test_splits_coverage.py"
    exit_code: 0
    passed: 63
  - command: "HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\" .venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
    passed: 40
skipped_checks: ["Full suite excluded by request"]
escalations: []
open_issues: []
```

Bound the target and correction ID in the coverage history formatter, sorted three import blocks and used byte literals for two test keys. Ruff passed. Node 24.21.0 backed both synthetic test runs, including migration rewind and inventory checks. Each run reported two dependency deprecation warnings. Local checkpoint only.
