```yaml
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 50d039fefb3c718ef346bdf97e596ac73ac72525
end_head: 335c4f7aaed80ca783dbdfb16097c02892b6d089   # the code commit; the handoff commit follows it
commit: 335c4f7aaed80ca783dbdfb16097c02892b6d089
changed_files:
  - tests/test_investment_corrections.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_corrections.py -q"
    exit_code: 0   # 21 passed (14 from SL-03 + 7 new)
  - command: ".venv/bin/python -m pytest tests/test_investments.py tests/test_provenance.py tests/test_tax_lots.py -q"
    exit_code: 0   # 51 passed
  - command: ".venv/bin/python -m ruff check tests/test_investment_corrections.py"
    exit_code: 0
  - command: "mutation probes (not committed): key_moves returns {}; write_holdings' held issues returned as []"
    exit_code: 1   # first: Journey A, Journey B, reverse move fail; second: both Journey B tests fail; src restored (git diff --stat src empty)
escalations: []
```

# SL-05 handoff: SC-183 correction journeys

## Changed files
`tests/test_investment_corrections.py` only. **No code fix was needed**: every journey passed against `finance/investments.py` and `documents/extraction.py` as SL-03/SL-04 left them, so `extraction.py` was not touched and `test_investment_engine_record.py` was not run. Not touched: specs, plan, approvals, `delegations.log`, `progress.yaml`, `docs/open-work.md` (the last two were modified before the slice and stay unstaged), docs, migrations.

## Tests added (7, a section "SL-05: the journeys" below SL-03's unit tests)
Each goes through the real reader and `ExtractionService` with the contract's `local_model` doubles; the seed is v59 patched in with the engine fault double, SYGC given no identifier. Expected values are the fixtures' literals and the contract's hand-worked numbers; every stored fact is read from SQL.
- `test_sc183_journey_a…`: steps 1–4. Step 1: value row 300000, one `record_corrections` row (`holding`, H, `value 2026-10-31`, `3000.00`). Step 2: same H, key `id:SYGC`, identifier `SYGC`, value 300000 (the reading says 300250), four holdings, one account, C-issues([]), C-checks 5, C-account/C-holdings/C-money. Step 3: correction row unchanged, `provenance_for` is `override` with `count` 1. Step 4: forced re-read of the unchanged reading, a new run, and the holding rows, value rows (ids and `created_at`) and the correction identical (FR-197). Also covers the variant "a correction on a listed holding wins" (300000, not 300250).
- `test_sc183_journey_b_a_reissued_statement…`: steps 1–3. Step 1 IN-BROK-SOLD read with STUB-BROK without SYGC: same account, value 1800000 `proposed`, holdings SYMX, SYBX, cash 442644, no value row for H, no 300000 anywhere, C-issues exactly the held sentence. Step 2: correction rows unchanged, H still exists with its name key. Step 3: the original IN-BROK forced: H 300000 under `id:SYGC`, issues `[]`, correction unchanged.
- `test_sc183_journey_b_step4_…`: from a fresh seed, Extract again with the engine fault double and a stub omitting SYGC: issues are today's sum issue (`14,997.50`, `18,000.00`) then the held one; H has no value row, no 300000 anywhere, four holdings (no new one), correction unchanged.
- `test_sc183_variant_reverse_move…`: seeded through the engine (`id:SYGC`), corrected, then fault double and a stub with no identifier (forced): H kept, key becomes the name key, value 300000, no new holding, no issue.
- `test_sc183_variant_a_decided_statement…`: verified through `Investments.review` before step 2 → `kept_reviewed`; `holdings`, `investment_valuations`, `record_corrections` identical row for row (`SELECT *`); H still under the name key.
- `test_sc183_variant_a_correction_on_a_listed_holding_wins…` (engine seed, forced re-read).
- `test_open_question_a_holding_listed_without_a_value_gets_no_held_issue_today` (data layer, `books` fixture): see below.
The "Two candidates" variant is SL-03's `test_two_candidates_means_no_move_and_both_corrections_are_held` (unchanged).

## Choices to check
1. **Calls instead of HTTP.** The contract writes `POST /api/investments/holdings/H/correction` and `…/valuations/{id}/review`; the tests call `Investments.correct_holding` / `Investments.review`, which the routes call with the request fields unchanged (`api.py:1644`, `:1688`), as SL-04's SC-185 test does for review. If the orchestrator wants the routes exercised, SC-183 needs a TestClient on this library.
2. **Journey B's "second library".** Each test builds its own library (the `pdf_store` fixture is per test), so Journey B step 4 re-seeds rather than continuing step 3's state, as the contract says.
3. **"Extract again" on the same version** is `force=True` (steps where the version is unchanged: A step 4, B step 3, reverse move, correction wins); where the version changes (A step 2, B step 4, the reverse move's first read) it is not forced and the run id is asserted new.
4. The sum issue in step 4 is matched by facts (`14,997.50`, `18,000.00`), as the contract says, not by full sentence.

## Open question (reported, not changed)
A holding the reading lists but gives **no value** for (`value_minor` None): its value row is gone for the date, its value correction therefore doesn't apply, and **no held issue is raised**, because `write_holdings` returns held issues only for holdings not listed. FR-194 (b) literally says "no longer lists", so this follows the spec, but the user's correction is silently not shown. The pin test `test_open_question_…` asserts today's behaviour (`result["held"] == []`, value None, issues []); if the orchestrator decides the issue should be raised, flip that test with the one-line change in `write_holdings`. No spec/contract contradiction found, so no escalation.

## Verification notes
Mutation probes (not committed, restored and diff-checked): `key_moves` returning `{}` makes Journey A, Journey B and the reverse move fail; dropping the held issues makes both Journey B tests fail. The "no undo for holding corrections" non-goal (G7): nothing added.
