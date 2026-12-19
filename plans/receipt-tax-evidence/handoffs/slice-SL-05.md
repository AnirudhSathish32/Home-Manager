```yaml
slice: SL-05
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 4f877eeda35179644e79d95ca4399eea7565d4fa
end_head: 8bf32cafabf51c8a88849ade16f689e4b8beb4b9
commit: 8bf32cafabf51c8a88849ade16f689e4b8beb4b9
changed_files:
  - src/home_manager/app/static/document_v2.js
  - src/home_manager/app/static/receipt.js
  - src/home_manager/app/static/style.css
  - tests/test_receipt_items_browser.py
  - tests/test_receipt_tax_evidence_browser.py
  - tests/test_add_missed_line_browser.py
checks:
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python .claude/skills/ui-redesign/scripts/ui_shots.py --routes 'documents/{receipt_doc}' --full-page --out .pytest_cache/sl05-before"
    exit_code: 0
    outcome: "Six synthetic captures"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
    outcome: "40 passed"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python .claude/skills/ui-redesign/scripts/ui_shots.py --routes 'documents/{receipt_doc}' --full-page --out .pytest_cache/sl05-after"
    exit_code: 0
    outcome: "Six synthetic captures"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py --tb=short"
    exit_code: 1
    outcome: "3 passed, 1 setup error. Fixed the stub's missing citation for the printed tax total."
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py --tb=short -k 'sc08 or sc01'"
    exit_code: 0
    outcome: "2 passed, 2 deselected"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py tests/test_item_paid_browser.py tests/test_add_missed_line_browser.py"
    exit_code: 1
    outcome: "20 passed, 1 failed. Product Code selector also matched Tax code. Changed to exact matching."
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n\"$HOME_MANAGER_NODE\" --check src/home_manager/app/static/document_v2.js && \"$HOME_MANAGER_NODE\" --check src/home_manager/app/static/receipt.js"
    exit_code: 0
    outcome: "Node 24.21.0"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py tests/test_item_paid_browser.py tests/test_add_missed_line_browser.py"
    exit_code: 0
    outcome: "21 passed, 2 dependency deprecation warnings"
  - command: "git diff --cached --check -- src/home_manager/app/static/document_v2.js src/home_manager/app/static/receipt.js src/home_manager/app/static/style.css tests/test_receipt_items_browser.py tests/test_receipt_tax_evidence_browser.py tests/test_add_missed_line_browser.py"
    exit_code: 0
    outcome: "Clean"
skipped_checks: ["Full suite excluded by worker scope"]
escalations: []
open_issues: []
```

The receipt page shows printed marks and all live tax lines through fallback. It supports Find, correction, addition, removal, coverage suggestions and saves, and Undo for held changes. The existing receipt table expectations now check the visible column and fallback lines. The missed-line test targets the product Code label exactly.

Synthetic data only. Compared light and dark captures at 390, 768 and 1440 px in .pytest_cache/sl05-before and .pytest_cache/sl05-after. The seeded receipt shows Add a tax line. Both screenshot runs logged a text-reading error during seeding but rendered all six receipt images each. Browser journeys exercise the populated table and coverage form. The incorrect-amount fixture includes a printed TAX 1.30 to support the summary independently of the mismatched lines.

Local checkpoint only. No push, progress, approval, or documentation edits.
