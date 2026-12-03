```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 1822b328f5b5d437d1466619ded14377d1de3ba7
end_head: 3cf48d49daa2d7311959686b94c25f923ae1e62c   # the code commit; the handoff commit follows it
commit: 3cf48d49daa2d7311959686b94c25f923ae1e62c
checks:
  - command: '.venv/bin/python -m pytest tests/test_investment_corrections.py -k "unit or two_candidates" -q'
    exit_code: 0   # 14 passed
  - command: '.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc176_b or sc176_c_unit or sc185_step3" -q'
    exit_code: 0   # 3 passed
  - command: ".venv/bin/python -m pytest tests/test_investments.py tests/test_provenance.py tests/test_statement_assets.py tests/test_tax_lots.py tests/test_traces.py tests/test_investment_confirmations.py tests/test_migrations.py tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature -q"
    exit_code: 1   # 101 passed, 3 failed; the 3 are tests/test_traces.py (return/tax-zen, engine steps, family figures): node rejects --allow-fs-read. All three are listed in baseline-failures.txt (START_HEAD). Everything else in the command passes, including both pins and test_migrations (32, with the new 085 test).
  - command: ".venv/bin/python -m ruff check src tests/test_investment_corrections.py tests/test_investment_engine_record.py tests/investment_engine_fixtures.py (and the other touched test files)"
    exit_code: 0
  - command: "mutation probes (not committed): key_moves allowing a manual/confirmation candidate; key_moves moving with two competing reading holdings"
    exit_code: 1   # each made the matching new test fail, then the code was restored
escalations: []
```

# SL-03 handoff: the printed price, migration 085, key moves and held corrections

## Changed files
- `src/home_manager/library/migrations/085_investment_printed_price.sql` (new): `ALTER TABLE investment_valuations ADD COLUMN price_text TEXT;` and `PRAGMA user_version=85;`. Nothing else; existing rows keep it NULL.
- `src/home_manager/documents/extraction.py`: `investment_price` (P7.1) and its use in `investment_rows` (holdings now carry `price_text`); `publish` appends the held issues returned by `publish_statement` to `record["issues"]` (P7.4 step 4).
- `src/home_manager/finance/investments.py`: `key_moves` (new) and a rewritten `write_holdings` (P7.4 steps 1 – 6), `publish_statement` (validation = reading's issues + held, returns `held`; `kept_reviewed` returns before any of it, unchanged), `holdings()` selects `v.price_text`, `holding_view` returns `price_text`.
- Tests: `tests/test_investment_corrections.py` (new, 14), `tests/test_investment_engine_record.py` (new: SC-176 b, the `sc176_c_unit` test, SC-185 step 3), `tests/test_migrations.py` (a `085` test), `tests/investment_engine_fixtures.py` (`c_holdings`, `c_money`), and the two pins `tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added` and `tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature` (001 – 084 exactly, names and order; then at most `[]` or `["085_investment_printed_price.sql"]`; nothing else changed).
- Not touched: specs, plan, `progress.yaml`, approvals, `delegations.log`, `docs/open-work.md` (both it and `progress.yaml` were modified before the slice and stay unstaged). No docs edited (SL-09 owns them).

## What was built
- **Price (FR-188, every reading).** `bill_tables.printed_rate(text.replace("$",""), currency)`: `price_minor` half up and magnitude; `price_text` (sign and parentheses removed) only when the value isn't whole minor units; never a precision issue. A text that is no number, or a currency with no minor-unit rule, takes today's `money` path. `10.1200` is 1012 with no text; `23.4567` is 2346 with `23.4567`; `99.875` is 9988 with text. `holding_view` sends `price_text` beside `price` (SC-176 step 5's server side; the page is SL-07).
- **`write_holdings`.** Exact key matches for every reading holding first; then key moves; then values updated in place (id and `created_at` kept; `price_text` written), stale statement/quote value rows of the date deleted after; `reapply_holding` by holding id; then held issues. A holding listed twice in one reading is one holding. It writes each listed holding's id into its `record["holdings"]` entry as `holding_id` (P7.4 step 5; `provenance` use is SL-07).
- **Key moves (D-P4, G5).** Candidates: `source='statement'`, `archived_at IS NULL`, key `id:`/`name:`, same normalized name; a reading with an identifier takes candidates with none, one without takes candidates with one. Key and identifier change on every reading date; terms only from the newest statement (as before). Manual and confirmation holdings never move or take a value.
- **Held.** Every non-manual holding not listed by this reading whose latest correction has `value <period_end>` gives `Your change to NAME (value on DATE) wasn't applied: this reading doesn't list that holding. Check the holdings and make the change again.` (stored name, holding id order). The correction row stays; it applies again, and the issue goes, when a later reading lists the holding. `kept_reviewed` writes nothing (snapshot test over five tables).

## Choices to check
1. **Stricter than the plan on ambiguity (no contract value changes).** P7.4 step 2 excludes holdings matched in step 1 or by an earlier move. I also refuse a move when two or more unmatched reading holdings share the same normalized name and identifier-ness (they compete for the same stored holding, so which one a correction lands on would be arbitrary). Then no move: they are new holdings and the stored one is held if corrected. The contract's cases (one exact + one new; two stored candidates for one reading holding) behave as written. Test: `test_unit_two_unmatched_reading_holdings_competing_for_one_stored_holding_move_nothing`. If the orchestrator prefers the plan's literal first-wins order, it is one condition in `Investments.key_moves`.
2. **Held and "listed without a value".** "Not written by this reading" is read as "not listed". A holding that is listed without a value loses its value row and its correction doesn't apply, but gets no held issue (the issue's wording says "doesn't list"). Spec FR-194 (b) says "no longer lists", so this follows it; flagging as a possible gap.
3. **The confirmation holding in the D-P4 test is a direct SQL insert** (`source='confirmation'`, a CUSIP), not `publish_confirmation`; the hand-entered CD uses `add_holding`.
4. **The scan test (SC-176 b)** drives a real one-page image-only PDF through `ReceiptService` + `ExtractionService` with the model doubles answering in question order (as `test_investments.py` does), citing lines by reading the saved evidence lines. It asserts EXP_BROK's holdings (`price_text` and cost basis included), `cross_checks == 1`, `issues == []`, the stored rows through `c_account` / `c_holdings` / `c_money`, the `price_text` the Investments API sends, and no native-anchoring wording.
5. **SC-185 step 3** is tested at the migration level (a library holding EXP_BROK's rows at version 84 migrated to 85: every other column identical, new column NULL; the file has only the two allowed statements; exactly one new file). The "recorded at v59 through the engine fault double" seed is SL-04's version double and does not exist yet.
6. **Carried finding done.** `c_holdings` now compares the full EXP tuple (name, class, identifier, value, quantity, price, printed price text, cost basis), `c_money` also checks `typeof(price_text)`; both were exercised against a migrated store (`test_unit_c_holdings_checks_every_stored_number…`, which also proves a wrong printed text or cost basis is caught) and by SC-176 b.
7. SC-184 note: `test_investment_rows_keep_only_what_is_printed` passes unchanged (its price is null), so no edit was needed to it.

## Open issues
- `tests/test_traces.py` has 3 baseline failures (node `--allow-fs-read`); unrelated.
- The held issue is appended to the saved result by `publish`, but nothing yet re-reads it end to end (Journey B is SL-05).
