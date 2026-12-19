---
slice: SL-03
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 1ec95e115e6fd1eae71a9a15238814779a3ece03
end_head: b45e0992072c637481184c9ab9c4a27dc63c5209
commit: b45e0992072c637481184c9ab9c4a27dc63c5209
changed_files:
- src/home_manager/app/static/donate.js
- src/home_manager/documents/donation_answers.py
- src/home_manager/documents/donations.py
- src/home_manager/library/storage.py
- tests/donate_raw_replies_data/ch2-schema.json
- tests/test_tax_donation_browser.py
- tests/test_tax_donation_review.py
checks:
- command: .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k 'sc01 or sc02 or hold or undo'
  exit_code: 0
  outcome: 21 passed
- command: ".venv/bin/python - <<'PY'\nimport json, sqlite3, subprocess\nfrom home_manager.library.storage import MIGRATIONS\npath = \"tests/donate_raw_replies_data/ch2-schema.json\"\
    \ndb = sqlite3.connect(\":memory:\")\nfor number, script in MIGRATIONS:\n    db.executescript(script.read_text())\n    schema = dict(db.execute(\"SELECT name,sql\
    \ FROM sqlite_master WHERE sql IS NOT NULL\"))\n    if number == 85:\n        assert sorted(schema.values()) == json.loads(subprocess.check_output([\"git\", \"\
    show\", \"1ec95e115e6fd1eae71a9a15238814779a3ece03:\" + path]))[\"sql\"]\n    if number > 85:\n        print(number, sorted(k for k in schema if schema[k] !=\
    \ before.get(k)))\n        assert not before.keys() - schema.keys()\n    before = schema\nassert number == 88 and sorted(schema.values()) == json.load(open(path))[\"\
    sql\"]\nPY"
  exit_code: 0
  outcome: 085 matched previous CH-2. 086, 087 and 088 account for all changes.
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py tests/test_tax_answer_format.py tests/test_donation_answers.py tests/test_donate_from_review.py
    tests/test_donate_bulk.py tests/test_donate_raw_replies_export.py
  exit_code: 0
  outcome: 209 passed before expanded tests
- command: HOME_MANAGER_NODE=$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py
    tests/test_donate_browser.py -k "locked_tax or sc07"
  exit_code: 0
  outcome: 3 passed
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py
  exit_code: 1
  outcome: 11 passed, SC-32 failed because a verified receipt retained the prior reading
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py -k sc32
  exit_code: 1
  outcome: Diagnostic run reproduced held TAX2
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py -k sc32
  exit_code: 0
  outcome: 1 passed after returning the receipt to needs_review before re-extraction
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py
  exit_code: 0
  outcome: 15 passed
- command: .venv/bin/python -m ruff check --output-format concise src/home_manager/documents/donation{_answers,s}.py src/home_manager/library/storage.py tests/test_tax_donation_{review,browser}.py
  exit_code: 1
  outcome: Two import order findings
- command: .venv/bin/python -m ruff check --fix src/home_manager/documents/donations.py tests/test_tax_donation_review.py
  exit_code: 0
  outcome: Sorted imports
- command: HOME_MANAGER_NODE=$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py
    tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py
  exit_code: 0
  outcome: 15 passed using msedge
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py tests/test_donation_answers.py
  exit_code: 0
  outcome: 43 passed after final rate comparison and Undo changes
- command: .venv/bin/python -m ruff check src/home_manager/documents/donation{_answers,s}.py src/home_manager/library/storage.py tests/test_tax_donation_{review,browser}.py
  exit_code: 0
  outcome: passed
- command: git diff --check
  exit_code: 0
  outcome: passed
- command: .venv/bin/python -m pytest -q tests/test_tax_donation_review.py tests/test_tax_answer_format.py tests/test_donation_answers.py tests/test_donate_from_review.py
    tests/test_donate_bulk.py tests/test_donate_raw_replies_export.py
  exit_code: 0
  outcome: 221 passed. Collected before the final rate test and projection changes, covered by the 43-test rerun.
- command: git diff --cached --check
  exit_code: 0
  outcome: passed
escalations: []
open_issues: []
skipped_checks:
- Full suite reserved for orchestrator
---

Built receipt checks now project applied edits, explicit coverage and confirmation from one locked snapshot. Locked display uses read-only text and preserves the panel inventory. Export validates stored bytes, rechecks state before publication and renames a flushed archive. Exclusive startup removes only matching temporary files.

CH-2 matched 085 exactly. Migration 086 changed receipt_items. Migration 087 changed receipt_items, receipt_tax_lines and receipts. Migration 088 changed receipts and added six review triggers. All schema equality assertions remain intact.

SC-32 required returning the fixture to needs_review so re-extraction could replace its verified reading. Final focused checks covered exact decimal rate equality and Undo after the larger run started. Manual conversion semantics remain assigned to SL-04. No push or merge.
