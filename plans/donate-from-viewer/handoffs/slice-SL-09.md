```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: c7c0af3
end_head: 10e7778761ae7f58a41d852be2eaf415771f185f   # the code commit; the handoff commit follows it
commit: 10e7778761ae7f58a41d852be2eaf415771f185f
changed_files:
  - src/home_manager/documents/donations.py
  - src/home_manager/library/migrations/082_donation_from_review.sql
  - src/home_manager/app/static/document_v2.js
  - tests/test_donate_from_review.py
  - tests/test_migrations.py
  - tests/test_donate_from_viewer_browser.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_migrations.py tests/test_trash.py tests/test_donate_from_review.py tests/test_donations.py tests/test_donation_api.py tests/test_donate_bulk.py <test_document_split sc07 + coverage> <test_bill_engine_record sc121>"
    exit_code: 0   # 143 passed, 176 s
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_from_viewer_browser.py tests/test_donate_browser.py tests/test_document_v2_browser.py"
    exit_code: 0   # 18 passed, no skips, 129 s
  - command: ".venv/bin/ruff check src/home_manager/documents/donations.py tests/test_donate_from_review.py tests/test_migrations.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
escalations: []
```

## What was done
A first attempt hit a rate limit and left an uncommitted draft; I reviewed it line by line, kept it, and added the missing browser test.

- **R1-1 (a).** Migration 082 makes `donation_checks.id` `INTEGER PRIMARY KEY AUTOINCREMENT` (082 is new on this unreleased branch). The migration test asserts the copied ids carry on from the highest one, that a deleted maximum id is not given out again, and that the table's SQL says AUTOINCREMENT. The document-split coverage test, the trash tests and the migration tests all pass with `sqlite_sequence` present.
- **R1-1 (b).** `donations.py` gets `standing(check_id, made)` (returns ours, gone or foreign, by comparing record_type, record_id, blob_hash and created_at) and `abandon(check_id, made)`. `abandon` deletes the row and folder only when the row is ours. If the row is gone, it removes only the folder (ids are never reused, so the folder is ours). If another check holds the id, it touches nothing. `donate()` uses them on failure and again after success, in place of the unconditional `delete` and `rmtree`. `start()` had the same pattern and uses `abandon` too. Both now take one `now()` stamp for created_at and updated_at.
- **R1-1 tests (`tests/test_donate_from_review.py`).** Three tests. (1) For donate and start: A's worker trashes A, B's check is made meanwhile, then the worker raises; B's row, answers and page folder survive. (2) The id is forced onto B's row, as on a database without AUTOINCREMENT; the failing worker leaves it alone. (3) The same on the success path. Against the old migration and old `donations.py`, all four cases fail. With only the old `donations.py` and the new migration, only the forced-reuse test (2) fails, because AUTOINCREMENT alone already stops the other two.
- **R1-2.** In `document_v2.js`, `doc2DonateDraw` takes the GET path's guards (the `doc2 === state`, `donateTurn` and record key checks) into a `live()` check. The POST result, the POST error path, the check after the Remove confirmation, and the refresh after the DELETE all run only if `live()` is still true.
- **R1-2 test.** `test_a_late_answer_for_one_document_never_draws_into_the_page_of_another` in `tests/test_donate_from_viewer_browser.py`. It holds the POST with a Playwright route, opens another document, releases it, and asserts B's region is unchanged and A's check exists. It then does the same for Remove, holding the DELETE. It fails on the old JS (B's region showed A's state) and passes now.

## Deviations
None. The two draft tests I did not need to rewrite were kept as they were.

## Open issues
- A document that was already on an earlier build of this unreleased branch with the old 082 table is not migrated again; 082 has not shipped, so this does not matter.
- The browser tests use fixed `wait_for_timeout` pauses (300 ms and 500 ms) around the held request, so they are slightly timing-dependent but passed on every run here.
