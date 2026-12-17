---
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9e5ba77
end_head: 6b8b632
commit: 6b8b632
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k \"sc04_order or sc04_b_only or sc21_2_case_scope or sc04_v or sc05_documents or sc06_documents or sc07 or sc24_empty\"   # 33 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q   # 55 passed (SL-06's 22 unchanged + 33 new)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_capture.py tests/test_residency.py -q   # 212 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py -q   # 27 passed (task runner still imports run.format_context, candidate_sampling)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py -q   # 80 passed (replay calls run_case)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py -q   # 85 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py -q   # 36 passed (CH5_PORTS, run alone)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_app.py -q   # 21 passed (CH5_PORTS, run alone)"
    exit_code: 0
escalations: []
---

# SL-07 handoff: documents runner empties LM Studio, `load_fail`, thinking, temperature

Commit `6b8b632`. `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. No existing test was edited, and `tests/eval_server_fixtures.py` is unchanged this slice. Never touched `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`: synthetic corpora and loopback doubles only.

## Changed files
- `evals/servers.py`
  - `pick_thinking(candidate)`: a callable `config -> {"enable_thinking": bool} | None`. `VisionConfig` reads `vision_thinking`; `ReasoningConfig` (so `ReviewerConfig`) reads `reasoning_thinking`; any other config, or an unset key, gives None.
  - `case_scope(candidate, lmstudio=(), openai=())`: a context manager entering, in the plan's fixed order, the candidate's `reading_format` (only when it has one), then `model_client.eval_requests(pick_thinking(candidate), plain_servers=openai)`, then `residency.empty_before(openai, lmstudio)`. It yields the `Emptying`.
  - `servers.py` cannot import `evals.run` (module doc), so `case_scope` calls `vision.reading_format` itself instead of `run.format_context`. `run.format_context` is unchanged, since the task runner still imports it (SL-08 switches it).
- `evals/run.py`
  - `run_case(..., seed=None, servers=None)`: new optional last parameter `servers = (lmstudio URLs, openai URLs)` of the whole run. Unset, it is derived from `base_url` and the one candidate (what the replay's call gets: no `openai` role, so a no-op scope). The pipeline runs inside `case_scope`. After it, `emptying.failure` set returns `("load_fail", None, {"failure": "load_fail", "error": failure[:300]}, [])`, exactly the shape of today's `load_models` failure line.
  - `run()` computes `lmstudio_servers({**config, "base_url": base_url}, candidates)` and `openai_servers(candidates)` once, before the case loop, and passes them to each `run_case`. So every LM Studio server of the run is emptied, whether or not the case's own candidate uses it (SC-04-V3, SC-24.1).
  - `candidate_sampling` adds the candidate's `temperature` when set (FR-08). The request, the in-memory attempt `params` and `candidate_sampling_of` all carry it. The judge and the top-level `sampling` keep the run's (the task runner's judge call does not use `candidate_sampling`; SL-08 re-checks).
  - `candidate_sampling_of` adds `thinking: {"vision": …, "reasoning": …}` only when some role sets it. `thinking` is deliberately not part of `candidate_sampling`, which goes into `**sampling` of the model configs (they would refuse the key).
- `evals/stages/index.py`: `Sampling.thinking: dict[str, bool | None] | None = None` and a `model_serializer(mode="wrap")` that drops `thinking` when None. An index of a config without thinking is byte-identical to today's (checked: `tests/test_stage_replay_capture.py` passes; SC-06 test asserts no `thinking` key in an unset index).
- `tests/test_eval_model_servers_run.py`: 33 new tests (the file's docstring updated). Names carry the plan's keywords: `sc04_order`, `sc04_b_only`, `sc21_2_case_scope`, `sc04_v` (V2 – V7), `sc05_documents`, `sc06_documents`, `sc07`, `sc24_empty`.

## What the tests cover
- **SC-04.3** (`emptied` fixture, `M` over c1, c2 and the text PDF c3 with every request on A and B in C-ORDER): the compressed sequence of management calls and chats equals `unload:A, chat:B, load:A, chat:A` per photo case and `chat:A` alone for the PDF; C-ORDER-EMPTY(A, B) at every B chat; `synthetic-embed` loaded throughout; A's own `native["calls"]` equals the log rebuilt from C-ORDER; A ends holding the reasoner.
- **SC-04.4, .5 (run-wide):** B's log is only `POST /v1/chat/completions`, `GET /v1/models`, `GET /api/v1/models`, never `/api/v0` or load/unload. Not vacuous: B still gets `GET /v1/models` after its first chat (the pipelines' own lookups, skipped for `/api/v0`), and A gets more than one `/api/v0/models/synthetic-reasoner` (the skip is per server). **.6:** every `stages.json` identity equals `run.json`'s.
- **SC-21.2 with the real scope:** two `case_scope`s from two threads (different format, thinking, `openai` and LM Studio sets) take turns, each sees its own values (format, per-role key, identity skip, emptying), a worker started inside sees them, and the defaults return. A second test shows a candidate with no `openai` server and no new key changes nothing.
- **SC-04-V2** (reverse mix: `load` → A vision chat → `unload` → B reasoning chat, matches `(u?lAuB)+`), **V3 with SC-24.1/.2** (A, A2 and B: both LM Studio servers empty at every B chat, A emptied though no role uses it, A never asked to `load`), **V4 and V7** (`M` then `L`: not refused, `L` sends nothing to B, `L`'s vision chat is preceded by a `load`, no A chat while its model is not loaded), **V5** (B stopped after c1: `model_connection`, attempt category `connection`, not `load_fail`, the run finishes, the summary counts it), **V6** (B answers 422: `http_422`, `model_http`, exactly one request per vision attempt, each with the key).
- **SC-05.1 – .4** (unload 500 with a 1000-character body for the first case): `load_fail`, `details` exactly `{failure, error}`, the error is a prefix of the emptying's text, ≤ 300 characters, names A's URL, holds no body, case id or model; no chat on either server between the refused unload and the next good one; the next case runs; the summary and report count one `load_fail`; `finished_at` set. **V1** (A stopped by the echo after c1: c2 is `load_fail` "it did not answer", B saw nothing), **V2** (persistent listing 500), **V3** (unload always 500, `repeat=2`: four `load_fail`, B saw none), **V5** (reverse mix, refused unload before the reasoning chat on B: that case is `load_fail`, the vision chat on A ran), **V6/V7 = SC-24.3/.4** (parametrised: closed `base_url`, and `base_url` without the native API: the guard passes, the run folder exists, every case is `load_fail` naming the `base_url`, B saw no chat).
- **SC-06 (documents):** `reasoning_thinking = false` puts `"chat_template_kwargs": {"enable_thinking": false}` on reasoning requests only, after today's keys (dropping the key gives byte for byte the unset run's body); vision bodies equal the unset run's bytes; `vision_thinking = true` sends `true`; `run.json` roles; `stages.json` `sampling.thinking = {"vision": null, "reasoning": false}`; the attempts' `params` (CH-8's key set where unset, plus the key where set); the captured `reasoning/attempt-<n>.request.json` shows it; result lines of both runs have equal key sets and no `thinking`/`chat_template_kwargs`.
- **SC-07.1 – .4, .6:** P0 (`temperature = 0`) and L (`[sampling] 0.1`) requests, `run.json` top-level and per-candidate `sampling`, result lines (CH-2's top-level keys, equal key sets, no sampling field), `stages.json` and the attempts' `params`, the dry run (P0's line shows `temperature 0`, L has no extra line), and `temperature = 2` on the wire.

## Decisions the plan did not settle
- `run_case` gets the run-wide server lists as a new optional `servers` parameter (the plan only says "`run_case` scope"). SL-08's replay and task runner should pass theirs the same way, `(lmstudio_servers(...), openai_servers(...))` of the whole run, or leave it unset for a candidate alone.
- `case_scope` duplicates `format_context`'s one line instead of importing it, to keep `servers.py` free of `evals.run`.
- `network_guard=False` everywhere, as SL-06 did (the contract's `True`): `install_network_guard` is a permanent `sys.addaudithook` for the whole pytest process, and `tests/test_stage_replay_replay.py:1199` only runs with it by monkeypatching the installer. What SL-07 tests is the emptying, not the socket hook.
- SC-05-V2 uses a persistent listing fault (`once=False`), not a single one: the first `GET /api/v1/models` is the guard's own probe, which would use it up, and `load_models` swallows a 500. So every case is `load_fail`, not one.
- SC-05-V5 starts A with only `synthetic-embed` loaded, so the first unload is the emptying before the reasoning chat on B (not `ensure_loaded`'s own unload of the other model).
- SC-05-V1 and SC-04-V5 stop A / B from the runner's `echo` callback after case 1's line.
- Cases still end in extraction failures where the reasoning reply is the double's default; the tests assert `status != "load_fail"` and failure not in `load_fail`/`model_connection` for "ran normally", as SL-06's do.

## Not here (other slices)
- The `report.md` half of SC-07.4 (the candidate's temperature in the report) is SL-10. SC-04-V1, SC-04.8, SC-05-V4/V8, SC-07.5, SC-24.7/.8 and the replay/task `load_fail` are SL-08. SC-24.8 (dry-run emptying lines for A and A2) is not in SL-07's list; the lines are SL-05's.
- `evals/tasks/runner.py` and `evals/replay.py` are untouched. The task runner's `candidate_sampling(candidate, sampling)` call (`runner.py:60`) now picks up a candidate `temperature` automatically; SL-08 should confirm the judge call keeps the run's value.

## Open issues
- Timing: the new tests take about 49 s; the whole `test_eval_model_servers_run.py` about 70 s; the regression command about 4 m 53 s. `test_eval_model_servers_ch.py` and `test_eval_model_servers_app.py` use `CH5_PORTS`: I ran them one at a time.
- Not run: the full suite (the orchestrator's).
