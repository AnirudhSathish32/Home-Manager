# Test contract: receipt-tax-evidence
Spec sha256: the bundle hash (spec.md + this file) comes from the user's gate tooling (`gate.py hash --stage spec`). It
isn't copied here, because writing it in would change it.

Every expected value comes from `spec.md` or is worked out by hand below from the synthetic fixtures. None comes from
running the current code. Where the spec leaves an outcome open it is listed under "Gaps", not invented.

## Conventions for every scenario
- **Environment.** A `tmp_path` library and database only. Readings go through the real extraction service with the
  `local_model` stub answering by schema, as `tests/test_receipt_tax_codes.py` does today; a reading that needs no
  model path may publish straight from a dict as `tests/test_add_missed_line.py` `receipt` does. API checks use
  `create_app(…)` with `TestClient` against the real routes (`PATCH /api/receipts/{id}/items/{position}`,
  `POST /api/receipts/{id}/items`, `POST /api/finance/records/receipt/{id}/corrections/undo`,
  `POST /api/receipts/{id}/extractions/{run_id}/restore`, plus whatever routes the plan adds for tax lines and coverage).
  Browser scenarios are opt-in (`RUN_BROWSER_TESTS=1`) through `tests/seed_documents.py` `document_server`. Nothing
  touches `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`.
- **Stub shape.** Stubs give values, not field names; tax lines and marks cite their fixture line as in
  `specs/receipt-tax-codes/test-contract.md`.
- **P-check.** Before a scenario's first checkpoint the test asserts the stored subtotal, tax and total the fixture
  says. A failed P-check is a fixture problem, never a reason to change an expected value.
- **Shares** are `category_splits` rows with `transaction_id IS NULL`, per item in position order, in cents.
- **Oracle.** SQL on `receipt_items`, `receipt_tax_lines`, `record_corrections`, `receipts.validation_json`,
  `receipts.review_status` and `category_splits`, read independently of the code under test, plus the record API's
  `tax_lines`, `tax_lines_used` and `tax_issues`.
- **Shared checks.**
  - **C-sum:** split rows add up exactly to the receipt's counted total; every amount an integer.
  - **C-issue(text) / C-noissue:** the record's `tax_issues` hold one containing text / hold none.
  - **C-held(text):** `review_status='needs_review'` and an issue containing text; the correction row still exists.
  - **C-totals:** subtotal, tax, tip and total equal the P-check's values (FR-11, invariants).
  - **C-healthy:** `conftest.assert_ledger_healthy`.
- **Test files.**
  - `tests/receipt_tax_evidence_fixtures.py` (new): fixtures below.
  - `tests/test_receipt_tax_evidence.py` (new): journeys SC-01 – SC-23 except browser parts.
  - `tests/test_splits_coverage.py` (new): independent unit tests of the coverage rule and Suggest, no database.
  - `tests/test_receipt_tax_evidence_browser.py` (new, opt-in): the page parts of SC-01, SC-02, SC-08, SC-17, SC-23.
  - `tests/test_receipt_tax_codes.py`, `tests/test_item_paid.py`, `tests/test_add_missed_line.py`,
    `tests/test_receipt_corrections.py`, `tests/test_family_routing.py` (existing): must pass unchanged (regression).
- **Cleanup.** pytest removes `tmp_path`; browser tests close through `document_server`.

### Doubles
| Component | Real or double | Specification |
|---|---|---|
| Transcription and reasoning model | `local_model` stub by schema | Answers per fixture; a "reading again" swaps the stub answer. |
| Suggest | Real | Pure arithmetic; exact expected output. |
| Clock, actor | Real | Only presence of `created_at` and `actor` is asserted. |
| Family delivery (SC-15) | Real `family_routing` between two `tmp_path` libraries, as `tests/test_family_routing.py` | — |

### Fixtures
**S: SYNTH SUPER** (Walmart-shaped). Lines: `SYNTH SUPER`, `2026-12-01`, `A ITEM 10.00 X`, `B ITEM 5.00 X`,
`C ITEM 3.82 R`, `D ITEM 2.00 N`, `SUBTOTAL 20.82`, `TAX1 7.750 % 15.00 1.16`, `TAX2 3.750 % 3.82 0.14`, `TOTAL 22.12`.
- **S0** (stub): subtotal 20.82, tax 1.30, total 22.12; items A 10.00 `X`, B 5.00 `X`, C 3.82 `R`, D 2.00 `N`, categories
  groceries; tax lines TAX1 (7.750, 15.00, 1.16), TAX2 (3.750, 3.82, 0.14).
- **S0-15**: as S0 with TAX2's amount read 0.15.
- **S0-noT2**: as S0 with no TAX2 line kept (only TAX1).
- **S0-D250**: as S0 with D printing 2.50 (subtotal 21.32, total 22.62).
- **S-one**: the same items, one printed `TAX 1.30`, no tax lines kept (`tax_source` not `tax_lines`).
- **S-120**: as S0 with TAX1 printing 1.20; tax 1.34, total 22.16.
- **S-dup**: as S0 with both lines labelled `TAX` (first 7.750/15.00/1.16, second 3.750/3.82/0.14).
- **S-ret**: S0 recorded as a return (Sale or return correction).

**K: state and county.** Items P 10.00 `X`, Q 5.00 `X`, S 3.00 `N`; subtotal 18.00; lines STATE (4.000, 15.00, 0.60),
COUNTY (1.000, 15.00, 0.15); tax 0.75; total 18.75.

**M: many fits.** Items A 10.00 `X`, B 10.00 `Y`; subtotal 20.00; lines L1 (5.000, no taxable, 0.50), L2 (5.000, no
taxable, 0.50); tax 1.00; total 21.00.

**R: SYNTH MART** — `specs/receipt-tax-codes/test-contract.md` fixture R0, unchanged.

**Hand-worked shares** (exact fractions, rounded down, leftover cents to the largest remainders):
- **SC-02 (coverage X→TAX1, R→TAX2):** TAX1 116 over A 1000, B 500 → 77.333, 38.667; TAX2 14 → C.
  Exact A 1077.333, B 538.667, C 396, D 200; floors 2211, one cent to B. **A 1077, B 539, C 396, D 200 (2212).**
- **SC-05 (D also X):** TAX1 116 over 1000/500/200 → 68.235, 34.118, 13.647. Floors 1068+534+396+213 = 2211, one cent to D.
  **A 1068, B 534, C 396, D 214.**
- **SC-08 before (S0-15, fallback):** lines 1.31 ≠ tax 1.30. Taxed = belongs to some covered line: A, B, C. 130 over
  1000/500/382 (1882) → 69.075, 34.538, 26.387. Floors 1069+534+408+200 = 2211, one cent to B. **A 1069, B 535, C 408, D 200.**
- **SC-11 (K, both lines cover X):** P 40+10, Q 20+5. **P 1050, Q 525, S 300 (1875).**
- **SC-12 (B → Z):** TAX1 all on A. **A 1116, B 500, C 396, D 200.**
- **SC-19 (S-120, SC-02 coverage):** TAX1 120 over 1000/500 → 80, 40. **A 1080, B 540, C 396, D 200 (2216).**
- **SC-21:** exact cents depend on how a corrected Tax meets the unchanged total; see Gap G1.

**Suggest worked by hand.** S: TAX1's printed taxable 15.00 equals only the X sum; TAX2's 3.82 only the R sum; 3.82 ×
3.75% = 0.14325 → 0.14 under both rounding modes. Unique: TAX1⟵{X}, TAX2⟵{R}, N in none. M: at least L1⟵{X}, L2⟵{Y};
L1⟵{Y}, L2⟵{X}; and both⟵{X} fit → several.

## SC-01 — The page shows marks and every tax line, also under the fallback
Requirement IDs: FR-01, FR-06, FR-07 (Find). Initial state: S read with S0; no corrections.
1. GET the record → items' `tax_code` X, X, R, N; `tax_lines` TAX1 and TAX2 with rate, taxable, amount; `tax_lines_used`
   false; C-issue("TAX1 tax line has no items").
2. Browser: open the document page → Tax code column shows X, X, R, N; under Tax both lines are listed
   ("TAX1 · 7.75% on $15.00", amount $1.16; TAX2 likewise) beside the fallback reason; each has Find and Correct.
3. Find on TAX2 → its fixture line is highlighted.
Expected final state: DB unchanged by viewing (no `record_corrections` rows). Failure variants: a receipt with no marks
and no lines (R with codes removed, no lines) → no Tax code column.

## SC-02 — Coverage replaces the substring rule
Requirement IDs: FR-13, FR-14, FR-05. Initial state: SC-01.
1. Save coverage TAX1⟵{X}, TAX2⟵{R}, N in none → 200; exactly one new receipt-level `record_corrections` row; history
   lists "Which marks each tax line covers" once.
2. GET → `tax_lines_used` true; C-noissue; shares **A 1077, B 539, C 396, D 200**; C-sum; C-totals.
3. Undo that correction → shares back to SC-01's fallback; `tax_lines_used` false.
4. Save it again → step 2's state.
Expected final: one live coverage correction (plus the undone one). Browser: each item's Paid shows its share with no
Paid typed. Variants: double submit of step 1 → shares identical, at most two identical rows, no error.

## SC-03 — Suggest fills the form and stores nothing
FR-17. Initial: SC-01. 1. Suggest → TAX1⟵{X}, TAX2⟵{R}, N in none. 2. Count `record_corrections` → unchanged.
3. Save → SC-02 step 2. Unit test (`test_splits_coverage.py`): same input → same answer; half-up and half-even both
accepted.

## SC-04 — Suggest with several fits
FR-17. Initial: M read. Suggest → "More than one assignment fits; choose by hand."; no corrections; form unchanged.
Variant (unit): a line with no rate or no amount → no suggestion, message says why.

## SC-05 — Correcting a mark moves the share
FR-02, FR-05. Initial: SC-02. 1. PATCH item 4 with Tax code " x " → stored `X`; correction field `tax_code:4`;
history "Tax code of D ITEM". 2. Shares **A 1068, B 534, C 396, D 214**; C-sum.
3. Undo → SC-02's shares, D's mark `N`. 4. Redo step 1.
Variants: 11-character mark → 400, nothing saved; blank → mark cleared, D untaxed and not named (no mark is not an
unmentioned mark).

## SC-06 — A mark correction survives an identical reading
FR-02, FR-09, FR-16. Initial: SC-05 end. Extract again with S0 → D's mark `X`, coverage applied, shares as SC-05, no held
reason, review status as before the reading.

## SC-07 — A mark correction is held when its line prints another amount
FR-02. Initial: SC-05 end. 1. Extract again with S0-D250 → D's mark is `N` (as read); C-held naming D; `tax_code:4` row
remains. 2. Extract again with S0 → mark `X` applied; held reason gone.

## SC-08 — Correcting a tax line's amount clears the fallback
FR-07, FR-11. Initial: S read with S0-15; coverage as SC-02.
1. GET → fallback; C-issue("don't add up"); shares **A 1069, B 535, C 408, D 200**.
2. Correct TAX2 amount 0.15 → 0.14 → history "Tax line TAX2 amount"; shares **A 1077, B 539, C 396, D 200**; C-noissue;
   C-totals; `receipt_tax_lines.locator_json` for TAX2 unchanged.
3. Undo → step 1's state. 4. Redo step 2.
Browser: TAX2 Correct form shows four fields; after save the row reads $0.14.

## SC-09 — Held tax-line correction and held coverage across readings
FR-09, FR-10, FR-16. Initial: SC-08 end.
1. Extract again with S0-noT2 (prints TAX2 nowhere) → TAX2 correction held, coverage held; substring rule used
   (fallback); C-held naming TAX2; the held correction listed with Undo.
2. Extract again with S0-15 → TAX2 shows 0.14 (correction fits: printed the 0.15 it was made on), coverage applied, held
   reasons gone; shares as SC-08 step 2.
3. Variant: from step 1, Undo the held correction, then Extract again with S0-15 → TAX2 stays 0.15 (undone while held
   stays off), fallback.
4. Variant: reading prints TAX2 as 0.20 → held ("prints 0.20 now"); reading prints 0.14 → applied (exactly the set value).

## SC-10 — Validation
FR-08. Each → 400, `record_corrections` count and `receipt_tax_lines` unchanged: rate `abc`; rate `120`; amount `-1`;
taxable `1.2.3`; label empty; label of 21 characters; relabel TAX2 to `TAX1`. Accepted: label `tax 2` → `TAX2`; rate
`3.75%`; blank taxable.

## SC-11 — One mark feeding two lines
FR-14. Initial: K read. Coverage STATE⟵{X}, COUNTY⟵{X}, N in none → **P 1050, Q 525, S 300**; C-sum; no item named.

## SC-12 — A mark the coverage doesn't mention
FR-15. Initial: SC-02. Correct B's mark to `Z` → C-issue("B ITEM's tax code Z isn't in the tax lines' coverage");
shares **A 1116, B 500, C 396, D 200**; coverage row unchanged.

## SC-13 — A line you add carries a mark
FR-03. Initial: SC-02. 1. Add a line E ITEM 4.00, mark `X` (form key k1) → chain row `added_line:k1` holds `X`.
2. Retry with k1 → no new rows. 3. E participates in TAX1 with a positive tax contribution. The unchanged subtotal
spreads 2082 across 2482 cents of items. E gets 400 × 2082/2482 + 116 × 400/1900 ≈ 359.957 cents,
so E's Paid is **360 cents** after largest-remainder rounding. C-sum is 2212. 4. Extract again with S0 → E kept
with `X`. 5. Correct E's mark to `R` → one new chain version; E now in TAX2. 6. Undo the add → E gone.

## SC-14 — A typed Paid still wins
FR-18. Initial: SC-02, C's Paid typed 4.00. Re-save coverage → C 400; C-sum; others shared by `splits.pin` rules
(`tests/test_item_paid.py`).

## SC-15 — A family copy carries the corrected evidence
FR-19. Initial: SC-08 end plus SC-05's mark. Send to a member → member's copy: D `X`, TAX2 0.14, same coverage; member's
shares equal the sender's **A 1068, B 534, C 396, D 214**.

## SC-16 — Regression: SYNTH MART unchanged
Initial: R read with R0, no corrections. Shares **Ruffles 445, Little Veg 4347, Water filter 1400** (as in the earlier
contract); the existing `tests/test_receipt_tax_codes.py` passes unchanged.

## SC-17 — No stored tax lines
FR-12. Initial: S-one. GET → `tax_lines` empty. Browser: no tax-line rows, no coverage control, Add a tax line shown.

## SC-18 — A return
R1. Initial: S-ret with SC-02's coverage → shares **−1077, −539, −396, −200**; tax lines stored as magnitudes; C-sum.

## SC-19 — Printed amount that doesn't fit
R2, FR-17. Initial: S-120. Suggest → no fit, message. Save SC-02's coverage by hand → **A 1080, B 540, C 396, D 200**.

## SC-20 — Restoring an earlier extraction
R3. Initial: SC-09 step 1 (held). Restore the S0-15 run → TAX2 correction and coverage applied as SC-09 step 2.

## SC-21 — Tax and tax-line corrections together
R4, FR-11. Initial: SC-02. 1. Correct Tax to 1.40 → fallback, C-issue("don't add up"), total 22.12 unchanged (C-sum against
it; exact shares: Gap G1). 2. Correct TAX1 to 1.26 → lines 1.40 = tax: trusted; TAX1 126 over 1000/500 → 84, 42;
TAX1 to A and B only, TAX2 to C only; C-sum against the unchanged 2212 (exact cents: Gap G1). 3. Undo both in reverse → SC-02.

## SC-22 — Two lines with one label
R5. Initial: S-dup. 1. Correct the second `TAX` line's rate to 3.5 → correction keyed (`TAX`, 2); the first line is
unchanged. 2. Extract again with S-dup → lands on the second again. 3. Coverage first `TAX`⟵{X}, second `TAX`⟵{R}
→ shares as SC-02.

## SC-23 — Adding and removing tax lines
FR-21, FR-22. Initial: S-one.
1. Add TAX1 (7.750, 15.00, 1.16) and TAX2 (3.750, 3.82, 0.14) → two chains; history lists both; Add retried with the same
   key → nothing new. 2. Set coverage as SC-02 → SC-02's shares; taxed flags from coverage, not the model.
3. Extract again with S-one → both added lines and coverage kept; shares unchanged.
4. Remove TAX2 → lines 1.16 ≠ 1.30: fallback with reason; coverage held (names a removed line).
5. Undo the removal → step 2's state.
6. Variant on S (read lines): remove read TAX2, Extract again with S0 → still removed; with S0-15 → removal held (prints
   another amount), C-held.
7. Validation as SC-10 on the add form.

## Unit tests (`tests/test_splits_coverage.py`, independent)
- Coverage membership: item in two lines takes both; mark in none untaxed and unnamed; unmentioned mark named (FR-15).
- With coverage, two lines of one label are separate parts (FR-14); without coverage, summed (unchanged).
- Trust conditions unchanged with coverage: a line with no covered items → fallback; lines ≠ tax → fallback.
- Suggest: S → unique; M → several; line without rate → none; taxable printed but no subset sums to it → none;
  half-up vs half-even boundary case (covered 1.00 at 2.5% → 0.025 → 0.03 or 0.02; either printed amount fits).

## Traceability
| FR / SC | Test |
|---|---|
| FR-01 | SC-01 (API + browser) |
| FR-02 | SC-05, SC-06, SC-07 |
| FR-03 | SC-13 |
| FR-04 | `test_receipt_tax_evidence.py::test_removing_an_item_removes_its_tax_code_correction` |
| FR-05 | SC-02, SC-05; unit for `legend` and `printed` sources (OD-4) |
| FR-06 | SC-01, SC-08 |
| FR-07 | SC-01, SC-08 |
| FR-08 | SC-10, SC-23 step 7 |
| FR-09 | SC-06, SC-09, SC-20, SC-22 |
| FR-10 | SC-09 |
| FR-11 | SC-08, SC-21 |
| FR-12 | SC-17 |
| FR-13 | SC-02 |
| FR-14 | SC-02, SC-11, SC-18, SC-22; unit |
| FR-15 | SC-12; unit |
| FR-16 | SC-06, SC-09, SC-23 step 4 |
| FR-17 | SC-03, SC-04, SC-19; unit |
| FR-18 | SC-14 |
| FR-19 | SC-15 |
| FR-20 | Review of `docs/money.md`, `docs/open-work.md` (not automated) |
| FR-21 | SC-23 |
| FR-22 | SC-23 |
| Invariants | C-totals, C-sum, C-healthy in every journey; SC-16 and the existing suites listed above |

Commands: `pytest tests/test_receipt_tax_evidence.py tests/test_splits_coverage.py`; browser
`RUN_BROWSER_TESTS=1 pytest tests/test_receipt_tax_evidence_browser.py`; regression
`pytest tests/test_receipt_tax_codes.py tests/test_item_paid.py tests/test_add_missed_line.py tests/test_receipt_corrections.py tests/test_family_routing.py`.

## Gaps
- **G1 Correcting Tax away from total − subtotal.** `specs/receipt-tax-codes` FR-28 keeps the saved total when Tax is
  corrected, and splits are rebuilt against the unchanged total, so the difference becomes a charge difference shared by
  the existing rules. SC-21's exact cents depend on that rule, which this spec doesn't restate. Recommended: the test
  asserts C-sum against 2212, the fallback/trusted state and which items carry tax, not exact cents.
- **G2 FR-05 on `legend` receipts** needs a legend fixture; reuse `specs/receipt-tax-codes` SC-14's fixture.
