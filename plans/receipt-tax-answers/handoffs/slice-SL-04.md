---
slice: SL-04
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: b45e0992072c637481184c9ab9c4a27dc63c5209
end_head: cd7e3f107bc27904127f5fbf5c716dc769acc4d9
commit: cd7e3f107bc27904127f5fbf5c716dc769acc4d9
changed_files:
- src/home_manager/app/api.py
- src/home_manager/app/static/donate.js
- src/home_manager/app/static/index.html
- src/home_manager/app/static/style.css
- src/home_manager/documents/donation_tax.py
- src/home_manager/documents/donations.py
- tests/test_donation_api.py
- tests/test_tax_donation_browser.py
environment:
  HOME_MANAGER_NODE: $PWD/.venv/lib/python3.13/site-packages/playwright/driver/node
  browser: msedge
checks:
- command: .venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_donation_api.py tests/test_donations.py
  exit_code: 0
  passed: 70
- command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py
  exit_code: 0
  passed: 18
- command: .venv/bin/python -m pytest -q tests/test_style_tokens.py tests/test_donate_raw_replies_export.py::test_ch_3_the_donate_panel_inventory_is_index_htmls tests/test_donate_from_review.py::test_reopening_a_built_check_makes_a_manual_draft_with_confirmations_reset_and_no_longer_rebuilt tests/test_tax_donation_review.py
  exit_code: 0
  passed: 23
- command: .venv/bin/python -m ruff check src/home_manager/{documents/{donation_tax,donations},app/api}.py tests/{test_donation_api,test_tax_donation_browser}.py --output-format concise
  exit_code: 0
- command: '"$HOME_MANAGER_NODE" --check src/home_manager/app/static/donate.js'
  exit_code: 0
- command: git diff --cached --check
  exit_code: 0
earlier_checks:
- command: .venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_donation_api.py tests/test_donations.py tests/test_tax_donation_review.py
  exit_code: 0
  passed: 82
- command: .venv/bin/python -m pytest -q tests/test_donation_api.py -k 'sc39 or sc31 or sc36 or sc33'
  exit_code: 1
  passed: 1
- command: .venv/bin/python -m pytest -q tests/test_donation_api.py -k 'sc39 or sc31 or sc36 or sc33'
  exit_code: 0
  passed: 4
- command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k sc33
  exit_code: 1
  passed: 0
- command: RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py
  exit_code: 0
  passed: 18
- command: .venv/bin/python -m ruff check src/home_manager/{documents/{donation_tax,donations},app/api}.py tests/{test_donation_api,test_tax_donation_browser}.py --output-format concise
  exit_code: 1
- command: .venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_donation_api.py tests/test_donations.py
  exit_code: 0
  passed: 69
- command: .venv/bin/python -m ruff check --fix src/home_manager/documents/donation_tax.py
  exit_code: 0
- command: .venv/bin/python -m pytest -q tests/test_donation_api.py -k restart
  exit_code: 0
  passed: 1
skipped_checks: []
escalations: []
open_issues:
- Existing API request limit of 16384 bytes can reject large forms with HTTP 413. No change to the security boundary.
---

Manual receipt checks save ordered rows and tax evidence atomically. The server validates saved identities, endpoint values and explicit changes before deriving archive indices. Sparse built checks show live unchecked context without expanding the stored review answers. Conversion detaches only after a successful rebuild. Validation errors use schema locations and fixed messages.

Synthetic checks covered both entry paths, conversion and Cancel, restart after rollback, stale links, reordered occurrences, explicit none, locked redaction pixels, archive contents, privacy canaries and ledger snapshots. Panel inventory stayed unchanged. Earlier failures came from taking the baseline before first open, expecting the wrong redacted manifest shape, comparing unrelated viewer activity, and import order. All were corrected and rerun. No full suite, push, merge or orchestrator edits.
