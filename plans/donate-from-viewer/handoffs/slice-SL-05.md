```yaml
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 34e042e
end_head: 6bf667c9253f7eadf963b3331ff89aff267d3210   # the code commit; the handoff commit follows it
commit: 6bf667c9253f7eadf963b3331ff89aff267d3210
changed_files:
  - src/home_manager/documents/donations.py
  - src/home_manager/app/api.py
  - tests/donation_fixtures.py
  - tests/test_donate_bulk.py (new)
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_bulk.py tests/test_donation_api.py tests/test_donations.py"
    exit_code: 0   # 25 passed (9 new), no skips
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_from_review.py"   # extra: the shared fixture changed
    exit_code: 0   # 63 passed
  - command: ".venv/bin/ruff check src/home_manager/documents/donations.py src/home_manager/app/api.py tests/donation_fixtures.py tests/test_donate_bulk.py"
    exit_code: 0
escalations: []
```

## What was done
- **`Donations.reviewed_candidates(after=None)`** (new helper). One SQL per table (`income_record`, `receipt`) restating `proposal()`/`buildable()`: segment 0, document not in Trash, `blob_hash = current_hash`, succeeded reading, no `$.segments`, reading type matching (`document_kind` for receipts, `paystub` for pay stubs), no check for (type, id, blob_hash), `review_status='verified'`, PDF within `MAX_PAGES` (read at call time, so tests can patch it). "Confirmed by you" is the same test in SQL (`review_source='user'` and the latest `review_events` row going from `needs_review`/`proposed` to `verified`). Python then drops non-PNG/JPEG/PDF files and documents in a confirmed image group (one batched query), and computes the kind with the shared `source_kind()` from `$.exif_orientation` and the pages' methods. Ordered by (record type, id); the cursor `"receipt:123"` is pushed into the SQL (`id >`), and a type that sorts before the cursor's is skipped (pay stubs `income_record` come before `receipt`).
- **`reviewed_counts()`** returns `{"kinds": {phone_photo, scan, image_pdf, native_pdf}, "not_reviewed"}`: kinds count records confirmed by you; `not_reviewed` counts the other donatable verified ones (automatic, or a Reject undone).
- **`add_reviewed(source_kind=None, after=None, limit=BULK_LIMIT)`**: donates the confirmed records of that kind through `donate()` until `limit` were tried or `BULK_SECONDS` (module constants 25 and 20) passed; the budget is checked after each record, so a call always tries at least one. A `ValueError` goes to `skipped` with the document's name and its message; any other `Exception` is logged and reported as "It couldn't be donated. Try again." (no internal detail). Returns `{added, skipped, next, remaining}`; `next` is the last record tried (None when none), `remaining` the eligible confirmed records after it. A bad `source_kind` or `after` is a `ValueError`.
- **API**: `GET /api/donations/from-review` → counts; `POST` with strict `DonationFromReview` (`source_kind` optional, `after` matching `^(receipt|income_record):<digits>$`, extras 422) → `add_reviewed`. Shared session and family view answer 409 through `Manager.donations()`.
- **`tests/donation_fixtures.py`**: `record_receipt(..., form="scan")` now draws any of `FORMS`: `scan` (PNG), `phone_photo` (JPEG with EXIF orientation 1), `native_pdf` (`make_pdf` text page, read from its layer, cited as `page-1-layout-line-N`), `image_pdf` (`make_pdf(path,[None])` read by the fake vision model, cited as `page-1-line-N`). A text-PDF receipt could be recorded from stubs, so the bill/pay-stub fallback wasn't needed. Existing callers are unchanged (default `scan`); `test_donate_from_review.py` still passes.
- **`tests/test_donate_bulk.py`** (9 tests): each form's `donate()` stores its own kind and the counts put it under the same kind (FR-13); SC-15 (3 photos, 2 text PDFs, 1 automatic photo → 3/0/0/2, `not_reviewed` 1; a photo rejected and undone → `not_reviewed` 2 and never added; add photos 3; add all 2; again 0 with `next` None and `remaining` 0; `snapshot` identical after Add all); not counted and also refused by `donate()`: trashed, confirmed image group, earlier version, long PDF (`MAX_PAGES` patched to 1), several receipts; a check by hand isn't counted and `donate()` returns it unchanged; `limit` with `next`/`remaining` across a pay stub and receipts (the type ordering); time budget patched to 0 → one record then `next`; failing pages (`Donations.child` raising `TimeoutExpired` then `ValueError`, first two records, `limit=2`): both in `skipped` with their names, no row or folder left, following `next` adds the good two, a fresh run adds the two that failed; an unexpected error on one record is skipped with a plain reason; the API through `TestClient` (counts, add by type, continue, 422s) and 409 in a shared session.

## Deviations from the plan
- `reviewed_candidates` is an extra public helper both `reviewed_counts` and `add_reviewed` use (the plan names only those two).
- Time budget and batch size are module constants `BULK_SECONDS` / `BULK_LIMIT` in `donations.py`; the API body doesn't take `limit` (strict model, as the plan's API table says).
- The family-view 409 for these routes is not re-tested here (SL-03 already pins `Manager.donations()`'s family guard); only the shared session is.
- No docs changed (docs/evals.md for bulk belongs to SL-07 per P13).

## Notes for the orchestrator / later slices
- Count drift (plan Risks): the SQL and `buildable()` agree on every refusal in the tests above; a future mismatch shows up as a record in `skipped`, not a wrong add.
- SL-07's page loops on `next` until it is null or `remaining` is 0; `skipped` carries `{name, reason}`.
- `plans/donate-from-viewer/progress.yaml` was already modified in the tree; left alone and not staged.
- Not run (per rules): the full suite, mypy, browser tests.
