```yaml
slice: SL-02
result: stopped_p6_truth_check_failed      # STOP per the plan (P6): reported to the orchestrator/human, not worked around
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 4548da5
end_head: 4548da5
commit: null                                # nothing committed: the diff is preserved uncommitted in the checkout
checks:
  - command: ".venv/bin/python /tmp/sl02/stop_check.py /tmp/sl02/corpus   (P6 STOP check: pdf_reader.worker on each of the 30 synthetic text-PDF originals vs truth.json lines)"
    exit_code: 0                            # the script ran; its result is the failure below: 29 of 30 cases equal, 1 case differs
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q -k \"synthetic_corpus or dry_run\"   (with the uncommitted diff)"
    exit_code: 0                            # 3 passed, 58 deselected; CH-4 pins unaffected so far
  - command: "slice targeted tests (test_stage_replay_privacy.py -k 'marker or intake', test_stage_replay_measures.py -k truth) and the regression command"
    exit_code: null                         # NOT run: the tests were not written, because the STOP check failed first
escalations:
  - "P6 text-PDF truth STOP check fails for 1 of the 30 synthetic text-PDF cases (case f2ecd79187d36774, bank_statement, the first aligned statement, 'known2' two-line heading). Needs a human decision."
```

## The STOP check failure (evidence)
Method: `evals.synthetic.create` into a temp folder (with the new `truth.json` files), then for every `original.pdf` case run `pdf_reader.worker` in a temp folder and
compare each page's `text.splitlines()` (what `complete_pdf` turns into the reading's lines for an `embedded_text` page) with the page's truth lines.
All 30 pages are `embedded_text`. 29 cases are line-for-line equal to truth. One is not:

- Case `f2ecd79187d36774` (bank statement, tag `aligned`, created by `aligned_statement(37, "bank", signs="inout", heading="known2", …)`): its two-line column heading is printed as
  items at two baselines (y=708: `Deposits/`, `Withdrawals/`, `Ending daily`; y=696: `Date`, `Transaction`, `Additions`, `Subtractions`, `balance`).
  - Truth (printed lines, items grouped by equal y, highest first, x order): 2 heading lines, `Deposits/ Withdrawals/ Ending daily` then `Date Transaction Additions Subtractions balance`.
  - The extraction gives 7 heading lines in this order: `Date Transaction`, `Deposits/`, `Additions`, `Withdrawals/`, `Subtractions`, `Ending daily`, `balance` (32 lines against 27 in truth; every other line is equal).
  - `layout_grading.grade_reading(expected_rows(truth page), extraction lines)` for that page: `missing: 2, extra: 7, out_of_order: 0, split: 0, merged: 0, cer: 0.1759`. For the other 29 cases (all pages) the same call gives zero missing, extra, out-of-order, split and merged.
- Cause (read from the code, not measured further): pdfium's `get_text_bounded` groups text by what it finds on one baseline within a tolerance and follows stream order, so the cells of a two-line heading whose items sit 12 pt apart come out per cell, not per printed line. The app's heading logic reads this through layout words, not through these lines, so this is a property of the line extraction, not a bug in the generator.

Why this blocks: plan P6 says FR-19's boundary counts and SC-13.2 depend on a zero-error extraction against truth, and "a failure there is brought to the human, not worked around".
I did not change `printed_lines` (e.g. to mimic pdfium's grouping) or the case list to make it pass.

Options for the human/orchestrator (not chosen by me):
1. Define truth for layout PDFs as the printed lines **as the app's extraction sees them** for such pages (breaks "truth = what is printed"; makes FR-19's `pdf_extraction` boundary blind to this case).
2. Keep truth as printed lines and accept that this one case counts reader errors at `pdf_extraction` (then SC-13.2 and the "zero reader errors" statements in P6/test contract must be amended to name `f2ecd79187d36774` as the known exception; tests assert the 2 missing / 7 extra).
3. Change the generator for that case so its heading items share a baseline (changes the case's PDF bytes and likely its id — violates CH-4/FR-15 "case ids, originals unchanged"; not recommended).

## What is in the working tree (uncommitted; usable once the decision is made)
- `evals/stages/__init__.py` (new), `evals/stages/truth.py` (new): `printed_lines(page)`, `truth_page`, `truth_of`, `read_truth(case|folder)`, `expected_rows(page)`, `known_boxes(page)`. Amounts are `layout_grading.parse_amounts(text)` (the one money rule the grader uses), signed minor units, two-decimal only (a JPY line with no decimals has `amounts: []`).
- `evals/corpus.py`: `Corpus.given` (absolute, unresolved path as given), `Corpus.synthetic` (`manifest().get("synthetic") is True`), docstring line.
- `evals/synthetic.py`: `drawing_font()` (extracted from `draw`, same font; PNG bytes unchanged), `truth_file(document)`, `write_case` writes `truth.json` last with no rng use; `create(root)` refuses an existing `corpus.json` without the marker (`ValueError("… is not a synthetic corpus …")`) before any write, and writes `"synthetic": True` into a new corpus's `corpus.json` (the only writer of the marker). Boxes: non-faded PNG cases, `ImageDraw.textbbox((48, 48 + 52·i), text, font=drawing_font())`, in the picture's own pixels (platform-dependent: arial.ttf vs the PIL default font, so `truth.json` bytes with boxes differ between Windows and Linux; CH-4 does not hash truth files).
- `evals/intake.py`: `SYNTHETIC_DONOR`; `add` refuses a marked corpus ("This is the synthetic corpus; donations go into their own corpus.") and donor `synthetic` (from `--donor` or the bundle), both before any write.
- Not done: tests in `tests/test_stage_replay_privacy.py` (`marker`, `intake`) and `tests/test_stage_replay_measures.py` (`truth`), because the STOP check failed first; `tests/stage_replay_fixtures.py` `mark_synthetic` still works unchanged (it does nothing once the marker exists), and `make_synthetic`'s docstring about "until SL-02 lands" is now stale (not edited).
- Check script (outside the repo): `/tmp/sl02/stop_check.py`; corpus `/tmp/sl02/corpus` (synthetic only).

## Notes
- `plans/stage-replay-evals/progress.yaml` shows as modified; that was the orchestrator's change and was left alone.
- This handoff file is untracked.
