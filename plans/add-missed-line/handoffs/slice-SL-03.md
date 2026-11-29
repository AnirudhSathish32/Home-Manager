```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b900fe8
end_head: 6ba81b4   # the code commit; the handoff commit follows it
commit: 6ba81b4
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_planned_bugfixes.py tests/test_correction_preview.py tests/test_record_history.py tests/test_items.py tests/test_paystub_split.py tests/test_dining_receipts.py tests/test_receipt_kinds.py tests/test_paystub_engine_record.py tests/test_reread_links.py"
    exit_code: 0
    note: "420 passed, 1 skipped (opt-in browser test), 9m31s; run once against the final tree, no fix was needed after it"
  - command: "grep -q \"A line you added\" docs/money.md"
    exit_code: 0
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_add_missed_line.py"
    exit_code: 0
escalations: []
```

## Retry note
This was a retry: the first worker stopped on a rate limit and left uncommitted changes (docs/money.md, `ledger.py`, `tests/test_add_missed_line.py`). I read the whole diff against the SL-03 contract and **kept all of it**. The diff was complete and correct, so I made no code change of my own. I ran the slice's verification command against it unchanged, and it passed. I committed it as is.

## What was built (SL-03, reading again)
- `_replace_items` takes added rows out of `earlier` so a reading's line never takes an added row's id. After the read and kept lines it moves them, with their lots, to the end in the order added. It returns `(kept, found_again)`.
- `publish_receipt`:
  - `stored` and `guard_line_corrections`' `printed` read read-lines only.
  - The kept-lines note and the OD-3 notes are combined in `validation_json` and the receipt goes to `needs_review`.
  - After `apply_corrections` it calls the new `add_lines_to_counted_total`, which is P4a after a reading (R-5, S-3, S-4). `counts_lines_sum` gained `read_only`, so the sum of read and kept lines only is compared. The added lines' amounts are then added to `total_minor`, and only then do `refresh_paid` and `refresh_splits` run.
- `publish_income`:
  - Only read lines are deleted and re-inserted, with their ids by position among read lines.
  - Added rows move out of the way (negated positions), then follow the read lines in their order.
  - `note_added_pay_lines_found_again` writes the OD-3 notes (same group and this period's amount) to `income_records`.
- `income_line_keys` skips added rows, so `apply_income_line_corrections`, `correct_income_line` and the history's pay line labels see read lines only.
- `added_lines_found_again` is the shared OD-3 matcher, which compares amounts as magnitudes. It writes one note per added line, with the text from the plan.
- Added rows are excluded (`AND added_key IS NULL`) in `_correct_item`, `_correct_item_field`, `_set_line`, `correct_line`'s lookup, `remember_line_amount`, the `apply_corrections` replays, `delete_item`'s ordinal count and the history's `receipt_item` position labels.
- `recategorise_items` keeps an added line from taking a reading's category and gives it memory's category only.
- docs/money.md "Reading a statement or receipt again": the "A line you added, after a record is read again" bullet, with the OD-3 and P4a sub-bullets.
- Tests (15 new in `tests/test_add_missed_line.py`):
  - SC-01 server: the added line is kept once with its values. A reading that finds one more line moves it after, with its lot, identification and category.
  - Stale `price:3` and stale `line_kind:3` never land on an added line or carry its name. FR-119's held correction on a read line still holds.
  - Pay stubs: a read "Bonus" correction stays on the read Bonus when an added "Bonus" is in the same group. A deleted read line stays deleted. A confirmed record read again changes nothing.
  - OD-3 for receipts and for stubs (group and this period decide), including the no-note cases.
  - SC-04: the rent bill with water added is read again, and `total_minor` is again 1,488.42. A bill that prints its new charges keeps them. S-3 (a kind correction to receipt keeps the total), R-4 (a corrected total stays) and S-4 (a kept line means no move).

## Deviations and open issues
- No deviations from the plan, no escalations.
- Not covered by a dedicated test: a pay stub with a tax line added and then read again with no other change. The Bonus test and the OD-3 stub test do show an added line surviving a stub re-read once, in order, with its id unchanged.
- SL-04 is untouched: the redirects for an added row (`correct_item_fields`, `correct_line`, `delete_item`, `correct_income_line`, Undo) are still to do. Until then the price, item-field and line-type paths refuse an added row ("Receipt item not found."). `delete_item` is not guarded against an added row (SL-03 changed only its ordinal count), so it would still delete one the old way, with a `deleted_receipt_items` row. SL-04 replaces that.
