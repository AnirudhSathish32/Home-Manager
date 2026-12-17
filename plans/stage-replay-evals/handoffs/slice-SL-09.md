```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e6b2e70
end_head: <follow-up commit, see git log>
commit: 1c3f722   # code, tests and first handoff; a follow-up commit (R-1 strengthening, this handoff update) sits on top
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q -k 'reasoning or sc22'"
    exit_code: 0   # 14 passed; R-1 and its non-vacuous variant are among them
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k sc13"
    exit_code: 0   # 8 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_extraction.py -q"
    exit_code: 0   # 87 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0   # 338 passed
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py tests/test_stage_replay_privacy.py"
    exit_code: 0
escalations: []
```

## R-1 checkpoint
Passed (`test_reasoning_r1_...`, first test of `-k reasoning`): the app's own extraction run on each FX-SUB case's saved `parser/reading.json` with the same stub replies writes `reasoning/*` (request bodies and replies) and `final/final.json` byte-equal to the capture's, and the stub received the same chat requests in the same order. With the stub's default reply every FX-SUB extraction ends `extract_failed`, so `final` there has no records. Second test `test_reasoning_r1_holds_for_a_succeeded_extraction_whose_final_holds_records` (fixture `capr_ok`) captures one FX-SUB photo case read as the app's own test receipt with the scripted reasoning replies (`fx.reasoning_outputs(receipt_summary())`): its `final` is `status: ok` with records, and the seeded extraction reproduces `reasoning/*` and `final/*` byte for byte. (It is one case because the stub's ordered replies go to whichever case reasons first; a PDF case ahead of the photo consumed them. The existing five-case test is unchanged.)

## What changed
- `evals/stages/seed.py` (new): `SavedReading` (publishes a saved reading through the app's `ReceiptService`: `enqueue` with `identity=None`, the no-model reader child for previews, `result.json`, `publish`), `KnownGood` (builds the reading from `truth.json` with the app's `transcribe_preview` / `complete_pdf` and a `vision.transcribe` stand-in active only inside the call; a `ReplyKeeper` keeps the truth replies so capture works as normal), `extract`, `seed_of` (FR-08: recomputed handoff must equal the handoff in use, else `Incompatible`; missing reading/handoff is `NotInChain`), `current_handoff` (reads `layout_context.HANDOFF_VERSION` and `evidence_lines`/`context_tables` at call time so test patches reach it), `ReasonedCase(CaseCapture)` (writes `reasoning`/`final`, and an index that refers to the earlier stages as the baseline's with `from`).
- `evals/run.py`: `pipeline`/`run_case` take `seed` (no vision model configured, inbox queues no reading, the seed publishes, the app's `start_extraction` runs; plain runs are unchanged: `organize_after_scan=seed is None`). `run(known_good=True)`, CLI `--known-good`: marked synthetic corpus only (refused before any write), variants `<candidate>@known-good`, vision `""` (not listed, loaded or called), refused together with `vision_only`/`formats`/`compare_schema`, `run.json capture.mode = known_good`, `run.json known_good = {text_pages, from_truth}`. `load_config(reasoning_only=True)` accepts candidates with no vision model.
- `evals/stages/truth.py`: `KNOWN_GOOD_SUFFIX`, `known_format` (`spans` when every box is known, else `v7-lines`), `truth_replies`, `substitute_text` (E1: a text page whose `text.splitlines()` is not its truth gets truth in `pages.json` `text` and `layout.raw_text`, layout words/positions kept). The pinned pages are not hard-coded anywhere; the test reads the pin.
- `evals/replay.py`: reasoning path. Guard: `check_server` + `check_connection` before anything is written, then `install_network_guard` if requested. Each captured variant is replayed apart with each config candidate as `<baseline variant>+<candidate>` (`baseline_variant` in `run.json`; name must be a plain label of at most 80 characters, `check_variants`). Cases that cannot be sent are `not_scored` (`incompatible` at `handoff`; missing reading/handoff `not_in_chain`; no index `index_write_failed`), nothing is sent for them. Measures kept: `final`, `outcome`. CLI `--config`. Dry run prints cases x variants x repeats x candidates, missing/incompatible counts (once per variant x case x repeat, not per candidate), the artifact-unit estimate and the model calls.
- `evals/report.py`: `decision_rows` drops `@known-good`; a run of only known-good variants prints "Known-good input (not ranked): no model is ranked." with "Text-PDF pages read from truth: n of m." and calls its table `## Results`, not `## Leaderboard`; `summary()` writes `vision: null` for a candidate with no vision model; reasoning replays use their own report section (no one-stage A/B, `ab` is `{}`; per-candidate scored/not-scored counts with denominators; the FR-34 sentence from `run.json test_cases`).

## Judgement calls to check
- **Reasoning dry-run model calls** count the cases that would actually be sent (missing and incompatible both excluded), not literally `(cases - incompatible)` of the plan text: a missing reading makes no call either.
- **Known-good photo with known boxes** is read from a `spans` reply built from the truth boxes (the variant's per-case `reading_format` is `spans`, giving a positioned page and a shadow-engine artifact); other photos use `v7-lines`. A `write_record` "stage record not written ... FormatError" log line appears for such a case: the app skips the record for non-`v7-lines` formats, as it does for any `@spans` capture.
- A reasoning replay has no one-stage A/B (it sets models side by side on one saved handoff); `recompute.RECOMPUTED` and `abtest` were not touched (outside this slice's file list), so `report.rebuild` special-cases `stage == "reasoning"` with `REASONING_STAGES`.
- The reasoning replay uses `config["sampling"]` for requests (as `run()` does), not the baseline's sampling.
- The existing "Where to look" text contains "does not rank them"; the SC-06 text scan strips it with the other negated "ranked" sentences.
- `progress.yaml` has an uncommitted orchestrator change that this slice does not stage.

## Tests added
`tests/test_stage_replay_replay.py`: R-1; SC-06.1-.5; SC-06-V1 (two named cases incompatible, zero requests for them); SC-06-V2 (`HANDOFF_VERSION` patched: all incompatible, zero requests); missing/odd reading; reasoning replay of a parser replay; over-long pair name; config required / code stage takes none; CLI; SC-18.3 reasoning dry run and every-stage dry runs; SC-22.1 (remote, tailnet, https, relay port, role alias; dry run too; nothing written) and SC-22.2. `tests/test_stage_replay_measures.py`: SC-13.1-.4 (photo, text PDF with the pinned page read from truth and all others from the text layer, plain capture still reports the real error, scorecard/decision/`previous_run`, refusal on a nomark copy and FX-DON), the substitution unit test, known-good dry run and combination refusals.
