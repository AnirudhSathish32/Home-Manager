```yaml
slice: SL-16
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9856fef1ed87dd579e6f01f99b6ccc6c6615d12b
end_head: 2c2496338388fedbc688d692873376faf2842324   # the code commit; the handoff commit follows it
commit: 2c2496338388fedbc688d692873376faf2842324
changed_files:
  - src/home_manager/finance/ledger.py          # CR5-1, CR5-2
  - tests/test_receipt_corrections.py           # 4 new regressions
  - tests/test_receipt_kinds.py                 # the SC-163 key-set edit
  - tests/test_planned_bugfixes.py              # the SC-163 stored-reading edit
  - docs/money.md                               # "Reading a statement or receipt again": where `read` comes from; no heading renamed
checks:
  - command: "pytest tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_engine_record.py"
    exit_code: 0     # 217 passed (252 s)
  - command: "pytest tests/test_invoice_engine.py tests/test_receipts.py tests/test_dining_receipts.py tests/test_bill_engine_record.py"
    exit_code: 0     # 264 passed (360 s)
  - command: "pytest tests/test_returns.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_record_history.py"
    exit_code: 0     # 85 passed (97 s). These three runs are the slice's one command split in three, because a foreground run is limited to 10 minutes: 566 passed = SL-15's 562 + 4 new.
  - command: "pytest tests/test_migrations.py tests/test_bill_account_holder.py tests/test_bill_printed_total.py tests/test_bill_kinds.py tests/test_statement_forms.py tests/test_paystub_forms.py tests/test_paystub_split.py"
    exit_code: 0     # 704 passed (572 s): the other test files that read details_json (below)
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py tests/test_planned_bugfixes.py"
    exit_code: 0
escalations: []
```

## The design as built (finance/ledger.py)

**How a reading is stored, for every receipt.** `guard_line_corrections` runs on every `publish_receipt` that writes (`stored` is always passed, `{}` on the first reading) and, for a receipt, always sets `state["read"] = {str(position): amount for the incoming reading's own rows}` (from `_replace_items`' third return value, before any correction, retention or sign), whether or not the receipt has a correction or a Sale or return change. It is saved in `details_json["line_corrections"]["read"]`, beside `amounts`, `held`, `undone`, `printed`. `capture_reading` and both its call sites are gone: no stored `receipt_items` row ever becomes a printed amount.

**null vs absent.** JSON keys are position strings. A position printed with no amount is a present key with value `null` (`{"1": null, "2": -500}`); a position the reading did not print (kept or added line) is not a key. An empty reading is `{}`, and is saved (a reading, not "no state"). `line_state` returns `read` as `None` only when the key was never stored (a receipt from before this feature); `save_line_state` keeps `{}` and drops a `None`. So `None` = no reading known, `{}` = a reading that printed nothing.

**`remember_line_amount`** (receipt):
- `read` exists and the position is in it (null included): the amount is `read[position]`, marked printed (id in `printed`).
- `read` exists and the position is not in it (a retained line): the correction is on a known non-printed position. Representation: its id in `line_corrections.unprinted` (a new list of correction ids as text, like `held`/`printed`, omitted from the JSON when empty). Its `amounts` entry is the stored line's amount, only so a held reason can name it; it is never compared.
- `read` is `None` (state from before this feature): SL-14's legacy rule, as SL-15 left it (stored amount, not marked printed; a prior price correction in the chain carries its remembered amount).

**The guard.** A correction in `unprinted` is never `fits`: it is held on any reading, whether that reading prints at the position (reason: "it was made on a line this receipt had not printed (one you worked on), and line N now prints X, so it can't tell that is the line it was made on.") or not ("the receipt no longer has a line N."; the wording without "it printed X", which is false for such a line). Legacy detection (`signed` and not in `printed`) is unchanged and excludes `unprinted`. Making the change again replaces the held one as before (the new one is made on whatever `read` says then).

**CR5-1:** MUG +450 retained by an empty reading → `read == {}`; the code correction made at position 1 is `unprinted`, held on the empty rereads and on both PAN +450 rereads. **CR5-2:** LAMP printed with no amount is `{"1": null}` in `read`, so the price correction remembers `None` as printed; an identical reread prints `None` there and the −400 reapplies with no reason, as in the base code.

**Bill-only (unchanged).** A bill's `read` is written only `if found`, only non-null amounts, `None` instead of `{}` (so nothing is saved for it when empty); `remember_line_amount` keeps its old rule for a bill (a position in `read` counts only when a price correction of the line applied); a bill never gets `printed` or `unprinted` entries (the `unprinted` list is left out of its JSON when empty); the guard reads a bill's lines from stored rows with its old wording.

## The two contract-listed test edits (SC-163 bullet, only these)

`tests/test_receipt_kinds.py::test_journey_kind_change_reading_again_and_review_protection`, the key set only:
```diff
-        assert set(json.loads(receipt_row(manager)["details_json"])) == {"general", "fuel"}
+        assert set(json.loads(receipt_row(manager)["details_json"])) == {"general", "fuel", "line_corrections"}
```
`tests/test_planned_bugfixes.py::test_item_only_correction_reapplies_and_undo_missing`: the `receipt_items` UPDATE stays; the reading is also set in the stored reading (and `import json` added):
```python
        db.execute('UPDATE receipt_items SET line_total_minor=NULL WHERE receipt_id=? AND position=1', (rid,))
        # The reading that printed no amount on line 1 is the stored reading (FR-170): the line printed none, line 2 printed 1000.
        details = json.loads(db.execute('SELECT details_json FROM receipts WHERE id=?', (rid,)).fetchone()[0])
        details['line_corrections']['read'] = {'1': None, '2': 1000}
        db.execute('UPDATE receipts SET details_json=? WHERE id=?', (json.dumps(details), rid))
```
Every asserted value (4000, the held `Your change to line 1 (price: 35.00) wasn't applied:` issue, 3500, undo to `None`, splits 5000) stands. Neither test needed any other change.

## Regressions (`tests/test_receipt_corrections.py`, through Extract and the real services; each run against the old `ledger.py`)

| Test | On the old code |
|---|---|
| (a) `test_cr5_1_…`: MUG +4.50 with your category, empty reread (retained), Return, code MUG-01 at position 1, an empty reread (held), then PAN printed +4.50 at position 1 twice: held with its reason both times, PAN has no code, correction rows unchanged; the correction is in `unprinted`, not `printed`. | **fails**: after the PAN reread the reason is gone (`[reason] = …` finds none) |
| (b) `test_cr5_2_…`: return with LAMP no amount and PAN −5.00, price correction 4.00 (stored −400), two identical rereads: −400 and −500, no held reason, rows unchanged; `read == {"1": None, "2": -500}`. | **fails**: the reread holds it with "made before the printed amount was kept…" |
| (c) `test_cr5_3_…`: an empty reread is stored as `{}` in `details_json`; a correction made afterwards on the retained line is held when a reading prints MUG +4.50 at position 1. | **fails**: nothing held (no reason) |
| `test_cr5_4_…`: a receipt with no correction stores `read == {"1": 450}`; a plain purchase's code reapplies on two identical rereads (FR-119). | **fails** on the stored-state assertion only (`read == {}`); the behaviour half passes on both, as FR-119 requires |

(d) All pass: every CR1–CR4 regression, SL-14's legacy variants, SL-08's whole return, the SC-162 journeys, `test_return_amounts_and_item_price_survive_reread`, `test_add_missed_line`, all of `test_bill_corrections`.

## Other tests that assert `details_json`
`grep -rln "details_json" tests/` lists 15 files. Run: test_receipt_corrections, test_receipt_engine_record, test_receipt_segments, test_dining_receipts, test_invoice_engine, test_bill_engine_record, test_bill_corrections, test_receipt_kinds (all in the slice command), and test_migrations, test_bill_account_holder, test_bill_printed_total, test_bill_kinds, test_statement_forms, test_paystub_forms, test_paystub_split (the 704-test run). All pass. The only changed expectation is the SC-163 one above. (`test_receipt_kinds.py` line 285 asserts a bill's `details_json` equals `{"general": {}}`; unchanged, as bills store no `read`.)

## Notes
- `ruff check` on `tests/test_receipt_kinds.py` reports an F402 at line 1007 (`classification` shadowed by a loop variable). It is in the file at HEAD too (checked) and not in my diff, so I left it; the slice's ruff run is on the files I changed with code, and it is clean.
- A receipt stored before this feature (no `read`) still uses SL-14's legacy rule until its next reading, which stores `read`.
- A held `unprinted` correction stays held until the person makes the change again on the right line (there is nothing a reading could print to match it).
- `docs/money.md` "Reading a statement or receipt again": one paragraph reworded (no heading renamed).
- Nothing escalated; no contract value changed. Not run, by instruction: the full suite. Nothing under `P:\` read. A scratch copy of the new `ledger.py` in /tmp was used to run the regressions against the old file and restored.
