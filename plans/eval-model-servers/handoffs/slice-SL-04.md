---
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5c84e99
end_head: eb6636c
commit: eb6636c
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_app.py -q   # 21 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_residency.py tests/test_reading_stages_unchanged.py tests/test_reading_formats.py tests/test_eval_model_servers_ch.py -q -p no:cacheprovider   # 126 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_spotting.py -q -k sc13   # 11 passed; only comments changed there"
    exit_code: 0
escalations: []
---

# SL-04 handoff: inert hooks in shared code

Commit `eb6636c`. `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it.

## Changed files
- `src/home_manager/models/model_client.py`
  - `eval_requests(template_kwargs=None, plain_servers=())`: a process-wide scope. `_eval_scope_lock` (RLock) is held for the whole block; the short `_eval_lock` guards `_eval`, the only thing readers take, so a worker never waits on the scope lock (F-09). `plain_servers` become netlocs on entry.
  - `apply_sampling` adds `payload["chat_template_kwargs"]` **last**, only when the callable returns a `dict`. A non-dict (`None`, a string) adds nothing.
  - `_record_attempt` adds `chat_template_kwargs` to `params` only when the payload has it.
  - `model_identity` skips `GET /api/v0/models/<id>` when the config's netloc is in the active scope's `plain_servers`; the fingerprint is computed as today without `details`. Outside a scope it is the old code, one indent deeper.
- `src/home_manager/models/residency.py`
  - `Emptying(openai_urls, lmstudio_urls)` with `.failure` and `.empty(work, openai_url=None)`. `empty_before(openai_urls, lmstudio_urls)` yields it, under the same two-lock pattern (`_scope_lock`, `_state_lock`).
  - `ensure_loaded` starts with the scope check, before the `_settings`, model and remote checks: an `openai` netloc calls `scope.empty(work, config.base_url)` and returns.
  - `empty` is sticky, holds `_lock`, and never reads or writes `_unsupported`. It lists each LM Studio URL in order without swallowing errors, unloads every non-embedding instance with the same `{"instance_id": ...}` POST as today, and runs `work.check()`/`report` before each unload. `Cancelled` is not a failure.
- `tests/test_eval_model_servers_app.py` (new, 21 tests).
- `tests/test_spotting.py`: comments only (the `test_sc13_1` docstring, and the comment above the SC-13.7/.8 task-run test, now cite E1). No assertion touched.

## What the tests do
- They import `tests/eval_model_servers_baseline.py` (not run as a script) and call its own capture functions (`ch5`, `app_read`, `identity_of`) on changed code, then compare with the SL-01 files. sc21_4 re-captures all of CH-5 and equals `ch5.json` whole.
- sc21_1 (app read on A and B at `CH5_PORTS` equals CH-5: bytes, files, request log), sc21_2 (two threads take turns with both scopes entered, each sees its own values, a worker sees the scope, defaults back; then app reads in the same process, and from a scope-free thread, equal CH-5), sc21_3, sc21_4 (CH-5 whole, plus `thinking`/`provider`/`chat_template_kwargs` alone → 422 in CH-5's shape, saved files and `GET` byte-identical), sc21_5 (CH-6 constants and `FAILURE_KINDS`), sc21_6 (JIT fallback on B, "relying on JIT loading", nothing sent to A), sc21_9 and sc21_10 (identity outside, after exit, inside, and from a worker thread; A and B on the fixed ports).
- Unit tests: body bytes with and without the key (`today[:-1] + b", " + key`), the callable picking per role, `params` key sets vs CH-8, emptying order across two LM Studio servers, embedding kept, B receives only its chat, failure texts for unload 500, listing 500, stopped (SC-05-V1) and no native API, sticky failure with no server asked, `_unsupported` unchanged, no attempt recorded, an `lmstudio` role keeps today's `ensure_loaded` inside the scope, and cancellation is not a failure.

## Decisions the plan did not settle
- **Failure reasons for non-HTTP errors.** The plan lists four reasons. A listing or unload reply that is not valid JSON (a non-HTTP `ValueError`) is reported as "it did not answer". A `MANAGED_MARKER` listing is "it has no load/unload API".
- **`empty(work, openai_url=None)`** takes the target URL (the plan wrote `scope.empty(work)`), so the text can name `{openai_url}`. `ensure_loaded` passes `config.base_url`; with no URL the text says "an openai server".
- **The listing calls use a `SimpleNamespace(base_url=url, model="")`** as the config, so `residency` does not import `vision`. A tailnet LM Studio URL would not be treated differently from a loopback one; the guard (FR-02) is what keeps these loopback.
- **sc21_4 uses `base.ch5()` whole** rather than `settings_and_models` alone. The capture's `get_settings` holds `loading_hint` (set because B was read first, putting it in `residency._unsupported`). A test of the settings alone cannot equal it.

## Notes for the next slices
- `case_scope` should enter `eval_requests(pick_thinking, plain_servers=openai)` then `empty_before(openai, lmstudio)`, as P5 says. `Emptying.failure` is the fixed text; `str(ValueError)` equals it, so SL-05 can use `failure[:300]` directly.
- Starting a fake server clears `residency._unsupported` (tests/model_server.py), so a test that reads B after another `ensure_loaded(B)` in the same server lifetime sees a different request log. Start fresh servers per capture, as these tests do.
- No test here asserts `owned_by`. B's `owned_by: "synthetic"` (SL-01 note) is untouched.

## Open issues
- I ran the new test file while the regression command was still running in the background; both use the fixed ports, and that run showed one failure. A clean rerun alone gave 126 passed. Run the two commands one after the other, never together.
- `docs/evals.md "Model servers"`, which my comments cite, does not exist until SL-11 (as the plan says).
- The regression command takes about 4.5 minutes (`tests/test_reading_stages_unchanged.py` dominates).
