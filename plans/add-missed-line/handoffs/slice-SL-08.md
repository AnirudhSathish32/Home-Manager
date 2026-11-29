```yaml
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 84c8c36
end_head: 95ba84e   # the last code commit; the handoff commit follows it
commits:
  - 3a2a092  # fix 1: letters alone are not a currency code
  - 2d2a799  # fix 2: Correct… stays open after Add a line
  - 95ba84e  # fix 3: item-sum warning follows the lines (OD-4)
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_record_history.py tests/test_correction_preview.py tests/test_paystub_forms.py tests/test_bill_kinds.py tests/test_items.py tests/test_reread_links.py tests/test_dining_receipts.py tests/test_receipt_kinds.py tests/test_receipt_tax_codes.py tests/test_extraction.py tests/test_reextraction.py tests/test_finance.py tests/test_bill_printed_total.py"
    exit_code: 0
    note: "1135 passed, 1 skipped (opt-in local browser test in test_bills_ledger), 16m45s. Run on the final tree of fix 3. test_finance.py holds the money parser tests; test_extraction.py / test_reextraction.py / test_receipt_tax_codes.py / test_bill_printed_total.py cover the reading's checks, which fix 3 now routes through the shared function."
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_record_components_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
    note: "32 passed, 3m48s; run on the final tree (and once after fix 2, same result)."
  - command: ".venv/bin/ruff check src/home_manager/finance src/home_manager/documents/extraction.py src/home_manager/core/money.py tests/test_add_missed_line.py tests/test_finance.py tests/test_add_missed_line_browser.py"
    exit_code: 0
  - command: "each new regression test against the pre-fix source (git stash of src/, or of document_v2.js)"
    exit_code: 1
    note: "all new/changed tests fail before their fix (listed below) and pass after."
escalations: []
```

## Fix 1: unparseable amount ("abc")
`src/home_manager/core/money.py` `to_minor`: a trailing three letters count as a currency code only when what comes before them has a digit (`re.search(r"\d", code.group(1))`). "12.00 USD", "12.00 EUR" (currency differs), "25.00 usd" and the codes inside negative marks ("(-25.00 EUR)", "-62.91 USD") work as before; "abc", "xyz", "-abc", "(abc)", "$abc" now fall through to the not-a-number check ("Amount is not an unambiguous number (use digits, optional thousands commas and a decimal point)."). Only a trailing code is supported by the parser ("USD 12.00" never was); I kept that. "12abc" still says the currency differs (it has a digit), which I judged acceptable.

Tests (all failed before the fix):
- `tests/test_finance.py::test_letters_alone_are_not_a_number_and_not_a_currency_code` (7 params: abc, xyz, ABC, " abc ", -abc, (abc), $abc)
- `tests/test_finance.py::test_a_real_printed_currency_that_differs_is_still_named_as_such` (passes before and after: it is the guard)
- `tests/test_add_missed_line.py::test_a_price_that_is_not_a_number_is_refused_on_a_read_line_with_the_not_a_number_message_and_writes_nothing` (price PATCH on a read line: abc, xyz → 400 with the message, state unchanged)
- `tests/test_add_missed_line.py::test_fr01_a_receipt_line_that_is_invalid_is_refused_and_nothing_is_saved` (the `abc` param now asserts the message; a new `xyz` param) — Add a line API
- `tests/test_add_missed_line.py::test_the_item_fields_of_an_added_line_are_validated_like_a_read_lines_and_a_refused_save_writes_nothing` (`abc` now asserts the message)

## Fix 2: Correct… closes after each Add a line
`src/home_manager/app/static/document_v2.js` (add form's submit handler): the redraw after a save (`doc2Changed` → `doc2Ledger` → `doc2Decision`) builds a fresh, closed Correct…. The handler now notes whether Correct… was open before the save and, after the redraw, calls `state.cc.openCorrect()` again and focuses `#doc2-add-line`. It is a no-op when Correct… was not open (a confirmed pay stub's Add is offered without it; closed stays closed). No other Correct… rule changed: a confirmed record still hides Add until Correct… is opened, a row's own Correct save still closes it, the Undo toast's redraw is unchanged. Strict CSP untouched (no new assets), the new row is marked "Added by you" by the existing renderer.

Tests:
- New `tests/test_add_missed_line_browser.py::test_correct_stays_open_after_an_add_so_the_next_missed_line_is_added_without_reopening_it` (confirmed receipt: open Correct…, add "Bag fee", check Correct… still expanded, Add a line visible and focused; add "Carrier bag" with no Correct… click; both rows "Added by you"; DB has both rows and two chain rows; closing by hand hides Add again). Failed before the fix at the first `aria-expanded=true` assertion.
- Updated `test_sc02_sc01_sc05_sc06_...`: after the add on a confirmed receipt it now expects Correct… open and Add visible (it expected hidden); and later it opens Correct… only if not already open (the earlier add leaves it open).

## Fix 3: re-check the item-sum warning when lines change (OD-4)
- `src/home_manager/finance/document_checks.py`: new `item_sum_check(items, amounts, currency, derived=False)` returning `(checked, issue_text_or_None)`, plus `discount_parts` (moved here from extraction, which keeps the name as an alias) and the constants `ITEM_SUM`, `SUBTOTAL_DERIVED`. It is the reading's arithmetic exactly: lines' sum (less the part of an order discount the subtotal already has taken off; none for a worked-out subtotal) against the subtotal, not checked when there is no subtotal, no lines, a line without an amount, or an item with its own discount. It lives here, not in `extraction.py`, because `extraction` imports `ledger`.
- `src/home_manager/documents/extraction.py`: both sites that wrote the warning (the printed-subtotal check in `normalize`, the "worked out from the total" check in `unprinted_amounts`) now call `item_sum_check`, so the reading and the re-check cannot drift. Same texts, same `cross_checks` counting (the whole existing extraction suite passes unchanged).
- `src/home_manager/finance/ledger.py`: new `Ledger.refresh_item_sum(db, receipt_id)`. It reads the stored rows and amounts (total = printed total when set, as `net_subtotal` does), finds the stored warning by its `Item line totals (` prefix, and rewrites only that entry in `validation_json`: removed when the lines add up, replaced in the same position with the new numbers when they still don't, appended when a change breaks a sum that matched. It keeps the "worked out from the total" wording if the stored warning had it. Skips rejected records. Called right after `refresh_splits` in `_add_item`, `_set_added_item` (change of an added line and the Undo of a change), `_remove_added_item` (delete, Undo of an add), `_put_back_added_item` (Undo of a removal), `_correct_item` (a read line's price correction, and its Undo, which re-enters it with `signed=True`) and the read-line branch of `delete_item`. `refresh_splits` itself is deliberately not hooked: it also runs at publish and for header changes, where rewriting the reading's own warnings is not wanted.
- Corrections / Undo: item corrections write no `resolved_issues_json`, so nothing there can bring a stale item-sum warning back; the check is recomputed from the rows each time, so any order of change and Undo ends at the warning the lines imply. Header-field corrections (subtotal etc.) resolve issues by label prefix as before and do not touch this warning.
- Docs: `docs/open-work.md` "Money" entry removed; `docs/money.md` "Corrections" updated in three places (the old "stay until you Confirm" sentence, the receipt-items bullet, and a new "The item-sum warning" bullet under lines you add). No code comment cited the old wording.

Tests (all fail before the fix), in `tests/test_add_missed_line.py`:
- `test_sc03_a_receipt_short_by_a_line_takes_it_and_the_lines_match_the_subtotal` (updated: the added-line receipt and its price-corrected twin both end with no stored issues, same review state)
- `test_od4_adding_the_missed_line_removes_the_item_sum_warning_and_undo_brings_it_back_with_its_numbers` (the SC-03 receipt 0.50 short, plus another stored warning that stays; add → gone; Undo → back with the original text; review status unchanged)
- `test_od4_a_line_that_leaves_the_lines_short_takes_the_new_sum_into_the_warning_and_a_change_to_it_follows`
- `test_od4_a_read_lines_price_correction_and_its_undo_move_the_warning_and_a_removed_read_line_changes_its_numbers`
- `test_od4_a_change_that_breaks_a_sum_that_matched_adds_the_warning_and_no_other_warning_is_touched` (also: no subtotal → nothing added)
- `test_od4_a_return_receipts_warning_follows_its_negative_lines`

## Decisions to note / for the orchestrator
- **Review status untouched.** Nothing ties status to this warning in the ledger (status is set by the reading and `_apply_correction`'s auto-verify on header corrections), so I changed no status. Consequences: removing the warning leaves a `needs_review` record in review with one warning fewer, to be Confirmed (the SC-03 test asserts `needs_review`, source `None`, no review event); adding the warning to a record the reading had auto-verified leaves it verified with a stored warning. `refresh_paid` does demote to `needs_review` when it adds a warning, so demoting on an added item-sum warning would have a precedent. That is a status-semantics change, so I did not make it. Say if you want it.
- **Wording of an added-back warning** is always the printed-subtotal wording ("…do not equal the subtotal (Y)."), since the record doesn't keep whether the reading worked its subtotal out; a stored "worked out from the total" warning keeps its wording while it stays. 
- **Undo order:** a warning that returns after an Undo is appended last, not in its old position among other stored warnings (the text and numbers are the original's).
- **Not covered, by design:** a read line's deletion has no Undo anywhere in the app today (it only suppresses the line on later readings), so there is no "Undo of deletion" path to test; reading the document again re-runs the reading's own check and was not changed; a correction of the subtotal field itself does not re-run this check (it never has).
- **`docs/bugs.md` not updated:** the agent-testing skill defines only how to record a finding, not how to mark one fixed, so I left both 2026-11-29 entries as they are.
- The first browser run after fix 2 failed one existing assertion that the page redraw leaves Correct… closed on a missing-line receipt; that test was updated (see fix 2). No flakes seen in the final runs.
