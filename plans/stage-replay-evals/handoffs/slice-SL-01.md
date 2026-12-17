```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 53e78a9
end_head: 6be83eb
commit: 6be83eb
checks:
  - command: ".venv/bin/python -I tests/stage_replay_baseline.py"
    exit_code: 0          # ran twice; each run captures twice and refuses on any difference, so the strip/mask rules are deterministic
  - command: "git diff --quiet 133d526 -- evals src"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q -k \"dry_run or synthetic_corpus\""
    exit_code: 0          # 3 passed, 58 deselected
  - command: "git diff --quiet 133d526 HEAD -- evals src tests   (precondition, before starting)"
    exit_code: 0
escalations: []
```

## What changed (all new files, no `evals/` or `src/` change)
- `tests/stage_replay_fixtures.py`: FX-SYN (`make_synthetic`, adds the `synthetic` marker to `corpus.json` only while `evals.synthetic` does not write it yet), FX-SUB (`sub_ids`, `make_sub`), FX-DON (`make_donated`, `FixedSplit`), FX-NOMARK (`make_nomark`), FX-REG/FX-MX/FX-SC3 (`add_regions`, `add_mx`, `add_sc3`, `sc3_valid_replies`, `cap_f_cases`), FX-PDF-E (`make_pdf_e`), FX-STUB helpers (`vision_reply`, `spans_reply`, `stub_outputs`, `reasoning_outputs`, `donated_outputs`, `config_for`), FX-MARK (`marker`, `markers_in`, `seed_marked`), C-TREE (`tree`), the strip/mask rules (`stripped`, `strip_lines`, `strip_summary`, `mask_report`, `mask_ids`) and `recording_model()` (a context manager: `model_server.ModelServer` is swapped only while `start_model_server` runs, so `tests/model_server.py` is untouched; `state["raw_requests"]` is a list of `(path, raw bytes)` per POST).
- `tests/stage_replay_baseline.py`: writes CH-1..CH-4 to `tests/stage_replay_data/ch/{ch1,ch2,ch3,ch4}.json`. It captures twice and refuses to write if the two differ, and refuses to overwrite a file whose content differs (never regenerated).
- CH-1: FX-DON plain and keep-outputs run folders (file names, stripped `results.jsonl`/`summary.json`/`outputs.jsonl`, masked `report.md`). Case ids of FX-DON are random (uuid in the app's donation export), so they are masked `<case-N>`.
- CH-2: the 24 aligned text-PDF cases of FX-SYN: per-case `details` reader counts, plus the old-vs-new statement reader section of `report.md`.
- CH-3: dry-run echo lines on FX-SYN, plain and with `formats=["v7-lines","spans"]` (port masked).
- CH-4: the five `tests/test_evals.py` pins (re-verified against `documents()` before writing), the 68 case ids, and per-case sha256 of `answers.json`, `stubs.json` and PDF originals.

## Deviations and notes for the orchestrator
1. **FX-SUB has no multi-page `scan` statement**: `evals.synthetic` draws every image as one page (`pages()`), so none exists. `sub_ids` takes the first non-aligned multi-page `native_pdf` statement for that slot and a different non-aligned `native_pdf` (a receipt) for the last slot. The multi-page image pages the contract wants are covered by FX-SC3 (3 scanned pages) and FX-MX. This changes FX-SUB's composition, not any requirement.
2. **`details` key names**: the contract names the readers by function (`receipt_table_readers`, `investment_table_readers`, `receipt_readers`); `evals/run.py` writes them as `receipt_tables`, `investment_tables`, `receipt_rows`. CH-2 stores the real keys.
3. **PNG bytes are not hashed in CH-4**: PIL falls back to a different font on Linux and Windows, so a PNG original's bytes differ by platform. PDFs and answer files are hashed.
4. **No `.gitattributes` entry** for `tests/stage_replay_data` (the reading-stages data has one, commit ee437c6); the file list for SL-01 does not include it. The CH files are JSON with `\n` escapes inside strings, so a CRLF checkout still parses to the same values, but a byte-level `git diff` check on Windows could differ. Consider adding `tests/stage_replay_data/** -text` in a later slice or by the orchestrator.
5. FX-STUB covers vision/spans replies for synthetic cases and the full ordered replies for FX-DON's one test case. A "valid reasoning reply reproducing a synthetic case's answers" is not built here (the reasoning request order differs per document type); the slices that need it (SL-04 onward) can use `state["by_schema"]` or extend `stage_replay_fixtures.py`.
6. The handoff file itself is untracked (not in the commit). `plans/stage-replay-evals/progress.yaml` was already modified by the orchestrator and was left out of the commit.
7. The app prints extraction tracebacks to stderr during the CH-2 run (default stub reply is vision-shaped, so reasoning fails; statuses are `extract_failed`, readers still count). Expected, harmless.
