```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: defd941
end_head: 1ca10d8   # the code commit; the handoff commit follows it
commit: 1ca10d8
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_correction_preview.py tests/test_record_history.py tests/test_paystub_forms.py tests/test_bills_ledger.py"
    exit_code: 0
    note: "137 passed, 1 skipped (opt-in browser), about 2 minutes"
  - command: "grep -q \"POST /api/paystubs/{id}/lines\" docs/money.md"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src/home_manager/finance/ledger.py src/home_manager/app/api.py tests/test_add_missed_line.py"
    exit_code: 0
escalations: []
```

## What was built (SL-02, pay stubs)
- `ledger.py`: `Ledger.add_pay_line(income_id, key, values, reason)` / `_add_pay_line` (P3 for pay stubs): one `Store.transaction()`, `lines_open(db, "income_record", id)` (SL-01's helper already picked the table), repeated key answers `correction_ids: []`, validation (description by `item_value`, group in `paystub.GROUPS`, `current`/`ytd` exact `money`, blank counts as absent, at least one), the sign rule (earnings as entered, every other group a magnitude), the row at `max(position)+1` with category `other`, `locator_json '{}'`, the key, then the chain row `added_line:<key>` on `income_record` (`{"description","group","current","ytd"}`, money as exact decimal text). Answer `{**record, "correction_ids": [id]}`. No `income_records` column is written. `check_added_key` is now a shared helper (`add_item` uses it too; same message).
- `record()` gives every pay line `added` (bool) and pops `added_key`.
- History: `history()` routes `added_line:` rows on `income_record` through SL-01's `_added_line_entry`; `added_line_summary` now summarises a pay line ("Bonus · Earnings · 100.00 USD this period · 1,200.00 USD year to date"; a missing amount is left out; group title from `paystub.GROUPS`).
- `api.py`: `AddPayLineInput` (strict, key pattern, `group` a plain string) and `POST /api/paystubs/{income_id}/lines`.
- docs/money.md "Corrections": a "Pay stub lines" sub-bullet under "Lines you add".
- Tests (17 new in `tests/test_add_missed_line.py`): SC-04 add (gross 52,000.00 / net 40,000.00 stub: both breakdown checks go from not matching to matching, line category `other`, `income_records` row unchanged, worked-out taxes, `Manager.paystub` runs, history entry text); one-amount/each-group/reason; nine refusals with a snapshot of `income_lines`, `record_corrections`, `income_records`; bad key, unknown field, missing stub; SC-06 (rejected, earlier version, Trash, each with its message, snapshot unchanged); SC-08 (same key twice, two keys, two threads); restart; Empty trash; sign rule ("-12,000.00" / "(12,000.00)" stored as 12,000.00 and the check matches; earnings "-50.00" stays negative); OD-6 pin (`tax_year.jobs` withholding figures and per-check values are 0 for federal/state/Medicare before and after the add).

## Deviations and notes for the orchestrator
1. None from the plan. The Undo guard SL-01 added (`"Undo of a line you added isn't available yet."`) already matches `added_line:` on any record type, so it covers pay stubs until SL-04.
2. Not done here (later slices, as the plan assigns): `income_line_keys` still counts added rows in its ordinals and `correct_income_line` still treats an added row like a read line (SL-03/SL-04); `publish_income` doesn't protect added rows from a reading (SL-03); `remove_pay_line` and the pay-line chain versions (SL-04).
3. Pay-stub `record()` no longer returns `added_key` on its lines (the SL-01 note); it returns `added` instead.
4. The OD-6 test also runs `Manager.paystub` on the added stub; it passes with no tax tables loaded (`withholding` is not None).
5. Not run: the whole suite, ruff over `src tests` (ruff on the three changed code files passes; the docs and test file also pass).
