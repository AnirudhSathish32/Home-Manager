# Plan reviews: pdf-table-engine-receipts
Spec bundle: 2d34e34c39cee8b7b39274d34865d482c83f0b3df66abf44533cd39c63936eed (re-approved after R-B1; pass 1 ran on
f8c7c11d…). HEAD 273005f.

## Pass 1
Reviewer: provider claudeAgent, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`,
max_subs 0). Verdict: REVISE.

The reviewer confirmed that the hash matches, that every FR-151 – FR-177 and SC-146 – SC-169 maps to a slice, that slice
checks are targeted, that Final verification is present, and that the plan's citations are accurate.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MAJOR | Five run-time tests pin `EXTRACTION_VERSION == "typed-extraction-v58-tenders-every-receipt"`: `test_bill_engine_record.py:249`, `test_bill_printed_total.py:367`, `test_bill_account_holder.py:311`, `test_vision_indent.py:444` and `test_dining_receipts.py:758`. A sixth pin, `test_dining_baseline_capture.py:237`, is capture-only. FR-172 forces the bump, but SC-163 says that editing any test not on its list is a defect. | **Verified** by the planner (grep). This is a contradiction between FR-172 and the contract's SC-163 list, so the plan cannot settle it. **Route-back R-B1:** the test contract's "Tests this change edits" list must name the five pins under FR-172. The plan now lists them ("Version pins" row; SL-03), and they are edited only once the contract lists them. The capture-only test is skipped by default and is not edited. |
| 2 | MAJOR | Summary charges skew the category shares. `splits.allocate` spreads `subtotal − Σ items`, so a charge printed outside the subtotal comes off every item: on RC-ONLINE, Shipping gets 541 instead of 599. `discount_off` and `discount_parts` also ignore charges. | **Verified** by the planner (`splits.py` `allocate` and `discount_off`; `ledger.py` `net_subtotal`, `split_inputs`). **Fixed.** P7.8 and D-P6 add `charges` to `discount_off`, `discount_parts` and `net_subtotal` (through `split_inputs` details), so the charge stays in the item base and `allocate` is unchanged. The P4 target uses charges. Hand-worked share assertions were added (`-k shares_charge`), and SL-04 now covers the files and regression suites. No spec change: FR-162 says shares follow today's rules for an item like any other. |
| 3 | MINOR | Slice dependencies are incomplete for SL-09, SL-10 and SL-11. | Fixed: SL-09 now depends on SL-06 and SL-08, SL-10 on SL-05, SL-07 and SL-08, and SL-11 on SL-07 and SL-10. |
| 4 | MINOR | Import cycle: `item_tables` would import `extraction.COUNT_LINE` and `NOT_CODES`. | Fixed: both constants move to `item_tables` and `extraction` imports them back (P1, P3). |
| 5 | MINOR | G6 storage would add notes to photographed receipts and show them on the page, against FR-171. | Fixed: notes and guesses are stored only for receipts with a text page this feature read (P6.5, D-P7). |
| 6 | MINOR | The SC-164 (4) seed (INV-MULTI as one invoice) can't be built with the engine fault alone. | Fixed: the seed also uses the split-rule fault double, and the test asserts the seed's shape first (Test environments). |
| 7 | MINOR | Invoice keys and item anchors could change the split of a non-invoice bill (FR-171). | Fixed: item anchors feed `has_due` only when `invoice=True`. D-P9 falls back to today's split when no part reads as an invoice, and SL-07 adds a `not_invoice` regression. R5 is updated. |
| 8 | MINOR | SC-168 can fail at random when the printed random temp path contains forbidden digits. | Fixed: the test sets `TMPDIR` and strips the printed path before scanning (P11). |
| 9 | INFO | Reset `bill_part`/`from_columns` on the `on_invoice` path. Fuel volume handling was unspecified. | Fixed: P7.1 now does the reset. D-P8 makes the fuel volume line a joined line, and fuel fields keep today's rule (P3). |

**After pass 1:** MAJOR 2 and every MINOR and INFO item are fixed in the plan. MAJOR 1 needs the test contract amended, so the
loop stops here per plan-feature ("contradictory or missing requirement → route back"). After the contract is amended and
re-approved, the next planner run records the new spec hash and runs pass 2 on the corrections and changed sections
(P1, P3, P4, P6.5, P7.1, P7.8, P8.2, P8.3, P11, the slice table, Test environments, Risks).

Plan status after pass 1: NOT READY (route-back R-B1 pending).

**R-B1 resolved.** The test contract's SC-163 "Tests this change edits" list now names the five version pins under FR-172
(`test_bill_engine_record.py:249`, `test_bill_printed_total.py:367`, `test_bill_account_holder.py:311`,
`test_vision_indent.py:444`, `test_dining_receipts.py:758`; version string only; `test_dining_baseline_capture.py` not
edited), and the spec bundle was re-approved (hash `2d34e34c…`). The plan records the new hash; SL-03 edits the five pins and
runs their files in its regression command; the coverage matrix's FR-172 row and the Risks entry say so.

## Pass 2
Reviewer: provider claudeAgent, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`,
max_subs 0; recorded `subagent-review-plan-2`). Verdict: REVISE. Scope: pass 1 dispositions, the sections changed since
pass 1 (P1, P3, P4, P6.5, P7.1, P7.8, P8.2, P8.3, P11, slice table, Test environments, Risks, hash).

The reviewer confirmed the gate is APPROVED at `2d34e34c…` and matches plan.md:3, that the contract lists the five pins, and
that pass 1 dispositions 1 and 3–9 hold. Disposition 2 (charges in shares) held for the share math but was incomplete.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MAJOR | P7.8 claimed `totals_mismatch` (`ledger.py:2338–2339`) gains charges with no edit. It calls `net_subtotal(row)` on a `receipts` row, not `split_inputs`' dict, so charges read as 0 and RC-ONLINE (and any receipt with a summary charge) shows "Doesn't add up" while its checks hold. | **Verified** (`ledger.py:1392–1400`, `:2292`, `:2338–2339`). **Fixed:** `net_subtotal(receipt, charges=0)` takes charges as an explicit argument; the split path passes `split_inputs`' charges, and `totals_mismatch` passes `found[0]["charges"]` (0 for bills). `shares_charge` tests and RC-ONLINE now assert `totals_mismatch is False`; `tests/test_planned_bugfixes.py` joins SL-04's regression command. D-P6 and SL-04's file list are updated. |
| 2 | MINOR | The plan didn't say which amounts dicts carry `charges`: `normalize`'s `discount_parts(record)` (`extraction.py:2974`), `receipt_checks` (`:2589`, whose total check has no charges term), and `refresh_item_sum`'s amounts (`ledger.py:1337`). | **Verified. Fixed** in P7.8 and P7.4: `normalize` passes `{**record, "charges": charges}` (never stored), `receipt_checks` adds charges from its items' details to its total check, and `refresh_item_sum` selects `details_json` and passes `charges`. The `shares_charge` cases also assert no review reason and no item-sum warning, including after a `refresh_item_sum` edit. |
| 3 | MINOR | P11 said the diagnose script prints its temp path (it doesn't, `statement_diagnose.py:262–268`); P8.2 tied INV-JOIN's outcome to the `invoice=False` branch. | **Verified. Fixed:** P11 now says the `receipt` mode adds the printed path line. P8.2 now gives the `invoice=True` consequence (INV-JOIN) and the `invoice=False` invariant separately. |
| 4 | INFO | On the `on_invoice` path, `layout_notes` keep the bill engine's waiver; today's `InvoiceBill` branch re-adds `pdf_layout_review` messages (`:5053`). | **Verified** (`extraction.py:5036–5038`, `:5053`). **Fixed:** P7.1 recomputes the layout notes for the item engine's part as P6.2 does. |

**After pass 2:** the single MAJOR is fixed with repository evidence and no BLOCKER or MAJOR remains open, so the loop exits
early (plan-feature loop rule 4; the orchestrator's instruction "run pass 3 only if any remain"). Pass 3 was not run. The
pass 2 fixes were not independently re-reviewed; they are confined to P7.1, P7.4, P7.8, P8.2, P11, D-P6 and SL-04.

Plan status: **READY** for the orchestrator's approval decision (not approved here). Review-Risk: HIGH. Slices: 11.
