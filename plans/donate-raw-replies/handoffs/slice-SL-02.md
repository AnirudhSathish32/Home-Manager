```yaml
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 4cd1e59
end_head: 6db8ed5          # the slice commit; the handoff commit follows it (see git log)
commit: 6db8ed5
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_docs.py -q"
    exit_code: 0           # 6 passed
  - command: ".venv/bin/python -m pytest --collect-only -q tests/test_donate_raw_replies_docs.py"
    exit_code: 0           # 6 tests collected; lists test_sc08_the_real_consent_form_has_the_bullet_and_the_date
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_docs.py -q"
    exit_code: 0           # 18 passed
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_docs.py tests/test_stage_replay_docs.py -q"
    exit_code: 0           # 24 passed
  - command: ".venv/bin/python -m ruff check tests/test_donate_raw_replies_docs.py"
    exit_code: 0
escalations: []
```

# SL-02 handoff: consent bullet, retention date, FR-09 doc test

## What was done
No `src/` or `evals/` change. Committed as 6db8ed5:
- `docs/donation-consent.md`: "The file contains" list gains the OD-3 bullet verbatim, after "What Home Manager read". The retention bullet reads "until **two years after the date you sign below**, then I delete them unless you agree to keep them longer." (OD-2). No `[date` is left.
- `docs/evals.md:5-6`: dropped "fill in its retention date before using it."
- `docs/open-work.md`: dropped the "Donation consent" item (was :196).
- New `tests/test_donate_raw_replies_docs.py` (6 tests, no mark/skip/xfail):
  - pure `consent_problems(text)`, which returns one entry per problem: bullet missing from the list, `[date` present, or (only when there is no `[date`) retention line not as decided.
  - real-file test and a second one checking the bullet count (1), no `[date`, and exactly one retention line.
  - 3 negatives on in-memory copies, each giving exactly one problem: bullet removed; `[date, e.g. two years from today]` restored; bullet moved to "What it's used for".
  - SC-08.4: an AST scan of the test module finds no `mark`/`skip`/`skipif`/`xfail`/`importorskip`/`lmstudio`, and a subprocess `pytest --collect-only -q` of the file exits 0 and lists the consent test.

## Notes for the orchestrator
- "The file contains" is a bold paragraph line in the form, not a Markdown heading, so the checker takes the bullet list that follows the line `The file contains:` (a bullet elsewhere counts as "outside").
- The plan's SL-02 row drops only the "Donation consent" item from `docs/open-work.md`. SC-08.5 / FR-08 also says to drop item 4 (the `donate-raw-replies` entry) there, and the plan puts that, with the "Items 3 and 4 are built" intro edit that `tests/test_stage_replay_docs.py:174` reads, in the docs slice. I did not touch item 4. So SC-08.5 is not yet fully met.
- `plans/donate-raw-replies/progress.yaml` was already modified in the working tree (by the orchestrator); I did not stage or commit it.
- Only targeted tests were run, not the full suite.

## Open issues
None.
