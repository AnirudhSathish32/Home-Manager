```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ebc2d6f
end_head: 2bae30e   # the code commit; the handoff commit follows it
commit: 2bae30e
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_migrations.py tests/test_bill_engine_record.py tests/test_bill_kinds.py tests/test_reread_links.py tests/test_record_history.py tests/test_planned_bugfixes.py tests/test_correction_preview.py tests/test_bills_ledger.py tests/test_trash.py tests/test_donations.py tests/test_statement_accounts.py tests/test_paystub_split.py tests/test_document_split.py"
    exit_code: 1
    note: "410 passed, 1 skipped (opt-in browser), 1 failed: test_document_split.py::test_sc13_the_repair_runs_once_... (my without_081_columns filter quoted the two index names). Fixed in the same commit."
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_document_split.py"
    exit_code: 0
    note: "20 passed, after the fix; the other 13 files were not re-run (nothing else changed)"
  - command: "bash -c 'grep -q \"POST /api/receipts/{id}/items\" docs/money.md && grep -q \"added_lines\" docs/development.md'"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src tests"
    exit_code: 1
    note: "2 findings, the known baseline ones (test_document_v2_browser.py I001, test_receipt_kinds.py F402); changed files clean"
escalations: []
```

## What was built (SL-01, receipts and bills)
- `083_added_lines.sql` as in P1; docs/development.md 083 row.
- `extraction.bill_lines` sets `record["total_from_lines"] = not invoice` in the lines'-sum branch only. `publish_bill` passes it; `publish_receipt` stores 1 only when it is set and `source["run_id"]` is not None.
- `ledger.py`: `ADDED_LINE`; `lines_open` (P3 step 1, reusable for pay stubs: it picks the table from `RECORD_TABLES`); `added_line_json`/`added_line_summary`/`_added_line_entry` (history entries, P8, receipt and bill summaries only; pay-stub summaries are SL-02); `counts_lines_sum` (P4a conditions, `standing` imported inside); `add_item`/`_add_item` (one `Store.transaction()`, key check, repeated key returns `correction_ids: []`, validation, row at `max(position)+1`, category per P5, chain row, P4a total move, `refresh_splits`). `record()` pops `total_from_lines` and gives each item `added` (without `added_key`).
- `document_traces.py`: `added_provenance`/`line_provenance` give `manual` for an added line's amount in the bill Charge lines, quantity x rate and grocery count x unit price inputs.
- `api.py`: `AddItemInput` and `POST /api/receipts/{receipt_id}/items`.
- docs/money.md: "Lines you add" bullet (Corrections), a sentence in "Item categories and splits", and a bullet in "Bills and their lines" (P4a).
- Tests: `tests/test_add_missed_line.py` (37 tests: SC-03 with price-correction parity, rent bill P4a with manual trace input, printed / corrected / receipt-as-bill / no-reading cases, refusals with unchanged snapshots, SC-06, SC-08 including two threads, categories, return receipt, history, Empty trash, SC-07); `test_migrations.py::test_083_…` (two tests) and the 081 test's column check by name (R-2); R-1 rewind helpers and S-1 comparisons in `test_statement_accounts.py`, `test_paystub_split.py`, `test_document_split.py`; `test_bill_engine_record.py` (83 files).

## Deviations and notes for the orchestrator
1. **Undo guard (not in the plan).** `undo_corrections` for an `added_line:` row would otherwise raise a `KeyError` (500, rolled back). I added a refusal in its ownership loop: `ValueError("Undo of a line you added isn't available yet.")`. SL-04 replaces it with the real branch.
2. **SC-07 grading.** `proposal.json` in the export has the shape `{document_type, fields, rows}`, not the grader's `items`; the test calls `grade(answers, {"items": proposal["rows"]})` and gets `missing == 1`. The plan's "grade(answers, proposal.json)" would score 3 missing.
3. **Actor in traces.** In tests `actor.current()` is empty, so the `manual` provenance has `actor: {person: None, at: ...}`; the test checks the keys, not a person's name.
4. **Not done here (later slices):** `delete_item` and `correct_item_fields` on an added row still behave as for a read line until SL-04, and `_replace_items`/`publish_income` don't protect added rows until SL-03. Pay stub `record()` still returns `added_key` on lines (SL-02).
5. Final-verification note: `ruff` shows only the two known findings.
