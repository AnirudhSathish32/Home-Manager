```yaml
slice: SL-11
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 712f724
end_head: 499c1a7   # the fix commit; the handoff commit follows it
commit: 499c1a7
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_intake.py tests/test_reading_stages_static.py -q"
    exit_code: 0   # 77 passed
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_intake.py -q -k dangling  (fix reverted)"
    exit_code: 1   # 1 failed, FileExistsError from mkdir
escalations: []
```

# SL-11: fixes for code review round 2

## Changes
- `evals/intake.py`: the destination preflight in `add` now uses `os.path.lexists(corpus.case_folder(donor, id))` instead of `.exists()`.
  - Any existing directory entry, including a dangling or live symlink, refuses the bundle with `Case <id> is already in the corpus.` before the first write.
  - The write loop has no `exists()` check of its own. Its `folder.mkdir(parents=True)` (no `exist_ok`) stays the strict backstop, so I left it unchanged.

## Test added
`tests/test_donate_raw_replies_intake.py::test_sc10_a_dangling_symlink_at_a_later_cases_destination_refuses_the_whole_bundle_before_the_first_write`
- It puts a dangling symlink at the second case's folder in a fresh corpus.
- `intake.add` raises the "already in the corpus" message with no reply text.
- C-TREE and the manifest are unchanged, the bundle is not recorded, the symlink is still there, and the first and third case folders do not exist.
- After the symlink is removed, the retry takes in all cases.
- `dr.tree` skips dangling symlinks because `is_file()` is false for them. The test therefore asserts `link.is_symlink()` and the absence of the other folders separately.

## Fail without the fix
`evals/intake.py` was restored from HEAD and the new test run alone (`-k dangling`): 1 failed with `FileExistsError: [Errno 17] File exists: '.../donors/d07/cases/<id>'` raised by `mkdir`. That is the partial-import failure from CR2-1. The fix was then restored, the test passed (1 passed), and the full verification command passed.
