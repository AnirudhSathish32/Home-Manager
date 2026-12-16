---
slice: SL-14
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 8c6204a
end_head: COMMIT_PLACEHOLDER
commit: COMMIT_PLACEHOLDER
changed_files:
  - evals/servers.py
  - tests/test_eval_model_servers_run.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_receipt_layout_task.py -q (before the fix)"
    exit_code: 1   # 9 failed, 292 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_layout_task.py -q (after the fix)"
    exit_code: 0   # 301 passed (292 + the 9, unchanged tests)
  - command: "pytest tests/test_eval_model_servers_run.py -k sl12_r1, 20 times in a shell loop"
    exit_code: 0   # 0 failures in 20
  - command: "same test with the no-format branch temporarily nullcontext()"
    exit_code: 1   # test_sl12_r1 fails, as it should; working copy restored and diffed identical
  - command: "new test_sl14 with the SL-12 code temporarily restored (reading_format(own or DEFAULT_FORMAT))"
    exit_code: 1   # test_sl14 fails, as it should; working copy restored
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_run.py tests/test_eval_model_servers_config.py tests/test_eval_model_servers_retries.py tests/test_eval_model_servers_report.py tests/test_spotting.py tests/test_spotting_stages.py tests/test_reading_formats.py tests/test_evals.py tests/test_eval_tasks.py tests/test_receipt_layout_task.py -q"
    exit_code: 0   # 781 passed
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py -q"
    exit_code: 0   # 36 passed
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_app.py -q"
    exit_code: 0   # 21 passed
escalations: []
---

# SL-14: a case without its own format keeps its caller's format and still holds the format lock

**Cause.** SL-12's R-1 fix made `case_scope` enter `reading_format(candidate.get("reading_format") or DEFAULT_FORMAT)`, so a case with no format forced `v7-lines` and overrode the
format an enclosing `reading_format(...)` had set (tests/test_receipt_layout_task.py wraps `run_one` that way for `v6-text`, `layout-text`, `spans`). That broke FR-20's "every existing test passes unchanged".

**Fix** (`evals/servers.py`, `case_scope`): a candidate with its own `reading_format` still enters `reading_format(own)`. One with none enters `vision._scope_lock` (the RLock `reading_format` takes
before it sets `_format`) and leaves the format alone: the case reads whatever its thread's enclosing scope set, or the default, and no other thread's `reading_format` block can change it
while the case runs (R-1, FR-20/S-3, SC-21.2). The RLock lets a thread already inside its own block re-enter. The private name is imported with a comment citing `docs/evals.md "Model servers"`.
vision.py is untouched. Lock order is unchanged: the format lock first, then `eval_requests`, then `empty_before`, so no new deadlock.

**Test added** (tests/test_eval_model_servers_run.py): `test_sl14_a_case_with_no_format_of_its_own_reads_the_format_its_callers_scope_set` runs `run_one` on a receipt_layout case with no
format inside an outer `reading_format("spans")` against the loopback fake, asserts every image request carries the `document_text_spans` schema, the outer format holds after the case and
the default is back after the outer block. It fails with the SL-12 code and passes with the fix. `test_sl12_r1_...` fails with `nullcontext()` and passes 20/20 with the fix.

**Not run:** the full suite (the orchestrator runs it). No test installs the network guard. No live data or corpus was touched.
