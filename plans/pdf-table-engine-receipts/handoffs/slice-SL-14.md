```yaml
slice: SL-14
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b2b31c4722cf32a2f74da3c19a1bdc5621de3269
end_head: 8dd8001b554c6c273ce57e58f01d2c8e93c75ed0   # the code commit; the handoff commit follows it
commit: 8dd8001b554c6c273ce57e58f01d2c8e93c75ed0
changed_files:
  - src/home_manager/finance/ledger.py          # CR3-1
  - tests/test_receipt_corrections.py           # CR3-1 regressions (4 new tests)
  - docs/money.md                               # "Reading a statement or receipt again": the guard's rule; no heading renamed
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_receipts.py tests/test_dining_receipts.py tests/test_bill_engine_record.py -q"
    exit_code: 0     # 474 passed (595 s)
  - command: ".venv/bin/python -m pytest tests/test_returns.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_record_history.py -q"
    exit_code: 0     # 85 passed (94 s); extra, they use Sale or return and kinds
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py"
    exit_code: 0
escalations: []
```

## CR3-1 as built (finance/ledger.py)

The sign heuristic (`previously_mixed`, `returned`, the unsigned `same()`) is gone. The guard now compares `now_prints == remembered` (or, for a price, `now_prints == to_minor(corrected value)`), always signed. Both sides are in the **printed** convention.

**Where the convention comes from.** `guard_line_corrections`' `printed` is read from `receipt_items` after `_replace_items` and before `apply_corrections` runs `set_receipt_direction`, so it is always the reading's own amounts. No normalization of it was needed. (Kept worked-on lines at the end of the list carry their stored amounts; both sides see the same stored value there, so they stay consistent.) The remembered side is the part that was stored-signed, and is what changed.

**Every writer of remembered amounts.**
1. `remember_line_amount` (the only writer for a new correction; every `correct_item_fields`, `_correct_item`, `_correct_read_line`, `correct_line` and undo path goes through it). It now stores the printed amount: `state["read"][position]` when the latest reading's amounts are kept (always, for a receipt, once it has a correction or a Sale or return change), else the stored line when no Sale or return change ever existed on the receipt (a stored line is then as printed, because only `set_receipt_direction` signs lines), else (a Sale or return change exists and `read` is absent: a receipt published before this change) the stored amount, **not marked as printed**. A bill keeps the old amount rules exactly, and never gets the marker.
2. `price_chain_start` fallback (inside `remember_line_amount`, for a prior price correction with no remembered amount): unchanged; the result is marked only if no Sale or return change exists.
3. The guard's own legacy fill (`state["amounts"][id] = before if found_chain else stored.get(position)`): unchanged; it never marks the correction as printed, so it stays legacy.
4. `state["read"]` (the reading's own printed amounts) is written by the guard. It is now written for a receipt whenever it has a line correction or a Sale or return change, and cleared when it has neither (the old code wrote it only `if found`). A bill still only `if found`. A new `remember_reading` also writes it before the first Sale or return change on a receipt with none, because after that change the stored lines are no longer as printed. It is called from `_apply_correction` just before `set_receipt_direction`; the family view copy's own `set_receipt_direction` is untouched.

**The marker and legacy detection.** `state["printed"]` is a list of correction ids (as text, like `held` and `undone`) whose remembered amount is in the printed convention. A correction is *legacy* when its id is not in it. The guard holds a legacy correction when the receipt (not a bill) `signed`: it has a Sale or return change (`direction_corrected`), or its effective direction is return. Nothing is dropped or rewritten: the correction row stays, `held` gets its id, and the reason reads "Your change to line N (what) wasn't applied: it was made before the amount a line printed was kept, and this receipt's amounts change sign with Sale or return, so it can't tell that line N, which prints X, is the line it was made on. Check the receipt's items and make the change again on the right line." Making the change again replaces it with a correction that has the printed amount, so it applies from then on. A legacy correction on a receipt that never was a return behaves as before (stored equals printed there), so SC-162's "made before this change" variant is unchanged. `line_state` returns the new `printed` key; nothing else reads it.

**Sign rule on a price.** "Exactly the corrected price" is now compared signed, in the guard's printed convention, like the rest. The only case that changes: a whole return whose lines print positive and a price you corrected (stored negative), where the reading now prints the unsigned corrected price. It used to apply through `abs`; it is now held, and the line ends with the same signed amount either way (its own printed amount, then signed by the saved return).

## Regressions (`tests/test_receipt_corrections.py`, through Extract and the real services)

| Test | Result on the old code |
|---|---|
| `test_cr3_1_a_correction_held_on_a_reread_is_still_held_on_the_identical_reread_when_the_receipt_is_a_saved_return`: the reviewer's repro (LAMP −4.50, PAN −5.00, MUG +4.50; direction saved as return; LAMP's code; reread with MUG only, twice, then as the first time). Held with "that line now prints 4.50, not -4.50." after the first reread and after the second identical one; MUG has no `LAMP-01`; correction rows unchanged; read as the first time the code applies and the reason goes. The state checks (`amounts == -450`, id in `printed`) come after the behaviour. | **fails** (the held reason is gone after the second identical reread: `[reason] = …` finds none) |
| `test_cr3_1_b_a_correction_made_before_printed_amounts_were_kept_is_held_on_a_return_never_guessed`: the same state with the remembered amount and `printed` removed (two variants: none at all, and one with the stored −450 marked not printed). Held on the first and second reread and when the lamp is read at line 1 again, with the legacy reason; MUG has no code; rows unchanged. Making the change again then applies it. | **fails** on the old code, but at the new legacy reason's wording on the first reread (the old code also holds there, with its usual reason); the second-reread leak itself is shown by test a |
| `test_cr3_1_c_a_whole_return_you_made_from_a_printed_sale_keeps_its_correction_across_rereads`: MUG prints +4.50, saved as a return (stored −4.50), code correction remembered as **+450**; two identical rereads keep `(1, MUG, -450, MUG-01)` with no reason. SL-08's whole-return case in the printed convention. | fails (remembered −450 under the old code) |
| `test_cr3_1_d_a_purchases_corrections_keep_applying_across_rereads`: a plain purchase's code applies on every identical reading, no reason. | passes on both |

Also unchanged and passing: CR1-1 (exchange swap), CR1-1's whole return (the extraction signs it itself, printed −2500), CR2-1 (MUG +450 → LAMP held, and its reverse), SL-12/SL-13's tests, the SC-162 journeys and variants, `test_return_amounts_and_item_price_survive_reread` (direction saved on a printed sale, price correction remembered as +4000, reread applies), and every `tests/test_bill_corrections.py` test.

## Deviations and notes
- No contract value changed; nothing escalated. FR-170's wording ("prints the amount the correction was made on") is what the guard compares now.
- `details_json` of a receipt with a line correction or a Sale or return change now also holds `line_corrections.read` (it did for a bill with corrections already). A receipt with neither has none, so `details_json` of ordinary receipts is untouched (the `receipt_segments`, `dining`, `kinds` suites pass).
- A new correction on a receipt with a Sale or return change made before this change and not read since (no `read` yet) is stored without the marker, so if the receipt is read again it is held with the legacy reason until the change is made again (after any reread `read` exists). That is the only case where a new correction can be held for lack of a printed amount. The human's "hold rather than guess" rule applies.
- A legacy correction on a receipt whose own reading is a return (effective direction return, no Sale or return change) is also held, per "is or was a return", although its stored amount is then as printed. It costs a To check reason only.
- Only a bill's guard stays byte-identical in its held wording and amounts rules; its `printed` marker is not written.
- A 4th Codex review of this change is the human's decision (progress.yaml); not part of this slice.
- Not run, by instruction: the full suite. Nothing under `P:\` was read. Scratch copy `/tmp/ledger_new.py` was used to check the regressions against the old `ledger.py` and restored.
