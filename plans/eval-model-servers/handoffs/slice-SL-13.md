---
slice: SL-13
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 576b610
end_head: 996d4ea
commit: 996d4ea
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py tests/test_eval_model_servers_config.py tests/test_eval_model_servers_retries.py -q   # 223 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py -q   # 27 passed"
    exit_code: 0
  - command: "for i in 1..50: .venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k sl12_r1   # 50 x 1 passed"
    exit_code: 0
escalations: []
---

# SL-13 handoff: fixes for code review round 2

No requirement, contract value or pinned test changed. `tests/test_eval_model_servers_ch.py` and `_app.py` were not run (the orchestrator has a full run going on fixed ports). Only `evals/tasks/runner.py` and `tests/test_eval_model_servers_run.py` changed.

| R | Change | Test | Before / after |
|---|---|---|---|
| R-8 | `run_tasks` computes `loadable` (a role no chosen task uses is blanked only when it is on its own provider, or on a server other than `[server] base_url`) **before** the guard, from `config["base_url"]` (`netloc` makes the checked and configured URLs the same server), and passes it to `check_servers` instead of `called`. So every model `load_models` will load is guard-checked (alias refusal) and listing-checked on `[server] base_url`. `called` still feeds `lmstudio_servers` and `openai_servers`; decision URLs unchanged; an unused role on its own server or provider stays blanked in both and is never contacted. | `test_sl13_r8_a_transcription_only_run_refuses_...` x2 (reasoning `home-manager/reasoning`, and `unlisted-reasoner`) refuse with no `<out>` folder and no POST at the fake; `test_sl13_r8_an_unused_reasoning_role_on_its_own_server_is_still_never_contacted_nor_checked` (alias reasoning on B `openai`, transcription run succeeds, B gets no request). | first two: fail (`DID NOT RAISE`) with the runner change stashed / pass. The third passes both ways (it pins (c)). |
| R-9 | In `test_sl12_r1_...` the first thread now sets `first_done` as its last action inside `case_scope`, so the second thread can only enter after it is set. | the same test | 50 runs: 50 passed. With `case_scope` temporarily reverted to the old conditional (`nullcontext` when no `reading_format`), 5 of 5 runs failed on `assert 'spotting' == 'v7-lines'` (the intended assertion); `evals/servers.py` restored, no diff. |

## Checks on (a)-(c)
- (a) Today's config: the pinned `TODAYS_TASK_MANAGEMENT` sequence (`test_sl12_r5_...`, both tasks) still passes unchanged. Both models of today's config are used or already listed, and the added listing check adds no request that the pinned filter (`/api/v1/` paths) counts.
- (b) Refused before any folder or management POST. Message label: an alias on `[server] base_url` is refused by the guard step, which names that server `[server] base_url server <url>: '<alias>' is not a model ID...` (the existing label for anything on `base_url`, as for a used role there); an unlisted model is refused by the listing step as `reasoning server <url>: <model>: ...does not list this model ID`.
- (c) Unused role on its own server or provider: blanked in `loadable`, so neither guarded nor contacted, as in SL-12.

## Open issues
- The alias refusal on `[server] base_url` names `[server] base_url`, not the role, because the server entry takes its label from the first thing found on it. Same as for used roles before this change; I did not alter `check_servers`.
- `docs/evals.md` "Model servers" says nothing contradicting this; I did not edit docs.
