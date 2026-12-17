```yaml
slice: SL-02
attempt: 2
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b3278ee
end_head: 40b1555
commit: 40b1555
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k \"marker or intake\""
    exit_code: 0          # 7 passed (the final run); 2 deselected before two tests were renamed to match -k
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k truth"
    exit_code: 0          # 11 passed (run again after removing two unused imports)
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py -q"
    exit_code: 0          # 129 passed, 2 warnings, 375 s (run before the two-unused-import removal and the fixtures docstring edit, neither changes behaviour)
  - command: ".venv/bin/python -m ruff check evals tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py"
    exit_code: 0
escalations: []
```

## Attempt 1 (note)
Attempt 1 built the truth file, marker, intake refusals and `Corpus.given/synthetic`, then STOPped because the text layer of `f2ecd79187d36774` differs from the printed
lines. The human decided "Keep printed truth" (plan route-back E1); this attempt reviewed attempt 1's uncommitted diff against the plan, kept all of it unchanged
and added the report, the pin and the tests.

## What this attempt added
- `evals/stages/truth.py`: `text_layer_mismatches(corpus)` (+ `MISMATCH_COUNTS`): runs `pdf_reader.worker` on every PDF original in a temp folder; each page whose
  `text.splitlines()` differs from the truth lines is listed (even with all-zero counts) as `{case_id: {"<page>": {missing, extra, out_of_order, split, merged}}}`
  from `grade_reading`. A page-count difference raises. A report, not a gate; no text in the result.
- `tests/stage_replay_data/truth/text_pdf_mismatches.json`: the pin. Confirmed by running the function on a fresh `evals.synthetic.create`:
  `{"f2ecd79187d36774": {"1": {"missing": 2, "extra": 7, "out_of_order": 0, "split": 0, "merged": 0}}}`.
- `tests/test_stage_replay_privacy.py` (`marker`, `intake`): SC-03 (synthetic corpus refused by `intake.add` and the CLI; `--donor synthetic` and a bundle whose own donor is
  `synthetic` refused; C-TREE and `corpus.json` bundles unchanged), SC-03-V1/V2 (`synthetic.create` and `python -m evals.synthetic` on FX-DON refused with no change; an empty
  folder becomes a marked corpus), CK-MARK.1-.3 (create writes it, `intake init`/`Corpus.create` do not, a static scan finds the marker write only in `evals/synthetic.py`, an unmarked
  copy is not synthetic), `Corpus.given` is absolute and unresolved.
- `tests/test_stage_replay_measures.py` (`truth`): SC-10.1/.2 (68 cases all have truth; truth lines equal `printed_lines`/`pages` per page; boxes known only for non-faded
  PNGs; amounts/rows), CK-TRUTH.1 (case ids, answers and PDF originals equal the CH-4 file hashes, read from `ch4.json`, which was not edited), CK-TRUTH.2, truth file determinism, read
  validation, and the pin equality test plus a whitespace-only mismatch listed with zero counts.
- `tests/stage_replay_fixtures.py`: only the stale `mark_synthetic` docstring ("until SL-02 lands").

## Notes for later slices
- `Corpus.cases()` of a corpus holding a truth-less PDF case would raise in `text_layer_mismatches` (`read_truth`); only synthetic corpora are meant for it.
- Pre-existing ruff findings in `tests/stage_replay_fixtures.py` (import order, unused `Answers`) are SL-01's and left alone.
- `plans/stage-replay-evals/progress.yaml` is modified by the orchestrator; not committed here. Pictures' boxes depend on the platform font (Linux default font vs arial.ttf), so `truth.json` of
  those cases differs between platforms; no test pins box values.
