slice: SL-04
round: 2 (fix)
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: acb4f086ca66393ddc3d732f05297e5d2b656bd0
end_head: daf3646403c3b1c67c09b93d73a5ed26660fb533   # the code commit; the handoff commit follows it
commit: daf3646
changed_files:
  - src/home_manager/documents/extraction.py
  - tests/test_investment_engine_record.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_investment_engine_record.py -q"
    exit_code: 0   # 54 passed
  - command: ".venv/bin/python -m pytest tests/test_extraction.py tests/test_receipt_engine_record.py tests/test_bill_engine_record.py tests/test_paystub_engine_record.py tests/test_investments.py -q"
    exit_code: 0   # 247 passed
  - command: "mutation check: the new tests run against extraction.py at HEAD (acb4f08)"
    exit_code: 1   # 5 of the 7 new/changed tests fail without the fix (the other 2 are positive controls)
escalations: []


## What changed

**D1 (FR-187, plan P5).** The model's ending value now skips its citation check in `ask` only when the printed ending value is certain to replace it.
- New module-level `printed_ending(part, evidence, lines)` returns the printed ending only when the part has a holdings table (`engine_pages`), a summary ending anchor, and that anchor's amount line is in the part.
- `anchor_holdings`' nested `cited` moved to module-level `cited_amount` (plus `holding_maps`), so the pre-check and the copy use the same code.
- `trusted = {"ending_value"}` is set from `printed_ending(...)`, not from the mere existence of an anchor. A part with no holdings table (the FR-190 no-table fallback, SC-179), or one where `cited_amount` finds no amount, keeps today's check: failure, one correction, then a failed run.
- One guard remains. `investment_tables.choose` re-decides the table after the summary is asked. If the printed value still did not replace the model's, the final header's `ending_value` gets today's check and fails with `Extraction failed validation: ending_value: …`. The model's value is never stored unchecked.
- With the holdings table, STUB-BROK-WRONG's 18,500.00 is still replaced by the printed 18,000.00. `test_sc170_every_holding_number…` passes unchanged.

**D2 (FR-190, OD-3).** Activity rows of an investment statement now get today's citation check in `ask`, whatever the question's holdings tables.
- In `read_form`, the investment statement's rows question keeps `amount_field`. It passes `trusted={"holding_rows"}`, and `problems_in` skips amounts only for `row_type == "holding"` rows. Their amounts are copied or checked by `anchor_holdings` (FR-186/G23), so that rule is unchanged. Activity rows are checked: an unprinted amount means a correction retry, then failure.
- The drop-with-note branch for activity in `anchor_holdings` is removed. Holdings that cite no engine row keep the FR-186 leave-out-with-note rule.
- `problems_in`'s docstring now describes `"holding_rows"`.

## Tests (`tests/test_investment_engine_record.py`)

The old `test_sc179_d_an_activity_amount_not_printed…_is_left_out_with_a_note` asserted the drop. It encoded the defect, so I replaced it with:
- Activity 46.10 against a printed 45.10, beside the holdings table: two `InvestmentLines` requests, the run fails, no events or holdings are stored.
- The same activity, with the correction returning the printed 45.10: recorded, with no drop note.
- A summary-block page with no holdings table and a model ending of 18,500.00: two summary requests, then a failed run (D1 a).
- The same page with 18,000.00 where it cites: the model's ending is stored.
- `cited_amount` forced to find no ending amount on IN-BROK, with 18,500.00 cited: the run fails (D1 b).
- A guarantee that holds when the summary is asked but fails at the copy: the post-check fails the run.

## Decisions kept (for the docs slice)

- Waiving `unresolved_columns` on a failed part's text pages is accepted, as the orchestrator instructed. Record it in `docs/` when the docs slice lands.
- The post-check after the anchoring step fails the run without a retry. A retry is not possible by then, and the guard only trips when `choose` moves the table. This is a decision for the docs slice, not a spec change.

## Notes

- `docs/open-work.md` and `progress.yaml` were not touched or staged.
- No spec or contract contradiction found.
