---
slice: SL-05
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 6882261
end_head: 63a3b82
commit: 63a3b82
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py -q   # 85 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_eval_model_servers_ch.py -q -p no:cacheprovider   # 124 passed"
    exit_code: 0
escalations: []
---

# SL-05 handoff: config keys and dry runs

Commit `63a3b82`. `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. No existing test was edited (only the header docstring and imports of `tests/test_eval_model_servers_config.py`, where SL-03's sc09 tests are kept as they were).

## Changed files
- `evals/servers.py` (new, pure, no server contact; `evals/run.py` imports it, never the reverse)
  - `role_url`, `role_server(candidate, role, base_url) -> (url, provider)`, `named_roles` (roles that name a model), `netloc` (the `host:port` key; None when `endpoint_url` refuses), `tidy`.
  - `lmstudio_servers(config, candidates, calls_decisions=False)`: `base_url` first, then each distinct `lmstudio` role URL, then each `lmstudio` decision URL only when `calls_decisions`; one entry per netloc. `openai_servers(candidates)`.
  - Dry-run builders `candidate_line`, `server_lines(config, candidates, base_url, own_formats, calls_decisions, compare_schema)`; `SERVER_KEYS`, `NO_SCHEMA` (moved here; `evals.run.NO_SCHEMA` still resolves, `evals/report.py` imports it from there).
- `evals/run.py`
  - `load_config` -> `server_settings(name, item)`: each key only when present; URLs through `endpoint_url` (stored normalised, so `…/v1/` becomes `…/v1`); provider in `lmstudio|openai`; thinking `isinstance bool`; temperature a non-bool number, then `Sampling` for the range; `reading_format` in `READING_FORMATS`. Every message starts `Candidate <name>: <key> …`.
  - `check_one_provider_per_url(base_url, candidates)`: compares `netloc`; LM Studio set = `base_url`, `lmstudio` role URLs of roles that name a model, `lmstudio` decision URLs; a URL `endpoint_url` refuses is skipped (left to the guard).
  - `check_names` (the old duplicate-name check, now also called by both runners right after `format_variants`).
  - `format_variants` leaves a candidate that has its own `reading_format` as it is. `schema_variants` skips `reading_format == "spotting"`. Known-good drops an own `reading_format` along with the vision model.
  - `run()` dry run: the `--formats` line counts only the candidates `--formats` expanded, and `server_lines` come after every existing line (capture lines included).
- `evals/tasks/runner.py`: same `check_names`, same format-line count, and `server_lines(..., calls_decisions="decision" in roles, ...)` after the existing lines.
- `tests/test_eval_model_servers_config.py`: 85 tests in all, 63 new (SL-03's sc09 tests unchanged).

## What the tests do
- sc01_1: `base.ch1(tmp_path)` (the baseline's own CH-1 function, on changed code) equals `ch1.json` whole. sc01_5 and sc19_4: `base.dry_runs` (plain, `--formats`, `--compare-schema`, both runners) equals `ch3.json`, and both CLIs' `--dry-run` print CH-3's plain lines; nothing written, no POST.
- sc02_1 to sc02_8: each refusal names candidate and key; booleans, bounds, all five formats, defaults (nothing defaulted into the dict), a name clash with a `--formats` variant refused before the guard (`contacts` stays empty), and the one-URL-one-provider cases, including the accepted ones.
- sc10: variants `A, A@no-schema, P` (and a unit test on `schema_variants`), the "no P@no-schema" line in both runners, known-good's `P@known-good` line with no format and no vision server.
- sc19_1 to sc19_5, sc24_8: the mixed config's exact printout (today's lines, then M's line, then the emptying line; L has no line; temperature shown only when it differs), the task runner's lines, an own-format candidate not counted in the `--formats` line, A and A2 emptying lines, and a called vs uncalled `lmstudio` decision URL (A3 gets no request at all when `decisions` is not chosen).
- The doubles A, A2, A3, B all list every model name, so these tests pass whether the guard (SL-06) checks models on `base_url` or on each role's own server. They use free ports, not `CH5_PORTS`.

## Decisions the plan did not settle
- **Variant vs own format in the dry run.** `--formats` variants carry `reading_format` in their dict, so "candidate sets a key" cannot read the dict alone. Both runners take `own_formats` = names of the configured candidates that set `reading_format` (before expansion); `servers.own_format` strips a `@no-schema` suffix and looks the name up. A `--formats` variant's format is therefore not an own key and gets no extra line (CH-3 holds), while `P@no-schema` of an own-format `P` does.
- **Dry-run text.** Thinking prints `thinking vision off` (plan's `off|on`; the contract's "`vision false`" is a paraphrase). A candidate with no vision model prints no `reading format` part (it reads no image; true of a known-good variant).
- **Line order.** Candidate lines, then emptying lines, then the compare-schema lines (the plan's order).
- **Post-expansion name check.** SC-02.7 needs "Candidate names must be different." for `X@spans` own plus `X --formats spans`. The plan says that check "runs after expansion, as today", but today it lives only in `load_config`, so I added `check_names` after `format_variants` in both runners (it is a no-op for today's configs).
- **`--formats` line count** now excludes own-format candidates (`mine`); for today's configs it equals the old count, also with `--compare-schema`.
- **Roles with no model** do not count as servers (`named_roles`), in the one-URL-one-provider check, in `lmstudio_servers` and in `openai_servers`.
- **`vision_url` is stored normalised** (trailing slash dropped), not as typed.

## Notes for SL-06 and later
- `load_models`, `pipeline`, `task_config`, the guard (`check_servers`), `identity`, `run.json` `roles`/`sampling` and `case_scope` are untouched: a real run of an own-format or role-server candidate still goes to `base_url`. My dry-run tests avoid depending on that.
- `evals/replay.py` still builds its names and candidates through `load_config(reasoning_only=True)`, which now accepts the new keys; it does not read them yet (SL-08).
- `format_context` already honours a candidate's own `reading_format`, so a real run of `P` already reads spotting once SL-06 routes it.

## Open issues
- The regression command took about 2.3 minutes here; the config tests about 14 seconds.
- Not run: the full suite (the orchestrator's), and any test that starts doubles on `CH5_PORTS`.
