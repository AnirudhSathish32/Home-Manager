```yaml
slice: SL-15
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: a6169869e59d19b4d94c54d9da7a28c582d6c139
end_head: c6c9e2bbe818ee8dcaa05bf9b2f3ebc68c9a5eae   # the code commit; the handoff commit follows it
commit: c6c9e2bbe818ee8dcaa05bf9b2f3ebc68c9a5eae
changed_files:
  - src/home_manager/finance/ledger.py          # CR4-1, CR4-2
  - tests/test_receipt_corrections.py           # 3 new regressions
  - docs/money.md                               # "Reading a statement or receipt again": where the printed amounts come from; no heading renamed
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_engine_record.py tests/test_invoice_engine.py tests/test_receipts.py tests/test_dining_receipts.py tests/test_bill_engine_record.py tests/test_returns.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_record_history.py -q"
    exit_code: 0     # 562 passed (700 s; run in the background with a long limit, since it passes 10 minutes)
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py"
    exit_code: 0
escalations: []
```

## The design as built (finance/ledger.py)

**The root cause.** The guard's printed amounts (`printed`, `state["read"]`) and `remember_reading`'s capture were read back from `receipt_items`, which can hold your price correction, a sign set by Sale or return, or lines kept by retention.

**1. The guard's `printed` is the incoming reading's own.** `_replace_items` now returns a third value: `{position: line_total_minor}` for the rows it writes from `record["items"]`, keyed by the position each lands at, taken from the reading's items before any correction, retention or sign. It is skipped for items you removed (they do not land). `publish_receipt` passes it as `apply_corrections(..., stored, printed)` and on to `guard_line_corrections(..., printed)`. A position held only by a kept or added line is not in it, so any correction there is held like a missing line ("the receipt no longer has a line N; it printed X."). `state["read"]` is built from the same map (non-None amounts), still only for a receipt with a line correction or a Sale or return change, and cleared otherwise, as SL-14 did.

**2. `remember_reading` is gone** (it read stored rows). Its job is done by `capture_reading`, called at the two moments a stored line could first be changed: before a Sale or return change (where `remember_reading` was) and at the start of `remember_line_amount` for a receipt. It keeps the stored lines as `read` only while nothing could have changed them: no `read` yet, no Sale or return change, and no price correction made before the one being written (the only writers of an amount are a reading, a price correction and `set_receipt_direction`). After that it never captures. It is the only place a stored row becomes a printed amount.

**3. `remember_line_amount`** takes a receipt's amount from `read[position]` and marks it printed. With no `read` for the position (a line you added, a position the reading did not print, or a receipt stored before this change) it stores the amount without the `printed` marker, so SL-14's legacy rule applies. A price correction chained on an earlier one carries that one's remembered amount, marked only if that one was. The old `known = not signed` ("a stored line is as printed") is gone. Never certifies a corrected value as printed.

**Bill-only.** `guard_line_corrections` still reads a bill's lines from stored rows (`noun == "bill"`), and `remember_line_amount` skips `capture_reading` for a bill and keeps its old amount rules (`known` is never used for a bill). So bills' rules and held wording are unchanged. It is also the fallback when no `printed` is passed (nothing in the repo does that now; `apply_corrections` only calls the guard from the publish path).

**Retained and added positions.** Retained lines sit after the incoming ones and an added line after those; neither is in `printed`, so a correction on that position is held, never compared against the line's stored amount. The only stored-row capture left is `capture_reading`'s first-change snapshot (below), which can include a kept line's position; the guard still holds there because that position is not in the incoming map.

## Regressions (`tests/test_receipt_corrections.py`, through Extract and the real services)

| Test | On the old code |
|---|---|
| (a) `test_cr4_1_a_…`: LAMP −4.50, price to 5.00, Sale, code LAMP-01; a reading with PAN printing −5.00 at line 1, twice. Held with "now prints -5.00, not -4.50.", PAN has no code, correction rows unchanged; the code remembered −450 and marked printed; read as LAMP again it applies. | **fails** (no reason: `[reason] = …` finds none) |
| (b) `test_cr4_1_b_…`: MUG +4.50, price to 4.00, Return, code MUG-01; two identical +4.50 rereads apply the code, nothing held, remembered 450. | **fails** (the code is held: `[None] == ['MUG-01']`) |
| (c) `test_cr4_2_a_…`: LAMP/PAN/MUG, Return, LAMP code, MUG category (household supplies); two identical empty rereads: LAMP's correction held both times ("no longer has a line 1"), MUG kept at position 1 with its category and no `LAMP-01`, rows unchanged; read as the first time, the code applies. | **fails** (on the second reread the reason is gone) |

Also passing unchanged: CR1-1, CR2-1, CR3-1 (a to d, including both legacy variants), SL-08's whole return, the SC-162 journeys, `test_return_amounts_and_item_price_survive_reread`, `test_add_missed_line`, `test_planned_bugfixes` and every `test_bill_corrections` test. (e), a plain purchase's corrections reapplying across rereads, is covered by `test_cr3_1_d_…` and SC-162-b, both passing.

## Deviations and notes
- **Not captured at store time for every receipt.** My first build stored `read` on every receipt in `details_json` at store time, as the brief says. It broke two existing tests whose expectations cannot change: `test_receipt_kinds.py::test_journey_kind_change_reading_again_and_review_protection` asserts `set(details_json) == {"general","fuel"}`, and `test_planned_bugfixes.py::test_item_only_correction_reapplies_and_undo_missing` edits a stored row to fake a reading with no amount. So `read` is still kept at store time only for a receipt that has a line correction or a Sale or return change, and the first correction or sign change takes the snapshot (`capture_reading`) while stored lines still are the reading's. It reads stored rows, but only under a condition that makes them the reading's own. A kept-for-your-work line's position can be in that snapshot, and a correction made there before any reread is remembered with the amount that line last printed; the guard still holds it, because that position is not in the incoming reading. Persisting the incoming amounts for every receipt (a column or table) is the cleaner end state. It needs a schema change, and those two tests' expectations would have to move, so I did not do it. The human can decide.
- A receipt that already has a price correction but no `read` (state before SL-14's guard wrote it) is not captured; a later correction on it is stored unmarked (legacy), and held only if it is or was a return.
- No contract value changed; nothing escalated. Only `docs/money.md`'s "Reading a statement or receipt again" gained a short paragraph; no heading renamed.
- Not run, by instruction: the full suite. Nothing under `P:\` was read. A scratch copy of the new `ledger.py` in /tmp was used to run the regressions against the old `ledger.py` and restored.
