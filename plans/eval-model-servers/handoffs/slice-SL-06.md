---
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 8bd0615
end_head: 4b996dd
commit: 4b996dd
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k \"sc01_documents or sc03_documents or sc04_routing or sc24_guard\"   # 22 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_capture.py tests/test_eval_model_servers_ch.py -q   # 239 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py tests/test_eval_model_servers_config.py -q   # 107 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_tasks.py tests/test_stage_replay_replay.py -q   # 107 passed (the task runner and replay still import evals.run.identity)"
    exit_code: 0
escalations: []
---

# SL-06 handoff: documents runner guard, routing and `run.json`

Commit `4b996dd`. `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. No existing test was edited. `evals/stages/capture.py` is unchanged: the run's `identity` already reaches `CaseCapture`, and a test checks it.

## Changed files
- `evals/servers.py`
  - `check_servers(config, candidates, judge="", decision_urls=(), probe=True, check=check_server)`. It builds one entry per distinct server (by `host:port`): `[server] base_url` first, with the judge's model if any, then each role server of each candidate, then each decision URL. Next, `check` (the guard) runs once per server with that server's own models. Last, `check_connection` runs per (server, model). It returns the checked `[server] base_url`.
    - A refusal reads `<label> server <url>: …` (label `vision`, `reasoning`, `decision` or `[server] base_url`; an unlisted model reads `<role> server <url>: <model>: <problem>`). `GuardError` stays `GuardError` and the listing `ValueError` stays `ValueError`. The text holds no case id.
    - `[server] base_url` goes through the guard even when no role uses it, and is asked for no model unless a role (or the judge) uses it.
  - `identity(url, provider, model)`.
    - `lmstudio`: today's identity keys (the old body of `evals.run.identity`).
    - `openai`: `model_identity` inside `eval_requests(plain_servers=[url])`, so no `/api/v0`. It returns `{model, fingerprint, quantization, architecture, context_length, reported}`. `quantization` is `meta.ftype` and `context_length` is `meta.n_ctx` when each is valid, else `"unknown"`. `architecture` is always `"unknown"`. `reported` is the listing entry minus `VOLATILE_METADATA`.
  - `roles_entry(candidate, base_url)` gives `{role: {url, provider, thinking}}` for the roles that name a model.
- `evals/run.py`
  - `run()` calls `check_servers(config, config["candidates"], probe=probe, check=check_server)` in place of the single `check_server` plus the `check_connection` loop. This is before any folder is made. The `check=check_server` argument keeps `evals.run.check_server` the live guard, because `tests/test_evals.py:1355` and the SL-05 config tests monkeypatch it.
  - `pipeline` configures vision and reasoning on `role_url(candidate, role, base_url)`.
  - `load_models` loads only `lmstudio` roles, each on its own URL. An `openai` role is not loaded.
  - The `run.json` candidate entry is `{**candidate, prompt_version, roles, sampling, identity}`.
    - `identity` comes from `candidate_roles_identity`, per role server.
    - `sampling` comes from `candidate_run_sampling`: `effective_sampling` of the run's sampling with the candidate's `temperature` applied.
  - `evals.run.identity(base_url, model)` stays as a thin wrapper over `servers.identity(…, "lmstudio", …)`; the task runner and the replay still import it.
  - Imports: `check_connection` and `model_identity` dropped (unused now).
- `tests/eval_server_fixtures.py` (additive): `start_labelled(..., owned_by=None)` and `servers(..., owned_by={label: owner})` make a double's `/v1/models` entries carry that `owned_by` (used with `{"B": "llamacpp"}`). Unset, nothing changes. `tests/model_server.py` and the CH captures are untouched.
- `tests/test_eval_model_servers_run.py` (new, 22 tests).

## What the tests do
Names carry the verification keywords (`sc01_documents`, `sc03_documents`, `sc04_routing`, `sc24_guard`).
- **SC-01.2 – .4:** a documents run of FX-CFG-TODAY on A, on a free port.
  - `run.json` equals CH-2's after removing `roles` and `sampling` from each candidate. Those two keys are asserted: both roles `lmstudio` on the run's URL with `thinking` null, and `sampling` equal to the top-level one.
  - Result lines, their key sets, the summary, the report and the file list equal CH-2.
  - The request bytes equal CH-4's `documents_v7_lines`, with the image digest masked (the CH-4 platform-font note). No `chat_template_kwargs`, and temperature 0.1.
  - CH-2 and CH-4 compare equal on Linux.
- **SC-03 (documents):** the relay port on a vision URL (through `run` and through the `main` CLI), a model unlisted on its own role server (listed on A), a closed reasoning URL, a relay-marked native listing (probe), and a dry run of the same.
  - Each is refused with the role and URL named and no case id. The corpus tree is unchanged, `results/` does not exist, and no server saw a POST.
- **SC-04.1, .2, .5, .7, .9:** one run of `M` (vision `paddle-ocr-vl` on B `openai`, spotting; reasoning on A) over c1, c2 and the text PDF c3, with B's listing saying `owned_by: llamacpp`.
  - Every image chat is a spotting chat on B. Its model, the absence of `response_format`, the lone user message and the `Spotting:` text are checked.
  - Every other chat is on A.
  - B's chat count equals the photo pages and the transcription attempts. A's count equals the non-transcription attempts. The PDF sends nothing to B.
  - `run.json` roles, `sampling`, format and prompt version, the own keys under their names, B's identity (`quantization`, `architecture` and `context_length` all `unknown`; `reported` has `owned_by: llamacpp` and `meta`) and A's identity from `/api/v0`.
  - Direct `servers.identity` calls: B gets `GET /v1/models` only and A gets `/v1/models` then `/api/v0/models/<reasoner>`. The ftype and n_ctx rules. A and B fingerprints differ for one model id, and the same listing gives the same one.
  - A v7-lines candidate with vision on B has every `stages.json` `identity` equal to `run.json`'s.
- **SC-24.5, .6:** `vision_url` equal to `base_url` with `openai` is refused by `load_config`, naming candidate, key and URL. A relay-port `base_url` and a relay-marked `base_url`, each with no role on it, are refused before any folder or POST. A closed `base_url` and one without the native API pass the guard (dry run), and no model is asked of them (GR-4). Models are listed on their own role servers, so an A2 that lists nothing is refused.

## Decisions the plan did not settle
- `check_servers` signature and the `check=` hook: described above.
- The refusal label when a role shares `[server] base_url`'s URL stays `[server] base_url` for the guard's own refusals; unlisted-model refusals name the role.
- `roles_entry`'s `url` is passed through `tidy` (the normalised `endpoint_url` form), as `load_config` stores role URLs.
- `network_guard=False` in all of SC-03 and SC-24.6, not `True` as the contract says. `install_network_guard` is a permanent audit hook for the pytest process, and the refusal under test is the server guard, not the socket hook (`tests/test_evals.py` runs the socket hook in a subprocess for the same reason).
- The contract's SC-03.4 (decision URL on the relay port) and SC-03.6 (task runner) are SL-08's, and are not tested here. `check_servers` already takes `judge` and `decision_urls` for them.

## Notes for SL-07 and later
- In this slice only the run's own identity step skips `/api/v0` on an `openai` server. The pipelines' own `resolve_identity` → `model_identity` lookups still go to B with `/api/v0` until `case_scope` (SL-07) enters `eval_requests`. So the `routed` run's B log does contain such requests, and SL-07's C-B-ONLY(B) test must show them gone.
- `run.json` `sampling` already applies the candidate's `temperature`, but the requests still use the run's temperature. `candidate_sampling` gets the temperature in SL-07 (FR-08).
- Nothing empties LM Studio before a B request yet (SL-07). `ensure_loaded` on B takes today's JIT path: `GET /api/v1/models` answers 404, so B is remembered as unsupported.
- The routed run's reasoning replies are the double's default, so the cases end in extraction failures; the routing tests don't depend on that.
- `candidate_roles_identity` takes `candidate[role]`, so a candidate dict missing a role key raises. The documents runner's `partial` check already guarantees both keys.

## Open issues
- Test timing: the SL-06 tests take about 21 s; the regression command about 4 m 45 s here. `tests/test_eval_model_servers_ch.py` uses `CH5_PORTS`, so it must not run in parallel with other such files (I ran everything sequentially).
- Not run: the full suite (the orchestrator's).
