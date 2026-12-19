```yaml
slice: SL-07
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: fbe89b5bb0ce54983119e424a2626fa2853a319a
end_head: ce87581ab641705820be52f0e124036a3a6c1f9e
commit: ce87581ab641705820be52f0e124036a3a6c1f9e
changed_files:
  - docs/money.md
  - src/home_manager/app/static/document_v2.js
  - src/home_manager/app/static/receipt.js
  - src/home_manager/finance/ledger.py
  - tests/test_receipt_items_browser.py
  - tests/test_receipt_tax_evidence.py
  - tests/test_receipt_tax_evidence_browser.py
checks:
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py"
    exit_code: 1
    outcome: "14 passed, duplicate fixture error and old Find selector failure"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_splits_coverage.py tests/test_family_routing.py -k 'whole_reading or held_rate or legacy_legend' --tb=short"
    exit_code: 0
    outcome: "5 passed, 60 deselected"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py -k duplicate --tb=short"
    exit_code: 1
    outcome: "Ambiguous fixture citation, fixed by including rate"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py"
    exit_code: 1
    outcome: "15 passed, old Find selector failed and was updated"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_splits_coverage.py tests/test_family_routing.py"
    exit_code: 0
    outcome: "65 passed"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\nRUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py"
    exit_code: 0
    outcome: "16 passed"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\n.venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_items_browser.py tests/test_receipt_tax_evidence.py tests/test_receipt_tax_evidence_browser.py && \"$HOME_MANAGER_NODE\" --check src/home_manager/app/static/document_v2.js && \"$HOME_MANAGER_NODE\" --check src/home_manager/app/static/receipt.js && git diff --check -- docs/money.md && ! grep -F 'No column is added for it.' docs/money.md"
    exit_code: 0
    outcome: "Passed"
  - command: "export HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\"\ngit diff --cached --check"
    exit_code: 0
    outcome: "Clean"
skipped_checks: ["Full suite reserved for orchestrator"]
escalations: []
open_issues: []
```

M1 clears effective family coverage for added, suppressed or incompletely covered lines while preserving the read snapshots. Undo restores coverage and clears the warning. Local choices keep their existing rules. m1 retains the prior correction for replay after held Undo. m2 adds a legacy legend notice and tests restoration and fresh reading. m3 removes the conflicting documentation sentence. m4 covers the hidden column and distinct Find, Correct and Remove names.

Both final pytest groups reported two dependency deprecation warnings. No push, protected edits or changes to open work. The rejected m5 and orchestrator records remain outside this checkpoint.
