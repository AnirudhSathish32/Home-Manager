```yaml
slice: SL-02
result: blocked
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: 8431ce325d92ce6e34ef1b7c35fe985b6cfa4724
end_head: 96f6a3455d909aac94464d72fc9875852f32fe9a
commit: 96f6a3455d909aac94464d72fc9875852f32fe9a
changed_files:
  - src/home_manager/app/api.py
  - src/home_manager/finance/ledger.py
  - src/home_manager/finance/splits.py
  - tests/test_receipt_tax_evidence.py
  - tests/test_splits_coverage.py
checks:
  - command: ".venv/bin/python -m pytest -q tests/test_splits_coverage.py tests/test_receipt_tax_evidence.py --tb=short"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_document_split.py::test_sc05_three_files_merged_under_document_pdf_are_split_each_with_its_own_records tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_splits_coverage.py tests/test_splits_by_code.py tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_spending_splits.py tests/test_traces.py"
    exit_code: 1
  - command: ".venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py -k 'missing_line or coverage_fallback' --tb=short"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_paystub_split.py::test_sc75_a_failed_upgrade_leaves_the_old_schema_and_data_untouched tests/test_document_split.py::test_sc10_the_diagnostic_reports_counts_only_before_and_after_the_upgrade"
    exit_code: 0
  - command: ".venv/bin/python -m pytest -q tests/test_splits_coverage.py tests/test_splits_by_code.py tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_spending_splits.py tests/test_traces.py"
    exit_code: 1
  - command: "node --permission --version"
    exit_code: 9
  - command: ".venv/lib/python3.13/site-packages/playwright/driver/node --permission --version"
    exit_code: 0
  - command: "HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\" .venv/bin/python -m pytest -q tests/test_splits_coverage.py tests/test_splits_by_code.py tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_spending_splits.py tests/test_traces.py"
    exit_code: 1
  - command: "HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\" .venv/bin/python - <<'PY'\nimport importlib.abc, importlib.util, subprocess, sys, pytest\nclass Baseline(importlib.abc.MetaPathFinder, importlib.abc.Loader):\n    def find_spec(self, fullname, path, target=None):\n        if fullname in ('home_manager.finance.splits', 'home_manager.finance.ledger', 'home_manager.app.api'):\n            return importlib.util.spec_from_loader(fullname, self)\n    def exec_module(self, module):\n        path = 'src/' + module.__name__.replace('.', '/') + '.py'\n        module.__file__ = str(__import__('pathlib').Path(path).resolve())\n        source = subprocess.check_output(['git','show','8431ce325d92ce6e34ef1b7c35fe985b6cfa4724:' + path])\n        exec(compile(source, module.__file__, 'exec'), module.__dict__)\nsys.meta_path.insert(0, Baseline())\nsys.exit(pytest.main(['-q','--tb=short','tests/test_traces.py','-k','return_and_tax_zen or family_figures']))\nPY"
    exit_code: 1
  - command: "HOME_MANAGER_NODE=\"$PWD/.venv/lib/python3.13/site-packages/playwright/driver/node\" .venv/bin/python - <<'PY'\nfrom datetime import date\nimport pytest, sys\nfrom home_manager.app import manager\nfrom home_manager.finance import tax_year, tax_zen, tax_traces\nclass Midyear(date):\n    @classmethod\n    def today(cls):\n        return cls(2026, 6, 17)\nfor module in (manager, tax_year, tax_zen, tax_traces):\n    module.date = Midyear\nsys.exit(pytest.main(['-q','--tb=short','tests/test_traces.py','-k','return_and_tax_zen or family_figures']))\nPY"
    exit_code: 0
  - command: "git diff --cached --check"
    exit_code: 0
escalations:
  - "Required verification fails in pre-existing W-4 trace assertions on 2026-12-17."
open_issues:
  - "System Node 18 rejects the OpenTax permission flags. Use HOME_MANAGER_NODE pointing to the venv Node 24 executable."
  - "tests/test_traces.py lines 284 and 494 expect W-4 traces even when no paycheck can still be changed."
```

SL-02 saves coverage as one receipt correction, holds the entire choice when a line disappears and restores it on replay or Undo. Suggest returns coverage and none on a unique fit, otherwise a message. The record exposes tax_marks, tax_coverage_set, tax_held entries with id and reason, and covers per line. Both amended SC-13 branches passed, including 360 cents for E after retry and reread.

The first focused run passed 25 tests and the later focused run passed five. Migration, inventory and rewind checks passed 38 plus two. The two system Node runs passed 169 and 171 respectively with three trace failures each. The final seven-file check with Node 24 passed 172 with two failures. Both failures reproduced when loading all three changed application modules from START_HEAD. Both passed in a separate diagnostic simulating June 17 in the tax and manager modules. The real-date check remains blocked. No trace tests or clock settings were changed on disk.

Only synthetic data was used. Full suite and browser checks omitted per slice scope. No push.

