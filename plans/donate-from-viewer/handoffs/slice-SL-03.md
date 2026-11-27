```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 1d96f28
end_head: 682bb89bf4318d6c548f46cee3195eb2868e5a56   # the code commit; the handoff commit follows it
commit: 682bb89bf4318d6c548f46cee3195eb2868e5a56
changed_files:
  - src/home_manager/documents/donations.py
  - src/home_manager/app/manager.py
  - src/home_manager/app/api.py
  - tests/test_donate_from_review.py
  - tests/test_donation_api.py (new)
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_from_review.py tests/test_donation_api.py tests/test_donations.py \"tests/test_share.py::test_session_uses_a_temporary_copy_and_never_touches_your_library\""
    exit_code: 0   # 58 passed, no skips
  - command: ".venv/bin/ruff check src/home_manager/documents/donations.py src/home_manager/app/api.py src/home_manager/app/manager.py tests/test_donate_from_review.py tests/test_donation_api.py"
    exit_code: 0
escalations: []
```

## What was done
- **`Donations.record_state(record_type, record_id)`** (P5). Read only. Returns `{record_type, record_id, document_id, name, reviewed, action, reason, check}`; `check` is `{id, status, built_from, source_kind, exported_in, opened_at, stale}` or null. Actions in the plan's order: statement → null with rule 1's reason (its check still shown); built check → `in_donation`; manual check → `open_check`; `buildable` refuses → null with the reason; `answers_for` finds nothing graded → `check_and_donate`; else `donate`. Unknown record id → `ValueError` "Financial record not found."; unknown type → the existing "Only receipts, statements and pay stubs…" message.
- **`Donations.donated(record_type, record_id)`**. Reads the state, calls `donate()` (unchanged), reads the state again and adds `created` (true when no check existed before). `donate()` and its SL-02 tests are untouched.
- **`Manager.donations()`**: refuses in a family view (`self.family`) with the plan's P11 message, as a `RuntimeError` (409 through the API), after the shared-session check.
- **API**: `GET` and `POST /api/donations/records/{record_type}/{record_id}` (`DonationDonate`, strict empty body). POST answers 200 with the state plus `created`. `record_type` is a plain string so an unknown one is a 400 as the plan's table says, not a 422.
- **Tests.** `test_donate_from_review.py` gained state tests: `donate` (confirmed, and unconfirmed with a correction), `check_and_donate` (auto-verified; rejected-then-undone; no check row, no folder, snapshot unchanged), `open_check`, `in_donation` (opened_at stays null), `donated` / `created`, a statement, rejected / trashed / retyped (and `start()` refuses the retype too), several receipts, a confirmed image group, a PDF over the page limit, an earlier version, and Restore (OD-5) both for a donated confirmed receipt (new check with a different id, `opened_at` null) and an auto-verified receipt with a manual check. New `tests/test_donation_api.py` (7 tests): POST created / again, SC-08, SC-04, statement 400, trash and restore through `/api/documents/{id}/trash` and `/restore`, 409 in a shared session, 409 in a real family profile.

## Deviations from the plan
- `check.stale` is always `None` in `record_state`. The plan says it reports staleness when P7 can't rebuild a check, but `rebuild` belongs to SL-04 (P7); I did not half-implement it. SL-04 should fill it in (and drop `None`).
- The "earlier version" and "several receipts" / "confirmed group" / "PDF over the page limit" cases are made by SQL on a recorded receipt, not by the real Inbox rewrite or real files. A real Inbox rewrite needs `organize_after_scan=False` plus a manual read and recording pipeline, and the library will not move a document to the Inbox. The refusal logic is the same code path (`buildable`).
- The shared-session API test sets `manager.session` to a stub dict (a real session needs an encrypted share); the family test uses a real family profile at the manager and API level.
- No docs changed (the plan puts them in SL-01 and SL-07).

## Notes for the orchestrator / later slices
- `confirm()` in the fixtures and "undo a rejection" are not the same: a rejection undone straight to verified leaves the record `check_and_donate`; undone to needs review and then confirmed it is `donate`. Covered by tests.
- Ids in `donation_checks` are reused after a delete (no AUTOINCREMENT); the Restore test creates a second check so the new id differs from the old one.
- `plans/donate-from-viewer/progress.yaml` was already modified in the working tree; left alone and not staged.
- Not run (per rules): the full suite, mypy, browser tests.
