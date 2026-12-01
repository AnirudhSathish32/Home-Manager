```yaml
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b2b1be4af029e62a800532ee78eebbdbe3a45c00
end_head: 7f9dfa44964364c0644cc4c0bd471a80f11f7064   # the code commit; the handoff commit follows it
commit: 7f9dfa44964364c0644cc4c0bd471a80f11f7064
changed_files:
  - src/home_manager/finance/ledger.py
  - tests/test_receipt_corrections.py        # new: 7 tests (SC-162 Journeys A, B, C and the three variants)
  - tests/test_bill_corrections.py           # the SC-163 edit (test_sc119_variant_a_...)
  - tests/test_add_missed_line.py            # FR-170 flip, named below (not in the contract's list)
  - tests/test_planned_bugfixes.py           # FR-170 flip, named below (not in the contract's list)
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_corrections.py -q"
    exit_code: 0     # 7 passed
  - command: ".venv/bin/python -m pytest tests/test_bill_corrections.py tests/test_receipt_item_table.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_items.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_family_ledger.py tests/test_bills_ledger.py -q"
    exit_code: 0     # 295 passed, 1 skipped (opt-in browser test); run after the three fixes below
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_donate_from_review.py -q"          # extra: a file that calls correct_item, outside the row's list
    exit_code: 0     # 71 passed
  - command: ".venv/bin/python -m pytest tests/test_dining_receipts.py -k xd8 -q"       # extra: the same
    exit_code: 0     # 35 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py -k shares_charge -q"   # extra: the same
    exit_code: 0     # 4 passed
escalations: []
```

## What the code commit holds
- **`finance/ledger.py` (P9).**
  - `remember_line_amount` no longer filters on `document_kind='bill'`: every receipt remembers the amount its line printed when a correction is made.
  - `publish_receipt` builds `stored` for every receipt, so `apply_corrections` runs `guard_line_corrections` for receipts too.
  - `guard_line_corrections`: the reason tail is `Check the receipt's items and make the change again on the right line.` for a receipt and `Check the bill's lines …` for a bill (G3). A missing line says `the receipt no longer has a line N` (bills keep `the bill no longer …`). `rent` is already False for a receipt (`bill_kind` is not `rent`). The held wording of a bill is byte-identical.
  - Docstrings say bills and receipts. `_replace_items` and the identity rule are untouched (SL-06's `test_bill_corrections.py:151` still passes).
- **Return sign (a small addition to P9 that the plan does not list).** A return's lines are signed only after the guard runs (`set_receipt_direction` runs inside `apply_corrections`, after the guard), so the new reading's lines are positive while the amount remembered at correction time is negative. Without a fix every correction on a return would be held. The guard now compares amounts without the sign when `effective_receipt_direction` is `return` (`flat(...)`). Bills have no returns, so they are unchanged. This is what keeps `test_return_amounts_and_item_price_survive_reread` passing unedited.

## Tests
- **`tests/test_receipt_corrections.py` (new, 7).**
  - Journey A (one ordered test, steps 1 – 6, including "the same item ids" at step 5, the line 3 code and the cleared line 2 code at step 6 ending C-auto) and the final-state test (one receipt, four items, one correction row, `needs_review`).
  - Journey B (the stub lists all three goods; `MOUSE-9` is applied; C-auto).
  - Journey C (an image receipt through the vision double; `price:2` held with `line 2`, `1.00`, `3.52`; applied again on the first transcription).
  - Variants: made before this change (the row inserted by SQL with no remembered amount, compared with the stored 3999), a decided receipt (the `receipts` and `receipt_items` rows are byte-identical), and member + description (`member:2` inserted by SQL; both held naming line 2, 24.99 and 39.99).
- **The SC-163 edit.** `tests/test_bill_corrections.py::test_sc119_variant_a_receipts_price_correction_still_lands_on_its_position_with_no_reason` keeps its name (the contract lists it by name; its docstring now says the 5.00 is held). Positions are `(1, Napkins, 50)`, `(2, Coffee, 300)`, `(3, Bagel, 450)`; exactly one issue starting `Your change to line 2 (price: 5.00) wasn't applied:` that names `3.00` and `4.50`; `needs_review`. The old `details_json is None` assertion is dropped, because the held state now lives in `details_json`.

## Receipt tests whose position correction now holds (FR-170) — named before editing, as the contract allows
Both are outside the contract's SC-163 list; both flip only because FR-170 now guards receipts. I edited each minimally. Neither deleted anything.
1. **`tests/test_add_missed_line.py::test_a_stale_position_correction_never_lands_on_an_added_line_or_carries_its_name`.** The reading drops line 3, so `price:3` is now held (`Your change to line 3 (price: 31.00) wasn't applied:`, `needs_review`), as the bill sibling in the same file already asserts. Undoing a held correction no longer raises `Receipt item not found` (it is `undo_held_line`: nothing is written to a line). The last two assertions now say that: undo of the held entry works, Bag fee stays `(3, Bag fee, 50, key(1))`, and the reason goes. The test's other assertions stand.
2. **`tests/test_planned_bugfixes.py::test_item_only_correction_reapplies_and_undo_missing`.** The test sets line 1's amount to NULL by SQL, corrects it to 35, then reads again with a fixture that prints 4000 on line 1. By the rule that line now prints a different amount, so 35 is held and the line keeps 4000. I rewrote the re-read step: first the held case (4000, one issue starting `Your change to line 1 (price: 35.00) wasn't applied:`), then a second reading that prints no amount on line 1 (inline `publish_receipt`), where the correction is applied again (3500). The undo and split assertions that follow are unchanged.

## Things for the orchestrator
1. **`home` is not a category.** The contract's Journey A sets the Desk Lamp's category to `home`, but `RECEIPT_CATEGORIES` has no such name (`ValueError: Choose one of the listed categories`). The test uses `furniture & decor` (a constant `HOME`, commented). Every other expectation is the contract's. STUB-ONLINE's `lamp_category: home` in `tests/receipt_engine_fixtures.py` is unused by these tests.
2. **Held wording.** Reasons read `(code: LAMP-01)`, `(person: blair)`, `(name: Lamp)`, `(price: 5.00)` (`HELD_WORDS`); the contract's C-reason checks `line 2`, `wasn't applied`, `24.99`, `39.99` and my tests assert those plus the exact prefix.
3. **Member/description variant.** Renaming line 2 to `Lamp` means the reading no longer finds that item by description and amount, so today's rule keeps it as a worked-on item at the end (blair stays on it, with the "no longer finds" note). The contract's expectation (both held, naming line 2, 24.99, 39.99) holds; the test also asserts blair is on no printed line.
4. **Seed.** `seed_online` uses `online_stub(..., single=True)` with the engine fault double (two items cite their table rows `page-1-layout-table-1-row-1/3`); the seed reads `needs_review` as the contract says. The correction rows in Journey A go through `correct_item_fields` and `set_item_category` (the ledger calls behind `PATCH /api/receipts/{id}/items/2` and `PUT .../category`), not through HTTP.
5. **Not run (by instruction).** The full suite. Besides the row's commands I ran three extra targeted checks (listed above) for other files that call `correct_item`. I did not run `tests/test_bill_engine_record.py`, `tests/test_receipt_engine_record.py` (beyond `shares_charge`), `tests/test_bill_engine_browser.py`, or the rest of `test_dining_receipts.py`; none of the bill tests there use receipt position corrections that I could find by reading, but the orchestrator's one full run will tell. No failure appeared that I needed to compare with START_HEAD, so I made no worktree. The first run of the row's second command (before my sign fix and the two edits) failed three tests, listed above; they are not in `baseline-failures.txt`, I did not run them at START_HEAD (no worktree), and each failure traces to this change as explained above.
6. **Docs.** `docs/money.md` "Reading a statement or receipt again" (FR-170 wording) is SL-11's.

## Open issues
None blocking.
