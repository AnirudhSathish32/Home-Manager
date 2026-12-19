---
slice: SL-07
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: d82e1bd9700c23318381567071244263afee6035
end_head: 94832fef491c9da963a6306b8664fc9a372cde62
commit: 94832fef491c9da963a6306b8664fc9a372cde62
changed_files:
  - docs/open-work.md
  - docs/ui.md
  - evals/graders.py
  - src/home_manager/app/api.py
  - src/home_manager/app/static/donate.js
  - src/home_manager/documents/donation_tax.py
  - tests/test_donation_api.py
  - tests/test_tax_donation_browser.py
  - tests/test_tax_donation_review.py
  - tests/test_tax_grading.py
environment: 'export HOME_MANAGER_NODE=$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node'
checks:
  - command: ".venv/bin/python -m pytest -q tests/test_donation_api.py tests/test_tax_grading.py -k 'large_manual or body_limit or malformed_candidate or loop_a_rate' --tb=short"
    exit_code: 0
    passed: 14
  - command: ".venv/bin/python -m pytest -q tests/test_tax_donation_review.py -k 'ordinary_review or stale_refusal or after_rename' --tb=short"
    exit_code: 0
    passed: 5
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
    passed: 18
  - command: ".venv/bin/python -m pytest -q tests/test_donation_api.py tests/test_tax_donation_review.py tests/test_tax_answer_format.py tests/test_tax_grading.py tests/test_donations.py"
    exit_code: 0
    passed: 115
  - command: ".venv/bin/python -m pytest -q tests/test_api.py::test_local_auth_and_browser_origin tests/test_stage_replay_docs.py tests/test_donate_raw_replies_docs.py"
    exit_code: 0
    passed: 32
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k 'manual_tax or remove_and_repair'"
    exit_code: 0
    passed: 3
  - command: "git diff --check"
    exit_code: 0
escalations: []
skipped:
  - Full suite excluded by worker scope. Existing baseline unchanged in scope.
open_issues:
  - Requests above 4 MiB still receive 413. The maximum density test uses the HTTP TestClient. Browser tests use smaller receipts.
---
## Round 1

Only authenticated PUT requests to the numeric check route receive the 4 MiB limit after host and origin validation. Header and stream checks enforce both limits. Synthetic HTTP save, reload, finish and export exercised 500 items, 500 lines and 250,000 links. Shared snapshots retain revision, identity and value validation. Inline bindings remain accepted and exported /3 references are unchanged.

The grader uses the answer rate grammar including plus signs and long precision. Malformed values miss checked answers. Added ordinary review and Undo Reject grade comparisons, stale rejection and missing pages, rollback after rename, and browser save and reload of an edited unchecked value. Reran the affected browser cases after optimizing saved snapshot comparisons. Only dependency deprecation warnings appeared. The concurrent progress.yaml change was left untouched.
