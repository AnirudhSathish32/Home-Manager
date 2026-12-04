```yaml
slice: fix-holding-key-digits
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 4f8345f65aca68628bf0a8cdf5bc3e6161e992a2
end_head: <handoff commit; the code commit is 5f2c178ec3ae621900acd545be378d6e84c5c141>
commit: 5f2c178ec3ae621900acd545be378d6e84c5c141
changed_files:
  - src/home_manager/finance/investments.py
  - tests/test_investment_corrections.py
  - docs/money.md
  - docs/open-work.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_corrections.py tests/test_investments.py tests/test_investment_confirmations.py tests/test_statement_assets.py tests/test_tax_lots.py tests/test_provenance.py tests/test_investment_engine_record.py tests/test_investment_engine_generator.py -q"
    exit_code: 0   # 427 passed
  - command: "same tests/test_investment_corrections.py run with investments.py stashed (the pre-fix code)"
    exit_code: 1   # 4 failed (the four tests below), 22 passed
escalations: []
```

## What changed
- `finance/investments.py`: new `holding_name(name)` (NFKC, upper case, punctuation and legal suffixes removed, whitespace collapsed, numbers kept; uses `ledger.LEGAL_SUFFIX`). `holding_key` uses it. `ledger.normalize_name` is unchanged.
- `Investments.key_moves`: the ticker<->name comparison uses `holding_name` on both the reading and stored sides. A second pass handles old-form keys. A name-keyed reading holding that matched nothing and was not moved takes the stored statement holding (not archived) whose key is `name:` + `normalize_name(name)` when:
  - it is the only unmatched reading holding with that old key;
  - exactly one stored holding has that old key and is not already taken or claimed by the first pass;
  - the stored holding's `holding_name` equals the reading's.
  `write_holdings` then moves it exactly as it did for other key moves: same id, new key, no other row touched. No migration, no stored row rewritten except the key move.
- Docs: a new bullet in `docs/money.md` "Corrections" beside "A holding keeps its id when its key moves" (that bullet now says "same name (numbers kept)"); the digit-collision bullet in `docs/open-work.md` is replaced by what remains.

## One addition to the design (stricter, not looser)
The old-form move also requires the stored holding's name to equal the reading's by `holding_name`. Without it, a merged holding whose stored name is "Target Date 2050 Fund" would move onto a reading that only lists 2045. Same rule as the existing key moves (same name). If the names differ, nothing moves and the reading's holding is new.

## Tests (tests/test_investment_corrections.py, synthetic)
Each of (a)-(d) failed before the fix (run with the code stashed: 4 failed, 22 passed).
- (a) `test_names_that_differ_only_in_digits_are_two_holdings_with_their_own_values`: failed before (1 holding, not 2).
- (b) `test_key_moves_never_pairs_a_2045_reading_holding_with_a_stored_2050_holding`: failed before (a ticker-ed 2045 reading took the stored 2050). It also checks that the same name with a ticker still moves.
- (c) `test_an_old_form_key_moves_to_the_new_form_on_the_next_reading_keeping_id_history_and_correction`: failed before (the key stayed `name:TARGET DATE FUND`). It checks that the id, both value rows (as_of 2026-09-30 and 2026-10-31), the correction (7,100.00 still applies) and the lot are kept.
- (d) `test_an_old_form_holding_that_the_next_reading_shows_as_two_funds_does_not_move`: failed before (one holding, not three). After the fix: the old holding is unchanged, two new holdings carry the printed values 700000 and 450000, and the correction is held on the old one (HELD issue) and lands on neither new holding.
- (e) `test_merchant_normalize_name_still_strips_store_numbers`: passes before and after, as intended (unchanged behaviour).

## Callers left alone, and what to know
- `manual:` keys (`normalize_name`, l.~1397) are unchanged. They are keyed by name and issue date and are never statement identity.
- `holding_key` is also used by `confirmed_holding` (l.~1325), `write_events` (identifier only) and the exchange import (identifier keys, unaffected). Effect on `confirmed_holding`: a confirmation holding written by older code under a ticker-less name with digits keeps its old key and is not moved ("never a confirmation holding"). A later trade or re-read of that same name now makes a new holding instead of finding the old one. I did not change this because the design says to leave such callers alone; it is noted in `docs/open-work.md`. If you want it, a fallback lookup by the old key plus an equal `holding_name` in `confirmed_holding` is small.
- `evals/investment_pdf_layouts.py:88` (`AVOIDED`) still describes the digit-collision as a layout the generator keeps clear of. It is out of my permitted files, so I left it; the text is now stale.
- No stored rows were rewritten except the key move. No migration was needed.

## Part 2: a confirmation or trade finds a holding stored under its old name key

```yaml
slice: fix-holding-key-digits (part 2)
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b4f9f3592a5da1b0ce4d1f03090b3775e7faa662
end_head: <handoff commit; the code commit is 061b14009ba691bb54912930070f66d9fce957d8>
commit: 061b14009ba691bb54912930070f66d9fce957d8
changed_files:
  - src/home_manager/finance/investments.py
  - tests/test_investment_corrections.py
  - docs/money.md
  - docs/open-work.md
  - evals/investment_pdf_layouts.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_corrections.py tests/test_investments.py tests/test_investment_confirmations.py tests/test_tax_lots.py tests/test_investment_engine_generator.py -q"
    exit_code: 0   # 320 passed (the shell's exit=0 was of `tail`; pytest's own summary line is "320 passed")
  - command: "same test_investment_corrections.py -k confirmation with investments.py stashed (pre-fix code)"
    exit_code: 1   # 1 failed (the first test below), 2 passed
escalations: []
```

- `finance/investments.py`: new `find_holding(db, account_id, item)`. It looks up `holding_key(item)`. For a row with no identifier that finds nothing, it takes the one holding of the account whose `holding_key` is `name:` + `normalize_name(name)` and whose `holding_name` equals the row's, and updates only its `holding_key` to the new form (id, lots, values and corrections are kept). Zero or two or more matches find nothing. A `manual:` key can't match, because the lookup is by the `name:` form.
- Used by `confirmed_holding`, the exchange import and `write_events`. The activity and crypto lookups always carry an identifier today (`id:` key), so the fallback never runs there. Only `confirmed_holding` can reach it now, but all three share the one helper as asked.
- Tests (`tests/test_investment_corrections.py`, synthetic, through `publish_confirmation`):
  - `test_a_confirmation_finds_a_holding_stored_under_its_old_name_key_and_moves_the_key`: **failed before** (the key stayed `name:TARGET DATE FUND` and a second holding was made). It passes now: same id, key `name:TARGET DATE 2045 FUND`, the buy event is on that holding, and its lot and correction are kept.
  - `test_a_confirmation_of_a_fund_that_differs_in_digits_does_not_take_the_old_name_key_holding`: **passed before and after.** It is a guard. The old code never reused the old row, so it can't fail on the pre-fix code. It checks that a 2050 confirmation leaves the 2045 old-form row untouched and creates its own holding.
- `evals/investment_pdf_layouts.py`: removed the digit-collision entry from `AVOIDED`. The fund pool and generated cases are unchanged.
- `docs/open-work.md`: removed the confirmation caveat. `docs/money.md` "Corrections": a new bullet describing the fallback.
- No migration, and no stored row is rewritten except the key move on the next confirmation or trade.

## Part 3: a rate in a holding's name isn't part of its identity; the old-key fallback skips archived holdings

```yaml
slice: fix-holding-key-digits (part 3)
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 804954d5d872c8c3aeb4f1f24a3cf38e8e18cd0a
end_head: <handoff commit; the code commit is 2744ca062ef82c8aa9cbb9c8ed9ad84a0d036c98>
commit: 2744ca062ef82c8aa9cbb9c8ed9ad84a0d036c98
changed_files:
  - src/home_manager/finance/investments.py
  - tests/test_investment_corrections.py
  - docs/money.md
  - docs/open-work.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_corrections.py tests/test_investments.py tests/test_investment_confirmations.py tests/test_statement_assets.py tests/test_tax_lots.py tests/test_investment_engine_record.py tests/test_investment_engine_generator.py -q"
    exit_code: 0   # 418 passed
  - command: "same tests/test_investment_corrections.py run with investments.py stashed (pre-fix code)"
    exit_code: 1   # 4 failed (the four below marked failed-before), 29 passed
escalations: []
```

- `holding_name` first drops a number followed by `%` (`PERCENT_IN_NAME`: `4.10%`, `4.10 %`, `4%`, `.5%`; not a digit glued to a word, as in `B4%`), then normalizes as before. Every other number is kept. Because `holding_key` and the old-form move both use `holding_name`, they follow. A rate-only name (`Insured Deposit 4.10%`) has the same new key as old key (`name:INSURED DEPOSIT`), so it matches exactly and nothing needs to move.
- `find_holding`'s old-key fallback adds `AND archived_at IS NULL`. Docstring and docs no longer claim activity or exchange-import rows reach it (only a confirmation's trades do).
- Docs: `money.md` (percent bullet, reworded confirmation bullet), `open-work.md` (merged-holding correction caveat).

Tests (`tests/test_investment_corrections.py`):
- `test_a_confirmation_never_takes_or_revives_an_archived_old_name_key_holding`: **failed before** (the archived holding was taken and its key moved); passes now.
- `test_a_rate_in_a_holdings_name_is_not_part_of_its_identity` (unit: 4.10%, 3.95%, `4 %`, `4%`, `.5%` equal; 2045 vs 2050 differ; the two Ally CDs with different dates differ): **failed before**; passes now.
- `test_a_cash_sweep_whose_printed_rate_changes_stays_one_holding`: **failed before** (two holdings); passes now (same id).
- `test_an_old_form_holding_whose_name_prints_a_rate_moves_when_the_rate_changes` (stored `Target Date 2045 Fund 4.10%` under the old key, next reading `3.95%`): **failed before** (a second holding was made); passes now (same id, key moved, value from the new reading).
- `test_funds_and_cds_that_differ_in_more_than_a_rate_stay_two_holdings` (2045/2050 and the two Ally CDs, four holdings): passes before and after (a guard).

No migration. The full suite was not run.
