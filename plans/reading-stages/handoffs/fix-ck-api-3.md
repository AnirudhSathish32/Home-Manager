```yaml
slice: SL-06-fix
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9c9145f
end_head: <this handoff is committed with the test; see git log>
commit: see "reading-stages: fix CK-API.3 test ..." on reorganize-packages
changed_files:
  - tests/test_reading_stages_unchanged.py
  - plans/reading-stages/handoffs/fix-ck-api-3.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k ck_api -q"
    exit_code: 0     # 3 passed, 38 deselected
  - command: "mutation: add `reading_stages.record(store, \"x\")` to manager.py line 1147, run -k ck_api_3"
    exit_code: 1     # 1 failed; lists ('manager.py', 'reading_stages.record(')
  - command: "mutation: replace `reading_stages.sweep(store)` with `pass` (stale allowance), run -k ck_api_3"
    exit_code: 1     # 1 failed
  - command: "git diff --quiet -- src   # after reverting both mutations"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0     # 20 passed
  - command: ".venv/bin/python -m ruff check tests/test_reading_stages_unchanged.py"
    exit_code: 0
escalations: []
```

## Result

Only `test_api_ck_api_3_...` changed (plus `import ast`, an `APP` path, `FILE_NAMES`/`READ_NAMES`/`SWEEP_ALLOWED` constants and a helper `uses_of_the_stages_module`). `src/` untouched.

- `app/static/`: every file (read as bytes) must not contain `raw-reply`, `stage-record`, `raw_replies`, `RECORD_FILE` or `reading_stages` (broader than before: any file type, not just js/html/css).
- `app/` Python: text must not contain the four file/function names (comments too). Then an AST scan finds every use of the module: imports of or from `reading_stages` (any form, incl. `as`), attributes `reading_stages.X` (with `(` if called), `reading_stages` as a bare value, the names `raw_replies`/`RECORD_FILE`/`OWN_FILE`, and string constants holding those names or `reading_stages`. The found list must equal `SWEEP_ALLOWED` exactly: `from ..documents import reading_stages` and `reading_stages.sweep(`, both in `manager.py`, once each. An extra use or a stale allowance fails.
- The English word "record" is not matched: `app/` has dozens of locals, `ledger.record(...)` calls and docstrings with it, so a substring/bare-name ban would be wrong. Only `reading_stages.record` and imports from the module count.

Note: `plans/reading-stages/progress.yaml` and `docs/open-work.md` were already modified in the tree when I started; I did not touch or stage them.
