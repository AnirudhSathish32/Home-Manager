# Plan reviews: pdf-table-engine-table-finder
Spec bundle: 0f3c0212c2f0e6f8dcb41dd1534f89385e2308d63a87c76f23d23d5b9c3a7f3a (APPROVED). Planned at HEAD 141bbbe.

## Pass 1
Reviewer: provider claude, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`, max_subs 0).
Plan reviewed at 09a4e3d. Verdict: REVISE.

The reviewer confirmed the gate is APPROVED and the hash matches plan line 3, `src/tests/evals/scripts` are unchanged since 377e6a8, every
FR-202 – FR-214 and SC-190 – SC-199 maps to a slice, slice checks are targeted with one Final verification, R-B1's seven pins exist as
cited, P7's allowlist matches a grep with its patterns, and the shims (G9 and `anchor_*`) are justified by unlisted tests.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MAJOR | Statement viewer tables wired into `record`, but `rebuild` is a local of `publish` (`extraction.py:5687`, `:5706–5727`), which returns only (normalized, publication); putting them in `normalized` would break SC-198's field-by-field comparison | **Verified. Fixed** (P5): `publish(viewer=…)` sink dict; `record` copies `viewer["engine_tables"]` into the result; nothing in `normalized` / `publication`; `[]` on `REBUILD_FAILED`, an unavailable rebuild or an early return |
| 2 | MAJOR | Statement header cells had no word ids, so SC-194 step 5 ("every non-blank engine cell is a button") fails on S (`trace.js:400–406`) | **Verified. Fixed** (P5): header cells hold the heading lines' words within each `column.zone` (heading lines = layout lines whose text is in `table.headings`, above the first row); a continuation page's header cells are blank (not buttons). No engine change |
| 3 | MAJOR | SC-198's expected-difference rule too narrow and run too late: statements' and every Classification's requests carry the grid today, so `whole` vs `table_summary` and `chunks` vs `paystub_chunks` can change request lines, chunking and the "too long" note on large files; H6's "already true for engine kinds" is false for unread statement pages | **Verified. Fixed**: new P10 with difference categories (a) – (e); the guard moved to its own slice SL-03 right after SL-02 (slices renumbered, seven now); category (c) is a STOP unless the human pre-accepts G1-ext (added to "Decisions for the human"); H6 wording corrected (P3) |
| 4 | MINOR | `scripts/ui_shots.py` doesn't exist; it is `.claude/skills/ui-redesign/scripts/ui_shots.py` | Fixed (P6, SL-05), with a fallback to browser-test screenshots |
| 5 | MINOR | No determinism test for `engine_tables` | Fixed (SL-04: Extract again on BL-UTIL and S gives an equal `engine_tables`) |
| 6 | MINOR | `viewer_tables` row / table selection unspecified | Fixed (P5): kinds transactions / balance / schedule shown, `other` not; rejected rows skipped; candidate rows `total` |

Plan status after pass 1: revised; pass 2 checks P3 (H6 wording), P5, P10, the decisions table (G1-ext, G3), the slice table (SL-01 – SL-07)
and the coverage matrix.

## Pass 2
Reviewer: provider claude, model claude-opus-5-5, subagent type general-purpose (a new fresh context; route `via=subagent`, max_subs 0).
Plan reviewed at b757008. Verdict: PASS WITH MINORS (no BLOCKER or MAJOR). All six pass-1 findings verified fixed against the code.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MINOR | "Per-segment result carries no copy" is false: `run` builds segments as `{**bound, **outcome[0]}` (`extraction.py:5996`) | Fixed (P5): `run` pops `engine_tables` from each outcome result before building segments |
| 2 | MINOR | A (c) request change can make stubs answer differently, which P10 would file under (e) "defect in SL-02" | Fixed (P10): on a file with a (c) difference every other difference STOPs with it; never restore grid-sized chunking |
| 3 | MINOR | Statement viewer row / cell ids undefined | Fixed (P5 "Ids"): `{table.id}-p{page}-row-{n}`, `…-cell-{i}`, a native cell's id when the words are exactly one native cell |
| 4 | MINOR | Dedupe by `(id, page)` could drop a second part's rows | Fixed (P5 "Run"): entries with the same `(id, page)` are merged, rows in printed order |
| 5 | MINOR | Docs row still said SL-06 | Fixed (SL-07) |
| 6 | INFO | "`data-role` … as today" is wrong; today it is set only for labelled pay roles | Fixed (P6): the gate goes; every role gets `data-role` |
| 7 | INFO | No statement viewer tables when `publish` has no currency (`:5707`) | Recorded (P5) |
| 8 | INFO | Open human decisions stated correctly | No change |

Loop exit: no BLOCKER/MAJOR remains after pass 2, so no pass 3 was run (plan-feature "Internal plan review loop" step 4).
