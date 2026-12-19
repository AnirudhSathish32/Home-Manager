# Receipt tax evidence you can see and correct (Loop A)
Feature: receipt-tax-evidence

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: `specs/receipt-tax-codes` (approved; FR-08 – FR-29 there). That spec's reading rules, its fallback and its trust
conditions are kept. This spec changes three things: an item's mark can be seen and corrected; each tax line can be seen
and corrected; and you can say which marks each tax line covers, which replaces the substring rule for that receipt.

Origin: `docs/open-work.md` "Tax evidence you can correct and donate", Loop A (decided 2026-12-17). Loop B (tax answers in
donations) is a separate spec and depends only on the data shape this spec leaves (see "Out of scope").

## Decisions already made (not to be re-asked)
- **D1 Defaults accepted** (user, 2026-12-17: "go ahead with test contract then planning", read as accepting the
  recommended defaults). OD-1 (add and remove tax lines) becomes FR-21 – FR-22; OD-2 (coverage by whole mark), OD-3
  (Suggest in this loop, FR-17) and OD-4 (FR-05's rule per `tax_source`) stand as written. Risk candidates R1 – R5 become
  SC-18 – SC-22; R5 also changes FR-14 (with coverage, each line is shared on its own, not summed by label).

## Goal / users / scope / non-goals
**Goal.** While reviewing the backlog of about 70 receipts, you can see every item's printed tax mark, every printed tax
line and which marks each line covers, correct any of them, and have the split and each item's Paid follow your
corrections without typing a Paid by hand.

**Users.** The household user on a receipt's document page; every total that counts by item category (they follow the
split).

**In scope.**
1. Item marks: a visible Tax code column and a Tax code field in an item's Correct, on read lines and on lines you add.
2. Tax lines: each tax line's label, rate, taxable amount and amount shown, with Find, Correct, Undo and history; a
   correction kept across readings by a key that finds its line again, and held when that line is gone.
3. Mark-to-line coverage: a per-receipt choice of which marks each tax line covers, used instead of the substring rule.
4. Docs: `docs/money.md` "Tax codes and tax lines" and "Corrections", `docs/open-work.md`.

**Non-goals.**
- Donations, answer files, graders, `summary.json` (Loop B).
- Changing how a reading finds marks or tax lines (`documents/extraction.py` `tax_codes`, `item_tables.mark_of`); the
  arithmetic solver, deterministic tax-line reader and shadow mark measure (open work, "After the corpus run").
- Bills (`document_kind` bill) and statement rows.
- Changing the trust conditions or fallback of `specs/receipt-tax-codes` beyond FR-13 – FR-16 here.

## Existing behavior (verified)
- `receipt_items.tax_code` is stored (migration `075_receipt_tax_codes.sql`) and shown only as a row hover
  `Tax code BF` (`src/home_manager/app/static/receipt.js:412`). It is not in `ITEM_FIELDS`
  (`src/home_manager/finance/ledger.py:212`), so it can't be corrected.
- Item corrections are `record_corrections` rows with `record_type='receipt_item'`, `record_id` = receipt id and
  `field` = `<name>:<position>` (`_correct_item_field`, `ledger.py` ~3646). On a re-read they are re-applied by position
  (`apply_corrections`, ~3405) unless `guard_line_corrections` (~3300) holds them because the line now prints a
  different amount than the one the correction was made on (`remember_line_amount`, ~3244; FR-170 of an earlier spec).
- A line you added keeps its own chain under `added_line:<key>` on the receipt (`ADDED_LINE`, `add_item` ~3901,
  `_correct_added_item` ~3983).
- Undo is `undo_corrections` (~3100): latest-of-field only, refused with "It was changed again since; correct it instead."
- `receipt_tax_lines` (code, rate_text, taxable_minor, amount_minor, locator_json, position) is deleted and re-inserted as a
  set on every reading (`ledger.py` ~852). Amounts are magnitudes; the receipt's tax gives the sign.
- The page lists tax lines under Tax only when they set the shares (`record.tax_lines_used`, `receipt.js:458`,
  `taxLineRow` ~359), each with a Find button and no Correct. When the fallback applies, the lines are not shown at all.
- `splits.by_tax_line` (`src/home_manager/finance/splits.py:111`): an item belongs to a line when the line's code is a
  substring of the item's code and no other line's is; codes are compared with spaces removed, upper case
  (`printed_code`). Lines of one code are summed. An item matching two lines gets neither and is named.
- `ledger.split_inputs` (~1400) passes each line's code and amount only.
- A Paid typed by hand (`receipt_items.paid_minor`, migration 086, uncommitted on this branch) overrides an item's
  worked-out share.
- `family_routing.py` (~271 – 281) sends items' `tax_code`, `tax_source` and the tax lines as stored.
- Reading rules: if any printed tax line has no code, or the receipt prints a single TAX line, no tax lines are kept
  (`docs/money.md` "Tax codes and tax lines").

**Assumptions / unknowns (to verify in planning).**
- A1: Where an item's taxed flag is derived from the lines (`tax_source='tax_lines'`) it is stored at reading time; a
  corrected mark therefore needs it worked out again (FR-05).
- A2: A tax line's `code` as stored for a receipt printing `TAX1 7.75% … ` is `TAX1` (the motivating Walmart case).

## Functional requirements
Terms. **Mark**: an item's `tax_code` as compared (`printed_code`). **Tax line**: a `receipt_tax_lines` row. **Label**: a
tax line's code. **Coverage**: the per-receipt choice of which marks each tax line covers.

### Item marks
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | The item table on a receipt (not a bill) shows a Tax code column with each item's mark as stored, blank when none. The column is shown when any item has a mark or the receipt has tax lines. | Synthetic receipt with marks `X`, `R`, none: column shows `X`, `R`, blank. Receipt with no marks and no tax lines: no column. |
| FR-02 | An item's Correct has a Tax code field. Saving it is one more item field: kept by printed position across readings, applied, held and released by the same guard as the item's other fields, listed in history as "Tax code of <item>", undone on its own. Blank clears the mark. Up to 10 characters; stored as `printed_code` of the entry. | Correct `R` → `X` on item 3; Extract again with the same printed amount: item 3 is `X`. Again with item 3 printing a different amount: correction held, receipt in To check with the held reason, as for a held price. Undo restores `R`. |
| FR-03 | A line you add takes an optional Tax code, and its Correct has the field; both are kept in its `added_line:` chain. | Add a line with mark `X`; it is `X` after Extract again; Undo of the add removes it. |
| FR-04 | Removing a read item removes its tax-code correction with its other field corrections. | After removing item 3, no `tax_code:3` correction remains. |
| FR-05 | After a mark is corrected, set back by Undo, or re-applied on a reading, the receipt's taxed flags, tax plan, splits and every item's Paid are worked out again by the rules for its `tax_source` (lines or coverage, legend, or unchanged for `printed`/none). | Correcting a `tax_lines` receipt's item from `N` to `X` (X covered by TAX1) gives it a share of TAX1 with no Paid typed. |

### Tax lines
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-06 | Every stored tax line is listed under Tax whenever the receipt has any, also when the fallback applies: label, rate (as `rate_display`), taxable amount and amount, blanks shown as "—". When the lines do not set the shares, the fallback reason stays shown beside them. | Receipt whose lines don't add up to tax: both lines listed and the reason shown. |
| FR-07 | Each tax line has Find (its cited lines in the source, as today) and Correct, with fields Label, Rate, Taxable amount, Amount. One save is one history entry per changed field, "Tax line <label> rate" etc., each undone on its own. | Correct TAX2 amount 0.15 → 0.14: history lists it; Undo puts 0.15 back. |
| FR-08 | Validation, nothing saved on error: Label 1 – 20 characters after trimming, stored as `printed_code`, not equal to another line's label on the receipt unless that line already had it; Rate blank or a number 0 – 100 (a trailing `%` allowed); amounts blank or non-negative money in the receipt's currency. | `TAX 2` saves as `TAX2`; rate `abc`, `120` and amount `-1` are refused with a message. |
| FR-09 | A tax-line correction is kept by a key that finds its line again after a reading replaces the set: the label as the line was read (before your correction) and its ordinal among read lines of that label. It applies on a later reading to the line of that key only when that line prints the same amount as when you corrected it, or exactly the value you set; otherwise it is held: kept, not applied, the receipt in To check with a reason naming the line and what it prints now. A held correction that fits again on a later reading is applied and its reason goes. One undone while held stays off. | Correct TAX2 rate; Extract again prints TAX2 as before → applied. Extract again with no TAX2 → held, reason shown, receipt in To check. Extract again with TAX2 back → applied, reason gone. |
| FR-10 | The page lists held tax-line corrections with the held reason and lets you undo them, as held item corrections are listed today. | A held TAX2 correction is visible and Undo removes it. |
| FR-11 | Correcting a tax line never changes the receipt's saved subtotal, tax, tip or total. The tax plan and splits are worked out again; if the corrected lines now fail a trust condition, the fallback applies with its reason, and if they pass, it clears. | Lines 1.16 + 0.15 vs tax 1.30: fallback. Correct TAX2 to 0.14: lines trusted, shares by line. |
| FR-12 | A receipt with no stored tax lines shows no tax-line rows and no coverage control; it offers only Add a tax line (FR-21). | A single-TAX-line receipt shows Add a tax line and nothing else of this feature. |
| FR-21 | **Add a tax line** (receipts, not bills): label, rate, taxable amount, amount, validated as FR-08. The line is kept in its own `added_line:`-style chain on the receipt (corrected, removed, undone and listed in history like a line you add to the items), listed after the read lines, has no Find, and outlives every reading. A receipt with any tax line, read or added, is shared by its tax lines (as `tax_source='tax_lines'`): taxed flags come from the lines (or coverage), never the model's answers. A retried add with the same form key adds nothing. | One-TAX-line receipt: add TAX1 and TAX2, set coverage: shares as SC-02. Extract again: both added lines and the coverage kept. |
| FR-22 | **Remove** a tax line. A read line's removal is kept by its FR-09 key and applied on later readings while a line of that key prints the amount it was removed at, else held as FR-09. An added line's removal ends its chain. Both undo. Coverage naming a removed line is held (FR-16). | Remove TAX2: lines 1.16 vs tax 1.30 → fallback with reason; Undo → SC-02. |

### Coverage (which marks each tax line covers)
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-13 | A receipt with tax lines offers **Tax lines cover…**: for each tax line, the set of marks it covers, chosen from the marks its items carry (each distinct mark once). A mark may be in several lines' sets (state and county on the same items) or in none (a food-stamp `F`). Saving stores the whole coverage as one correction on the receipt ("Which marks each tax line covers"), shown in history and undone as one. | Set TAX1 ⟵ {X}, TAX2 ⟵ {R}, N in none; history shows one entry; Undo returns to the substring rule. |
| FR-14 | With coverage set, it replaces the substring rule for that receipt: an item belongs to every line whose set holds its mark. An item in two lines takes a share of each, in proportion to its amount within each line. An item whose mark is in no set is untaxed and not named. Each line is shared over its own covered items, so two
lines of one label (two printed `TAX` lines) are kept apart; without coverage, lines of one label are summed as today. All other trust conditions and the fallback are unchanged; the fallback uses taxed = "belongs to some line". | Walmart-shaped receipt: TAX1 1.16 over X items, TAX2 0.14 over R; every item's Paid follows with no typed Paid. State+county: an X item of 10.00 takes 0.40 + 0.10. |
| FR-15 | An item whose mark the coverage does not mention (a mark added later by a reading or a correction) gets no line's share and is named: "<item>'s tax code <mark> isn't in the tax lines' coverage, so it got no tax line's share." | Correct an item to `Z` after coverage was set: issue shown, item untaxed, coverage kept. |
| FR-16 | Coverage refers to lines by the FR-09 key. On a reading where a line it names is gone, the coverage is held (not applied, substring rule used, receipt in To check, reason given); it applies again when every named line is back. A covered line that a correction relabels keeps its coverage. | Extract again without TAX2: substring rule, held reason. Again with TAX2: coverage applies. |
| FR-17 | **Suggest** (in the coverage form, never automatic): offers a coverage when exactly one assignment of the receipt's marks to its lines fits the print, where a line fits when its covered items' line totals (net of item discounts) × its rate rounds half-up or half-even to its printed amount, and equals its printed taxable amount when that is printed. Lines without a rate or amount can't be suggested for; none or several fits say so and change nothing. The suggestion fills the form; only Save stores it. | Synthetic Walmart: suggests TAX1 ⟵ {X}, TAX2 ⟵ {R}. A receipt where two assignments fit: "More than one assignment fits; choose by hand." |
| FR-18 | A Paid typed by hand still overrides an item's share, as today. | An item with a typed Paid keeps it after coverage is set. |

### Family copies and docs
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-19 | A receipt sent to a family member carries marks and tax lines as corrected, and its coverage, so the member's shares match the sender's. | Sent copy's item Paid values equal the sender's. |
| FR-20 | `docs/money.md` "Tax codes and tax lines" and "Corrections" describe marks, tax-line corrections, held corrections and coverage; the sentence "The tax lines themselves can't be corrected one by one" goes; `docs/open-work.md` Loop A is removed or reduced to what is left. Headings stay stable. | Doc review. |

## Invariants, privacy, security and data retention
- Nothing leaves the machine; no model is called by any of this. Suggest is arithmetic only.
- A reading still replaces tax lines as a set; your corrections are applied on top and never overwrite what the reading
  stored in `locator_json` (Find keeps pointing at the printed line).
- Correcting a mark, a tax line or coverage never changes the saved subtotal, tax, tip or total, and never verifies a
  receipt by itself (the existing auto-verify rule for clearing the last issue applies as for other corrections).
- Splits add up to each target exactly (largest-remainder rounding unchanged). Receipts with no corrections of these kinds
  split exactly as before this change (regression: the `specs/receipt-tax-codes` scenarios pass unchanged).
- Every correction keeps who and when (`actor`, `created_at`) like the others.
- Library data: tests and docs use synthetic receipts only (CLAUDE.md).

## Errors, recovery, duplicates, restart behavior
- Invalid input: 400 with a message; nothing saved (FR-08).
- Undo of a correction changed again since: refused as today.
- A coverage save is one transaction; a double submit writes the same coverage twice, which is harmless (second entry
  identical); the page disables Save while saving.
- Crash mid-save: the transaction leaves either all or none of one save.
- A correction whose receipt was deleted goes with it.

## Nondeterministic outputs and how they are verified
None new. Readings in tests use fixed stub extractions of synthetic receipts; Suggest and splits are deterministic and
checked exactly. Timestamps are checked present, not by value.

## Scenarios
Synthetic receipt **SYNTH SUPER** (Walmart-shaped): items A `X` 10.00, B `X` 5.00, C `R` 3.82, D `N` 2.00; subtotal 20.82;
lines `TAX1 7.75 on 15.00 1.16`, `TAX2 3.75 on 3.82 0.14`; tax 1.30; total 22.12. Under the substring rule nothing matches.

| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01, FR-06 | SYNTH SUPER read | Open page | Tax code column X, X, R, N; both tax lines listed with "—" nowhere; fallback reason shown (no line has items) |
| SC-02 | FR-13, FR-14, FR-05 | SC-01 | Set coverage TAX1⟵{X}, TAX2⟵{R} | One receipt correction; tax_lines_used true; Paid A 10.77, B 5.39, C 3.96, D 2.00 (sum 22.12); no fallback reason |
| SC-03 | FR-17 | SC-01 | Suggest | Form filled with SC-02's coverage; nothing stored until Save |
| SC-04 | FR-17 | Receipt where two assignments fit | Suggest | Message, form unchanged |
| SC-05 | FR-02, FR-05 | SC-02 | Correct D's mark N → X | `tax_code:4` correction; D now shares TAX1; lines still add up; Paid follows |
| SC-06 | FR-02, FR-09 | SC-05 | Extract again (stub identical) | D's mark X re-applied; coverage applied; splits same as SC-05 |
| SC-07 | FR-02 | SC-05 | Extract again with D printing 2.50 | D's mark correction held, receipt To check with reason |
| SC-08 | FR-07, FR-11 | SC-02 with stub reading TAX2 amount 0.15 | Correct TAX2 amount → 0.14 | Fallback (1.31 ≠ 1.30) before; trusted after; history entry; Undo returns fallback |
| SC-09 | FR-09, FR-10, FR-16 | SC-08 | Extract again without TAX2; then again with it | Held tax-line correction and held coverage, reason shown, To check; then both applied, reasons gone |
| SC-10 | FR-08 | Any | Rate `abc`, amount `-1`, label clash | 400s, nothing stored |
| SC-11 | FR-14 | State 4.00 + county 1.00 lines both covering X; X items 10.00, 5.00 | Set coverage | Each X item takes a share of both lines |
| SC-12 | FR-15 | SC-02 | Correct B's mark to Z | B untaxed, named issue; TAX1 all on A; coverage kept |
| SC-13 | FR-03 | SC-02 | Add line E 4.00 mark X; Extract again | E kept with X, shares TAX1 |
| SC-14 | FR-18 | SC-02, C Paid typed 4.00 | Re-save coverage | C stays 4.00 |
| SC-15 | FR-19 | SC-02 + SC-08 | Send to a family member | Copy's marks, lines, coverage and Paid equal the sender's |
| SC-16 | regression | `specs/receipt-tax-codes` SYNTH MART | Read, no corrections | Shares $4.45, $43.47, $14.00 as before |
| SC-17 | FR-12 | Receipt with one TAX line | Open page | No tax-line rows, no coverage control; Add a tax line offered |
| SC-18 | R1, FR-14 | SC-02 receipt as a return | Read | Each share is SC-02's with a minus sign |
| SC-19 | R2, FR-14, FR-17 | SYNTH SUPER with TAX1 printing 1.20 (tax 1.34, total 22.16) | Suggest; then set SC-02's coverage by hand | No fit offered; shares use the printed 1.20 |
| SC-20 | R3, FR-09 | SC-08's correction, then a reading without TAX2 | Restore the first extraction | Held correction applies again |
| SC-21 | R4, FR-11 | SC-02 | Correct Tax to 1.40, then TAX1 to 1.26 | Fallback after the first, trusted after the second; total unchanged |
| SC-22 | R5, FR-09, FR-14 | Two printed lines both labelled `TAX` (1.16 and 0.14) | Correct the second's rate; set coverage on each | Correction lands on the second; shares as SC-02 |
| SC-23 | FR-21, FR-22 | One-TAX-line SYNTH SUPER | Add TAX1, TAX2; set coverage; Extract again; remove TAX2; Undo | As FR-21 / FR-22 criteria |

A stateful, multi-step feature with held states: run `design-tests` for a test contract before approval.

## Out of scope / product decisions requiring approval
**Data shape Loop B depends on** (for its spec): marks and tax-line values as corrected, each correction distinguishable
from a value only the reading produced (a `record_corrections` row exists), and the coverage as one receipt correction.
A Confirm of unchanged values is Loop B's to define.

**Open decisions and domain risks**: settled by D1. None open.

No tax-law rules are invented here: rates, labels and what a mark means come only from the printed receipt or from you.
