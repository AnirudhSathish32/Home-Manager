```yaml
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e75ef81
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q -k 'not reasoning and not sc22'"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k sc11_replay"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k 'replay and sc28'"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_capture.py -q"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py tests/test_stage_replay_privacy.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/stages/chain.py` (new, kept from the earlier attempt and extended): `Chain` follows `replay_of` from a direct baseline back to the original capture (depth guard 32, cycle refused). `find`/`locate`/`read` give the nearest file of a stage unit (a unit the index lists as `missing`, `not_run`, or a stage the run did not recompute, or whose file is gone, is passed over). `resolve(variant, case, repeat, folder)` copies the nearest artifact of every unit into a temp folder with a `stages.json`, so `measures.case_measures` (the function capture used) can run on a replay; a file found nowhere reads `missing: not_in_chain`. Nothing here writes into a run.
- `evals/stages/recompute.py` (new, kept and fixed): `Replayed(CaseCapture)` reuses capture's `shared_pages`, `engines` and `handoff` methods, so an unpatched replay is byte-identical to the capture. `parser` rebuilds the saved reading from the kept replies (`rebuild_image` mirrors `vision.transcribe_preview`, `rebuild_pdf` mirrors `complete_pdf`'s vision branch). `pdf` runs `pdf_reader.worker` in-process, then the app's own `complete_pdf` with `vision.transcribe` swapped for the kept replies. `RECOMPUTED` gives the stages each replay writes. Unscored outcomes (`NotInChain`, `Incompatible`, `OriginalAbsent`, `NoIndex`) become `not_scored` with the stage index's reasons; any other exception is one `error` line with the class name only. Fixes to the earlier attempt: calls go through the module attributes a test patches (`format_parsers.parse_reply`, `pdf_reader.worker`); `step_read` wrote `str.encode` on bytes (every pdf replay errored); a case whose capture left no index (`index_write_failed`) is carried as `missing` for every stage.
- `evals/replay.py` (new): `replay(corpus, run_folder, stage, ...)` and `python -m evals.replay --corpus --run --stage [--split --case --private --dry-run]`. Refusals before anything is written: not a run folder of this corpus, no `run.json` or another format, unfinished, no stages saved, a case gone or a donor whose withdrawal is pending (names no case), a tuned test case (FR-27 message of `evals.run`), the placement rule (FR-36), an unmarked corpus without `--private` (FR-31). The new run folder holds `run.json` (`replay_of`, `stage`, `stage_versions`, `baseline_stage_versions`, `capture.mode: replay`), `results.jsonl` (status `replayed`/`not_scored`/`error`, no grade), `stage-measures.jsonl`, `stages/` with the recomputed artifacts only, `report.md`, `summary.json`. `--dry-run` recomputes in memory in a temp folder and prints the counts of missing, incompatible and not applicable artifacts, the artifact units and size estimate, and `0 vision calls, 0 reasoning calls`; it writes nothing. `reasoning` raises "not built yet" (SL-09). On an unmarked corpus the echo is `[n/N] <status>`, counts, stage names, reasons and run ids; "N test cases included." appears whenever N > 0 (FR-34).
- `evals/stages/abtest.py` (new): the one-stage A/B. For each variant, case, repeat and measure of the replayed stage and the later stages (and the boundary counts) the verdict is `better`, `worse`, `same` or `not comparable` with a reason (`missing`, `incompatible`, `not_applicable`, `error`, `not_checked`, `unsupported`). `box_overlap` is better when larger; sizes (`SIZE_MEASURES`), descriptive counts and a measure both sides left unchecked have no side. A group the baseline did not measure is computed from the chain's artifacts with `case_measures`.
- `evals/stages/report.py`, `evals/report.py`: the replay report (`Decision` says no model is ranked, then `One-stage A/B against <run>` with the per-variant and per-split table, regressions by case id, breakdowns with `(few)`, `Not scored in <candidate>: ...`, then the scorecard of the stages the replay recomputed); `summary.json` gains `replay_of`, `replay_stage`, `stage_versions` (plain labels, else `unlabelled`) and per candidate `ab` and `replay` counts, all through the allowlist and the small-cell rule (1 or 2 is `{"suppressed": true}`), with no case id and no stage pairing. `STATUSES += replayed, not_scored`; `previous_run` skips replays in both directions.

## Tests (all on synthetic data; no live model, no corpus outside `tmp_path`)
- `tests/test_stage_replay_replay.py`: **the P9.3 identity checkpoint is the first test** (`test_identity_...`, 5 code stages x the two FX-CAP-F runs, all four reading formats, a PDF with a text page and a scanned page, an all-scanned PDF): every artifact a replay writes equals the capture's byte for byte, only `RECOMPUTED[stage]` is written, the baseline tree is unchanged, and the A/B reads only `same`/`not_applicable`. Then SC-05 (a planted parser change is `better` for two cases and `worse` for one, text PDFs `not_applicable`, no model ranked, a replay is never `previous_run`), SC-07 (+V1, three missing: counts shown, one or two suppressed), SC-04-V5 replay half, SC-08 refusals, SC-17 (+V1, .3), SC-18.3 dry runs for the five code stages (1 missing, 1 incompatible, not applicable = text-PDF pages for `parser` and photo pages for `pdf`; tree unchanged; no connection opened), SC-20.1-.5, SC-21, SC-25.3 (units = variants x cases x repeats x pages x recomputed stages; size from the baseline's per-stage mean; unknown when a stage has no file), SC-26, FR-31 (unmarked corpus: refused without the flag naming `--private`, counts-only with it, the CLI line `Done. Replay run <id>.`), and summary-key tests (`stage_versions` -> `unlabelled`, small-cell suppression).
- `tests/test_stage_replay_measures.py` `sc11_replay`: SC-11.4 (a `pdf` replay with only the extraction defect adds exactly one count at `at_pdf_extraction` for its case and nothing anywhere else), .5 (`shared_page` with only the converter patch counts at `at_converter`), .6 (`handoff` with only the handoff patch counts at `at_handoff_reasoning` and `lines_omitted` +1), .8 (originals read-only, a deleted original is `missing: original_absent` and not scored while the rest are scored, photo pages `not_applicable`). Every replay runs with `http.client.HTTPConnection.connect` made to fail.
- `tests/test_stage_replay_privacy.py` (`replay and sc28`, plus SC-23.2-.4): .1 link into the checkout, .2 a `stages/<v>/<case>` link out of the run folder (outside stays empty, the case is `not_scored` with `write_failed`, the other case's line is as without the link), .4 a marked copy under `.runtime/` succeeds and every new file is under `results/<run id>/`, .5 `tests/synthetic-corpus` refused, .6 unmarked copies under `tests/` and `.runtime/` refused (also as a dry run), .7 `results/` linked into `tests/out` refused, with `tests/out` unchanged.

## Things a reviewer may want to check
- **Incompatible vs error.** `Incompatible` is raised only where a saved artifact no longer validates against what the current code reads (a saved reading that is not a reading, a shared page that does not validate, a `pdf` extraction with another page structure). Any other exception from a stage is `error` (class name only), never a guess.
- **The `pdf` replay's `digest`.** `read_pdf` stamps layouts with the digest of the original, like the app. A test that plants an extraction defect by reading another PDF must restamp the hash (SC-11.4 does).
- **Small cells beside a total.** `ab` cells are suppressed individually (FR-25 rule); a total `of` and an unsuppressed `same` count remain, as in the existing summary groups.
- **The A/B excludes** sizes and the shadow counts (`SIZE_MEASURES`, `DESCRIPTIVE_MEASURES`) and every measure where both sides carry the same word (both `not_checked`), per the SL-07 hint.
- **Dry-run grammar.** "Dry run of a engine replay" uses the stage name verbatim.
- `progress.yaml` has an uncommitted orchestrator change that this slice does not touch or stage.

## For SL-09 (reasoning replay)
- `replay()` already routes `reasoning` to a refusal; the manifest, chain, A/B, report and summary code is stage-agnostic (`abtest.STAGE_GROUPS` and `groups_for` need the reasoning and final groups added; `recompute.RECOMPUTED` has no reasoning entry).
