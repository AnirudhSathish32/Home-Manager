```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 3d08879
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k 'sc11_capture or sc12 or sc14'"
    exit_code: 0     # 9 passed (61 s); the same tests are inside the full-file run below, which is the one after the last edit
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_reading_stages_shadow.py -q"
    exit_code: 0     # 66 passed, run after the last change to evals/
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0     # 258 passed (399 s), run after the last edit
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_measures.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/stages/measures.py`: new measure groups, all counts or words (never text), computed by `case_measures` from the files a case's `stages.json` lists and never raising:
  - `shared_page` (FR-16): `lines_omitted/changed/added` over the stage's input (parser lines for a photo unit, the extraction's lines for a text-PDF unit, aligned with `difflib`), `indent_changed` (`unsupported` where the input has no indent), `cells_changed` (model tables against the page's non-printed grids; `unsupported` with none), `characters` (a size).
  - `handoff` (FR-16): `lines_omitted/changed/added` against the lines the shared pages give the handoff, `citations_unresolved` (handoff line ids and table-cell `line_id`s that are no id of any shared page, `n of lines + cells offered`), sizes `characters` and `tokens` (`not_checked` when the capture knows no prompt tokens).
  - `engine` (FR-17): `lines_unplaced` and `amounts_misplaced` (text-PDF pages, truth amount lines that are on the shared page; `not_checked` without truth), `answer_amounts_unplaced` (answers' row amounts no engine row holds; works on an unmarked corpus), `rows_found` (size). A case no engine ran for (v7-lines photo, `no_positions`) is `not_applicable` in every engine measure; that is the "never correct or wrong" of SC-12.3 (the status table carries the reason).
  - `shadow` (FR-18): on photo units with a `positioned` page and shadow engine rows, each answers row is `shadow_right` / `shadow_wrong` (a row with the same words but another amount) / `not_placed`; with a final record, rows the engine placed split into `engine_only_right`, `model_only_right`, `both_right`, `both_wrong`. Without a final record those four read `not_checked`. A positioned page the engine did not read: all seven `not_applicable`.
  - `boundary` (FR-19): `at_pdf_extraction`, `at_converter`, `at_engine`, `at_handoff_reasoning` over truth lines with an amount of text-PDF pages (amount lines only, P6's mismatch adds none). A line fails at the first boundary that loses it; once on the shared page unchanged it is checked at the engine and at the handoff/final independently (so both are counted when both fail).
  - `outcome.not_passed` (`{n:0|1, of:1}`, `not_applicable` for a vision-only case, `not_checked` for an ungraded `ok`): the report's own `case_pass`, so a report can list failing cases from `stage-measures.jsonl` alone.
  - `merged` and `tidy` accept sizes `{"size": n}`; `SIZE_MEASURES`, `DESCRIPTIVE_MEASURES` (the shadow counts) are named for SL-08's A/B: neither has a "better" side.
- `evals/stages/report.py`: `GROUPS`, `LABELS`, `STAGE_MEASURES`; the placeholder status tables of SL-06 (shared page, engine, handoff) keep their "Documents by status" row and gain the measure rows; new tables `Shadow engine on positioned photo pages…` and `Amount lines of text PDFs, counted at each boundary`; `Documents that did not pass` in the final table; `## Where to look` (`where_to_look_markdown`, appended to `scorecard_markdown`'s output) lists, per failing (or ungraded-and-differing) case and repeat, every stage whose own measure is above zero, as `Stages where this case differs: <stage>: <measure> n of m, …`; no causal wording, no ranking, shadow/sizes/review/latency never count as a difference. `read_measures` now also returns `case_id` (only if 16 hex) and `run_index` for it. `scorecard_keys` adds `shadow`, `boundary`, `outcome`; sizes never reach `summary.json`; no case id or stage pairing reaches it (SC-14.5, tested).
- `tests/test_stage_replay_measures.py`: `sc11_capture` (4), `sc12` (6), `sc14` (4) tests (below); two SL-06 tests (`test_sc10_summary…`, `test_sc10_the_measures_file…`) had their allowed group sets widened to the new groups (nothing else weakened).
- No change to `evals/report.py`, `evals/run.py`, `evals/stages/capture.py`, `src/`, results lines (still byte-identical; tested by SL-06's `test_sc10_results_lines…`), or the earlier slices' tests.

## Tests and how defects are planted
- SC-11 capture (`test_sc11_capture_1…`): one baseline vision-only run and one patched run of five text-PDF cases: G (aligned bank statement), H (another), C (aligned card statement), E (a copy of C's statement whose PDF lacks the amount item of the line C's patch would change, so C does not fire on it), V1 (a copy of G's statement lacking its last placed amount; G's engine patch also hits it). C patches `page_converters.convert_layout`, G `table_engine.read_pages`, H `layout_context.project_page`, all by `monkeypatch` around the run. Each case counts exactly +1 at its own boundary and 0 at the others against the unpatched baseline, with the same denominator (the truth's amount-line count). V1: both `at_pdf_extraction` and `at_engine` +1 and where-to-look lists both stages. H also reads `lines_omitted: 1`. SC-11.3 patches `capture.evidence_lines` to add a line id on no shared page (`citations_unresolved 1 of <offered>`). SC-11.7: sizes and tokens (known 321 from the stub's timings; `not_checked` without).
- SC-12: 12.1 compares the `details` reader counts of every aligned PDF case (both variants of `formats=[v7-lines, spans]`) and the masked statement section with `ch2.json`; 12.2 and 12.V1 capture a spans photo (SP-1's pieces drawn on one plain white page, because SP-1's own photograph is read as two pieces of paper) planted 3/2/1 and 1/1/2/1; 12.3 a v7-lines page; 12.4 a patched `untrusted_positions` verdict (the capture module's `FORMAT_PARSERS` swapped for a wrapper); 12.5 two runs with the shadow engine on and disabled give equal result lines and equal `final/` and `reasoning/` files.
- SC-14: three photo cases outside the pinned mismatch set; one case has the reader drop a line and the handoff omit another (lists exactly `Reader (photo)`, `Handoff`), one the reader drop only, one passes (not listed); scans of the where-to-look section and the scorecard for causal wording; FX-DON (`capture_stages=True`): a wrong total from the reasoning stub and a handoff missing a line list `Handoff`, `Final result`, with the reader `not_checked` (no truth used).

## Things a reviewer may want to check
- **SC-12.2's model side is hand-written.** The real capture is vision-only (so the real engine and `positioned` page are measured), then the test writes `final/final.json` and edits `stages.json` to hold the final record "a reasoning stub answering MODEL" would leave. A real extraction over a spans reading needs replies that cite the saved line ids and quotes; I judged that more fragile than the measure itself. SC-12.5 does run the real extraction twice.
- **Natural engine baseline.** The engine artifact holds only rows, so an amount line the engine reads as an opening or closing balance, a total or a subtotal (not a table row) counts as `lines_unplaced` / `at_engine`, and so does a line the engine places with other amounts (some receipts' totals). On FX-SUB's aligned bank statement that is 2 lines (the opening and closing balance); pay stub and bill files are read by their own engines, so their table-engine counts are large. A count is therefore compared across two runs (the SC-11 tests use a baseline run and exact deltas), not read as "zero is expected". SL-08's identity A/B is unaffected (same measure both sides).
- **Handoff expectation mirrors `project_page` without calling it** (`handed_over`): a measure must not run through the function a test or a change patches (SC-11's H patch), or it would measure the patch against itself.
- A probe consumes a `by_schema` reply: the spans capture test passes `probe=False`.
- Engine row line ids are the positioned (`layout_lines`) ids, not the converter's `lines` ids; `shared_ids` prefers `layout_lines`, the converter boundary checks `lines`.
- `outcome` as a group goes through `scorecard_summary` like any other (a count `not_passed`, suppressed when small); where-to-look is built from it in `report.md` only.

## For SL-08
- A/B direction: error counts (smaller is better) except `RIGHT_MEASURES` (`box_overlap`); skip `SIZE_MEASURES` (`{"size": n}`) and `DESCRIPTIVE_MEASURES` (shadow counts).
- `case_measures(case, stage_folder, line)` works on a replay's folder if its `stages.json` lists `file`s only for recomputed stages; groups whose artifacts a replay did not recompute need the chain's files (SL-08 reads them through the chain) or read `not_checked`.
- `STAGE_MEASURES`, `EXTRA_TABLES` and `DIFFERENCE_STAGES` in `evals/stages/report.py` are where a new group is added to the tables and to the where-to-look list.
