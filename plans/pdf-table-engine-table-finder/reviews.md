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

## Revision round (2026-12-04): the human's decisions
The human answered every row of "Decisions for the human at plan approval" on 2026-12-04, via the orchestrator (R-B1 treat as listed;
G1 reading stands; G1-ext and G3 accepted in advance; G4 accepted; G5 as written; G6 add the Find control on confirmation trades; H6
accepted, no line-based replacement; H7 done at 0c85bef). The plan was revised at df02c94: the decisions recorded, the R-B1 and H7 STOPs
removed, P10 rewritten ((b) evidence-only passes; (c) passes; new (c′) and (f)), new P11 and slice SL-06 (Find on a confirmation trade),
old SL-06 / SL-07 renumbered SL-07 / SL-08, progress.yaml matched.

### Pass 3 (first pass of this round)
Reviewer: provider claude, model claude-opus-5-5, subagent type general-purpose (fresh context; route `via=subagent`, max_subs 0).
Plan reviewed at df02c94. Verdict: REVISE (one MAJOR). The reviewer verified every P11 / SL-06 citation against the code
(`receipt.js`, `document_v2.js`, `provenance.py`, `api.py`, `investments.py`, `extraction.py`, `docs/ui.md`, `pages/document.md`),
that `trace.js` resolves `page-1-layout-table-1-row-1` to the row's 10 words, that **SL-06 needs no spec or contract change** (contract
G6 and SC-195 step 2 leave the control to the human; FR-207 covers Find from a record; nothing in out of scope excludes it), and that
the pass-2 minors are fixed.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MAJOR | (c′) loosens pass 2's "any other difference on a (c) file STOPs" and is recorded as the human's acceptance, which the human did not give | **Partly accepted. Fixed.** The human's instruction (orchestrator, 2026-12-04) asked the plan to "decide and state" how other differences on a (c) file are treated, with value / row / direction / status changes still STOPping; so (c′) is within the delegation, but it was mislabelled. P10 (c′), the G1-ext row and progress.yaml now call it the planner's decision, shown to the human at approval (deleted, falling into (f), if they reject it); each (c′) difference is listed with the words Find lit before and after |
| 2 | MINOR | Name the provenance type `investment_confirmation`, as the record type is elsewhere; `record_corrections` would key on `confirmation` | **Rejected with evidence:** the human named the type `confirmation`; purchases are never corrected (docs/ui.md:424), so no correction is keyed under either name. P11 now states both facts |
| 3 | MINOR | P11's sketch shows "· Find", the precedent (`receipt.js:511`) appends `" "` | Fixed: `" "` |
| 4 | INFO | (c) / (c′) depart from SC-198 step 2's wording by the human's decision; say so | Fixed (P10 last paragraph) |
| 5 | INFO | Split recommendation's SL-07 depends on SL-06 | Fixed: the note says to re-derive SL-07's dependency and P7's allowlist if the split is used |
| 6 | INFO | Some integration-table citations are hit sites inside functions | No change (they are the hit lines P7's scanner reports) |
| 7 | INFO | Checks that hold (null `confidence` for trades, kept-reviewed run id, 400 on unknown id) | No change |

### Pass 4 (second pass of this round)
Reviewer: provider claude, model claude-opus-5-5, subagent type general-purpose (a new fresh context; route `via=subagent`, max_subs 0).
Plan reviewed at a0aa5d1. Verdict: PASS WITH MINORS (no BLOCKER or MAJOR). All pass-3 corrections verified; dispositions of #1
(partly accepted, relabelled) and #2 (rejected: the human named the type) judged justified.

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | MINOR | "All decided" (Decisions intro), Risks and progress.yaml read as if (c′) were the human's choice | Fixed: each now names (c′) as the plan's decision shown at approval |
| 2 | MINOR | SL-03's row did not carry (c′)'s "words Find lit before and after" listing | Fixed: SL-03 lists, per (c′) item, the words each old and new line id resolves to through the unchanged saved layout, and the test prints them |

Loop exit: no BLOCKER/MAJOR remains after this round's second pass (four passes in total across rounds; two in this round), so no
further pass was run (plan-feature "Internal plan review loop" step 4).
