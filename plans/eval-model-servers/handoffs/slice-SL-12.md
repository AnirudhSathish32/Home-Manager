---
slice: SL-12
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: dfa94ab
end_head: dc780be
commit: dc780be
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py tests/test_eval_model_servers_run.py tests/test_eval_model_servers_report.py tests/test_eval_model_servers_docs.py tests/test_eval_model_servers_retries.py tests/test_spotting.py tests/test_spotting_stages.py   # 373 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py   # 36 passed (alone)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_app.py   # 21 passed (alone)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_reading_formats.py tests/test_reading_stages_static.py tests/test_reading_stages_unchanged.py tests/test_residency.py tests/test_evals.py tests/test_eval_tasks.py tests/test_shared_page.py   # 296 passed"
    exit_code: 0
escalations: []
---

# SL-12 handoff: fixes for code review round 1

Each fix has one regression test that failed on START_HEAD's code (the fix stashed) and passes now. No requirement, contract value or plan contract changed; `vision.py` was not touched.

| R | Change | Regression test | Before / after |
|---|---|---|---|
| R-1 | `evals/servers.py` `case_scope` always enters `reading_format(candidate.get("reading_format") or DEFAULT_FORMAT)` (vision's own constant; `nullcontext` import dropped). No runner wraps `case_scope` in an outer format scope (`run.format_context` is unused, `--formats` variants carry `reading_format` on the candidate dict), so the default cannot override a variant. | `test_sl12_r1_a_default_format_case_never_reads_a_spotting_case_format_while_that_one_waits_for_the_request_lock` (tests/test_eval_model_servers_run.py, before `run_threads`). An `eval_requests` wrapper sets an event when the spotting thread reaches the request lock; the default case reads `active_format()` after that event (bounded 1 s wait, which times out after the fix). | fail (first case read `spotting`) / pass |
| R-2 | `residency.empty_for(config, work)`: empties the scope's LM Studio servers when a scope names `config`'s server as `openai`; a no-op (no request) otherwise. `request_completion` calls it before every retry exchange (`attempt > 0`), covering budget and structured-output retries. The first exchange is still `ensure_loaded`, so outside a scope the request sequence is unchanged. | `tests/test_eval_model_servers_retries.py` (new file): A gets a model loaded between B's truncated reply and its retry, and the order log must show unload(reasoner) < chat 1 < unload(vision) < chat 2; plus an unscoped run pinned to GET listing, chat, chat with `empty_for` a no-op. | first fail (second unload missing) / pass; second is a characterization that passes both ways |
| R-3 | `evals/run.py` `server_settings`: `reading_format` and `*_provider` need a string before the membership test. Checked url (already `isinstance`), thinking (`isinstance bool`), temperature (`isinstance` number): no other key had the problem. | `test_sl12_r3_...` in tests/test_eval_model_servers_config.py: 8 keys x array, table, `[]`, `[1, 2]` (32 cases). | `reading_format` cases fail with `TypeError: unhashable type` / all pass |
| R-4 | `format_parsers._spotting_box`: tokens must be digits, leading zeros are dropped, then more than 4 digits or `> 1000` is `None` before `int` sees it. Leading zeros still read as the number, even past 4,300 of them. | `test_sl12_r4_...` x3 in tests/test_spotting.py (5 and 5,000 digit tokens; a 5,002-digit zero-padded token that still reads as 10). | 5,000-digit and zero-padded cases fail with the `int` digit-limit ValueError / pass |
| R-5 | `evals/tasks/runner.py`: `load_models` now gets `loadable`, not `called`. A role no chosen task uses is blanked only when it is on its own provider (not `lmstudio`) or on a server other than `[server] base_url`; a role on `[server] base_url` keeps its model, so today's config loads both models as at b13610d. `called` still feeds the guard, `lmstudio_servers` and `openai_servers`. | `test_sl12_r5_...` x2 (`transcription`, `receipt_layout`) in tests/test_eval_model_servers_run.py: today's example config on a fake LM Studio, `limit 1`, management sequence pinned as `GET, GET, unload, load, GET, unload, load, GET, unload, load` (`/api/v1/models...`). I ran the same scenario on a b13610d worktree and got that exact list for both tasks. | fail (5 entries, the reasoning model never loaded) / pass |
| R-6 | `evals/tasks/report.py` `markdown`: after the leaderboard note, one `<name>: Temperature: <t> (this candidate's own; the run's is <r>).` line per candidate where `report.temperature_note` is not None (the documents report's note, reused). Nothing otherwise. | `test_sl12_r6_...` in tests/test_eval_model_servers_report.py: X at 0, L unset, E at the run's own 0.1; only X is named, once. | fail (no line) / pass |
| R-7 | `docs/evals.md` "Model servers": "The dry run of `python -m evals.run` and of `python -m evals.tasks` says which servers will be emptied; `python -m evals.replay --dry-run` prints no server line." No heading changed. | `tests/test_eval_model_servers_docs.py` does not pin the old sentence and still passes (25). | n/a |

## Open issues
- Ruff reports 11 findings in the touched files (mostly import-sort I001, one UP031, one unused import in tests/test_spotting.py). 10 of them are on START_HEAD too (the 11th is an import-order finding in one of the touched test files); I did not reformat anything.
- R-1's regression test ends with a bounded `Event.wait(1)` that times out on the fixed code (the spotting thread cannot reach the request lock). It is an event, not a sleep, but costs one second per run.
- R-2 covers `request_completion` only. `request_json` has no retry loop, so nothing else needed the hook.
