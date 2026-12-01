```yaml
slice: SL-10-FIX
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ef3277b9c156a136a9a0a48443c031441e095692
end_head: a710e6b1decbe009be4cf7933a134a8783326859   # the code commit; the handoff commit follows it
commit: a710e6b1decbe009be4cf7933a134a8783326859
resolves: SL10-E1
changed_files:
  - src/home_manager/documents/item_tables.py      # the fix (charge_tables.py untouched)
  - tests/test_receipt_engine.py                   # 3 new tests (4 cases) for `601 T`, `601T` and the OD-9 negatives
  - tests/test_receipt_engine_generator.py         # the six cases and the xfail mechanism removed
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py -q"
    exit_code: 0     # 318 passed (1m54s)
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_generator.py -q"
    exit_code: 0     # 257 passed, 120 skipped (each case skips in the receipt or the invoice test it does not belong to), 0 xfailed, 0 failed (4m42s)
  - command: ".venv/bin/python -m pytest tests/test_bill_engine.py tests/test_bill_engine_generator.py tests/test_paystub_engine.py tests/test_table_engine.py -q"
    exit_code: 0     # 1032 passed, unchanged behaviour (4m55s)
  - command: ".venv/bin/ruff check src/home_manager/documents/item_tables.py tests/test_receipt_engine.py tests/test_receipt_engine_generator.py"
    exit_code: 0
escalations: []
```

## The fix (`src/home_manager/documents/item_tables.py`)
The cause was in the shared row shape: `charge_tables.cells_of` takes a whole number as a cell only when it is alone in its run, and `JOINED_MARK` needs a decimal point. I fixed it inside the item engine, in `prepared`, so `charge_tables` is untouched and the bill and pay-stub readers are byte-for-byte as before.
- **Joined (`601T`).** `split_marks` splits a word that is digits and a mark into an `integer` token and a `text` mark token, as it already does for `12.99T`. It does so only in the line's last run, and not in the label run (`JOINED_WHOLE`).
- **Apart (`601 T`).** `whole_with_mark` returns an `ItemLine` (a `Line` subclass) when the line's last run is exactly a whole number and a mark within `MARK_GAP` of it. `shaped(line)` is what `classify` and `_row_or_text` give to `charge_tables.shape`: the same line with the mark token taken out of that run, so the run is the lone whole number `cells_of` already takes. The line itself keeps its tokens as printed, so `mark_of` reads the mark exactly as for a decimal amount. The cell token is the same object, so the column, the integer kind and the role pass behave as for a JPY row with no mark.
- **OD-9 and the mark rule.**
  - The mark must be one to three capitals, not in `NEVER_MARKS` (CR, DR, units, ISO codes), and not `AM` or `PM` (a time such as `10 AM`).
  - The label run (the first run) is never touched, so `12AB`, `12 AB` and a code before the label stay label text.
  - A whole number is still money only when it lands in an amount column: it is a cell like any lone whole number, and the existing column rules decide.
  - A mark counts only in the line's last run, where a tax mark sits after the line total. A `12AB` in a middle run, with an amount after it, stays text.

## Tests
- `tests/test_receipt_engine.py` (after the SC-169 tests):
  - `test_sc169_step4_a_whole_number_amount_with_a_tax_code_mark_is_the_amount_and_its_mark` (apart and joined). A JPY receipt of three rows (two with `T`, one with none) gives amounts `601`, `420`, `300` in one `integer` column, marks `T`, `T` and none, labels and codes unchanged, no unplaced line and no other table.
  - `test_sc169_step4_the_mark_words_of_a_whole_number_are_the_printed_mark`: `mark_word_ids` are the printed `T` words.
  - `test_sc169_step4_a_code_like_word_in_a_label_and_a_time_are_never_an_amount_or_a_mark` (the negative): `CABLE 12AB`, `TEA 12 AB`, `LUNCH ... 12AB ... 300` and `OPENED ... 10 AM` give the amounts 450, 150 and 300 only, marks none, labels unchanged, and the time line is text.
- `tests/test_receipt_engine_generator.py`: `WHOLE_NUMBER_MARK`, `ESCALATED_RECORD`, `ESCALATED_ROWS`, `escalated()` and the xfail marks are deleted, and `ROW_CASES` is folded into `CASES`. I also deleted `test_generator_only_every_variation_is_also_read_by_a_case_that_passes_through_the_record` (about the escalated files only; the coverage test above it still checks every FR-174 tag) and the escalated skip in `probed_cases`. The generator's draw and expected values are unchanged, and all 120 cases pass with zero misses.

## Notes for the orchestrator
- The first run of my negative test expected `OPENED 10 AM` to be an unplaced line. It is plain text (unplaced lines are label-and-amount lines), so I corrected the test's expectation. The engine is unchanged by that.
- Docs (`docs/documents.md`, FR-151's whole-number wording) belong to SL-11. The item engine now reads a whole number followed by a mark, which that doc should say.
- The full suite was not run (by instruction). No scratch files are left in the repo.
