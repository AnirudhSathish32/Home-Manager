```yaml
slice: SL-11
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 34c4bc8
end_head: <this handoff's commit>
commit: <this handoff's commit>   # code, tests and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_privacy.py -q -k 'sc16 or sc24'"
    exit_code: 0   # 14 passed
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q -k 'intake or withdraw'"
    exit_code: 0   # 4 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q -k sc08"
    exit_code: 0   # 4 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_measures.py -q"
    exit_code: 0   # 366 passed (about 9 minutes)
  - command: ".venv/bin/python -m ruff check evals/intake.py tests/test_stage_replay_privacy.py"
    exit_code: 0
escalations: []
```

## What changed
- `evals/intake.py` (P12): `now()` returns aware UTC (patchable). `withdraw`:
  1. refuses with a ValueError (nothing written, no case id or path in the message) while any `results/*/run.json` has `finished_at` null and `now() - started_at < 1 h`; exactly 60 min proceeds; an unreadable `started_at` counts as recent;
  2. uses the recorded `pending_withdrawals[donor].case_ids` when there is an entry, else the donor's case ids (cases found through `case.json` plus any `cases/<id>` folder), and records `{case_ids, started_at}` in `corpus.json` before deleting anything;
  3. for every run folder (capture and replay, finished or not): removes `stages/*/<case_id>`, drops those ids' lines from `results.jsonl`, `outputs.jsonl` and `stage-measures.jsonl` (other lines keep their exact text; a file is rewritten only if a line goes), then rebuilds every run that has a `run.json`;
  4. deletes `donors/<donor>` last; then adds the donor to `withdrawn` (once), clears the pending entry (and the key when empty), saves.
  An `OSError` propagates, so the command exits 1 with the donor pending and not withdrawn; a retry finishes. A link is unlinked and never followed; a path whose real location is outside the corpus is left alone.
- `tests/test_stage_replay_privacy.py`: module fixture `withdrawing` (FX-DON, donor-a and donor-b, a capture with outputs kept, a parser replay and a reasoning replay). New tests: `sc16` 1–3, V1 (library and CLI exit code), V2, V3, retry with recorded ids when the folders are gone, no deletion through a link leaving the corpus; `sc24` 1 (capture and replay run), 2 (exact hour via patched `intake.now`, and one second short), 3, 4; `sc08_5_and_8` end to end (a replay is refused while a withdrawal is pending after a failure on the baseline's stages; after the retry the replay covers donor-b only; stage folders of a gone case, built by hand, refuse the whole replay). The sc16/sc24/sc08 tests fail on the previous `withdraw` and pass on the new one.
- `tests/test_stage_replay_replay.py` unchanged: its SC-08.5/.8 tests already pass; the end-to-end check lives in the privacy file.

## Notes for the reviewer
- SC-08.5/.8 end to end needs the failure to be in the baseline's stage folders. A failure only at the donor folder (V3) leaves the stage folders already gone, so there is nothing for a replay to refuse; the test says so by failing in the baseline's stages.
- `intake add` does not refuse a donor with a pending withdrawal (only a withdrawn one); the plan does not ask for it and I did not add it.
- A second `withdraw` after success returns 0 and changes nothing (the `withdrawn` list no longer gets a duplicate entry).
- `progress.yaml` has an uncommitted orchestrator change that this slice does not touch or stage.
