---
slice: SL-02
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: b5536e17e5e19f9edd84fd85872318aaa80c5cde
end_head: 22e6d024a2987295b55daac7532965225759b534
commit: 22e6d024a2987295b55daac7532965225759b534
changed_files:
  - tests/reading_stages_fixtures.py
  - tests/receipt_review_fixtures.py
  - tests/test_bill_engine_record.py
  - tests/test_document_split.py
  - tests/test_paystub_split.py
  - tests/test_reading_stages_retention.py
  - tests/test_receipt_engine_record.py
  - tests/test_statement_accounts.py
checks:
  - command: .venv/bin/python -m pytest -q @plans/receipt-tax-answers/reg-focused.log
    exit_code: 0
    passed: 45
  - command: .venv/bin/python -m pytest -q tests/test_migrations.py tests/test_tax_donation_review.py tests/test_receipt_tax_evidence.py
    exit_code: 0
    passed: 102
  - command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k confirmation
    exit_code: 0
    passed: 2
    deselected: 4
  - command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q @plans/receipt-tax-answers/reg-difference.log
    exit_code: 0
    passed: 48
  - command: git diff --cached --check
    exit_code: 0
escalations: []
open_issues: []
---
Test-only fix. Rewind all six 088 triggers and both columns before rebuilding older schemas. Verify the restored trigger names and compare financial rows as before. Check unconfirmed state separately in saved readings, shared copies and bill snapshots. Receipt snapshots exclude only the advancing revision from the previous comparison. Production invalidation and privacy logic and golden files are unchanged.

Compared full-failed.log from b5536e17 with the independent ce87581a baseline.log. Of 101 unique IDs, 53 also failed or errored on baseline. Left those unchanged. All 48 remaining IDs passed, including the split-document browser journey. The offline browser case originally reported a module teardown error involving SO_EXCLUSIVEADDRUSE and passed in this selection. No platform workaround added.

Browser runs used HOME_MANAGER_NODE=$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node. No selected checks skipped. Full suite left to the orchestrator.
