```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 2863203
end_head: a7ccae8   # the code commit; the handoff commit follows it
commit: a7ccae8
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_record_history.py tests/test_correction_preview.py tests/test_paystub_forms.py tests/test_bill_kinds.py"
    exit_code: 0
    note: "285 passed, 1 skipped (opt-in browser test), 4m50s; run once against the committed tree (an earlier run of tests/test_add_missed_line.py alone: 85 passed)"
  - command: "bash -c 'grep -q \"Removed line\" docs/money.md && grep -q \"added_line:\" docs/money.md'"
    exit_code: 0
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py src/home_manager/app/api.py tests/test_add_missed_line.py"
    exit_code: 0
escalations: []
```

## What was built (SL-04, change, remove and Undo of a line you added)
- `ledger.py`, added rows redirect to their chain (P6):
  - `correct_item_fields` (and `correct_item`, which now goes through it) → `_correct_added_item`: the read line's validation, one chain row for the whole save, no `price:<n>`/`ITEM_FIELDS` correction. A blank, zero or negative price is refused on an added line.
  - `correct_line` → `_set_added_item` (Type, rent type with its mapped line kind, Person with `member_source`); `FamilyRouting.set_line_member` goes through it.
  - `delete_item` → `_remove_added_item`: row deleted, lots detached, evidence links dropped, chain row with `value` NULL, no `deleted_receipt_items` row, no position correction deleted. It still refuses a rejected receipt.
  - `correct_income_line` → `_correct_added_pay_line`/`_set_added_pay_line`: one chain version, the reading's sign rule (a non-earnings amount stored as a magnitude), at least one amount kept.
  - New `remove_pay_line` (added lines only; read line, missing line or stub, rejected stub refused with messages).
- Undo: the SL-01 temporary guard is replaced. The validation loop runs `lines_open` (P3 step 1) for an undone removal; the write loop calls `_undo_added_line`, which removes the line (undoing an add or a put-back), puts it back (undoing a removal: last position, direction or charge sign, category looked up again, new id) or sets back only the fields the chosen row's `previous` and `value` differ in. Every branch writes one Undo chain row (`UNDO_REASON`) read from the row before and after, so the invariant holds. "Changed again since" comes from the existing check.
- `_add_item`/`_add_pay_line` were factored into `_insert_added_item`, `_insert_added_pay_line`, `_write_added_chain`, `_move_counted_total` and `pay_line_json`, which the put-backs reuse (no behaviour change for the add; SL-01/SL-02 tests still pass).
- P4a: every change, removal, put-back and Undo asks `counts_lines_sum` before the change and moves `total_minor` by the line's amount difference, then `refresh_splits`.
- `api.py`: `DELETE /api/paystubs/{income_id}/lines/{position}`.
- Docs: docs/money.md "Corrections" (sub-bullet "Changing, removing and undoing a line you added"); docs/open-work.md "Money" (six entries from P12: OD-4, OD-5, OD-6, OD-1, OD-9/T-3, R-4).
- Tests (tests/test_add_missed_line.py, 16 new):
  - SC-05: price corrected to 0.75 through `PATCH …/items/3` → one chain row, no `receipt_item` correction, kept after a reading, Delete → row gone, no `deleted_receipt_items`, lot detached, history "Removed line: Bag fee", not back after another reading, another receipt untouched.
  - Item-field validation and the sign on a return receipt.
  - SC-01 Undo: add undone after a reading, removal undone (last, memory's category, review status), change undone, add after a change refused, undo row `previous`/`value`.
  - Undo of a removal refused on a rejected receipt, an earlier version and in Trash with nothing written.
  - S-2 rent bill: price 40.00 → 1,490.00, Undo → 1,488.42, Delete → 1,450.00, Undo of the removal, a second never-changed line undone, split equal to the total at each step.
  - R-3 credit bill: the line comes back as +5.00.
  - Bill Type and Person as chain versions with no `line_kind:<n>`/`member:<n>` rows; Undo writes back only what changed (the `member_id` set by SQL stays); a rent type and its line kind undone together.
  - A stale `price:3` survives Delete of the added line now at position 3.
  - Pay lines: Correct, `-100.00` stored as 100.00, empty amounts refused, Remove, Remove of a read line / missing line / missing stub / rejected stub refused, Undo of add, removal and change, Undo of a removal on a rejected stub refused.
  - **SL-03 carry-over (SC-04):** a pay stub with the "Federal tax" line added, read again with no other change → the line is there once (same id), values unchanged, chain row unchanged, printed amounts and the breakdown checks unchanged. It passed against SL-03's code with no fix.
- Every test of an added receipt line asserts the P2 invariant from SQL (`assert_chain_is_row` / `assert_pay_chain_is_row`: the chain's latest value equals the row's fields, NULL means no row), and printed amounts unchanged where relevant.

## Deviations and notes
1. No deviations from the plan. The new refusal messages not fixed by the plan: `remove_pay_line` on a rejected stub says "A rejected record's lines can't be removed."; Undo that finds a removal's row already back, or an add's row gone, says "It was changed again since; correct it instead." / "That line isn't there any more." (defensive, not reachable through the page).
2. `correct_item` (ledger) now delegates to `correct_item_fields`; behaviour for read lines is identical.
3. Not wrapped in `Store.transaction()` (the plan's add path is; the change, delete and Undo paths follow the existing code's plain connection, as the read-line paths do).
4. Not run: the whole suite and the browser tests (SL-05 and the final verification). Ruff was run on the changed files only.
5. Pre-existing and untouched, as SL-03 noted: SL-05 (the page) is not started; History Undo for added entries is server-side only here.
