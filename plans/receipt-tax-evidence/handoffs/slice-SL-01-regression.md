```yaml
slice: SL-01-regression
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 53bf7995bfe2d50a5a61f48f473dce29685b5dba
end_head: fbe89b5bb0ce54983119e424a2626fa2853a319a
commit: fbe89b5bb0ce54983119e424a2626fa2853a319a
changed_files:
  - tests/reading_stages_fixtures.py
  - tests/test_document_split.py
  - tests/test_reading_stages_saved.py
  - tests/test_reading_stages_unchanged.py
environment: 'export HOME_MANAGER_NODE="$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node"'
checks:
  - command: '.venv/bin/python -m pytest -q tests/test_document_split.py::test_sc13_the_repair_runs_once_and_changes_nothing_in_a_library_that_never_merged tests/test_reading_stages_saved.py::test_sc09_a_saved_reading_opens_searches_and_extracts_as_it_did tests/test_reading_stages_unchanged.py::test_photo_ch2_every_image_eval_case_reads_and_records_as_it_did'
    exit_code: 0
    passed: 15
  - command: '.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_migrations.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_add_missed_line.py tests/test_receipt_corrections.py'
    exit_code: 0
    passed: 312
  - command: '.venv/bin/ruff check tests/reading_stages_fixtures.py tests/test_document_split.py tests/test_reading_stages_saved.py tests/test_reading_stages_unchanged.py'
    exit_code: 0
  - command: 'git diff --check -- tests/reading_stages_fixtures.py tests/test_document_split.py tests/test_reading_stages_saved.py tests/test_reading_stages_unchanged.py'
    exit_code: 0
skipped_checks: ["Full suite excluded by request"]
escalations: []
open_issues: ["Baseline 123270c3 had 33 failures and 20 errors outside this delta."]
```

The supplied log comparison isolated 11 new failures. SC-13 now expects the exact five-column extension of the empty receipt_tax_lines table. CH-2 and CH-4 check printed read_tax_source and NULL tax_legend_json before comparing the original fields and hashes. These receipts have no items. Four synthetic mutations confirmed incorrect new values fail and changes to existing or unexpected fields remain visible. No production or golden changes. Each pytest run reported two dependency deprecation warnings. Local commit only.
