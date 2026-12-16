---
slice: fix-E3
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: fb7a030
end_head: d9c7eef2aab4f267cf05f0c3f0acaf00f39efc32
commit: d9c7eef2aab4f267cf05f0c3f0acaf00f39efc32
changed_files:
  - tests/test_reading_stages_static.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q   # 20 passed (test_ck_static_5 now passes)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_reading_formats.py -q   # 40 passed"
    exit_code: 0
  - command: "strictness proof (scratch edits of tests/test_reading_formats.py, restored byte-identical with cmp after each): pytest tests/test_reading_stages_static.py -q -k ck_static_5"
    exit_code: 0   # each mutation made the guard fail as required; the restored file passes
escalations: []
---

# fix-E3: guard entry for `tests/test_reading_formats.py`

Spec FR-20 (G-12) and test-contract SC-21.8 ("Round 7, amendment E3") allow an additive edit to `tests/test_reading_formats.py`.
`test_ck_static_5` failed because that file was not in `EDITED_TESTS`.

## Change (only `tests/test_reading_stages_static.py`)
- `EDITED_TESTS` gains `tests/test_reading_formats.py` with a reason citing eval-model-servers FR-20 (G-12, E3).
- New constant `SPOTTING_ADDITIONS = (", spotting", ', "spotting": "receipt-vision-spotting-1"')`.
- A special-case rule in the loop (after the `test_table_finder_sites.py` one) requires:
  - the file has the same line count as its base and exactly two removed and two added lines;
  - removing one `SPOTTING_ADDITIONS` entry from each added line gives back the removed lines exactly;
  - each of the two added lines holds one addition.
- The test's docstring mentions the new entry. Existing entries and rules are unchanged.

## Strictness proof (scratch edits, never committed)
Each mutation of `tests/test_reading_formats.py` made `test_ck_static_5` fail; the file was restored with `cmp` identical afterwards:
- An extra changed assert (`... == "v7-lines" and True`): fails ("only the two `spotting` lines change").
- The pin changed further (`receipt-vision-spotting-2`): fails ("a changed line may only gain `spotting`").
- An extra added line (`# extra`): fails ("only the two `spotting` lines change").
- The restored file: passes. `git status` showed only `tests/test_reading_stages_static.py` modified.

## Open issues
None. Not run (by instruction): the full suite.
