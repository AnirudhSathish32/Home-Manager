```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5c2071a
end_head: 205570b   # the fix commit; the handoff commit follows it
commit: 205570b
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_intake.py tests/test_donate_raw_replies_eval.py tests/test_reading_stages_static.py -q"
    exit_code: 0   # 136 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_privacy.py -q"
    exit_code: 0   # 158 passed, 2 warnings
escalations: []
```

# SL-10: fixes for code review round 1

## Changes
- `evals/intake.py`
  - `add` now refuses a manifest that lists a case id twice (`Case <id>: duplicate case; the donation file was not taken in.`). This happens in the validation loop, right after the case-id shape check and before `entries` is indexed. Every entry is therefore validated.
  - Every destination (`corpus.case_folder(donor, id).exists()`) is checked before the first write. A collision with an existing case still raises `Case <id> is already in the corpus.` (it names no reply text), and nothing has been written by then.
- `evals/corpus.py`: new `Case.reply_file(name)` that `donated_replies()` uses for every read.
  - It raises `ValueError` if `raw-replies` or the file is a symlink or junction (`os.path.isjunction`, Python 3.12+).
  - It raises `ValueError` if the resolved path leaves the case folder or is not a regular file.
  - The messages carry no path or text.
- `evals/stages/seed.py` is unchanged. `DonatedReading.replies` already turns `OSError` and `ValueError` into `SeedRefused("A donated reply is not there to read.")`, so a linked reply gives the same `missing: incompatible` as SL-08a's other refusals.
- No docs change was needed (docs/evals.md says nothing about these refusal messages).

## Tests added
`tests/test_donate_raw_replies_intake.py`
- `test_sc10_a_case_id_listed_twice_refuses_the_bundle_even_when_only_the_first_listing_is_wrong`. The first listing has page 99 and the second is valid. It uses `assert_refused`, which checks C-TREE unchanged, the bundle not recorded and the CLI path, then retries with the corrected bundle.
- `test_sc10_a_collision_with_a_case_already_in_the_corpus_refuses_the_whole_bundle_before_the_first_write`. Only the last case already exists. The tree and manifest are unchanged, the earlier cases' folders do not exist, and a corrected retry takes in all cases.

`tests/test_donate_raw_replies_eval.py`
- A symlinked reply file and a symlinked `raw-replies` directory both give `ValueError` from `donated_replies` and `SeedRefused` from seeding. The marker text of the external file is in neither the message nor any file of the throwaway library.
- A reply that is a directory is refused. This already passed before the fix, so it only pins behaviour.

## Fail without the fix
`git checkout evals/` (tests kept), then `pytest ... -k "listed_twice or collision or link or regular"`: 4 failed (both intake tests and both link tests), 1 passed (the pinning test above). The fix was then restored and the full runs above passed.

## Notes
- The eval tests check the seed level only: the artifacts of the throwaway library hold no external text. I did not add a case to the shared `journey` fixture, because its counts are asserted by existing tests. `SeedRefused` maps to `missing: incompatible` in the run exactly as for the altered-prompt case.
- The preflight only checks the folder path `donors/<donor>/cases/<id>`, as before. A case id reused under another donor is not detected, which is unchanged behaviour.
