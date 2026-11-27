```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 316b89f241e9f58c9fdff8670516745ae7385863
end_head: 2fe5ef586ec754dcd8a185317116d802f326987b   # the code commit; the handoff commit follows it
commit: 2fe5ef586ec754dcd8a185317116d802f326987b
changed_files:
  - src/home_manager/library/migrations/082_donation_from_review.sql (new)
  - src/home_manager/library/trash.py
  - src/home_manager/library/storage.py
  - tests/test_migrations.py
  - tests/test_bill_engine_record.py
  - tests/test_donations.py
  - tests/test_trash.py
  - docs/development.md
  - docs/documents.md
checks:
  - command: "the SL-01 verification command from plan.md (test_migrations, test_donations, test_trash, test_library, test_managed_library, test_text_index, test_recurring_bills, the sc121 test, the two test_document_split tests, the statement_accounts J2 test)"
    exit_code: 0   # 108 passed
  - command: ".venv/bin/ruff check src/home_manager/library tests/test_trash.py tests/test_migrations.py tests/test_donations.py tests/test_bill_engine_record.py"
    exit_code: 0
escalations: []
```

## What was done
- **Migration 082** rebuilds `donation_checks` as in 059: `'bill'` added to the `document_type` CHECK; new nullable `built_from` (CHECK `review`/`corrections`), `exported_in`, `exported_at`, `opened_at`. All rows copied by explicit column list (`built_from`/`exported_*` NULL, `opened_at` = `created_at`). Both foreign keys, the UNIQUE, the index and STRICT are as in 057. Nothing is deleted, so a trashed document's check survives (the SC-07 split test still passes).
- **`library/trash.py`**: `cleanup(store, only=None)` accepts `Donations/checks/<ascii integer>` and nothing else under `Donations`; for it, the liveness check is "a `donation_checks` row has that id" (then the queue entry is dropped, the folder untouched). `only` restricts the pass to the named queued paths. New `forget_donation_checks(db, document_id)` deletes the checks of the document and of later pages grouped under it (confirmed group, `page_no>1`, first page = the document) and queues their folders; returns the paths. New `queue_orphaned_checks(store)` queues every `Donations/checks/<digits>` directory with no row (non-numeric names and symlinks are ignored). `empty()` queues `Donations/checks/<id>` for each check it deletes.
- **`library/storage.py`**: `__init__` calls `queue_orphaned_checks` just before `cleanup`; `library_action("trash")` calls `forget_donation_checks` in the same transaction as the `deleted_at` update and then `cleanup(self, only=<those paths>)` after the commit.
- **Tests**: `test_082_…` in test_migrations (columns equal, NULLs, `opened_at`, trashed check kept, bill row inserts, `built_from='x'`/bad type/duplicate/blob-in-TEXT refused, foreign keys, STRICT, index, `foreign_key_check` clean); `test_bill_engine_record` sc121 (82 files, `names[80]`, last 082, `range(1, 83)`, docstring); `test_donations` bill check by hand, finished, exported with `document_type` bill and `line_holder` rows; `test_trash` has eight new tests covering every case the slice lists (including the held-folder retry, the `only` filter leaving a queued `extracted/<run>`, a live id left alone, Donations paths refused, orphan sweep).
- **Docs**: schema map group for 082 in docs/development.md; docs/documents.md "Trash" bullet.

## Notes for the orchestrator
- The docs/development.md schema map has no 081 row (dining-receipt-indent never added one); I did not add it. 082 got its own small group heading rather than extending "078 – 080".
- `plans/donate-from-viewer/progress.yaml` was already modified in the working tree before I started; I left it alone and did not stage it.
- The `docs/documents.md` Trash bullet links to `evals.md`, whose new section ("Donating from the document page") is SL-07's; the migration comment cites that heading by name, so SL-07 must use it or update the comment.
- Not run (per rules): the full suite, mypy, browser tests.
