```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 2   # Explore x2, read-only: located existing fixtures for the worked-out cases (their reports were verified by running the tests)
start_head: 937120babcc65b93775950b0fca6ab1736365cf3
end_head: 551ec7bf16c28b202b5a05c6ae90762958b7ea26   # the code commit; the handoff commit follows it
commit: 551ec7bf16c28b202b5a05c6ae90762958b7ea26
changed_files:
  - src/home_manager/documents/donation_answers.py (new)
  - src/home_manager/documents/donations.py
  - tests/donation_fixtures.py (new)
  - tests/test_donation_answers.py (new)
  - tests/test_donate_from_review.py (new)
  - tests/test_donations.py
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donation_answers.py tests/test_donate_from_review.py tests/test_donations.py"
    exit_code: 0   # 66 passed (26 + 33 + 7), no skips
  - command: ".venv/bin/ruff check src/home_manager/documents tests/donation_fixtures.py tests/test_donation_answers.py tests/test_donate_from_review.py tests/test_donations.py"
    exit_code: 0
escalations: []
```

## What was done
- **`documents/donation_answers.py` (pure, no database).** `CORRECTED_BY`, `standing()` / `standing_fields()` (latest correction exists and isn't an undo back to the first correction's `previous`), `printed()` (the printed-value test: header field `proposed` and converts to exactly the stored value, compared as magnitudes), `amount_due_worked_out()` (flag, or header doesn't print it, or its evidence cites only lines the new charges cite), `worked_out_fields()` (flags for the kind, less fields with a standing correction, in `CRITICAL` order), `current_fields()` (name rule), `build()` (P4: reviewed → correct/fixed with a complete row list; unreviewed → only a standing correction is `fixed`, rows an unchecked prefill; more than `MAX_ROWS` → rows None; nothing graded → `ValueError` with the plan's text).
- **`documents/donations.py`.** Module `source_kind(is_pdf, methods, exif_orientation)` (used by `start()` and `donate()`); `confirmed_by_you(db, record_type, record_id)` (verified + user + latest review event goes needs_review/proposed → verified); `proposal()` gains the "type was changed after it was read" refusal; `buildable()` (P5 rules 1–5); `current_record()` (the loader: row, merchant name, rows, corrections, review state, worked-out flags from `Ledger.worked_out_tip`, the run's saved header, `Ledger.current_details`, and `Ledger.record()["worked_out"]` for pay stubs); `answers_for()`; `donate()` (P6: existing check returned untouched, insert as `checked` with `built_from`, `IntegrityError` re-lookup, page failure → check deleted and a `ValueError`, trashed meanwhile → "It was moved to Trash while it was being donated.").
- **Tests.** `test_donation_answers.py` (pure), `test_donate_from_review.py` (service level: SC-02, SC-03, SC-05, SC-06, SC-07, SC-14; Reject undone; the worked-out cases from stubbed readings: pay stub taxes, dining tip with correction and undo, unprinted subtotal, return receipt, bills with no new charges / FR-118 / FR-142 b flag / due-now dropped / amount due set to held new charges on the model path / bill column engine; both-printed bill; insert race; page worker `TimeoutExpired` and `ValueError`; Trash during page making; `buildable` refusals), `donation_fixtures.py` (`record_receipt`, `record_paystub`, `confirm`, `reject_and_undo`, `correct`, `trash`, `snapshot`, small row readers), plus two `source_kind` tests in `test_donations.py`. I mutated the detection (dropped the evidence-subset rule; made `printed()` always true): the bill tests failed each time, so they pin it.

## Deviations from the plan
- `donate()` returns `get(id)` (the check dict); it does not report "created". SL-03's `POST …/records/…` needs `created`: compute it from whether a row existed before (or add a flag then).
- Pay stub `Ledger.record()["worked_out"]` also holds `total_deductions_minor`; `worked_out_fields` never returns it (not in `CRITICAL`), as the plan says. Asserted in a test.
- Fixture numbers differ from the plan's examples (receipt items LATTE 3.50 ×2 + SANDWICH 4.50 so the lines add up to subtotal 11.50 and the receipt is auto-verified; SC-03 edits SANDWICH to 6.00 rather than 11.00). Same behaviour.
- `buildable` returns the same 4-tuple as `proposal()`; `current_record`/`answers_for` are the loader names (the plan only said "the record loader").
- No docs changed in this slice (the plan puts them in SL-01 and SL-07).

## Notes for the orchestrator / later slices
- A bill printing "no previous balance or payments" path on the model (photographed) route is detected by the printed-value test (header amount due ≠ stored). The bill engine route needs the evidence-subset rule; both are tested.
- `confirm()` in `donation_fixtures.py` sends a verified record back to needs review first, so the latest review event is a Confirm; the UI never offers Confirm on an auto-verified record, but this is the shortest way to a confirmed one.
- `plans/donate-from-viewer/progress.yaml` was already modified in the working tree; left alone and not staged.
- Not run (per rules): the full suite, mypy, browser tests, `tests/test_evals.py` / `test_donate_browser.py` (they use `donations()` but only the default receipt kind).
