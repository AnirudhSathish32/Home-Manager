```yaml
slice: SL-18
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: a3756c21e3fd95eb988e0b83e4203dd9ed8e0a94
end_head: 0b8c60641c7b696c68172f163be12201f74cc930   # the code commit; the handoff commit follows it
commit: 0b8c60641c7b696c68172f163be12201f74cc930
changed_files:
  - src/home_manager/finance/ledger.py          # CR7-1, carry_basis only
  - tests/test_receipt_corrections.py           # 2 new regressions, 1 helper
checks:
  - command: "pytest tests/test_receipt_corrections.py tests/test_bill_corrections.py tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_receipt_engine_record.py -q"
    exit_code: 0     # 223 passed (262 s) = SL-17's 221 + 2 new
  - command: "pytest tests/test_returns.py tests/test_receipt_kinds.py tests/test_receipt_segments.py tests/test_record_history.py -q"
    exit_code: 0     # 85 passed (96 s)
  - command: ".venv/bin/ruff check src/home_manager/finance/ledger.py tests/test_receipt_corrections.py"
    exit_code: 0
escalations: []
```

## The fix (finance/ledger.py `carry_basis`)

The ordinal of a kept line's basis was taken from `item_keys(earlier)`, which counts stored `line_total_minor`, and those can hold your own corrections. It is now computed the way `printed_item` does on the guard side: among the earlier positions the previous reading printed (the positions in `read`, so never a retained or added line), the count with the same normalized description and the same printed amount (`read[position]`). Stored totals are no longer used anywhere in `carry_basis`.

Unchanged: a basis a line already carried through retention (`state["basis"]`), the description source (the stored description, normalized as before), the amount (from `read`), the no-`read` and no-printed-amount cases (no basis), and the rewrite of `basis` to hold only this reading's kept lines.

## Regressions (tests/test_receipt_corrections.py; through Extract and the real services)

| Test | On the old code |
|---|---|
| (a) `test_cr7_1_a_…`: MUG 4.50 + MUG 4.00 with your category, line 1's price corrected to 4.00, an empty reading keeps both (`read == {}`, bases `["MUG",450,0]` and `["MUG",400,0]`), line 2's code corrected to MUG-SECOND (`unprinted_basis == ["MUG",400,0]`), the original reading twice: line 2 has MUG-SECOND, no held reason. | **fails**: the basis is `["MUG",400,1]`; with that assertion removed, the returning line is held with "Your change to line 2 (code: MUG-SECOND) wasn't applied: … it can't tell that is the line it was made on." |
| (b) `test_cr7_1_b_…`: the same with no price correction: basis `["MUG",400,0]`, the code applies on both readings. | passes (unchanged behaviour, as required) |

Old-code runs: HEAD's `ledger.py` restored from git, tests run, new file copied back (diff confirmed). Helper `two_mugs_kept` builds both from `MUG_LINES`/`mug_outputs`.

## Notes
- No contract value changed; no assertion weakened or deleted. Not run, by instruction: the full suite. Nothing under `P:\` read; synthetic fixtures only.
- A line kept by a reading and then printed with an amount other than its basis still fits only through the exact-price rule (as SL-17).
