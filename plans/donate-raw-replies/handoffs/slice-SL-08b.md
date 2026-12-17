```yaml
slice: SL-08b
result: ready_for_verification   # with one ESCALATION: a pre-feature test fails because of HD-3 (see "Escalation")
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ec9028a
end_head: afe0c7c          # the slice commit; the handoff commit follows it (see git log)
commit: afe0c7c
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_eval.py tests/test_donate_raw_replies_intake.py -q"
    exit_code: 0           # 110 passed (eval 56, intake 54), ~38 s
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0           # 20 passed (test_ck_static_5 included)
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py -q"
    exit_code: 0           # 310 passed, 690 s (the row's second command, first half; run in two parts to fit the tool timeout)
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py tests/test_evals.py tests/test_eval_model_servers_config.py -q"
    exit_code: 0           # 275 passed, 256 s (the row's second command, second half)
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_report.py tests/test_eval_model_servers_run.py tests/test_eval_model_servers_ch.py -q"
    exit_code: 1           # NOT in the row. 165 passed, 1 failed: test_sc23_4_summary_json_is_byte_identical_with_and_without_the_note_and_the_allowed_keys_are_ch6s
  - command: ".venv/bin/python -m ruff check <changed files>"
    exit_code: 1           # only the import-order errors that exist at START_HEAD in evals/run.py and evals/report.py; my test file and capture.py/index.py are clean
escalations:
  - "HD-3 breaks tests/test_eval_model_servers_report.py::test_sc23_4 (a pre-feature test the guard forbids editing). See below."
  - "The plan's `NOT_RUN_REASONS += (...)` would break tests/test_stage_replay_capture.py::test_index_reasons_are_the_plan_enums; I used a separate tuple. See below."
```

# SL-08b handoff: `--donated-readings` run, report and withdraw tests

## Escalation (decide before marking done)
1. **HD-3 and a pre-feature test.** `tests/test_eval_model_servers_report.py:261` asserts `sorted(eval_report.allowed_keys()) == CH6["allowed_keys"]` (the whole set, `tests/eval_model_servers_data/ch/ch6.json`). CH6 equals CH-7 (`tests/donate_raw_replies_data/ch7-allowed-keys.json`) exactly, so the test passed at START_HEAD. HD-3 (the human's decision) adds `no_donated_reading` to `allowed_keys()`, so that assertion now fails. Nothing in `evals/` can satisfy both. The test file is not in `EDITED_TESTS` (`tests/test_reading_stages_static.py:332`), it is not in the SL-08b row's commands, and I may not edit it. The fix is outside this slice's permissions: add the file to `EDITED_TESTS` with a reason and change that one assertion to `set(allowed_keys()) - set(CH6["allowed_keys"]) == {"no_donated_reading"}` (plus the CH6 subset). Not in `baseline-failures.txt`.
2. **`NOT_RUN_REASONS` kept as it was.** The plan says `NOT_RUN_REASONS += ("no_donated_reading",)`. `tests/test_stage_replay_capture.py:311` pins that tuple's exact set, and it is a pre-feature file the guard forbids editing. I added `DONATED_NOT_RUN_REASONS = ("no_donated_reading",)` in `evals/stages/index.py` and made `check_reason`, `Reason` and `report.allowed_keys()` use both tuples. Behaviour is the plan's; only the constant's name differs. If you prefer the plan's literal form, the same file would need to join `EDITED_TESTS`.

## What was done (commit afe0c7c)
Edited: `evals/run.py`, `evals/report.py`, `evals/stages/capture.py`, `evals/stages/index.py`, `tests/test_donate_raw_replies_eval.py`. No `src/`, `docs/`, spec, plan, approvals, `evals/intake.py`, `evals/replay.py`, `evals/stages/seed.py` or pre-feature test change. `progress.yaml` was modified by someone else and is not staged.

- **`evals/run.py`**
  - `run(..., donated_readings=False)` and `--donated-readings`.
  - Refusals come first, before the guard and any write: the synthetic corpus ("Donated readings come from donations; the synthetic corpus has none."); `known_good`, `vision_only`, `formats` or `compare_schema` ("a run of its own"); no `capture_stages` ("add --capture-stages").
  - The variant is `<candidate>@donated-reading` (`DONATED_SUFFIX`, imported from `report.py`), `vision ""`, `reading_format` dropped. The `partial` check treats it like known-good. `manifest["capture"]["mode"]` and `CaseCapture(mode=...)` are `donated_reading`. The dry-run line says `vision none (donated reading)`.
  - Per case `seed = DonatedReading(case)`. `NoDonatedReading` gives `status "not_scored"`, `details {"not_scored": "no_donated_reading"}` and `stages.unscored("not_run", "no_donated_reading")`. `SeedRefused` gives `{"not_scored": "incompatible"}` and `stages.unscored("missing", "incompatible")`. `grades` stays None. Outside a donated run a refused known-good seed is still an `error`, as before.
- **`evals/stages/capture.py`**: `CaseCapture.unscored(state, reason)` removes whatever `from_library` wrote for the case folder (`remove_folder`, which stays inside the run folder), clears units and extraction, and sets every stage to the one unit. The case folder then holds `stages.json` only.
- **`evals/stages/index.py`**: `MODES += "donated_reading"`; the reason tuple above.
- **`evals/report.py`**
  - `NOT_COMPARED_MODES += "donated_reading"` (G-7). `DONATED_SUFFIX`, `unranked_name()` (known-good or donated) is used by `decision_rows` and `known_good_run`. A donated run prints one fixed Decision line and "Donated readings (not ranked): no vision model, ..." for the candidate; the summary's `vision` is None because the candidate's vision is empty. The variant is never ranked and never given to `decision.py`.
  - **R-a (counting).** The existing code did count `not_scored` lines: `score(None)` is 0.0, so the donated run showed "6 of 10 cases passed", mean score 60% and "failed 4 of 10". `aggregate` now skips `not_scored` lines for type, fields, strata, per-case pass and score; `runs` and the status counter still include them. The leaderboard's "Failed to process" no longer counts them, and its denominator is the scored runs. This also changes replay runs' aggregates (their `not_scored` lines were counted as 0 there too). No existing test noticed (all green above), but the verifier may want a look.
- **Summary key.** `allowed_keys()` gains `no_donated_reading` through `DONATED_NOT_RUN_REASONS`. It appears in a summary only when 3 or more cases share it (`whole_group` suppresses smaller counts), so the journey summary shows `reader: {suppressed: true}`.

## Tests (`tests/test_donate_raw_replies_eval.py`, 56 in all: 17 seed, 39 new)
`Source` now also exports a second donor's photo (PHB, `d08`) and keeps each source's reasoning replies and normalized record. `Source.derived` re-issues a one-case bundle under a new `bundle_id` and `case_id` so that variants sit in one corpus. `Journey` (module fixture) runs `evals.run.run(..., donated_readings=True)` under `recording_model` over a 10-case corpus: FX-PH, FX-PH-ROT, FX-RS, FX-MX, FX-TXT (d09), FX-PHB (d08), the committed pre-feature CH-1 zip, an altered `prompt_version`, an unparsable reply, a hand-built region reply; then `replay --stage parser --private`.
- SC-13.1 – .8: zero vision requests; variant and run.json name no vision model; reader files equal the donated bytes (main, rescue, page 2 of the mixed PDF); final record equals the source's under `rsf.stripped` for all six read cases; the text PDF runs normally (G-9); unscored cases hold only `stages.json`; counts exclude them; no decision row, no leaderboard, not a previous run (G-7); summary passes `check_summary`, and with 3 such cases `no_donated_reading` is a key; parser replay makes 0 requests and prints "10 test cases included.".
- HD-3: `allowed_keys() - CH-7 == {"no_donated_reading"}`.
- SC-13-V1 (rotation 90), V2 (region reply: `missing: incompatible`), V3 (unparsable), SC-09.5 (pre-feature case).
- SC-14: each forbidden combination (4 flags, no `--capture-stages`, synthetic corpus) raises `ValueError` with the corpus tree unchanged, no `results/` and no request; the CLI exits 1 with no traceback; a dry run; one end-to-end CLI run printing counts only.
- SC-12.2 – .3 and SC-12-V1: withdrawing `d09` after the run and the replay leaves none of its markers anywhere under the corpus and keeps PHB; the failing-delete double leaves the donor pending, and a retry equals an uninterrupted withdrawal.

## Notes for the verifier
- With `--capture-stages` a refusal on a donated corpus prints the withheld-reason line (existing FR-31 behaviour); the explicit message shows only for the no-`--capture-stages` refusal. The tests assert both.
- The dry run's "about N vision calls" line comes from `evals/stages/estimate.py` (not in my list) and still counts photo pages; it is wrong for a donated run (as for known-good). Not changed.
- Source library records matched the eval's `final` with the usual stripping; no special normalizing was needed.
- Not run: the full suite and browser tests.

## Open issues
The two escalations above.
