```yaml
slice: SL-14
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: fde66b0
end_head: <filled by commit>
commit: <see git log>
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py -k sl14 -q"
    exit_code: 0   # new regression tests; all but R1-10's (a test-only fix) failed on START_HEAD's evals/ (checked with evals/ stashed)
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py -q"
    exit_code: 0   # 218 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 195 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py tests/test_table_finder_sites.py tests/test_extraction.py -q"
    exit_code: 0   # 180 passed
  - command: ".venv/bin/ruff check evals tests/test_stage_replay_*.py"
    exit_code: 0
escalations: []
```

# SL-14: fixes for code review round 1, part B (handoff fidelity, versions, SC-12.2, docs)

No spec, contract or plan change was needed. Synthetic data only; the full suite was not run. `plans/stage-replay-evals/progress.yaml` was modified by someone else and is not in the commit.

| Finding | Change | Regression test |
|---|---|---|
| R1-7 handoff drops indent | `capture.handoff_line` / `capture.handoff_of(lines, tables, version)`: one builder for the saved handoff and for the FR-08 recomputation (`seed.current_handoff` now calls it). Each line is built from `extraction.line_payload(line)` (`line_id` saved as `id`, plus `page`), so a field the request sends is saved and compared, indent included. The tables were already saved whole (every cell id, line id and quote of the model-read tables the request sends), so only lines changed. | `test_sl14_r1_7_the_captured_handoff_holds_the_indent_the_request_sends`; `test_sl14_r1_7_a_handoff_that_differs_only_in_indent_is_incompatible_and_nothing_is_sent` (indent 0 → 2: every case incompatible, zero requests). The P9.3 / R-1 identity tests pass unchanged. |
| R1-8 handoff cells not measured | `measures.handed_cells(page)` (a non-eligible page's model grids' cells, in the handoff's order, via `model_grids`); `handoff_measures` aligns them with the handoff's cell quotes: new `cells_omitted` and `cells_changed` (omitted/changed over the shared page's cells), `unsupported` when neither side has cells. Added to `HANDOFF_MEASURES`, so they flow to the scorecard, A/B, where-to-look (`differences`), and `allowed_keys` (derived from `MEASURE_NAMES`; counts only, MIN_CELL applies as for the other measures). Label "Cells omitted" in `stages/report.py`. | `test_sl14_r1_8_a_handoff_cell_that_differs_from_the_shared_pages_is_counted_and_listed_where_to_look` (1.00 → 999.00: `changed 1 of 9`, Handoff listed under where-to-look, unaltered run does not list it, summary passes `check_summary`); `test_sl14_r1_8_a_handoff_that_drops_a_cell_counts_it_omitted` (3 of 9). |
| R1-9 first version wins | `replay.py` collects a set of versions per stage over every case (both sides); a case whose stage outcome is `not_run: not_applicable` (a text PDF in a parser replay) is skipped. `index.version_value` writes one version as the plain string it was (unchanged for single-version runs) and several as a sorted list; `version_list` reads either. `stages/report.py` "Stage versions" line joins them with "and"; `report.summary` labels each version and `check_summary` accepts a label or a sorted list of ≥2 distinct labels (`versions_ok`; still strict: only `STAGE_VERSION_LABELS | unlabelled`). | `test_sl14_r1_9_a_parser_bump_in_one_reading_format_is_not_hidden_by_another` (photo + text-PDF capture read as `v7-lines` and `spans`; the `spans` parser version is bumped; run.json both sides, the A/B line and the summary list each version; the PDF's converter version is not listed). |
| R1-10 SC-12.2 edits artifacts | The test now captures SP-1 with scripted reasoning replies (`shadow_replies`: classification, receipt starts, summary, seller, items, description, rewards) and reads the app's own `final.json`; no `final.json` or index is written by hand. The app refuses an amount its cited line does not print, so a model cannot be wrong in an unprinted amount: the test plants `SHADOW_ANSWERS` against the printed rows (and the model's 3.91 from the tax line) to give the same counts as before (3/2/1 and 1/1/2/1 of 6). `spans_capture` gains a `rows` argument (default unchanged). Unused `MODEL` removed. | `test_sc12_2_the_shadow_engine_against_the_model_and_the_answers_counts_exactly_what_was_planted` (rewritten; a test-only fix, so no before/after). |
| R1-11 open-work intro | `docs/open-work.md`: the sentence now reads "Items 3 and 4 are features still to build … item 2 is built and lists only what it left:" | `test_sl14_r1_11_the_open_work_introduction_does_not_count_the_built_item_as_remaining` (docs test file; the existing docs tests are unchanged). |

## Notes

- Older baselines captured before this slice have handoffs without `indent`; a reasoning replay of one with indented lines is now `incompatible` (handoff) rather than silently compatible. The feature is unreleased, so no migration.
- `docs/evals.md` line "Shared page, engine, handoff: lines omitted, changed or added; indent and cells" already covers handoff cells; I did not edit it (outside this slice's permissions).
- Files changed: `evals/replay.py`, `evals/report.py`, `evals/stages/{capture,seed,measures,report,index}.py`, `docs/open-work.md`, `tests/test_stage_replay_{replay,measures,docs}.py`, this handoff.
