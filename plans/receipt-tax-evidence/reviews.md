# Receipt tax evidence plan reviews

## Pass 1 of 3 — REVISE

Claude general-purpose subagent, routed to claude-opus-5-5 at b5d96089. Recovered from T3 thread 75db311c-54d2-4bf9-82e6-d7f3f5894830, activity 94.

The interrupted planner restart consumed no review pass. The revised draft addresses all six majors and nine minors below. Pass 2 checked these changes.

### Major findings

**M1. Nothing keeps a tax line's read amount after a correction, so FR-09's held check goes wrong.**
- Plan: "Correcting now" ("remember the line's read amount"), P3, and `apply_tax_evidence` step 2, which the plan says "every correction path" also runs.
- The repo: `receipt_tax_lines` has only `amount_minor` (`075_receipt_tax_codes.sql`), and the correction overwrites it. Migration 087 adds `read_key`, `added_key` and `covers_json`, but no read amount.
- Items solved the same problem with `line_state["read"]`. `remember_line_amount` (`ledger.py:3244`, read at about 3263) never takes the amount from the stored line.
- Failure: in SC-08, correct TAX2's amount from 0.15 to 0.14, then correct its rate. The rate correction remembers 0.14. Extract again with S0-15 prints 0.15, which is not 0.14, so the rate correction is held. FR-09 says it should apply.
- Second failure: re-running step 2 inside a correction path judges a line by its corrected amount, so other corrections get held.
- Smallest fix: add `read_amount_minor`, or the full read values, to 087. Have `publish_receipt` write them, and compare against them only. Step 2 should run only after a reading, not on correction paths.

**M2. Undoing the removal of a read tax line has nothing to rebuild the row from.**
- Plan: step 2 ("`removed` deletes the row when it fits") and the Undo branch ("put back `previous` on the line"). FR-22 says "Both undo."
- The repo: the row is gone and `previous` is NULL. `locator_json` is `NOT NULL` (075), and FR-07 needs it for Find.
- Failure: remove read TAX2, then Undo. There is no code, rate, amount or locator to re-insert. SC-23 step 6 and FR-22 fail.
- Smallest fix: either soft-remove (a `removed` flag that `split_inputs`, `record` and family payloads skip), or store the deleted row's JSON in the correction's `previous`.

**M3. The legend part of FR-05 relies on a stored legend that doesn't exist.**
- Plan: `refresh_taxed` "sets taxed from the stored legend (`details_json` legend entry…)", and gap G2.
- The repo: `extraction.tax_codes` builds `meanings` and `legend` as locals only (`documents/extraction.py:3690-3703`). `record["details"]` starts as `{}` (`extraction.py:3829`), and no legend is written anywhere. A search of `src` finds no stored legend.
- Failure: correcting a mark on a legend receipt cannot work out a taxed flag, so FR-05's legend case and the G2 test cannot be built as planned.
- Smallest fix: store the legend meanings in 087 (for example `receipts.tax_legend_json`, written by `publish_receipt`). Then decide what happens to receipts read before that, either "taxed unchanged until read again" or a new decision for the user.

**M4. "`tests/test_splits_by_code.py` must pass unchanged" contradicts the plan's own changes.**
- The tests pass tuple lines, `LINES = [("T", 101), ("B", 173)]` (line 10), and assert `plan.codes == {0: "B", …}` as strings (lines 34, 57, 65).
- `test_a_zero_tax_without_tax_lines_is_as_before` (lines 100-103) checks that sources `None`, `legend` and `printed` ignore the lines.
- The plan turns lines into dicts, `TaxPlan.codes` into lists, and in SL-04 uses the line rule "whatever `tax_source` says". The last change makes those three sources run `by_tax_line`, which reports "don't add up" because 274 is not 0, so `issues` is no longer `[]`.
- Smallest fix:
  - Keep `codes` as index to string, and add a new `TaxPlan` field with a default for coverage.
  - Accept tuples as well as dicts.
  - Implement FR-21 by setting `tax_source='tax_lines'` in `apply_tax_evidence` and `add_tax_line` when any line exists, instead of ignoring `source`.

**M5. SL-02's tests can't reach the contract's numbers until SL-03 exists.**
- SC-08, SC-20, SC-21 and SC-22 (step 3) all start from or assert SC-02 coverage. In SL-02 the substring rule still applies.
- In SYNTH SUPER, TAX1 and TAX2 match no mark, so after the SC-08 correction it falls back instead of giving A 1077 / B 539.
- The plan defers only SC-09's coverage steps to SL-03.
- Smallest fix: build the coverage rule (SL-03) before tax-line corrections (SL-02), or move the coverage-dependent checkpoints of those scenarios to SL-03 and say so in the matrix.

**M6. Starting point for FR-05: "Everything else … follows from the entry" is wrong.**
- `_correct_item_field` refreshes splits only for `paid` (`ledger.py:3658-3659`). Undo goes through the same function (`undo_corrections`, `stored=True`).
- SL-01's file list has no change there and no hook in `publish_receipt`. `refresh_taxed` is called from `apply_tax_evidence`, which only arrives in SL-02.
- Failure: the PATCH in SC-05 changes the mark, but the shares and Paid stay stale.
- Smallest fix: for `tax_code`, call `refresh_taxed` then `refresh_splits` in `_correct_item_field`, and in `_set_added_item` for added lines.

### Minor findings
- **Added lines lose their mark on Undo of a removal.** `_put_back_added_item` (about `ledger.py:4044`) rebuilds the item dict without `tax_code`. Add it there too. In `added_line_json`, include `tax_code` only when set, as `paid` is, so existing chains stay byte-identical.
- **Raw text refs are fragile in URLs and field names.** A ref like `TAX2#1` sits in a path segment, and a label containing `/` arrives decoded (`%2F` becomes `/`) and breaks routing. A label containing `:` breaks parsing of `tax_line:<ref>:<name>`. The precedent the plan cites, `income_line_keys`, uses a sha. Use an opaque hex key.
- **Pre-087 rows:** `tax_line_keys` takes "rows whose `read_key` is NULL", which includes added lines. Backfill `read_key` in 087 with `ROW_NUMBER() OVER (PARTITION BY receipt_id, code ORDER BY position)` instead, which also removes risk R-c.
- **Correcting an added tax line:** the corrections table doesn't say whether it writes a new `added_tax_line:` chain version or a `tax_line:added:…` row. FR-21 implies the chain.
- **Family copies:** the order of the `covers_json` write in `publish_receipt` against `apply_tax_evidence` step 3 is not stated. A copy has no `tax_coverage` correction, so step 3 must not clear the copied coverage.
- **SC-07's "C-held naming D":** `held_prefix` (`ledger.py:3214`) says "line 4", not "D ITEM". The test should assert the existing wording.
- **SL-01 expected values:** its "coded fixture variant" values aren't worked out by hand in the contract or the plan, which conflicts with "Expected values are the contract's hand-worked cents".
- **Wrong script path:** `scripts/ui_shots.py` doesn't exist. It is at `.claude/skills/ui-redesign/scripts/ui_shots.py`.
- **Doc not in SL-06:** held tax-line corrections across readings also belong in `docs/money.md` "Reading a statement or receipt again".

## Planner dispositions for pass 1

Codex gpt-6.3-astra, default, at b5d96089. All findings accepted. These are draft changes pending review.

- **M1 fixed.** Following the distinction in ledger.py remember_line_amount, migration 087 and publication preserve read_json. Only publication replays read fields. SL-03 checks amount then rate against both S0-15 and S0.
- **M2 fixed.** Migration 075 requires locator_json. SL-04 suppresses read rows with removed, filters live consumers and tests Undo, original citations and coverage release across readings. Added lines use inverse chain versions.
- **M3 fixed.** extraction.py tax_codes currently discards meanings. SL-01 persists validated meanings through normalization and publication, tests the accepted SC-14 fixture and documents P6 for unavailable legacy legends.
- **M4 fixed.** splits.py tax_parts and tests/test_splits_by_code.py require tuple compatibility, string codes and source gating. SL-02 keeps all three and adds separate refs. SL-04 manages effective source and restores the prior flags after Undo.
- **M5 fixed.** SL-02 implements coverage before SL-03 runs SC-08–10 and SC-20–22. SC-05–07 and SC-13 also wait for SC-02. No substitute cents.
- **M6 fixed.** ledger.py:3658 refreshes only Paid. SL-01 explicitly refreshes flags then splits on mark changes and Undo, added-item writes and put-back. Publication waits until after line insertion at 856.

### Minor dispositions in finding order

1. Carry tax_code through _put_back_added_item and omit absent marks from added_line_json. Test chain round trips and legacy serialization.
2. Use hex UTF-8 label and ordinal refs and test punctuation through the route.
3. Backfill all existing 075 rows in 087 with partitioned row numbers. Test SQL and publication key parity. Added rows remain unkeyed by read_key.
4. Added-line edits append one added_tax_line chain version per save.
5. Family publication writes incoming coverage including explicit none before local resolution. No override preserves that baseline.
6. SC-07 checks ledger.py held_prefix wording for line 4 and verifies D by position.
7. SL-01 uses R0 restoration and G2 checks. Full mark journeys use contract values in SL-02.
8. SL-05 uses the verified .claude/skills/ui-redesign/scripts/ui_shots.py path.
9. SL-06 includes docs/money.md “Reading a statement or receipt again” for hold and release.

## Pass 2 of 3 — REVISE, return to specification

Codex gpt-6.3-astra via fresh T3 task, medium effort, default role, no helpers.
Reviewed plan SHA-256 afea8841b55e4a63bd017eaa55a8e635843195bba6d362abd39ca7c0da7a1fdf at b5d96089.
Confirmed the six major and nine minor pass 1 dispositions, 22 FRs and 23 SCs mapped, targeted slice checks and final suite.

- **Major P2-1, escalated.** Test contract SC-13 step 3 requires E's share above 400. Adding a receipt item leaves the subtotal at 2082 (ledger.py:3945–3949).
  splits.py:185–190 spreads the deficit before allocating tax. E receives 400 × 2082/2482 + 116 × 400/1900 = 359.957 cents.
  Independently flooring A–E yields 899, 449, 334, 167, 359. The four remaining cents go to E, B, A, D.
  Proposed replacement for step 3 in the contract only, pending at review time — assert E participates in TAX1 with positive tax,
  Paid A–E of 900, 450, 334, 168, 360 and C-sum 2212. Retain separate latest-add Undo and stale Undo checks.
- **Major P2-2, accepted for revision.** FR-18/19, SL-06. family_routing.py:268–281 omits paid_minor and ledger.py publication resets it.
  Preserve typed Paid magnitudes in family delivery and recipient publication without changing ordinary extraction replay.
  Combine SC-14 and SC-15 and verify C stays 400 instead of 396 and all sender and recipient shares agree.
- **Minor P2-3, accepted for revision.** Include read ordinal in duplicate-label hold reasons and cleanup prefixes
  (ledger.py:3214–3226). Test independent release with identical labels, fields and corrected values.
- **Minor P2-4, accepted for revision.** TaxPlan is a NamedTuple (splits.py:77–86). Replace the proposed default factory
  with optional lines defaulting to None or fresh mappings at each construction.

Planning paused under review loop step 5 until the SC-13 contract amendment passed the spec gate.

## Planner dispositions for pass 2

Codex gpt-6.3-astra, default, at b5d96089. All four findings accepted and addressed in the draft.

- **P2-1 resolved by the user and amended contract.** The spec gate confirms approved bundle
  `59e8abcd55dce8f09d85d1a14cba344513ad2248af793a0a7b79f50bd081df65`.
  SL-02 checks TAX1 membership, positive tax, E Paid 360 and C-sum 2212 after retry and reread.
  Separate branches cover Undo while latest and refusal after editing, plus removal and put-back.
- **P2-2 fixed in SL-06.** Send stored paid_minor and bind it on recipient inserts and matched updates
  before local replay. Ordinary readings still reset incoming Paid. Keep SC-15 unchanged and add a
  combined SC-14/15 delivery with independent SQL checks in both libraries. Applying splits.pin by hand
  yields 1066, 533, 400 and 213 cents.
- **P2-3 fixed in SL-03.** Use the immutable read ordinal in both reason and cleanup prefix. Extend SC-22
  with identical held rate changes and verify independent release and Undo.
- **P2-4 fixed in SL-02.** TaxPlan.lines defaults to None. Trusted coverage results construct separate
  mappings and tests retain four-argument compatibility.

G1 and G2 remain accepted. Pass 3 of 3 awaits external review of plan SHA-256
`ff7967d94d380a351537dfd60721bff513d1fb8f1d5b02c83c4acace32eb2e6d`.

## Pass 3 of 3 — PASS WITH MINORS

Fresh T3 review by Codex gpt-6.3-astra, medium effort, default role, no helpers, at b5d96089.
Reviewed the pass 2 revision identified above. No blockers or majors remain. The reviewer verified
the amended spec hash, both allocation examples, all prior dispositions, migration recovery,
22 FRs, 23 SCs, targeted checks and final verification.

- **Minor 1 — SC-13 Undo wording.** Retain the approved contract and the plan's separate branches.
  Undo the original add while latest. After a mark edit, verify stale Undo refusal under ledger.py:3118–3121.
  Clarify the sequential wording next time the contract is opened for revision.
- **Minor 2 — SL-05 rendering.** Applied after review. Specify the tax_code text branch before the
  receiptCell Paid fallback and verify mark and blank rendering. No change to the intended UI behavior.

No further review required under the three-pass rule. Plan approval remains a human decision.

Plan SHA-256 after the SL-05 clarification is `0a6ade00c1828c2124568138957a89dd0baa34fdeb94304a515da8c5bc11687e`.
