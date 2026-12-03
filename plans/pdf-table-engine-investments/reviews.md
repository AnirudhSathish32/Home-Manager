# Plan reviews: pdf-table-engine-investments
Spec bundle: 8f115edcdc5292f1b2b105d9c57cff2d93f0543a9493eab8c29ce2d04e57b839 (APPROVED). HEAD 1f72532.

## Pass 1
Reviewer: provider claudeAgent, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`,
max_subs 0; recorded `subagent-review-plan-1`). Verdict: REVISE.

The reviewer confirmed the gate is APPROVED and the hash matches plan line 3, every FR-178 – FR-201 and SC-170 – SC-189 maps to a
slice, slice checks are targeted with one Final verification, the plan's line citations hold at HEAD, and R-B1 is real
(`tests/test_receipt_engine_record.py:736`, `tests/test_bill_engine_record.py:873–875`).

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MAJOR | Eval answer names don't match the normalized record: `ending_value` / `value` are text to `kind_of` (`core/answers.py:61–69`); the record holds `ending_value_minor`, holdings `name` / `value_minor`; `consistent` needs `description` (`:147`). | **Verified. Fixed** (P12): `CRITICAL` uses `ending_value_minor`, `ROWS` `("description", "quantity", "value_minor")`; `grade` reads `description` through a `ROW_ALIASES` map to the holding's `name`. |
| 2 | MAJOR | SC-186 needs identical `investment_valuations` ids; `write_holdings` deletes and reinserts (`investments.py:1152`, `:1167–1171`). | **Verified. Fixed** (P7.4 step 3, D-P7): value rows are updated in place by `(account_id, holding_id, as_of)`; only unlisted holdings' rows are deleted; SL-03 unit test asserts ids and `created_at` survive. |
| 3 | MAJOR | Migration must set `PRAGMA user_version=85` (`library/storage.py:149–152`). | **Verified. Fixed** (P7.3, Privacy/migration); the SC-185 step 3 test allows the PRAGMA line. |
| 4 | MAJOR | Key moves could take over hand-entered (`manual:` keys, `investments.py:1305`) or identified manual holdings. | **Verified. Fixed** (P7.4 step 2, D-P4): candidates are only non-archived `source='statement'` holdings with `id:` / `name:` keys; manual and confirmation holdings never move; SL-03 unit test added. |
| 5 | MAJOR | The generic branch is turned off for scans too, losing vision-table anchoring (`layout_context.py:54`), against FR-195's "scanned … as before". | **Verified, kept with evidence:** FR-190 ("on any page"), OD-1 ("never decide for this kind") and the contract's C-no-anchor-rows on SCAN-BROK (SC-176 step 2) require it. Recorded as D-P6 / R7 for the human to confirm (or amend FR-190 and SC-176 step 2). |
| 6 | MAJOR | R-B1 amends the contract, which changes the bundle hash; it must be settled before plan approval. | **Accepted. Fixed** ("Base", progress.yaml): the amendment and re-approval come before plan approval; the plan then records the new hash. |
| 7 | MINOR | Split-file provenance and notes would follow part 0. | Fixed (P8): the result part is chosen by the publication segment holding this value's id. |
| 8 | MINOR | SC-175 (d) "no unplaced note for y 456" not covered. | Fixed (P5): the cited line's unplaced note is dropped when a model holding keeps its printed value. |
| 9 | MINOR | P3 contradicted itself on titled runs. | Fixed (P3): titled runs compete; the title only names a loser's kind. |
| 10 | MINOR | D-P2 silent on a part printing two keys. | Fixed (P9): the part's first key line. |
| 11 | MINOR | D-P4 (re-key only on the newest date) narrowed FR-194 (a); P8 matched by key. | Fixed: D-P4 dropped (the key follows every reading, as FR-194 a says; R4); P8 matches by the `holding_id` written into the result (P7.4 step 5, D-P5). |
| 12 | MINOR | FR-187 "first on the part's first page" undefined for a preamble page. | Fixed (P4): falls back to the first in reading order. |
| 13 | MINOR | `holdings()` must select `v.price_text`. | Fixed (P7.3). |
| 14 | INFO | `holding_flags` default; `split()` kind lookup; P11 percent format; P1 imports. | Fixed (P7.3, P9, P11, P1). D-P3 noted as the plan's reading of FR-193. |

Plan status after pass 1: revised; pass 2 checks the corrections and changed sections (Base, P1, P3, P4, P5, P6.2, P7.3, P7.4, P8,
P9, P11, P12, decisions, SL-03, Risks).

## Pass 2
Reviewer: provider claudeAgent, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`,
max_subs 0; recorded `subagent-review-plan-2`). Verdict: HUMAN DECISION (R-B1 only). Scope: pass-1 dispositions and the changed
sections.

Pass-1 findings 1 – 4 and 6 – 14: resolved (finding 6 resolved in the plan, the route-back itself still open). Finding 5: the
reviewer brought new evidence that closes it: `anchor_summary` / `anchor_rows` index only `pdf_text` tables
(`native_values.py:34`, `:86`) and `VisionTable` has no `source` (`receipt_schema.py:54–57`), so the generic branch is a no-op on
scans today; skipping it keeps scans as before. SCAN-BROK has no vision tables, so SC-176 step 2 doesn't decide it either way.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MINOR | After `HOLDINGS_FAILED` the reader's tables would stay and reach the "native table row(s)…" check (`extraction.py:5474–5479`, `:5603–5607`). | **Verified. Fixed** (P6.3): `suppressed = True`, `without_printed_tables` on failure and on text parts with no table. |
| 2 | MINOR | `Answers.document_type` is a hard-coded `Literal` (`answers.py:119`); labels missing. | **Verified. Fixed** (P12). |
| 3 | MINOR | A holding listed without a value would keep a stale value row (today deletes it). | **Fixed** (P7.4 step 3): rows of holdings not written with a value are deleted, as today. |
| 4 | MINOR | P8 picks no part for a holding value row of a split file. | **Fixed** (P8): the segment whose publication `account_id` equals the row's. |
| 5 | MINOR | SL-03's `sc176_c` would select a test needing SL-04's C1. | **Fixed:** SL-03 selects `sc176_c_unit`; the Record half stays in SL-04. |
| 6 | INFO | `:5657` wording; `allowed_keys` needs the investment guess kinds; `bill_split` loads `charge_tables`. | Fixed (P9, P12); the import note is harmless. R7 / D-P6 rewritten with the new evidence and no longer asks the human. Typo fixed. |

**After pass 2:** no BLOCKER or MAJOR remains in the plan, so the loop exits early (loop rule 4); pass 3 was not run, and the
pass-2 fixes (P6.3, P7.4 step 3, P8, P9, P12, SL-03's filter, D-P6 / R7) were not re-reviewed independently. The plan still cannot be
approved: **route-back R-B1** (plan-feature loop rule 5) needs the human to amend the test contract's SC-184 list (or choose OD-4's
no-migration alternative) and re-approve the spec bundle; the plan then records the new hash and is ready for approval.

Plan status: **NOT READY for approval — held for route-back R-B1** (no open BLOCKER/MAJOR). Review-Risk: HIGH. Slices: 9.

## R-B1 closed (human decision, after pass 2)
The human chose to amend the contract. SC-184 now lists `tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature`
and `tests/test_receipt_engine_record.py::test_sc164_step3_no_migration_file_was_added` as edited tests (each keeps asserting
001 – 084 exactly and accepts exactly one later file, `085_investment_printed_price.sql`); SC-185 step 3 names that file. The spec
bundle was re-approved: 62b85580e70e272341bd5890b39ed39a459a0f49f56c989b650bf1df3b064b48 (was 8f115edc…), HEAD 7dab147. The plan
records the new hash and SL-03 edits and runs the two pins. Pass verdicts above are unchanged; slice scope is unchanged, so no new
review pass was run.

Plan status: **READY for human approval** (no open BLOCKER/MAJOR, no open route-back). Review-Risk: HIGH. Slices: 9.

## R-B2 closed (human decision, during implementation after SL-06)
Migration 085 (SL-03) broke 19 tests in `tests/test_document_split.py` and `tests/test_paystub_split.py`: the library rewinds
`merged_library` (to `SPLIT_STEP - 1`) and `library_at_076` re-run later migration steps without dropping 085's `price_text`. The
human chose to amend the contract: SC-184 now lists both helpers as edited tests (each also drops `investment_valuations.price_text`
exactly as it drops 081's and 083's columns; nothing else changes). The spec bundle was re-approved:
9176c18440e70c1a6a806d7bdf1b8a617f2c9b0572e514ce09e2424b21b8d602 (was 62b85580…), HEAD 8523bf5. The plan records the new hash, a
tests-edited row and an R-B2 risk paragraph: a fix worker after SL-06 makes the edit and runs
`.venv/bin/python -m pytest tests/test_document_split.py tests/test_paystub_split.py -q`. No slice row changed and slice scope is
unchanged, so no new review pass was run.
Extended (human decision): SC-184 also lets `tests/test_document_split.py::without_081_columns` strip `CREATE TABLE "investment_valuations"` and, for the upgraded dump only, 085's trailing `NULL` on `INSERT INTO "investment_valuations"` lines, as it treats 081/083; spec hash now d2ea5c6f80f75eb167a20e7a8645e53575afadaa9048a7763c04af0ce93cd07c (was 9176c184…); slice scope unchanged, no new review pass.

Plan status: **READY for human re-approval** (plan hash changed; no open BLOCKER/MAJOR, no open route-back). Review-Risk: HIGH. Slices: 9.

## R-B3 closed (human decision, after the final full suite)
The final full suite's only new failure was `tests/test_statement_accounts.py::test_sc07_the_upgrade_sorts_existing_accounts_and_running_it_again_changes_nothing`:
its rewind `Old.take_back` (to version 72) does not drop 085's `price_text`, so re-running 085 fails with `duplicate column name:
price_text`. The human approved amending the contract: SC-184 qualifies `tests/test_statement_*.py` with "(except below)" and lists
the helper as an edited test (it also drops `investment_valuations.price_text` exactly as it drops 081's and 083's columns; nothing
else changes). Spec hash now 67ead50bd4c3935b32130869f55736f9b7885fec44250262a7efbf23ba80ad10 (was d2ea5c6f…), HEAD 39378c3. The plan
records the new hash, a tests-edited row and an R-B3 risk paragraph: a fix worker makes the edit and runs
`.venv/bin/python -m pytest tests/test_statement_accounts.py -q`. Slice scope unchanged, so no new review pass was run.

Plan status: **READY for human re-approval** (plan hash changed; no open BLOCKER/MAJOR, no open route-back). Review-Risk: HIGH. Slices: 9.
