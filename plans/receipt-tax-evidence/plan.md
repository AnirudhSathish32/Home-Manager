# Receipt tax evidence you can see and correct (Loop A) — implementation plan
Spec: specs/receipt-tax-evidence/spec.md (+ specs/receipt-tax-evidence/test-contract.md)
Spec sha256: 59e8abcd55dce8f09d85d1a14cba344513ad2248af793a0a7b79f50bd081df65
Review-Risk: HIGH
Review-Risk-Rationale: It changes how a receipt's tax is divided into stored category shares (financial correctness), adds a
migration, adds correction kinds that must survive and be held across readings, and must leave every uncorrected receipt's
shares exactly as they are.

<!-- Approval lives in approvals/receipt-tax-evidence.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/receipt-tax-evidence/progress.yaml, never in this file. -->

Size note: the spec has 22 FRs, past plan-feature's ~10. It was approved whole (2026-12-17) as Loop A of the two loops in
`docs/open-work.md`; its three parts share one store (corrections on `receipt_tax_lines`) and one rule (`by_tax_line`), so
a split would leave stored corrections nothing applies. The plan keeps 6 slices.

Contract gaps (user, 2026-12-17: "i accept the two gaps"): G1 — SC-21 asserts C-sum against the unchanged total, the
fallback/trusted state and which items carry tax, not exact cents. G2 — FR-05's `legend` case reuses
`specs/receipt-tax-codes` SC-14's legend fixture.

Prerequisite: the item-Paid work on this branch (`086_item_paid.sql`, `tests/test_item_paid.py`, uncommitted at planning
time) is committed before SL-01 starts; this plan's migration is 087 and builds on `paid_minor`.

## Verified repository integration points
All in `src/home_manager/finance/ledger.py` unless named (line numbers as read 2026-12-17).
- `ITEM_FIELDS` (212), `ITEM_MONEY` (215), `HELD_WORDS` (238), `item_value` (3615), `_correct_item_field` (3644),
  `correct_item_fields` (3552): item field corrections, `record_corrections(record_type='receipt_item', field='<name>:<position>')`.
- `apply_corrections` (3393): re-applies latest `receipt_item` corrections through `guard_line_corrections` (3300, the
  held rule, FR-170), then receipt-level corrections; a receipt field not in `fields_for` is skipped (`if field not in fields: continue`).
- `line_state` / `save_line_state` (3179, 3203): held state in `receipts.details_json[LINE_CORRECTIONS]`;
  `merged_details` (861) keeps other keys across readings but, for a reading with no kind, keeps only `LINE_CORRECTIONS`.
- `undo_corrections` (3100), `undo_held_line` (3376), `history` (3033): ownership allows `record_type='receipt'` rows.
- Keyed corrections on a set the reading replaces: precedent `income_line_keys` / `_correct_income_line` /
  `apply_income_line_corrections` (3457 – 3546): key = sha of (group, normalized description, ordinal).
- Added-line chains: `ADDED_LINE` (226), `add_item` (3901), `_add_item` (3915), `added_line_json` (3839),
  `_added_line_entry` (3868), `_write_added_chain` (3973), `_undo_added_line` (4062); pay-stub variant
  (`add_pay_line` 4149, `remove_pay_line` 3512) shows a second chain kind on the same table.
- `publish_receipt` (764): items replaced (`_replace_items`), `apply_corrections` (831), `refresh_paid`, then
  `receipt_tax_lines` deleted and re-inserted (852 – 856), then `refresh_splits`. **Tax lines are written after
  corrections are applied**, so tax-line corrections must run after 856 and before `refresh_splits`.
- `restore_extraction` (3782) republishes through `publish_receipt`: SC-20 needs nothing extra.
- `split_inputs` (1400) passes `tax_lines` as `(code, amount)`; `tax_plan` (1426) → `splits.tax_parts` (95) →
  `by_tax_line` (111). `TaxPlan.codes` (index → one code) feeds the "with B tax" note in `record` (2349) and
  `traces.py` (208, `by_code`).
- `record` (2309): items' `correctable` list (2363), `tax_lines`, `tax_lines_used`, `tax_issues` (2411 – 2424).
- `documents/extraction.py` `tax_codes` (3638): the reading's taxed-flag rule for `tax_lines` (line ~3688: one line found
  and its amount None or > 0) and `legend` sources.
- `finance/family_routing.py` `record_payload` (258): sends items' `tax_code`, `tax_source`, `tax_lines`.
- `app/api.py`: `ItemInput` (229), `AddItemInput` (241), `PATCH /api/receipts/{id}/items/{position}` (1112),
  `POST /api/receipts/{id}/items` (1105), undo route (1504).
- `app/static/receipt.js`: `RECEIPT_COLUMNS` (340), column filter (392), row hover (412), footer and `taxLineRow`
  (359, 458). `app/static/document_v2.js`: `doc2RowCorrect` (965) builds item Correct from `row.correctable`;
  Add a line form (873 – 945).

## Architecture, contracts, data flow and decisions

### Stored data (SL-01, migration `087_receipt_tax_evidence.sql`)
Only columns that are NULL-able or carry a default are added; no existing value changes (regression SC-16).
- `receipt_tax_lines.read_key TEXT` — the line's **ref**: lower-case hex of the UTF-8 text `<label as read>#<ordinal>`,
  ordinal counted from 1 among read lines of that label in position order (`TAX2#1` → `544158322331`). Opaque,
  URL- and field-safe, and computable the same way in SQL (`lower(hex(code || '#' || n))`) and Python. 087 backfills
  existing rows with `ROW_NUMBER() OVER (PARTITION BY receipt_id, code ORDER BY position)`; `publish_receipt` writes it
  for every read line. NULL only on added lines.
- `receipt_tax_lines.read_json TEXT` — the line exactly as the reading stored it (`{"code","rate_text","taxable_minor","amount_minor"}`),
  written by `publish_receipt`, backfilled by 087 from the row's current values (no correction of a line exists before 087).
  Include the incoming coverage object here for family copies so Undo can restore it. Corrections compare against this, never against the stored, possibly corrected, values (M1).
- `receipt_tax_lines.added_key TEXT` — the form key of a line you added; NULL for read lines. An added line's
  `locator_json` is `{"added": true}` (no Find, FR-21).
- `receipt_tax_lines.covers_json TEXT` — an object `{"marks":["X"],"none":["N"]}` with the same explicit none list on every line; NULL when no coverage applies.
  Coverage applies to a receipt iff it has lines and every live line has non-NULL `covers_json`.
- `receipt_tax_lines.removed INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0,1))` — a read line you removed stays as a row
  (so Undo can bring it back with its values and locator) and is skipped by `split_inputs`, `record`'s live lines,
  coverage and `family_routing` (M2).
- `receipts.tax_legend_json TEXT` — the legend meanings the reading found (`{code: taxed}`, contradicted codes left out),
  written by `publish_receipt` from a new `record["tax_legend"]` that `extraction.tax_codes` sets from its `meanings`.
  NULL for receipts read before 087 (M3; decision P6).
- `receipt_tax_lines.code` stays `NOT NULL` (a label is 1 – 20 characters, FR-08). Columns are added with `ALTER TABLE ADD
  COLUMN`; the STRICT table needs no rebuild. `tests/test_migrations.py` already reads `LATEST` from the list; it gets a
  check that existing rows keep their values and get the backfilled `read_key`/`read_json`.

- `receipts.read_tax_source TEXT` and `receipt_items.read_taxed INTEGER` retain the source and flags before overrides.
  Backfill from `tax_source` and `taxed`, update on publication from the incoming record and items, and preserve
  them on kept rows in `_replace_items`. Added items start with NULL. When the last added line goes, restore the original source and
  flags before applying any legend corrections. If all printed lines are suppressed, keep the tax_lines fallback
  with no memberships. Test add and Undo on S-one with mixed model flags.

**Live lines**: rows with `removed = 0`, read ones in position order, then added ones in add order.

### Corrections (`record_type='receipt'`, `record_id` = receipt id, unless noted)
| Field | Value / previous | Made by |
|---|---|---|
| `tax_code:<position>` (`record_type='receipt_item'`) | the mark (`printed_code`) / the mark before | FR-02 — a new `ITEM_FIELDS` entry |
| `tax_line:<ref>:<name>`, name ∈ `label`, `rate`, `taxable`, `amount` | text, money as decimal text / value before | FR-07 on a read line |
| `tax_line:<ref>:removed` | `"1"` / NULL | FR-22 on a read line |
| `added_tax_line:<key>` | line JSON after / before (chain; NULL = no line) | FR-21; FR-07 and FR-22 on an added line write a new chain version |
| `tax_coverage` | JSON `{ref or "added:<key>": [marks]}` for every live line / previous saved coverage or NULL, both including `"_none": [marks]` | FR-13 |

- **Marks.** `ITEM_FIELDS["tax_code"] = ("tax_code", "Tax code of")`; `item_value` validates ≤ 10 characters after
  `splits.printed_code` (blank → NULL); `HELD_WORDS["tax_code"] = "tax code"`. The held guard, history labels and
  `delete_item`'s cleanup (1228, iterates `ITEM_FIELDS`) follow from the entry. Not automatic (M6): `_correct_item_field`
  (3658) refreshes splits only for `paid`, so for `tax_code` it calls `refresh_taxed` then `refresh_splits`; so do
  `_add_item`, `_set_added_item` and `_put_back_added_item` (4044, which must also carry `tax_code`). `added_line_json` includes
  `tax_code` only when set, as it does `paid`, so existing chains stay byte-identical. `_add_item`, `_insert_added_item`,
  `AddItemInput`, `ItemInput` and the item's `correctable` list carry it. Insert Tax code before Paid so Paid stays last (tests/test_item_paid.py:80–82).
- **Held state** for tax-line and coverage corrections: `receipts.details_json["tax_line_corrections"]` =
  `{"amounts": {correction id: read amount minor or null}, "held": [ids], "undone": [ids], "restore": {undo id: prior id or null}}`, saved like
  `LINE_CORRECTIONS`; `merged_details` keeps this key in its no-kind branch (866) too. The remembered amount is the
  line's `read_json.amount_minor` at the moment of the correction. Only read-line changes remember amounts.
  Decode the original label and one-based ordinal from the read ref even when the row is absent or relabelled.
  Keep added-line labels available from their chain for reasons when the row is absent.
- **After a reading** — `apply_tax_evidence(db, receipt_id)`, called by `publish_receipt` right after the tax lines are
  inserted (856) and before `refresh_splits`. It runs **only after a reading**, never inside a correction path (M1):
  1. Re-insert each live `added_tax_line:` chain's line (latest value not NULL) after the read lines; set
     the effective source after resolving removals below (FR-21, M4).
  2. For each latest `tax_line:<ref>:<name>` correction (not undone): the read line with that `read_key`. It **fits** when
     that line's `read_json.amount_minor` equals the remembered amount, or (for `amount`) its read amount equals exactly
     the corrected value. Fits → write the value to the line (or set `removed=1`), drop it from `held`, forget its held
     reason. Does not fit or no such line → add to `held`, append
     `Your change to tax line <label as read> #<read ordinal> (<name>: <value>) wasn't applied: <it no longer prints | it now prints X, not Y>. Check the tax lines and make the change again.`,
     set `review_status='needs_review'`, `review_source=NULL`.
  3. Call a separate coverage resolver after establishing the live set. Use the latest coverage version, including
     held versions. A missing named ref suspends the whole choice, clears all effective covers and adds one held
     reason naming the missing label and ordinal to validation, with the same review transition as step 2.
     Otherwise materialize every line's marks (empty for a newly appearing line) and none list and release the hold.
     No local choice means use incoming coverage from read_json (normally NULL). Never apply partial coverage.
  4. Set the effective source to tax_lines for any live lines, then refresh flags once and rebuild splits.
     SL-01 installs this final hook immediately after line insertion for corrected marks, including marked added items.
     SL-02 inserts coverage resolution before it, SL-03 inserts read-field replay, SL-04 inserts chain replay and removal.
     Never compute flags from the previous reading's lines at ledger.py:831.
- **Correcting now** — `correct_tax_line(receipt_id, ref, changes, reason)`, `set_tax_coverage`, `add_tax_line`,
  `remove_tax_line`: one transaction each; validate; write the correction row(s) and remembered amount; write the stored
  line directly (no re-run of step 2). On a coverage save or live-set change run step 3 immediately, including
  when a removal is undone (SC-23). Superseding a held version clears its id and specific reason. Update source,
  `refresh_taxed`; `refresh_splits`. Never touches subtotal, tax, tip or total (FR-11).
  A `ref` of the form `added:<key>` routes to the chain.
- **Undo** — keep `undo_corrections` ownership and latest-field checks. For read fields, removal and coverage,
  append an Undo history row with UNDO_REASON and a pointer in tax_line_corrections to the prior active version
  (or no override). Resolve that pointer on replay, retaining the original remembered amount. Undo of a held change
  disables it and clears its reason without touching the reading. For an applied change restore the preceding
  applicable version or current read_json field. Undo removal resets removed to zero, retaining the row's locator
  and other corrected fields. Undo coverage restores the prior choice or incoming baseline. Never let an undone
  removal or cleared choice revive on publication. For added tax lines append the inverse chain version as for
  `_undo_added_line`, recreating in original add order where needed. Resolve coverage, source, flags and splits
  in that transaction. Test remove → Undo → reread for read and added lines, including unchanged Find ids on read lines.
- **History** labels: `Tax line <label> label|rate|taxable amount|amount`, `Removed tax line <label>`,
  `Which marks each tax line covers` (shown `TAX1: X · TAX2: R · N: none`), `Added tax line: <label>`,
  `Tax line you added: <label>`, `Tax code of <item>`.

### The rule (SL-02, `finance/splits.py`)
- `split_inputs` passes live lines as dicts `{"ref", "code", "rate_text", "taxable", "amount", "covers"}`. `tax_parts`
  and `by_tax_line` accept a line as a `(code, amount)` tuple too, so `tests/test_splits_by_code.py` passes unchanged
  (M4). `tax_source` keeps its meaning: the line rule applies only for `tax_lines`, which step 4 and `add_tax_line` set
  when you add a line. Normalize tuple inputs to uncovered lines before testing for coverage.
- `tax_parts`: `tax_source == 'tax_lines'` and lines → `by_coverage` when every line has `covers` (not None), else
  `by_tax_line` exactly as today.
- `by_coverage`: one part per line (FR-14, R5). An item belongs to every line whose `covers.marks` holds
  `printed_code(item.tax_code)`. A non-empty mark in no line's covers and not in the coverage's mark set → FR-15 issue,
  no share. Marks in `none` and blanks are untaxed and unnamed. Validate the complete live ref set and normalized
  distinct nonblank item marks on Save. The union of selected and none marks must equal those current marks and
  the two groups must be disjoint. Preserve that saved universe across mark edits and readings. Trust as in
  `by_tax_line`, per line, with signed parts and the existing zero-tax handling. Fallback
  reasons name the label, with `(2nd)` when two live lines share one. Fallback = `tax_basis` over stored flags.
- `TaxPlan` keeps `codes: {index: label}` (a string; for an item in several lines, labels joined with " and ") and gains
  a trailing `lines: dict[int, list[str]] | None = None` field on the NamedTuple. Existing four-argument
  constructors keep working. Each trusted coverage result builds its own index-to-refs mapping. Consumers
  handle None for legacy and fallback plans. Test separate mappings on successive calls. The Paid note
  reads `with TAX1 tax` / `with STATE and COUNTY tax`; `traces.py` unchanged.
- `refresh_taxed(db, receipt_id)` (ledger): run for mark, coverage or tax-line edits, their Undo and their replay (P1). With live lines:
  with coverage use membership in any covered set even for zero amounts (FR-14). Without coverage group
  by distinct label, propagate unknown amounts and sum duplicates as extraction does. Exactly one matching
  label with unknown or positive total gives taxed = 1. Without lines and with a stored legend, derive flags by
  `extraction.tax_codes`'s rule (one meaning among the legend codes the mark contains, else NULL). Otherwise unchanged.
- **Suggest** — `splits.suggest_coverage(items, lines)`: marks = distinct non-empty item marks. Per line with a rate and an amount: subsets of marks whose covered `item_amount` sum in magnitude equals the
  printed taxable (when printed) and whose sum × rate / 100, quantized to the minor unit with `ROUND_HALF_UP` or
  `ROUND_HALF_EVEN`, equals the amount. Unique iff each line has exactly one candidate; else the FR-17 message.

### API
- `PATCH /api/receipts/{id}/items/{position}`, `POST /api/receipts/{id}/items`: `tax_code` (SL-01).
- `PUT /api/receipts/{id}/tax-coverage` `{coverage: {ref: [marks]}, none: [marks], reason?}`; `GET
  /api/receipts/{id}/tax-coverage/suggestion` (SL-02).
- `PATCH /api/receipts/{id}/tax-lines/{ref}` `{label?, rate?, taxable?, amount?, reason?}`; `DELETE
  /api/receipts/{id}/tax-lines/{ref}` (SL-03; SL-04 for `added:<key>` refs and `POST /api/receipts/{id}/tax-lines`
  `{key, label, rate?, taxable?, amount?, reason?}`).
- Strict bodies, extra forbidden; call `lines_open` for rejection and document checks and separately reject `document_kind == "bill"` for tax edits; `ValueError` → 400.
- `record` adds per tax line `ref`, `added`, `covers`, `correctable`; per receipt `tax_coverage_set`, `tax_marks`,
  `tax_held` (held corrections with their reason and correction id), and returns `tax_lines` always (live lines).

### Page (SL-05)
- In `receiptCell`, handle `tax_code` before the Paid fallback. Return a text node for `row.tax_code || ""` in the cell's node array.
  SC-01 checks the displayed mark against the fixture and confirms an unmarked cell stays blank on a mixed receipt.
- `receipt.js`: `RECEIPT_COLUMNS` gains `["tax_code", "Tax code", false]` after Code, shown when any item has a mark or
  `record.tax_lines.length`; the row hover goes. Footer lists every live line whenever there are any (FR-06) with Find
  (read lines with citations), Correct and Remove; Add a tax line; "Tax lines cover…" disclosure (a checkbox group per line, a "covered
  by none" group, Suggest, Save); held corrections listed with their reason and Undo (FR-10). Disable Save during requests. Hide tax controls on bills and coverage when there are no live lines.
- `document_v2.js`: item Correct takes the field from `row.correctable`; Add a line gets `field("tax_code", "Tax code", {max: 10})`.
- Before the page change: `ui-ux-pro-max` and `docs/ui.md` "Screen rules" (CLAUDE.md); no new assets or framework; CSP
  unchanged. Before/after shots with `.claude/skills/ui-redesign/scripts/ui_shots.py`.

### Family copies (SL-06)
`record_payload` sends live lines with their current values (added included, removed left out) and `covers` per line,
including explicit none marks, plus the copied `tax_legend`. Send each receipt item's stored `paid_minor`
(nonnegative magnitude including zero, NULL when unset). Never substitute its computed share.
For non-bill deliveries identified by the internal `family:` source key (family_routing.py:380),
`publish_receipt` writes incoming coverage to read_json and covers_json and stores tax_legend_json.
Without local corrections step 3 preserves this baseline. In `_replace_items` bind the incoming Paid
on both INSERT and matched UPDATE before local correction replay. Missing keys in older deliveries mean
NULL. Ordinary extraction and restore still initialize incoming Paid to NULL and replay guarded local
corrections. Leave kept and added item handling intact. Use existing sign handling and `splits.pin`.
Copy no sender correction history.

Run SC-15 unchanged, then a separate full delivery combining SC-14 and SC-15. On the corrected SC-15
sender set C's Paid to 400 and re-save coverage before sending. In both temporary libraries query
paid_minor in position order (NULL, NULL, 400, NULL), check C's paid_set and compare all split rows
by position. Pinning C adds four cents, so scale A, B and D by 1812/1816 from 1068, 534 and 214.
Floors 1065, 532 and 213 leave two cents for B then A. Expect **1066, 533, 400, 213**, C-sum 2212,
D marked X, TAX2 at 14 and identical effective coverage. Check no recipient Paid correction was created.
Exercise matched replacement, zero and missing Paid, and ordinary reread with a local override.

### Decisions taken in the plan (each consistent with the spec)
- P1 Skip flag changes on untouched receipts (SC-16). Include added-item chains carrying marks, and force refresh on clearing the last override so stale flags cannot survive Undo.
- P2 Suggest groups amounts by mark and uses dynamic programming over reachable sums, keeping up to two
  distinct subsets per sum. No arbitrary mark cutoff. Use Decimal at currency precision. A missing input or zero
  fits on any line precludes a suggestion even if another line has multiple fits. Test nine marks and returns.
- P3 The held rule compares read values only (`read_json`), for every field; an `amount` correction also fits on exactly
  its corrected value (FR-09).
- P4 A ref is the label **as read**, so relabelling keeps the ref and its coverage (FR-16).
- P5 Coverage is stored whole, one row per save; a double submit writes an identical second row.
- P6 A mark corrected on a `legend` receipt read before 087 (no stored legend) leaves taxed unchanged until the receipt
  is read again. Show this limitation on the record and test it, including restoration of old normalized runs.
  A fresh reading stores validated meanings and replays the mark. Never infer missing meanings from model flags.
- P7 SC-07's "C-held naming D" is asserted on the existing held wording, which names the line by position
  (`held_prefix`: "line 4 (tax code: X)"); line 4 is D.
- P8 Contract scenarios are asserted in the slice where every rule they need exists (matrix below); a slice never
  derives expected cents from production output. Additional combined cases use hand calculations in the relevant section.

## Error handling, idempotency and recovery
- Every write path is one `store.transaction()`; partial saves can't happen (spec "Errors").
- Validation before any write (FR-08); 400 with the message. Label clash: reject a changed or added label matching another live label after normalization.
  An existing duplicate may retain its own label. Parse rates as finite decimals in [0,100] with optional trailing %.
  Use nonnegative currency magnitudes even on returns. Distinguish omitted fields from blank clears.
- Add with a used key → no rows, `correction_ids: []`. Coverage double submit → harmless second row.
- Undo of a non-latest row → the existing refusal.
- Use one formatter for the held reason and its cleanup prefix through `wasn't applied:`, including the
  original label, read ordinal, field and value. On release, supersession or Undo pass only that prefix to
  `forget_held_reasons`. Keep coverage reasons separate. In an SC-22 variant correct both TAX rates to 3.5,
  reread with both amounts changed and check two distinct holds. Restore only the first amount on the next
  reading and check #1 applies while #2 stays held. From the two-hold state also Undo #1 alone and verify
  #2's id, reason and needs_review remain.

## Privacy/security and migration impact
- No data leaves the machine; no model call; Suggest is arithmetic.
- Migration 087 adds the columns listed above and sets user_version to 87. Test migration from 086 with duplicate
  labels, NULL amounts and punctuation, compare SQL keys against publication keys and verify original values,
  locators and category splits unchanged. In tests/test_migrations.py update the 083 receipts and receipt_items last-column checks and 086
  exact-column/row assertions to account for tax_legend_json, read_tax_source and read_taxed while retaining checks on every prior column. Include a correction before the first reread. Backups copy these tables.
- Tests use synthetic receipts only; nothing touches `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`.

## Vertical slices
| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-01 data, FR-02–05 mark paths, FR-06 API, SC-01 API, SC-16 | item-Paid committed | `087_receipt_tax_evidence.sql`, `documents/extraction.py` legend output, `ledger.py` publication, keys, mark validation, read/added item writes and Undo, history, record, substring and legend refresh, `api.py` inputs. Add `tests/receipt_tax_evidence_fixtures.py`, `tests/test_receipt_tax_evidence.py` and migration checks. Test G2, printed/none, FR-04, optional chain field round trip and R0 mark change/Undo | `.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_migrations.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_add_missed_line.py tests/test_receipt_corrections.py` |
| SL-02 | FR-02–05 journeys, FR-13–18, SC-02–07, SC-11–14, SC-18–19 | SL-01 | `splits.py` compatible inputs, by_coverage, suggest_coverage, optional TaxPlan.lines and independent mappings. `ledger.py` split_inputs, set_tax_coverage, resolver, held state, Undo/history, publication, flags and Paid note. `api.py` PUT coverage and GET suggestion. Add `tests/test_splits_coverage.py` and full coverage and mark journeys including amended SC-13 | `.venv/bin/python -m pytest -q tests/test_splits_coverage.py tests/test_splits_by_code.py tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_spending_splits.py tests/test_traces.py` |
| SL-03 | FR-07–11, FR-16 holds, SC-08–10, SC-20–22 | SL-02 | `ledger.py` correct_tax_line, read-field replay before coverage, held reasons, history, Undo and restore. `api.py` PATCH tax-lines. Full journeys plus amount then rate on S0-15, reread S0-15 and assert both apply, then S0 and assert only amount fits. Test independent duplicate-label hold release and Undo, relabel with coverage and punctuation in keys | `.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_receipt_tax_codes.py tests/test_receipt_corrections.py tests/test_receipt_engine_record.py` |
| SL-04 | FR-12, FR-21, FR-22, SC-17 (API), SC-23 | SL-03 | `ledger.py` `add_tax_line`, `remove_tax_line`, `apply_tax_evidence` step 1, chain history/undo, soft removal, source and coverage transitions, filter removed rows in `family_routing.py`; `api.py` POST/DELETE tax-lines; SC-17, SC-23 tests | `.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_splits_coverage.py tests/test_receipt_tax_codes.py tests/test_add_missed_line.py tests/test_family_routing.py` |
| SL-05 | FR-01, FR-06 (page), FR-07 (Find/Correct), FR-10, page parts of SC-01, SC-02–04, SC-08, SC-09 held Undo, SC-17, SC-23 | SL-04 | `receipt.js`, `document_v2.js`, CSS in the existing stylesheet; `tests/test_receipt_tax_evidence_browser.py`; before/after shots with `.claude/skills/ui-redesign/scripts/ui_shots.py` | `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py tests/test_item_paid_browser.py tests/test_add_missed_line_browser.py` |
| SL-06 | FR-18–20, SC-15 and combined SC-14/15 | SL-04 | `family_routing.py` `record_payload`, `ledger.py` publication of coverage, legend and typed Paid via `_replace_items`; `docs/money.md` "Tax codes and tax lines", "Corrections", "Reading a statement or receipt again" (holds and release); `docs/open-work.md`; `docs/ui.md` "The document page"; SC-15 and combined delivery tests in `tests/test_receipt_tax_evidence.py` | `.venv/bin/python -m pytest -q tests/test_receipt_tax_evidence.py tests/test_family_routing.py tests/test_family_ledger.py tests/test_item_paid.py` |

## Final verification
After SL-06, once:
- `.venv/bin/python -m pytest -q`, compare against existing baseline evidence where available.
- `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_receipt_tax_evidence_browser.py tests/test_receipt_items_browser.py tests/test_document_v2_browser.py tests/test_item_paid_browser.py tests/test_add_missed_line_browser.py`.
- `.venv/bin/ruff check src tests`.

## Requirements & scenarios coverage matrix
| FR | Slice | Scenarios / tests |
|---|---|---|
| FR-01 | SL-01 (data), SL-05 (column) | SC-01 |
| FR-02 | SL-01, SL-02 | SC-05, SC-06, SC-07 |
| FR-03 | SL-01, SL-02 | SC-13 |
| FR-04 | SL-01 | `test_removing_an_item_removes_its_tax_code_correction` |
| FR-05 | SL-01 (substring, legend), SL-02 (coverage) | SC-02, SC-05; unit legend/printed |
| FR-06 | SL-01 (API), SL-05 (page) | SC-01, SC-08 |
| FR-07 | SL-03, SL-05 | SC-01, SC-08 |
| FR-08 | SL-03, SL-04 | SC-10, SC-23 step 7 |
| FR-09 | SL-03 | SC-06, SC-09, SC-20, SC-22 including duplicate holds |
| FR-10 | SL-03 (API), SL-05 (page) | SC-09 |
| FR-11 | SL-03 | SC-08, SC-21 |
| FR-12 | SL-04, SL-05 | SC-17 |
| FR-13 | SL-02 | SC-02 |
| FR-14 | SL-02–03 | SC-02, SC-11, SC-18, SC-22; unit |
| FR-15 | SL-02 | SC-12; unit |
| FR-16 | SL-02–04 | SC-06, SC-09, SC-23 step 4 |
| FR-17 | SL-02 | SC-03, SC-04, SC-19; unit |
| FR-18 | SL-02, SL-06 | SC-14, combined SC-14/15 |
| FR-19 | SL-06 | SC-15, combined SC-14/15 |
| FR-20 | SL-06 | doc review |
| FR-21 | SL-04 | SC-23 |
| FR-22 | SL-04 | SC-23 |

SC-05–07 and the SC-13 branches run in SL-02 after SC-02. SC-09 runs intact in SL-03 with both holds.
SL-01 uses R0 to clear and restore a mark and verify membership, stored flags and restoration of SC-16 cents.
For G2 use SC-14 of receipt-tax-codes, change BREAD N to T, check both flags true, Undo and check
flags 1/0 and shares 862/300. Test a reread with the correction active.

For amended SC-13 use a valid 32-digit hex form key for symbolic k1. Add E and retry, checking one
chain version. Verify TAX1 membership and positive contribution from the TAX1 part (weight 400 of 1900
at 116 cents). The saved subtotal stays 2082 across 2482 cents of items. E receives
400 × 2082/2482 + 116 × 400/1900 ≈ 359.957 cents. Assert Paid **360** and C-sum **2212** by SQL
after retry and after rereading S0 with E still marked X. Branch here for Undo. While the add is latest,
Undo it and check E is gone and SC-02 restored. Separately edit E to R, verify one new chain version
and TAX2 membership, refuse stale Undo of the add without mutation, then remove and put back E
and verify its edited mark.

## Test environments, data, stubs for nondeterministic components, final-state oracle
- As the contract's "Conventions": `tmp_path` libraries; `local_model` stub by schema for readings (fixtures S0 and
  variants in `tests/receipt_tax_evidence_fixtures.py`, synthetic lines citing themselves); `TestClient` for the API;
  `document_server` for browser tests (opt-in).
- Journeys are single tests with ordered checkpoints; unit tests in `tests/test_splits_coverage.py` are independent.
- Oracle: SQL read independently of the code under test on `receipt_items`, `receipt_tax_lines`, `record_corrections`,
  `receipts.validation_json`/`review_status`/`details_json`, `category_splits`; plus `conftest.assert_ledger_healthy`.
- Use the contract's hand-worked cents and the independent combined delivery calculation in SL-06.

## Risks, unresolved decisions, alternatives
- **R-a Ordering in `publish_receipt`.** Tax lines are inserted after `apply_corrections`; `apply_tax_evidence` must run
  after them and before `refresh_splits`, or splits use uncorrected lines. SC-06/SC-09 catch it.
- **R-b** Keep tuple inputs, string codes and source gating covered by unchanged split and trace tests.
- **R-c** The migration and Python writer must agree on ordinal and UTF-8 encoding. Exercise both on the same fixture.
- **Legacy legend risk** is bounded by P6. Suggest can have many distinct reachable sums on unusually large receipts.
- **R-d Concurrency.** Writes take the store's write lock first (`store.transaction()`), as item corrections do.
- **Alternative rejected:** storing coverage only as a correction and reading it at split time — rejected because family
  copies have no corrections and `split_inputs` would need held-state logic; `covers_json` keeps the split pure.
