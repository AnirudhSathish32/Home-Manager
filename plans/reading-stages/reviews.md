# Plan reviews: reading-stages

## Pass 1 — 2026-12-05
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (route `via=subagent`, recorded as
`subagent-review-plan-1`). Verdict: REVISE (0 BLOCKER, 3 MAJOR, 10 MINOR). Required items N8, N9, N10, CH-first slice and the FR-05
version table confirmed present and correct.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M1 | MAJOR | H1/P12 edit list misses `tests/test_table_engine.py:110,112,781` (`view.layout.words`) | Fixed: added to H1 and P12 (`view.page.pieces`), SL-04 re-greps before editing. Verified the three lines |
| M2 | MAJOR | Conversion inside `ReceiptService.get` makes `ExtractionService.enqueue` (`extraction.py:5329`) raise before an extraction run exists (SC-10.1 unreachable) and affects ~30 `get` callers | Fixed: `get` no longer raises (omits `layout_context` on `ConversionError`); new `ReceiptService.view` used only by `GET /api/receipt-runs/{id}`; the extraction run converts right after `read_result` (`:5898`) and fails with the stage-naming message. P4, SL-03 |
| M3 | MAJOR | Cache wording could keep every page alive (entry holding the page defeats `weakref.finalize`) | Fixed: entry never holds the page; unit test with `gc.collect()` |
| m1 | MINOR | `partial` is reachable (`[unreadable]`) | Fixed: R-6 rewritten; SL-06/SL-07 plan-level tests |
| m2 | MINOR | SC-21 (c) call counts with two files; `discard` behaviour on partial failure | Fixed: P9 states try-all, one log line, per-path counts |
| m3 | MINOR | SC-04-V4 timeout needs a real double | Fixed: GR-1 with page 2's `child` raising `TimeoutExpired` |
| m4 | MINOR | Engine gate swap relies on layouts having words | Fixed: P1 allows positions with zero pieces |
| m5 | MINOR | TP-U fixtures not named | Fixed: TP-U-OVL real overlapping draws; TP-U-UNI/-DEG/TP-V via a named issue-injection double after the real child |
| m6 | MINOR | SL-06/SL-07 don't re-run the reading characterization | Fixed: `-k "photo or pdf"` added to both |
| m7 | MINOR | How SL-09 commits `docs/open-work.md` with the user's hunks | Fixed: only its own hunks via `git apply --cached`, else leave uncommitted and tell the human |
| m8 | MINOR | HEAD is `33fdb67`; precondition wording | Fixed: precondition is `git diff --quiet a445ff1 HEAD -- src tests evals scripts` |
| m9 | MINOR | Exemptions list names that a `.layout` attribute scan never hits | Fixed: only attribute expressions listed |
| m10 | MINOR | What the record's `ran` attests; `read_result` for the record; empty reply | Fixed: P8 states what each `ran` attests (parser run on the kept reply, compared with `result.json`), `read_result`, empty reply = empty kept file |
| — | MINOR | "history is squashed" wording | Fixed |

## Pass 2 — 2026-12-05
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as `subagent-review-plan-2`).
Verdict: REVISE (0 BLOCKER, 1 MAJOR, 3 MINOR). All 13 pass-1 findings confirmed fixed against the code.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M1 | MAJOR | Existing guard `tests/test_table_finder_sites.py` (FR-209 of the earlier feature) will fail: new reads in `page_converters.py` unlisted, `(layout_context.py, "native_page")` and `PDFTable`-only entries go stale; not on the edit list, so SL-04 STOPs | Fixed: new H2 (human yes at approval, like H1) — consumers reach `pdf_text` grids only via `shared_page.printed_grids`, `PATTERNS` gains `printed_grids(`, `ALLOWED` gains the two READER files, removals limited to reads moved into READER files or type-name-only hits, each listed in the handoff; each edit in the slice that changes the hit (SL-02 – SL-04 all run the test); P5, P12, SL-02 – SL-04 updated. Verified `tests/test_table_finder_sites.py:24-36,173-201,212,221` |
| m1 | MINOR | SL-01 row said TP-U named by `make_pdf` option, contradicting P11 | Fixed |
| m2 | MINOR | TP-V injection must also set `table_id = None` (`pdf_layout.py:198`) | Fixed |
| m3 | MINOR | SL-03 edits `extraction.py:5898` but doesn't run `tests/test_extraction.py` | Fixed: added (and `test_table_finder_sites.py`) |

## Pass 3 — 2026-12-05
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as `subagent-review-plan-3`).
Verdict: PASS WITH MINORS (0 BLOCKER, 0 MAJOR, 3 MINOR, 1 INFO). Pass-2 M1 confirmed fixed: the reviewer replayed H2's edits against
`tests/test_table_finder_sites.py`'s `scan()` at the end of SL-02, SL-03 and SL-04; all pass.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| m1 | MINOR | `context_tables` filtering grids with `origin != "pdf_text"` in `layout_context.py` would be an unlisted guard hit (likely SL-03 STOP) | Fixed: P5 routes it through `shared_page.model_grids(page)` (READER file) |
| m2 | MINOR | H2(3) said removals are listed in "the SL-04 handoff" though one is SL-03's | Fixed: "the handoff of the slice that makes it" |
| m3 | MINOR | `scripts/statement_diagnose.py:509-515` loops `layout.tables` into the changed `native_spec` | Fixed: P5 names that edit (`printed_grids(shared_of(page))`, `row_count`) |
| i1 | INFO | SL-05 – SL-07 add modules but didn't run the guard test | Fixed: added `tests/test_table_finder_sites.py` to SL-05 and SL-07 regression lists |

Loop exit: no BLOCKER or MAJOR remains after pass 3. Plan READY for human approval, with decisions H1 and H2 to confirm.

## Pass 4 — 2026-12-05 (amendment review, E1)
Scope: the narrow plan amendment for contract "Amendment 2026-12-05 (E1)" (the `chunked_model` double for R-HUGE/R-EDGE, option B);
spec bundle re-approved at `cb98cf3fea19…`. Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose`
(fresh; recorded as `subagent-review-plan-4`). Verdict: PASS WITH MINORS (0 BLOCKER, 0 MAJOR, 2 MINOR, 3 INFO). Every contract change
of the amendment (Doubles, Test files, Cleanup, CH-3 + neutrality premise, PH-1, SC-05, SC-16) confirmed reflected; spec hash matches;
nothing beyond E1 changed; passes 1 – 3 not reopened.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| m1 | MINOR | SL-01 precondition `git diff --quiet a445ff1 HEAD -- src tests evals scripts` fails on resume (rc=1: `a3d5a76` added the two SL-01 test files) | Fixed: the E1 note gives the resume precondition (`-- src evals scripts`, and `tests` lists only the two SL-01 files). Verified rc=0 / the two files |
| m2 | MINOR | SC-14.4's `<SL-01 commit>` ambiguous now that SL-01 has several commits | Fixed: "the SL-01 commit that writes tests/reading_stages_data/" |
| i1 | INFO | Contract's `chunked_model` row says the reuse key equals `local_model`'s; `model_identity` hashes `base_url` (`models/model_client.py:157`), so it differs. Harmless: comparisons strip identity, SC-05.2 – .3 use fresh libraries, no cross-server reuse | Noted; the plan does not repeat the claim. Contract text is not ours to edit (raise if the contract is touched again) |
| i2 | INFO | 6-bytes-per-character escape bound fails for non-BMP characters (12 bytes) | Noted; PH-1 replies are ASCII |
| i3 | INFO | Baseline script runs outside pytest, so it starts/stops `chunked_model` itself; tests import it from the fixtures module | Implementation detail for SL-01's resumed `ch3()` |

Loop exit: no BLOCKER or MAJOR after pass 4. Plan READY for human re-approval of the amended plan.
