```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: bda6a61
end_head: 31d2c64452c0d22173a4ecdf6524837114f57194   # the code commit; the handoff commit follows it
commit: 31d2c64452c0d22173a4ecdf6524837114f57194
changed_files:
  - src/home_manager/app/static/document_v2.js
  - tests/test_donate_from_viewer_browser.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_from_viewer_browser.py tests/test_donate_browser.py tests/test_document_v2_browser.py"
    exit_code: 0   # 19 passed, 137 s
  - command: ".venv/bin/ruff check tests/test_donate_from_viewer_browser.py"
    exit_code: 0
escalations: []
```

## What was done
- **R2-1.** In `doc2DonateDraw` there are now two guards: `same()` (same document page and same record) and `live()` (`same()` plus the same read turn). After Remove's DELETE, the region is read again whenever `same()` holds, whether or not the turn moved on. Donate's POST (answer or error) goes through a small `settle`: it draws the answer only when fully `live()`, and otherwise reads the record again if `same()`. Another document or another record is never drawn into or acted on, so R1-2 holds. Its browser test still passes.
- **Test.** `test_a_finished_remove_on_the_same_record_reads_it_again_after_a_correction`. It donates the corrected receipt, holds the DELETE with a route, corrects the purchase date on the same record and saves (waiting for the region's own GET, not a fixed pause), then releases the DELETE. It asserts the region offers Donate, shows no Open or Remove, and the database has no check. It fails on the old JS (no Donate button) and passes on the new.

## Deviations
None.

## Open issues
- `plans/donate-from-viewer/progress.yaml` was already modified in the shared checkout (not by me); I left it and did not commit it.
- The R1-2 test still uses fixed 300/500 ms pauses (SL-09); the new test waits on conditions.
