```yaml
slice: SL-08a
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 87e289e
end_head: 46cbbdb          # the slice commit; the handoff commit follows it (see git log)
commit: 46cbbdb
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_eval.py -k seed -q"
    exit_code: 0           # 17 passed, ~13 s
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -k \"known_good or sc13\" tests/test_stage_replay_replay.py -q"
    exit_code: 0           # 8 passed, 160 deselected (the -k applies to both files, as the row writes it)
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0           # 20 passed
  - command: ".venv/bin/python -m ruff check evals/stages/seed.py tests/test_donate_raw_replies_eval.py"
    exit_code: 0           # after `--fix` of import order only
escalations: []
```

# SL-08a handoff: eval seeding from donated replies (P6, function level)

## What was done
Committed as 46cbbdb. Only `evals/stages/seed.py` and the new `tests/test_donate_raw_replies_eval.py` changed. No `run.py`, `index.py`, `capture.py`, `report.py`, `src/`, `docs/`, spec, plan or approvals change. The `from . import truth as stage_truth` import stays.

`evals/stages/seed.py` adds:
- `DONATED = "donated-reading"`, `DONATED_FORMAT = "v7-lines"`, and `DONATED_IMAGE` (`preview`, `region-R`, `page-N`, `page-N-region-R`, all `.png`).
- `NoDonatedReading(ValueError)`, not a `SeedRefused`.
- `donated_vision(replies)`: a context manager that swaps `vision.transcribe` and yields the set of (page, region) units asked for.
  - It maps the image name to a unit and answers with `recompute.reading_of((attempt, text), "v7-lines")`.
  - It raises `NoDonatedReading` when `replies` is empty or None (a case with no donated replies whose reader asks for a vision page).
  - It raises `SeedRefused` for an unknown image name, a unit with no reply, or any failure of `reading_of`. The message carries no reply text.
  - It restores `vision.transcribe` on exit, error or not.
- `DonatedReading(case)` with `format = "v7-lines"` and `publish(manager, document, base_url)`:
  1. Replies come from `case.donated_replies()`. A missing or non-UTF-8 reply file → `SeedRefused`. Any reply whose `prompt_version != READING_FORMATS["v7-lines"]` → `SeedRefused`.
  2. `prepare` with `VisionConfig(base_url, model=DONATED)`, the recorded rotation for `included` and 0 otherwise.
  3. `ReplyKeeper` then `complete_pdf` (PDF) or `transcribe_preview` (image) under `donated_vision`.
  4. If the units asked for differ from the donated units, `SeedRefused`. This covers region replies for a photo the app reads whole (G-8) and a reply for a page the app reads from its text layer.
  5. `write_record`, then `publish`.
  
  It never calls `stage_truth`. No vision model is named beyond the label `donated-reading` and none is contacted.

## Tests (17, all with `seed` in the name)
Fixture: one real export of FX-PH, FX-PH-ROT, FX-RS, FX-MX and FX-TXT from a synthetic library, taken in with `intake.add` into a temporary corpus. Variants are made with `rewrite_bundle` and taken in as their own corpus. Each seed runs in a throwaway `Manager` built as `run.pipeline` builds one for a seed.
- A photo publishes a reading with the same lines as the donor's `result.json`. The run folder's `raw-reply-page-1-main.txt` equals the donated bytes. The model id is `donated-reading` and a stage record is written. `stage_truth.read_truth`, `truth_replies` and `substitute_text` are monkeypatched to raise, and the publish still succeeds (also for the mixed and text PDFs).
- The reading is the only one in the document's history, and the library has no vision model.
- FX-RS keeps the `rescue` reply. FX-PH-ROT gives `clockwise_rotation` 90.
- The mixed PDF reads page 1 from its text layer and page 2 from the donated reply.
- A text PDF with no replies (`none`/`text_only`) publishes and keeps no reply (G-9).
- Not seeded:
  - a photo with no replies → `NoDonatedReading`, including a case with no `raw_replies` key (pre-feature);
  - an altered `prompt_version` → `SeedRefused` ("another prompt");
  - an unparsable reply → `SeedRefused`, with none of its text in the message;
  - a hand-built bundle with region replies on a photo the app reads whole → `SeedRefused` ("holds no reply"; never read whole);
  - a donated reply file that has gone → `SeedRefused`;
  - a reply for text-layer page 1 of the mixed PDF → `SeedRefused` ("units the app does not read").
- The stand-in alone: it answers `preview.png`, `region-3.png`, `page-4.png` (rescue attempt and indent kept), `page-2-region-5.png` and `page-1.png` from their units and reports what it was asked. It refuses an unknown unit or image with `SeedRefused` and asks for nothing. It wraps an unparsable reply. It raises `NoDonatedReading` for a case with no replies. It restores `vision.transcribe`.

## Notes for the verifier
- A reply file that is gone or not UTF-8 is `SeedRefused` (incompatible), not an error. The plan did not say; `Case.donated_replies()` raises, and an `error` status for a case whose files intake already checked seemed worse than `incompatible`.
- `donated_vision` yields the used-unit set (the plan calls it a context manager that "marks the unit used").
- `prepare` failures are not wrapped, as in `KnownGood`.
- Not run: the full suite, the browser tests, and the rest of `tests/test_stage_replay_replay.py` outside the row's `-k` filter. No existing test failed, so `baseline-failures.txt` was not consulted.
- Next slice SL-08b: `run.py` `--donated-readings`, `index.py` reasons and modes, `capture.unscored`, report, and the run-level tests.

## Open issues
None.
