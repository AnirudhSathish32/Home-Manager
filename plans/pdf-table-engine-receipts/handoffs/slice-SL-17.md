```yaml
slice: SL-17
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 760eec47d48112855d6ed4e27249e0cb9d93ecad
end_head: 560a973d30dcab4f635902e9bd423fbdcd2f4366   # the code commit; the handoff commit follows it
commit: 560a973d30dcab4f635902e9bd423fbdcd2f4366
changed_files:
  - src/home_manager/finance/ledger.py          # CR6-1
  - tests/test_receipt_corrections.py           # :677 test updated, 4 new regressions, 2 helpers
  - docs/money.md                               # "Reading a statement or receipt again": the paragraph on a kept line; no heading renamed
checks:
  - command: "pytest tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_engine_record.py"
    exit_code: 0     # 221 passed (260 s)
  - command: "pytest tests/test_invoice_engine.py tests/test_receipts.py tests/test_dining_receipts.py tests/test_bill_engine_record.py"
    exit_code: 0     # 264 passed (358 s)
  - command: "pytest tests/test_returns.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_record_history.py"
    exit_code: 0     # 85 passed (94 s). The three runs are the slice's one command split in three (10-minute foreground limit): 570 passed = SL-16's 566 + 4 new.
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py"
    exit_code: 0
escalations: []
```

## The rule as built (finance/ledger.py)

**Carrying the basis through retention.** `_replace_items` calls the new `carry_basis(db, receipt_id, earlier, kept)` right after it decides which lines are kept (`item_worked_on`), before positions move. For each kept line:
- its `basis` is `[normalized description, amount, ordinal]`, from `item_keys(earlier)` for the description and ordinal and from the reading before this one (`line_corrections.read[str(old position)]`) for the amount;
- or, if that reading kept it too (its position is not in `read`), the basis it already carried in `line_corrections.basis[str(item id)]`;
- a stored `receipt_items.line_total_minor` is never used. A record with no `read` (before this feature), or a line no reading printed, gets no basis.

`line_corrections.basis` is rewritten each reading to hold only the lines kept in that reading: a line printed again is matched, no longer kept, and drops out. It is keyed by item id, which a kept line never changes. A null amount (a line printed with no amount) is a valid basis.

**A correction remembers it.** `remember_line_amount`, on the `unprinted` branch, copies the basis of the item at that position into `line_corrections.unprinted_basis[str(correction id)]`. With no basis the correction is `unprinted` with no entry, so it stays held as today. Both new keys are dropped from the JSON when empty, so a bill never carries them.

**The guard.** An `unprinted` correction now fits when either:
1. **The exact corrected price** (price corrections only): the reading prints, at that position, the corrected price, compared as for any price correction.
2. **Its basis:** `reading is not None`, the position is printed, the printed amount equals `basis[1]` (signed, as printed), and `printed_item(...) == (basis[0], basis[2])`.

Otherwise it is held, with today's reasons (no wording change). A non-`unprinted` correction is unchanged, and so is the legacy (`signed`, not `printed`) rule. A fitting `unprinted` correction stays `unprinted`: it is not promoted to `printed`, so the identity check applies on every later reading.

**MUG vs PAN (the identity rule I chose).** Amount alone cannot tell them apart (both +4.50), so the guard uses what retention uses, `item_keys`'s description and ordinal. The new static `printed_item` reads the description of the row the reading wrote at that position (after `_replace_items`, before any name correction is applied), normalizes it as `item_keys` does, and counts the earlier printed positions with the same description and printed amount for the ordinal. PAN at position 1 gives `("PAN", 0)`, not MUG's `("MUG", 0)`, so it is held. The MUG that returns gives `("MUG", 0)`. The check is only as exact as description and ordinal, as in retention. Known limits, both safe (they hold, never misapply):
- if you corrected the kept line's name, its basis carries the corrected name, so a reading printing the printed name stays held;
- a line printed with a different amount than its basis fits only through the exact-price rule.

**Added lines.** The brief's "an added line stays held" does not arise in this guard. `correct_item_fields` on an added line goes through the added line's own chain (`_correct_added_item`), never `record_corrections` by position, so it never reaches the guard and gets no `unprinted` entry. Regression (d) shows that, and tests the held case that does exist: a kept line with no known basis.

## The change to the :677 test, quoted

Renamed `test_cr5_3_an_empty_reading_is_stored_and_holds_a_correction_made_afterwards_on_a_retained_line` to `test_cr5_3_an_empty_reading_is_stored_and_a_correction_made_afterwards_on_the_retained_line_applies_when_the_same_line_returns`. It is a test of this feature's own behaviour, not contract-listed; no contract expected value changed. Docstring and ending, only:
```diff
-    """An empty reading is stored as `{}`. A correction made afterwards on the retained line is held when any later reading prints at that position, even one
-    printing the same amount the retained line last had."""
+    """An empty reading is stored as `{}`. A correction made afterwards on the retained line applies when the same mug is printed again at that position with the
+    amount it last printed (FR-170, CR6-1): it was held for ever before, whatever a later reading printed there."""
 ...
         record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])  # The same mug, printed again at position 1, +4.50.
-        [reason] = held_reasons(record)
-        assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:")
-        assert [row[3] for row in lines_of(manager, receipt_id)] == [None]
+        assert held_reasons(record) == []
+        assert [row[3] for row in lines_of(manager, receipt_id)] == ["MUG-01"]
```
The `read == {}` and `read == {"1": 450}` assertions stand. No other assertion was weakened or deleted. The CR5-1 test is unchanged and passes.

## Regressions (tests/test_receipt_corrections.py; through Extract and the real services)

| Test | On the old code |
|---|---|
| (a) `test_cr6_1_a_…`: MUG +4.50 with your category, empty reread (kept), code MUG-01 on line 1 (stored in `unprinted` with `unprinted_basis == {id: ["MUG", 450, 0]}`), held on another empty reread, then MUG +4.50 at position 1 twice: the code applies, no reason, correction rows unchanged, `basis == {}` after. | **fails** (the code stays null and the reason stays) |
| (b) `test_cr6_1_b_…`: MUG kept, price corrected to 4.00, held on an empty reread, then a reading printing a mug at 4.00 (own transcript `MUG_LINES`/`mug_outputs`, because 4.00 needs its own printed evidence line; the basis is 4.50, so only the exact price can apply it) twice: 400 stands, no reason. | **fails** (held with a reason) |
| (c) `test_cr6_1_c_…`: CR5-1 repro: code MUG-01 on the kept mug, PAN printing +4.50 at position 1, twice: held with "had not printed", PAN has no code, rows unchanged. Then MUG itself printed: the code applies. | the PAN half passes on old code (CR5-1 is held there too); **fails** at the last step (MUG's code is still held) |
| (d) `test_cr6_1_d_…`: the basis is removed from stored `details_json` (a line kept with no known basis): the same mug printing +4.50 at position 1 stays held, twice, `unprinted_basis == {}`. Then a line you added: its correction goes through its own chain, leaves the guard's state unchanged, and survives a reread. | the held half passes on old code; **fails** on the new `unprinted_basis` key |
| `test_cr5_3_…` (the updated :677 test) | **fails** (held for ever) |

Run by copying the new `ledger.py` to /tmp, restoring HEAD's, running `-k "cr6 or cr5_3"`, and copying the new file back: 5 failed. All pass on the new code.

## Notes
- Not run, by instruction: the full suite. SL-16's wider `details_json` list (test_migrations, test_bill_*, test_statement_forms, test_paystub_*) was not rerun: this slice adds `basis`/`unprinted_basis` only for a receipt's kept lines, and drops them from the JSON when empty, so a bill or a receipt with no kept line stores nothing new.
- `docs/money.md` "Reading a statement or receipt again": one paragraph reworded (the sentence that said an `unprinted` correction is "always held"); no heading renamed.
- Nothing escalated; no contract value changed. Nothing under `P:\` read. A scratch copy of the new `ledger.py` in /tmp was used for the old-code runs and restored.
