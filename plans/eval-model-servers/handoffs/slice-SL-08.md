---
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 0f930d5
end_head: 9f0977a
commit: 9f0977a
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k \"tasks or replay or sc20 or sc24_decision\"   # 32 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q   # 87 passed (SL-06's and SL-07's 55 unchanged + 32 new)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py tests/test_stage_replay_replay.py -q   # test_eval_tasks 27 passed; test_stage_replay_replay 80 passed (run apart)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py tests/test_receipt_layout_task.py tests/test_spotting.py tests/test_eval_model_servers_config.py -q   # 490 passed (other users of run_tasks / run_one)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q   # 61 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py -q   # 36 passed (CH5_PORTS, run alone)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_app.py -q   # 21 passed (CH5_PORTS, run alone)"
    exit_code: 0
escalations: []
---

# SL-08 handoff: task suite and reasoning replay

Commit `9f0977a` (code and tests). `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. No existing test was edited. `evals/judge.py` is unchanged: it already builds its config from the run's `sampling` and `[server] base_url`, so the judge keeps the run's temperature and goes to A (checked by the tests). `tests/eval_server_fixtures.py` is unchanged. Never touched `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`: synthetic corpora and loopback doubles only.

## Changed files
- `evals/tasks/runner.py`
  - **Guard.** `check_servers(config, called, judge, decision_urls, probe, check=check_server)` replaces the single `check_server` plus the `check_connection` loop. `called` is the candidates with the roles no chosen task uses blanked, so an unused role's model and server are neither checked nor contacted, as before. `decision_urls` is every candidate's `decision_url`, only when a chosen task has the `decision` role. After it, each decision model gets the role-alias check (`check_server(url, [model], probe=False)`) and one on `[server] base_url` is listed there, as every model of `[server] base_url` was before. The judge-is-a-candidate refusal is unchanged and still comes first.
  - `task_config` uses `role_url` per role (reviewer tasks are the reasoning role); the decision config is unchanged.
  - `run_one(module, case, config, candidate=None, servers=None)` runs in `servers.case_scope` in place of `format_context`. When the scope's `emptying.failure` is set it returns `load_fail_fields(failure[:300])`. `servers` unset gives `((), ())`, a no-op for the existing callers.
  - `load_fail_fields(error)`: the load-fail result fields the loop built inline, now shared with `run_one`.
  - `run.json` candidate entries: `{**candidate, prompt_version?, roles, sampling, identity}`. `identity.<role>` comes from `servers.identity(*role_server(...), model)` for `vision` and `reasoning`; a decision model keeps `identity(decision_url, model)`.
  - The run's `lmstudio` and `openai` server lists are computed once (`lmstudio_servers(..., called, calls_decisions="decision" in roles)`, `openai_servers(called)`) and passed to every `run_one`.
  - `load_models` now gets `called`, so only the chosen roles' models are loaded.
- `evals/replay.py`
  - **Guard:** `check_servers(config, config["candidates"], probe=probe, check=check_server)`; refusals read `reasoning server <url>: …`.
  - `described_pair(...)` builds each replay `run.json` entry. It drops the baseline's `roles`, `sampling`, `temperature`, `reasoning_url`, `reasoning_provider` and `reasoning_thinking`, and takes those from the replay candidate: its own keys under their names (`REPLAY_KEYS`), `roles.reasoning` from its server, `sampling = candidate_run_sampling`, and `identity.reasoning` from `servers.identity` on its own server. `roles.vision` is the baseline's `roles.vision`, or `{url: <baseline base_url>, provider: "lmstudio", thinking: null}` for a baseline from before the feature (only when the baseline entry names a vision model).
  - `reasoning_replay` computes the requests' sampling per candidate (`candidate_sampling`), and the index's `sampled` per candidate (`candidate_sampling_of`, which adds `thinking` when set). `reasoning_case` takes `sampled` and `servers` in place of building `sampled` from `sampling`.
  - `reasoning_case` passes the candidate's role keys (`REPLAY_KEYS` it sets) to `run_case`, and `servers = (lmstudio_servers(...), openai_servers(...))` of the whole replay. A `run_case` `load_fail` goes through the normal line path: status `load_fail`, details `{failure, error}`, the capture finished with that status.
- `tests/test_eval_model_servers_run.py`: 32 new tests (names carry the plan's keywords: `sc01_tasks`, `sc03_tasks`, `sc04_tasks`, `sc04_judge_tasks`, `sc07_judge_tasks`, `sc05_tasks`, `sc06_tasks`, `sc24_decision`, `sc20`, `sc05_replay`); the file docstring updated.

## What the tests cover
- **SC-01.2 – .4 (tasks):** a task run of FX-CFG-TODAY on A: `run.json` equals CH-2's `tasks` less `roles` and `sampling` per candidate (both asserted: lmstudio on the run's URL, `thinking` null, identity `vision` only), files, report, result lines and key sets equal CH-2; request bodies equal CH-4 `tasks_v7_lines` (image digest masked), no `chat_template_kwargs`, temperature 0.1.
- **SC-03.4, .5, .6:** vision URL on the relay port and a model unlisted on its own server (`run_tasks` and `python -m evals.tasks`), the relay-marked listing, and a decision URL on the relay port beside valid role servers. Each names the role server, creates no `<out>` folder and sends no POST. A config whose decision model is not called by the chosen tasks (`transcription` only) is not refused and A3 is never contacted.
- **SC-04-V1 with SC-04.8** (one run of `M`, `transcription,receipt_layout,describe`, 1 case each, `--judge synthetic-judge`): lines `ok`, never `load_fail`; every image chat on B is a spotting request, every other chat on A; B's chat count equals the vision attempts and A's non-judge chats equal `describe`'s attempts (the judge's attempt is `unattributed`); C-ORDER-EMPTY(A, B); C-B-ONLY(B), with B's one `GET /v1/models` of the identity step and A still getting `/api/v0/models/synthetic-reasoner`; `run.json` roles, sampling and per-role identity (B's `unknown` fields and `reported`, A's `Q4_K_M`). The judge test first asserts a `synthetic-judge` chat reached A, then the one `judge/synthetic-judge.jsonl` line, no judge chat on B, and the run-wide 0.1 on each.
- **SC-07.5:** `P0` (temperature 0) and `L`, `transcription,describe`, judged: the judge file has a line per candidate's `describe`; P0's task requests (describe included) carry 0, L's 0.1, every judge request 0.1; the in-memory attempts agree (the judge's are `unattributed` with 0.1).
- **SC-05-V4:** unload always 500 (`transcription`, 2 cases x repeat 2): four `load_fail` lines with today's load-fail fields, `error` ≤ 300 naming A, no server body or case id; B saw no chat; finished, counted in the report. A once-fault: the first case is `load_fail`, the next runs. `[server] base_url` closed or without the native API: every case `load_fail`, B saw no chat.
- **SC-06 (task half):** `T` (vision on B, `vision_thinking = false`) and `U` in one run: each T body is U's plus exactly the key (byte for byte), U's equals CH-4's transcription body but for the model, `vision_thinking = true` on A, `reasoning_thinking = false` only on the reasoning requests of `describe`, `run.json` roles with `thinking`, the attempts' `params` key sets (CH-8's, plus the key), result lines with equal key sets and no `thinking`/`chat_template_kwargs`.
- **SC-24.7:** `transcription,decisions` with an `lmstudio` decision model on A3: C-ORDER-EMPTY(A, A3, B), A3's model unloaded; `transcription` alone: C-ORDER holds no request on A3.
- **SC-20, SC-05-V8:** FX-SUB captured on A (`L`), then a reasoning replay with `R` (reasoning on B `openai`, thinking off, temperature 0): every reasoning chat on B, A empty at each, C-B-ONLY(B), every B body carries the key and temperature 0, the replay `run.json` entry's keys (own keys under their names, `roles` with vision from the baseline and reasoning on B, `sampling` temperature 0, B's identity with `quantization: unknown`, no `/api/v0` to B), the stage indexes' `sampling.thinking = {vision: null, reasoning: false}`; a plain candidate runs as today (run-wide sampling recorded, no key sent). **V2:** relay port refused before the replay folder exists, no POST. **V1/V8:** unload 500, persistent (both cases `load_fail`, B saw no chat) and once (later case runs).

## Decisions the plan did not settle
- `check_servers` takes decision URLs only (no models), so the decision model's alias check and its listing on `[server] base_url` stay in the runner (above). A decision model on another server is checked as before (guard, no listing).
- The runner guards, loads and empties only the roles the chosen tasks use (`called`). Otherwise a vision-only run would contact an unused reasoning role's server unchecked (the relay port, for example). `load_models` loses today's loading of an unused role's model: this changes only which models LM Studio loads, no request of a result.
- `run_one` takes `servers` as a new optional last parameter, as `run_case` does (SL-07).
- The replay's `roles.vision` is only written when the baseline entry names a vision model.
- SC-04-V1's task list is the plan's three tasks (no reviewer task). B's vision chat count is compared with the `transcription` and `receipt_layout` attempts.
- SC-05-V4 uses the `transcription` task alone: with `describe` (reasoning on A, `lmstudio`) no request goes to an `openai` server, so nothing is emptied and it does not fail.
- `network_guard=False` throughout, as SL-06 and SL-07 (`install_network_guard` is a process-wide audit hook).
- SC-04.5's "pipelines' identity lookups" clause: the task functions make none after the chat (only the documents pipeline does), so the test checks the run's own identity step (B: `GET /v1/models` only) and A's `/api/v0`.

## Open issues
- **Pre-existing bug, not fixed (outside my files):** `evals/tasks/receipt_layout.py` `sums()` only sets `reported["passed"]` inside the loop over graded lines, so `reading_table` raises `KeyError: 'passed'` in `report.md` when every `receipt_layout` line of a candidate is not graded, `load_fail` included (a `load_models` failure on today's code is the same). With SC-05-V4 on `receipt_layout` the run crashes in `rebuild`. I tested V4 with `transcription` instead. Whoever owns the `receipt_layout` report (SL-09/SL-10) should make `sums` return `passed` (and `pieces`, `unusable`) as 0.
- A reasoning replay's report counts a `load_fail` case in "Scored" (`sent = runs - not_scored`, `evals/report.py:972`); SL-10 may want it separate.
- Not run: the full suite (the orchestrator's). Timing: the new tests take about 31 s; the file about 100 s; `test_stage_replay_replay.py` about 2 m 20 s; `test_evals.py` about 2 m.
