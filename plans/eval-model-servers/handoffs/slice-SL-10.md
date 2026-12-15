---
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e7d1962
end_head: c0bdb57
commit: c0bdb570bd1758e2dfe44429cbf19d2f1ef2017e
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_report.py -q   # 24 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py -q -k \"sc25 or sc08_report or sc07_report\"   # 6 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py -q   # 88 passed (existing --formats tests unchanged)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py -q   # 36 passed (CH5_PORTS file, run alone)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py tests/test_eval_model_servers_config.py -q   # 183 passed (SL-06 – SL-09 tests unchanged beside the 6 new)"
    exit_code: 0
escalations:
  - "SC-08.4/.5 and SC-25.3 name a task run of `receipt_layout` alone and expect a weighted accuracy for `A`/`O`. `receipt_layout` is `MEASURED_ONLY` (evals/tasks/receipt_layout.py:23), so a run of it alone gives no candidate a decision row or an accuracy, and the leaderboard lists only the format-unranked ones. The contract contradicts the code. I did not change a requirement: the SL-10 tests (`sc08_report_5`, `sc25_3`, `sc11_4`) run `transcription,receipt_layout` so `transcription` supplies the weighted accuracy. SC-08.4 (nothing ranked) holds on `receipt_layout` alone and is tested on SL-09's existing run. The orchestrator should relax the contract's task list for those three checkpoints."
---

# SL-10 handoff: ranking, the server-change note, the reload sentence

Commit `c0bdb57` (code and tests). `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it (a `git stash`/`pop` pair I ran for a lint comparison restored it unchanged). Spec, test contract, plan, `approvals/` and the SL-01 CH captures are untouched. No existing test was edited. No helper subagent was used. Only synthetic data and loopback doubles; nothing under `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus`.

## Changed files
- `evals/report.py`
  - `format_ranked(candidate, manifest)` (P7): true with no `reading_format`, or with `v7-lines` when the candidate is not a `--formats` variant (`manifest["formats"]` non-empty and its name, less a `@no-schema` suffix, ends `@v7-lines`). `format_unranked` (format is the only reason: has a format, not ranked, schema enforced), `format_run` (every candidate has a format and none is `format_ranked`), `compared_not_ranked(manifest)` (the `Compared, not ranked: <names> (a reading format other than v7-lines, or a --formats variant).` lines).
  - `decision_rows` uses `format_ranked` in place of `candidate.get("reading_format")`. The documents decision appends `compared_not_ranked`.
  - `roles_of(entry, manifest)`, `server_changes`, `server_notes(manifest, previous_manifest)` (P8). A run without `roles` reads each named role as `base_url` + `lmstudio`; URLs are compared through `tidy`.
  - `reload_note(entry, manifest)`: the OD-7 sentence, only for `{lmstudio, openai}` providers over two roles and `not stage_run(manifest)`. Printed after the "Time per document" paragraph, once per candidate.
  - `temperature_note(entry, manifest)`: `Temperature: <t> (this candidate's own; the run's is <r>).` after the candidate's format line, only when its `sampling.temperature` differs from the run's (G-6).
  - `markdown(..., notes=None)` and `rebuild` pass the notes; the note is appended to the `Compared with …` line (`… newly passing none. Servers changed: vision from <url> (<provider>) to <url> (<provider>); reasoning from ….`). `summary.json` is not read from any of this.
  - `NO_SCHEMA` is now imported at module level from `evals.servers` (the local `from .run import NO_SCHEMA` in `schema_pairs` is gone).
- `evals/tasks/report.py`: `decision_rows` and the leaderboard filter use `format_ranked`; `compared_not_ranked` ends the decision; `rebuild` reads the previous `run.json` and passes `notes`; the note goes on the candidate's `compared with` line in the **first task section, in `manifest["tasks"]` order, where it has results**, printed whenever a note applies (`newly failing none; newly passing none` when nothing changed). Its other task lines are as before (GR-5). No reload sentence in a task report.
- `tests/test_eval_model_servers_report.py` (new, 24 tests): `sc11_1` – `sc11_6`, `sc11_4` (task report), `sc23_1`, `_2`, `_3`, `_4`, `_5` (two), `_6`, `_7`, `_8`, and `sc23_9` (sentence once in `M`, naming B's URL, none in `L`; all-`lmstudio`, all-`openai` and one-role entries none; a reasoning replay none though its entry reads as split; `summary.json` byte-identical with and without the sentence and the report differing by that paragraph only; today's config gives CH-2's `report.md` and `summary.json`; the task report never carries it), plus unit checks of `roles_of` and `server_notes`. `run.json` entries come from real runs on doubles (`O`, `A`, `B2`, `P`, with and without `--formats`, documents and tasks); the results of the ranking tests are synthetic lines copied from a real line and rebuilt.
- `tests/test_eval_model_servers_run.py` (appended, nothing edited): `sc07_report_4` (P0's section shows `Temperature: 0 (…)`, L's shows none), `sc08_report_4` and `_5`, `sc25_1` – `sc25_3`.

## Decisions the plan did not settle
- **Wording of the temperature line and where it sits** (plan names no text): `Temperature: <t> (this candidate's own; the run's is <r>).`, under the "Reading format" line. Only the documents report has it (the task report has no per-candidate section; the plan names `evals/report.py` for it).
- **`format_unranked` excludes schema variants** (`schema_enforced is False`) from the "Compared, not ranked" list, so `A@v7-lines@no-schema` is not named there; it is unranked for its schema, as today.
- **`@no-schema` suffix** is stripped before reading a name as a `--formats` variant, so `m@v7-lines@no-schema` (made by `--formats v7-lines --compare-schema`) is still a variant and `format_run` still holds as today.
- **The reload sentence's position**: right after the "Time per document" paragraph, before "Compared with".
- **Tests import helpers** (not fixtures) from `test_eval_model_servers_run.py`, as `tests/test_spotting_stages.py` already does.

## Open issues
- **Contract vs code (the escalation above):** `receipt_layout` alone cannot give a weighted accuracy (MEASURED_ONLY). SC-08.5, SC-25.3 and SC-11.4's "weighted accuracy for ranked ones" need a non-measured task; the tests add `transcription`.
- **`load_fail` counted as "Scored" in a reasoning replay's report** (`evals/report.py:1042` in `reasoning_markdown`, the "Scored" column of "Reasoning candidates on the saved readings"; `sent` at ~`:1050`): the spec and contract say nothing about how a replay report counts `load_fail` cases (SC-05-V8 only needs the lines and that later cases run). I left today's counting alone and invented no rule. If "Scored" should exclude `load_fail`, that is a requirement for the orchestrator to decide.
- The task report prints no per-candidate temperature (SC-07.4's report half is the documents `report.md`); say so if the task report should show it too.
- Not run: the full suite, the stage-replay suites (`rebuild` is shared; their candidates are unchanged and a replay has no previous run, so no note path is reached).
