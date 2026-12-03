```yaml
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 68b0eb5a4866e58caf8f9e5f28719ca0f0531e36
end_head: cd46beffe468cbc0de46d946031647de0f5c0b38   # the code commit; the handoff commit follows it
commit: cd46beffe468cbc0de46d946031647de0f5c0b38
checks:
  - command: '.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc170 or sc171 or sc172 or sc173 or sc174 or sc175 or sc176 or sc177 or sc178 or sc179 or sc180_a or sc185 or sc186_single or duplicate_brok" -q'
    exit_code: 0   # 49 passed (includes SL-03's sc176_b, sc176_c_unit, sc185_step3)
  - command: ".venv/bin/python -m pytest tests/test_investments.py tests/test_statement_assets.py tests/test_investment_confirmations.py tests/test_provenance.py tests/test_layout_consumers.py tests/test_extraction.py tests/test_receipt_engine_record.py tests/test_bill_engine_record.py tests/test_bill_printed_total.py tests/test_bill_account_holder.py tests/test_vision_indent.py tests/test_dining_receipts.py tests/test_table_engine_record.py tests/test_paystub_engine_record.py -q"
    exit_code: 0   # 979 passed; only the six version strings and the two migration-listing pins edited
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature tests/test_investment_corrections.py tests/test_migrations.py -q"
    exit_code: 0   # 48 passed (the two tightened pins, SL-03's suites)
  - command: ".venv/bin/python -m ruff check src <the touched test files>"
    exit_code: 0
  - command: "mutation probes (not committed): C1 check forced true; guesses dropped from the part"
    exit_code: 1   # each made the matching tests fail (sc178_b; sc174_d, sc175_a); code restored (diff-checked)
escalations: []
```

# SL-04 handoff: Record on one account

## Changed files
- `src/home_manager/documents/extraction.py` only (no new migration, no docs):
  - `EXTRACTION_VERSION = "typed-extraction-v60-investment-engine"`.
  - `HOLDINGS_FAILED`, `HOLDINGS_FAILED_NOTE`, `NO_HOLDING_TABLE`, `holdings_tables_of`, `anchor_holdings` (P5), `holding_range`, `holding_checks` (C1, C2 a), `summary_checks` (C3, C4), `printed_number`.
  - `run`: `investment_tables.read(evidence, item_currency(...))` once, in `try`, `log_failure("holding table read")`, `HOLDINGS_FAILED`; passed to `read(holdings=)`. `read`: part via `investment_tables.for_lines`, `suppressed`, `holdings_tables_of`, layout notes, the `anchor_holdings` branch before the generic one, which no longer runs for `investment_statement` on any path (D-P6); record notes (`part.notes`, unplaced notes, `NO_HOLDING_TABLE` per page), guesses; `holding_flags` returned.
  - `paystub_table_context` (source map and roles for `holding_engine`), `read_form` (`holding_engine` in `engine_tables`; direction text for copied holding cells), `normalize` / `publish` / `record` (`holding_flags` pass-through; notes and guesses stored in `details` for `investment_statement`), `investment_rows` (C1 – C4 with flags, C2 b counts accrued interest and cash apart, wording per terms present).
- Tests: `tests/test_investment_engine_record.py` (SL-04 section: 38 new tests; Inv/started helpers, spies, fault double), the six version pins (version string only: `test_receipt_engine_record.py:330`, `test_bill_engine_record.py:249`, `test_bill_printed_total.py:367`, `test_bill_account_holder.py:311`, `test_vision_indent.py:444`, `test_dining_receipts.py:758`), and the carried finding: both migration-listing pins now assert `names[84:] == ["085_investment_printed_price.sql"]` (run, pass).
- Not touched: specs, plan, approvals, `delegations.log`, `progress.yaml`, `docs/open-work.md` (both were modified before the slice and stay unstaged), docs (SL-09; `docs/documents.md:1475` still names v59).

## Behaviour added beyond the plan's text (please check)
1. **Summary amount check skipped for the ending value (needed by the contract).** STUB-BROK-WRONG's ending `18,500.00` is printed nowhere, and `ask` fails a summary whose amount isn't in its citation, so SC-170 step 3 could not run. `ask`/`problems_in`/`verify`/`without_invalid`/`base_answer`/`extract`/`read_form` gain a `trusted` set (default empty, no other caller changes); `read` passes `{"ending_value"}` only when the engine part found an ending anchor, which `anchor_holdings` then writes as the printed amount. Change it if you'd rather have STUB-BROK-WRONG's ending be a printed-but-wrong number.
2. **One rows question per part, not one per covered/uncovered run** (`read_form` doesn't split covered lines for `investment_statement`), so C-model-calls is 3 requests. Consequence: the whole chunk is `unchecked`, so `anchor_holdings` checks the amounts of every row the cells don't decide (a kept non-engine holding needs value, price and cost basis printed in its cited lines, else it is left out; an activity row whose amount isn't printed in its cited line is left out with the note `The activity "…" isn't printed with its amount in the line it cites, so it was left out.` — today's behaviour would fail the run; this is my choice, tested).
3. **`investment_tables.choose` is called after `extract`** with the lines the model's holdings cite (FR-183 hook), then `from_holdings` is recomputed; the table shown to the model in the rows question is the default one.
4. **Layout notes on engine failure:** `unresolved_columns` on a text page is waived when the holding engine failed (the printed grids are suppressed anyway), so the SC-179 seed (fault double) has C-issues([]).
5. **C1 range text** is `X – Y USD` (low without the code, high via `format_minor`) so G16's `3,002.37 – 3,002.63` is a substring; C1's basis is the engine's per-row `per_100` or the class in `TERM_CLASSES` (either basis holding counts).
6. An unclassified row's description is its label plus joined lines that carry no digit; the cash line printed apart takes the printed label (amount words removed) and is added last; a model holding citing it keeps its description with class `cash`.
7. A cell reference is named `value`, `quantity`, `price`, `cost_basis` in `cell_evidence` and the holding's `locator.cells`; the summary reference is `ending_value`.

## Scope notes
- SC-185 step 3 is completed on the v59 seed (`test_sc185_c_…`: the seed's rows loaded into a v84 library, migrated, `price_text` NULL, every other column unchanged). SC-185 (2) uses `Investments.review` (what the API calls), not HTTP.
- SC-186 for IN-BROK-STRAY, IN-TWIN, IN-BROK-CASH: the second run's `extraction_run_id` and `updated_at` are excluded from the comparison (they name the run). SC-176 step 5 (API/browser), SC-181, the split (`investment_parts`, `INVESTMENT_SPLIT_NOTE`, SC-180 b, SC-182) and household checks are SL-06/SL-07 and not done here.
- `details["guesses"]` is stored only when non-empty (as for the other kinds); tests read it with `.get`.

## Open issues
- Baseline failures in `tests/test_traces.py` were not in any command run here.
- Docs untouched (SL-09): `docs/documents.md` still says v59.

## Narrative
Wired the holding engine into Run and Read as the receipt engine is, copied each holding's value, quantity, price and cost basis from its cells, matched the model's holdings to rows as P5 describes, and ran C1 – C4 on the copied values. Every scenario of the SL-04 row passes on synthetic fixtures with the model wrong everywhere; the broad regression command (979 tests) passes with only the version strings and listing pins edited. No escalations, no helpers.
