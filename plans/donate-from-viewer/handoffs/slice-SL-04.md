```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 8d59ca2
end_head: 48b13a52e8614762c8316ab01d4b5a5f9fca5053   # the code commit; the handoff commit follows it
commit: 48b13a52e8614762c8316ab01d4b5a5f9fca5053
changed_files:
  - src/home_manager/documents/donations.py
  - src/home_manager/app/api.py
  - evals/corpus.py
  - evals/intake.py
  - evals/README.md
  - tests/test_donate_from_review.py
  - tests/test_donation_api.py
  - tests/test_evals.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_from_review.py tests/test_donations.py tests/test_donation_api.py <the six named tests/test_evals.py tests>"
    exit_code: 0   # 85 passed, no skips
  - command: ".venv/bin/ruff check src/home_manager/documents/donations.py src/home_manager/app/api.py evals/corpus.py evals/intake.py tests/test_donate_from_review.py tests/test_donation_api.py tests/test_evals.py"
    exit_code: 0
escalations: []
```

## What was done
- **`Donations.rebuild(row)`** (P7) returns `(answers, stale reason or None, worked_out)`. Read only. A check by hand comes back as stored, with `worked_out` as advice (`advised()`). A built check is stale, in this order, when: `buildable` refuses (its message); the record's `extraction_run_id` is not the check's ("read again after you donated it"); the folder has no `page-*.png`; `built_from` is `review` and the record isn't `confirmed_by_you` ("It is no longer confirmed by you."); or `answers_for` grades nothing. A stale check returns its stored answers. `stale_reason()` holds the first four.
- **`get(check_id, opened=False)`** rebuilds a built check and saves the answers (and `updated_at`) only when they changed and it isn't stale. It returns `built_from`, `answers_from`, `stale` (the reason string), `opened_at`, `worked_out`. `opened=True` sets `opened_at` once (`UPDATE … WHERE opened_at IS NULL`). Only `GET /api/donations/checks/{id}` passes it; `start`, `donate`, `save`, `reopen`, `record_state` and export do not.
- **SL-03 carry-over:** `record_state` now fills `check.stale` for a built check from `rebuild` (the reason, else None; None for a check by hand). It never saves a rebuild or sets `opened_at` (tested: row identical after the call, also when the record changed or went stale).
- **`save`** on a built check accepts only `source_kind` and `redactions` (stays built and `checked`; answers untouched); any `fields`, `rows`, `rows_state` or `rows_complete` → `ValueError` "…Choose Edit answers here…" (a 400 through the API). `finish` alone is allowed and changes nothing.
- **`reopen`** on a built check: `built_from` NULL, `draft`, current answers (rebuilt, or stored when stale) with `correct` → `unchecked` (values kept), `fixed` kept, `rows_state` unchecked (rows kept as values).
- **`checks()`** adds `built_from`, `exported_in`, `exported_at`, `opened_at` and `name` (file name, from `occurrences`).
- **`export`**: before anything is written (no `exports` folder is made), it checks every chosen check's document is not in Trash and rebuilds each built one. All problems come back in one `ValueError`: "These can't be donated now: <name>: <reason>; … Remove them from your donation, or check them on the Donate page." A built check's `answers.json` is the rebuilt answers. The manifest case gains `answers_from` (`review` for built, else `check`). After the zip is complete: changed rebuilt answers are saved and every exported row gets `exported_in` (the zip's name) and `exported_at`.
- **Evals:** `CaseInfo.answers_from: Literal["review","check"] = "check"`; `intake.add` passes `case.get("answers_from","check")`; `list` prints it after the source kind; `evals/README.md` has a paragraph on it.
- **Tests.** `tests/test_donate_from_review.py` (+23): SC-09, get not churning, SC-10 (rejected / no longer confirmed / pages gone, each stale, answers unchanged, refused with nothing written), a real re-read through `read_again`, two stale in one refusal, corrections-built then confirmed then Undo (both with and without an opening in between), exported marks, SC-11 (box burned, centre black, answers follow a later correction), save refusal, reopen, SC-16, SC-14, list, OD-7, OD-8 a (built and manual `worked_out == ["tip_minor"]`), OD-12 (manual check, document in Trash by SQL), and `record_state` staleness. `tests/test_donation_api.py` (+2): `opened_at` set once by the GET, PUT with answers → 400, a box saved, reopen. `tests/test_evals.py` (+2 tests and a `labelled_bundle` helper): the two SC-12 tests, including a `case.json` without the label and an unknown value being refused.

## Deviations from the plan
- `rebuild` returns a 3-tuple (adds `worked_out`) instead of the plan's pair, because `get()` needs the worked-out list from the same pass.
- `stale` is the reason string (or None), not a boolean; the plan says "stale when P7 can't rebuild it" and the page needs the reason.
- For a stale built check `worked_out` is `[]`; for a check by hand it is computed from the record's current run (best effort: an unexpected error is logged and gives `[]`, since it is advice only).
- "Read again" is tested through the app's real re-extract (`test_dining_receipts.read_again`), not SQL.
- No docs other than `evals/README.md` changed: docs/evals.md (the manifest gains `answers_from`, stale and refusal wording) belongs to SL-07 per the plan's P13; flag it if you want it earlier.

## Notes for the orchestrator / later slices
- `buildable` runs twice for a non-stale built check in `rebuild` (once in `stale_reason`, once for the answers); correct, only cheap queries.
- The list in `intake list` is ordered by case ID, not the bundle's order.
- `plans/donate-from-viewer/progress.yaml` was already modified in the tree; left alone and not staged.
- Not run (per rules): full suite, mypy, browser tests.
