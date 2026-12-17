```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 135e469
end_head: 1032ec2   # the code commit; this handoff is committed on top in a separate commit
commit: 1032ec2
changed_files:
  - src/home_manager/documents/reading_stages.py      # ActiveRuns, ACTIVE, active_run, sweep (P9)
  - src/home_manager/documents/receipt_service.py     # run: whole body (try and its three handlers) inside `with reading_stages.active_run(run_id):`; the diff is the re-indent, `git diff -w` is one line
  - src/home_manager/app/manager.py                   # open_library: reading_stages.sweep(store) right after the services' recover() loop, inside `if store is not previous`
  - tests/reading_stages_fixtures.py                  # additions: WAIT, Crash, Thread, Gate, Served (doubles for SC-20 - SC-22)
  - tests/test_reading_stages_static.py               # additions: CK-STATIC.6 (-k cleanup), a module-docstring paragraph
  - tests/test_reading_stages_recovery.py             # new: SC-21 (a1, a2, b, c, V1 - V4), R-6 sweep, sweep units, SC-22 (+V1 - V4; V5 is the static file)
  - tests/test_reading_stages_concurrency.py          # new: SC-20, SC-20-V1, active_run units
  - tests/test_reading_stages_leaks.py                # new: SC-16 matrix (SC-02, SC-03, SC-04, SC-05.1 - .3, SC-15) and SC-16.4 static
  - plans/reading-stages/handoffs/slice-SL-07.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_recovery.py tests/test_reading_stages_concurrency.py tests/test_reading_stages_leaks.py tests/test_reading_stages_static.py -q"
    exit_code: 0     # 53 passed, 0 failed (50 s), on the final tree; also 53 passed on an earlier run
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k \"photo or pdf\" -q"
    exit_code: 0     # 32 passed, 0 failed, 9 deselected (217 s)
  - command: ".venv/bin/python -m pytest tests/test_jobs.py tests/test_reading_formats.py tests/test_reading_format_capture.py tests/test_document_groups.py tests/test_reading_stages.py tests/test_table_finder_sites.py -q"
    exit_code: 0     # 116 passed, 1 skipped (the capture writer, needs CAPTURE_READING_BASELINE=1), 0 failed (82 s)
  - command: "repeat, thread tests: pytest tests/test_reading_stages_recovery.py tests/test_reading_stages_concurrency.py -q   (x2 more, 22 passed each, 30 s)"
    exit_code: 0
  - command: "repeat, the threaded tests only: pytest ... recovery concurrency -k \"sc22 or sc20 or active\" -q   (x5)"
    exit_code: 0     # 12 passed each time, 0 failed
  - command: ".venv/bin/python -m ruff check src scripts <the new and changed tests>"
    exit_code: 0
  - command: "git diff --quiet 1f7ba56 -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: "git diff --quiet a445ff1 -- src/home_manager/library/migrations   # no migration"
    exit_code: 0
escalations: []
```

Counts for the thread tests in total: the recovery and concurrency files were run 3 times as a whole (22 tests each, once inside the 53-test run) and the 12 threaded tests (SC-20, SC-20-V1, SC-22 paths E and R, V2, V3, V4, the active-set units) 5 more times: 8 runs, no failure.

## Result

The set of runs active in this process, the library-open sweep and the proofs for FR-10 (only the failing run's handler and the sweep remove files), FR-18, FR-23 and FR-24 are in. No recorded output differs from the reference data.

- **`ACTIVE`** (`ActiveRuns`: a set under a lock; `add`, `remove`, `snapshot` returning a `frozenset`) and `active_run(run_id)`. `ReceiptService.run` wraps its whole body, handlers included, so a run is active on whichever thread runs it until its handler has finished, and a `BaseException` (a crash, a `Crash` double) clears it on the way out.
- **`sweep(store, active=None)`**: every `parse_runs` row `failed`, `cancelled` or `interrupted` whose id is not active gets `discard(folder_of(store, id), id)`; nothing else is read or removed. Never raises (a database error is logged as `reading sweep stopped error=<Class>` and ends it). Idempotent. A failed removal is logged by `discard` (run id, error class) and met again at the next open.
- **Only caller:** `Manager.open_library`, the line after the `for service in (...): service.recover()` loop, inside `if store is not previous` (reopening the same root runs neither, as before). `recover()` and `ReceiptBatches` are not edited.
- **Tests.**
  - `test_reading_stages_recovery.py`: SC-21 (a1) crash at publish, (a2) crash at the record write (reopen publishes, record "none", `recover()` writes no record), (b) crash at `result.json` (`recover()` alone: `interrupted`, reply still there byte-equal; reopen: gone, CH-7's two files left; second reopen changes nothing), (c) SC-04-V1's scanned PDF with the removal double failing page 1's reply once (one log record with run id and `PermissionError`, no marker; call counts 2 and 1; further reopen changes nothing), V1 (removal fails in the sweep, retried at the next open), V2 (failed, cancelled, interrupted swept; published and pre-feature runs byte-unchanged; the `queued`/`running` unit part with `sweep(store, active=...)`), V3 (cancelled run, removal fails), V4 (path E and path R, `recover()` mid-session removes nothing, listing of `extracted/` equal before and after, then reopen sweeps); R-6 (the sweep leaves a `partial` reading's reply and record); SC-22 and V1 – V4 with the Hold, Batch-error and removal-observer doubles on real threads.
  - `test_reading_stages_concurrency.py`: SC-20 (both succeed; each folder one reply and one record naming its own run; pairing checked by the line marker; each `result_json` equals its CH-3 golden; no removal at all) and SC-20-V1 (run 1 fails both attempts, run 2 intact and byte-unchanged, only run 1's folder had removals); `active_run` units.
  - `test_reading_stages_leaks.py`: SC-16 for SC-02, SC-03, SC-04, SC-05.1, SC-05.2 and SC-05.3 (through `chunked_model`) and SC-15, each in its own library behind the real app (`create_app` + `TestClient`). Reply-only markers (`ZQX-RAW-PH1`, `-BAD`, `-RESCUE`): found, over the whole library folder, only in the one kept reply file that carried them, and in no log record, database table, `model_runs` row, status/progress/error, stage record, API response (`GET` run, History, extractions) or model request body. Line marker: in `result.json`, `result_json`, `GET`, search and the reasoning handoff; in no log, error, status, `model_runs` or stage record. A self-check test shows the scan does find a planted marker. SC-16.4: nothing under `app/static/` names the files or functions; no module outside `reading_stages` touches `raw_replies` or `reading_stages.record`; inside it only `write_record`, `record` and `raw_replies` read files and only `raw_replies` reads a reply.
  - `test_reading_stages_static.py -k cleanup` (CK-STATIC.6): a small call-graph scan over `src/home_manager`. (1) The callers of the three removers (`reading_stages.discard`, `reading_stages.sweep`, `ReceiptService.discard`) are exactly `ReceiptService.run` (its three handlers), the wrapper, `sweep` and `Manager.open_library` (the sweep call after the last `service.recover()`, once). (2) From `ReceiptService.recover` and from the calls inside the `except` handlers of `ReceiptBatches.enqueue` and `run`, following the calls that resolve by name, no remover, no caller of one and no `ReceiptService.run` is reached, and no unresolved call named `discard`, `sweep`, `open_library` or `run` appears in what is reached except listed ones. (3) Exemptions are listed with a reason and a stale one fails. (4) Only `reading_stages` names the file patterns and removes files there only in `discard` and the two writers' own `.pending` clean-up. A synthetic-source test proves the scan finds a violation. Mutation checks done by hand and reverted: no sweep call, a sweep that ignores the active set, and `recover()` calling `discard` each make several of these tests fail; a reply text added to a log line fails the leak test.

## Judgement calls (differences from the plan's wording)

1. **`run` wrapped by re-indenting the body** under `with reading_stages.active_run(run_id):` (the plan's wording); `git diff -w` is the one line.
2. **`sweep` looks at the active set again before each removal** when `active` is `None`, instead of taking one snapshot at the start (plan: "`active` defaults to `ACTIVE.snapshot()`"). Same result at a real open (nothing runs); safer if a run becomes active during a long sweep. An explicit `active` is used as given.
3. **SC-20's pairing is made deterministic.** The contract says replies are "served in arrival order, so the pairing is checked, not assumed". A `Gate` (installed as the model's `response_gate`) plus `Served` (its `raw_outputs`) hold each request until the test admits it and let the test wait for each reply to be taken, so run 1's request (thread 2 starts only after it arrived) gets the first stub and run 2's the second, with no sleep and no race for the pop. Both runs are held at the model together (the test asserts `ACTIVE` holds both ids then), and the pairing is still checked through the line marker.
4. **SC-22 path R: the batch thread does not re-raise.** The contract says thread 2 "re-raises the synthetic error"; for path R `ReceiptBatches.run` swallows it in its handler (as today), so the test asserts the batch row is `interrupted` and no error leaves the thread. Path E re-raises and the test asserts it. B's run in path R is `interrupted` by that `recover()` with today's message and has no folder (listing unchanged).
5. **SC-21 (c) and V2's "failed" run use SC-04-V1's scanned PDF** (page 1 – 2 replies exist when page 3 fails), as N10 says, since a failed attempt's reply is never kept; V2's "cancelled" run is PH-1/PH-2 cancelled right after its reply was written (the SL-06 helper pattern).
6. **SC-22-V4 is unit level**: `sweep(manager.store)` with this process's `ACTIVE` while A is held, plus a hand-placed reply in an `interrupted` run of another document to show the sweep ran. A second `Manager` on the same control folder is impossible (`DirectoryLock`).
7. **CK-STATIC.6 is name-resolved, not type-resolved.** Calls on a receiver the scan cannot resolve (`self.receipts.recover()`) are followed by method name only for the calls made directly in the batch handlers; everywhere else they are listed as unresolved and checked by name. The exemptions are the `set.discard` calls of `extraction.py` and `ActiveRuns.remove`, and the statement reader's own `.run`. The soundness comes from (1): the callers of the removers are a closed, listed set.
8. **`tests/reading_stages_fixtures.py`** gained `WAIT`, `Crash`, `Thread`, `Gate`, `Served` (additions; `Gate.set` is what the `local_model` fixture teardown calls on a `response_gate`). `tests/test_reading_stages_static.py` got a docstring paragraph and the new scan, nothing existing changed. No other existing test file was edited.
9. **Leak tests Record only the `local_model` cases** (SC-02, SC-03, SC-05.1, SC-15): `chunked_model` has no `by_schema`, and R-HUGE/R-EDGE's Record is not part of SC-16.

## Not in this slice / open issues

- SC-13 and SC-17 (retention) are SL-08. Docs are SL-09: `docs/documents.md "Reading documents"` should add the active-run set, the library-open sweep (when it runs, what it removes, that it skips runs active in this process, that a failed removal is retried at the next open) and that `recover()` removes nothing.
- I ran only the slice's three verification commands and focused checks, never the full suite.
- `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified in the tree: not mine, never staged.
