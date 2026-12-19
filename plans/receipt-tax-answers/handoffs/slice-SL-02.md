---
slice: SL-02
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 6d2d91ffb28f766a6aed1c88124bd432800fcbfd
end_head: 1ec95e115e6fd1eae71a9a15238814779a3ece03
commit: 1ec95e115e6fd1eae71a9a15238814779a3ece03
changed_files:
  - src/home_manager/app/api.py
  - src/home_manager/app/family_sync.py
  - src/home_manager/app/static/document_v2.js
  - src/home_manager/app/static/receipt.js
  - src/home_manager/app/static/style.css
  - src/home_manager/documents/donations.py
  - src/home_manager/finance/ledger.py
  - src/home_manager/finance/tools.py
  - src/home_manager/library/backup.py
  - src/home_manager/library/migrations/088_receipt_tax_review.sql
  - src/home_manager/library/share.py
  - src/home_manager/library/storage.py
  - tests/test_migrations.py
  - tests/test_tax_donation_browser.py
  - tests/test_tax_donation_review.py
checks:
  - command: .venv/bin/python -m pytest -q tests/test_migrations.py tests/test_tax_donation_review.py tests/test_receipt_tax_evidence.py
    exit_code: 0
    passed: 84
    earlier_exit_codes: [1, 1]
  - command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k confirmation
    exit_code: 0
    passed: 2
    earlier_exit_codes: [0]
  - command: .venv/bin/python -m pytest -q tests/test_share.py::test_export_and_open_rebuild_an_identical_library tests/test_family_hub.py::test_join_sends_a_first_copy_through_the_hub tests/test_backup.py::test_verification_reports_missing_and_changed_files
    exit_code: 0
    passed: 3
  - command: git diff --cached --check
    exit_code: 0
  - command: 'HOME_MANAGER_NODE=$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node; "$HOME_MANAGER_NODE" --check src/home_manager/app/static/document_v2.js && "$HOME_MANAGER_NODE" --check src/home_manager/app/static/receipt.js'
    exit_code: 0
  - command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py --tb=short
    exit_code: 0
  - command: .venv/bin/python -m pytest -q tests/test_migrations.py -k receipt_tax_review --tb=short
    exit_code: 0
  - command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py -k 'private or held' --tb=short
    exit_code: 0
  - command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py -k 'private or sc30' tests/test_share.py::test_export_and_open_rebuild_an_identical_library --tb=short
    exit_code: 0
  - command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k confirmation --tb=short
    exit_code: 1
    resolved: true
skipped_checks: ["Full suite reserved for orchestrator"]
escalations: []
open_issues: []
---

Migration 088 records receipt revisions and nullable confirmation. GET returns version, ordered items, live lines and confirmed. PUT takes the version object alone. SL-03 can compare tax_confirmed_revision with tax_revision inside its transaction. Coverage is independent.

Verified migration rollback and retry, durable state, stale tabs, Undo, hold release and restoration. Fixed historical migration fixtures, supplied saved coverage for the hold test and reduced evidence height after Edge exposed a clipped button. Both final Edge journeys passed. Shared and family copies reset consent while personal backups retain it. Only existing test-client deprecation warnings appeared.
