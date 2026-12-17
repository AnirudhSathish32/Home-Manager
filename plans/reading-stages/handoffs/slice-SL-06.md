```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: ccb5043
end_head: 9205cae   # the code commit; this handoff is committed on top in a separate commit
commit: 9205cae
changed_files:
  - src/home_manager/documents/reading_stages.py     # new: ReplyKeeper, write_record, record, raw_replies, discard (P8, P9 without ACTIVE/sweep)
  - src/home_manager/documents/receipt_service.py    # run: keeper, write_record before publish, discard in the three handlers; ReceiptService.discard
  - src/home_manager/models/vision.py                # transcribe_preview(folder, config, work=None, replies=None, page=1)
  - src/home_manager/documents/pdf_reader.py         # complete_pdf(..., replies=None)
  - tests/test_reading_stages.py                     # new: SC-01 (+V1), SC-02, SC-03 (+V1, -P is SL-05), SC-04 (+V1 - V4), SC-05, SC-06, SC-07 (+V1, V2), SC-08, SC-12 (+V1), SC-15, FR-14, R-6 partial, N10, keeper/discard units
  - tests/test_reading_stages_storage.py             # new: SC-19 (cap total, CH-7 replay, once per run, Settings)
  - tests/test_reading_stages_unchanged.py           # additions: CK-API.3, CK-API.4, an autouse fixture (see judgement call 4)
  - plans/reading-stages/handoffs/slice-SL-06.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages.py tests/test_reading_stages_storage.py -q"
    exit_code: 0     # 41 passed, 0 failed (54 s)
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_unchanged.py -k \"api or ck_api or photo or pdf\" -q"
    exit_code: 0     # 35 passed, 0 failed, 6 deselected (224 s)
  - command: ".venv/bin/python -m pytest tests/test_pdf.py tests/test_document_groups.py tests/test_regions.py tests/test_vision_indent.py tests/test_jobs.py tests/test_reading_formats.py tests/test_reading_format_capture.py tests/test_api.py -q"
    exit_code: 0     # 105 passed, 1 skipped (the capture writer), 0 failed (90 s)
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py tests/test_reading_stages_shadow.py tests/test_reading_stages_saved.py tests/test_table_finder_sites.py tests/test_shared_page.py tests/test_trash.py tests/test_vision_batch.py tests/test_evals.py tests/test_pdf_reader.py tests/test_layout_consumers.py -q   # focused: the neighbours of what changed"
    exit_code: 0     # 302 passed, 0 failed
  - command: "git diff --quiet 1f7ba56 -- tests/reading_stages_data/{ch1,ch2.json,ch2_stubs,ch3.json,ch4.json,ch5.json,ch6.json,ch7.json,parsers.json}   # SC-14.4"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check src scripts <changed tests>"
    exit_code: 0
escalations: []
```

## Result

Every successful vision attempt's reply is written to the run folder the moment it parses, a published reading gets `stage-record.json`, a run that fails, is cancelled or times out removes both in its own handler, and no recorded output differs from the reference data.

- **Where the code is.** `documents/reading_stages.py` is new (`ReplyKeeper`, `write_record`, `record`, `raw_replies`, `discard`). `ReceiptService.run` builds one keeper per run, passes it to `transcribe_preview` (single path and each group page, with `page=number`) and `complete_pdf`, calls `write_record` after `work.check()` and before `publish` (single and group paths), and calls the new `ReceiptService.discard(run_id)` right after `self.state(...)` in the three handlers. Nothing under `app/` mentions the new module (CK-API.3 greps for it).
- **Files** sit directly inside `extracted/<run_id>/`: `raw-reply-page-{p}[-region-{r}]-{main|rescue}.txt` (exact UTF-8 bytes of the reply) and `stage-record.json`. Names are constants of `reading_stages` only (`reply_name`, `REPLY_FILE`, `OWN_FILE`, `RECORD_FILE`).
- **Write order (N10).** `transcribe_preview` and `complete_pdf` call `replies.keep(...)` straight after each `transcribe`, so a reply is on disk before `result.json` and before the next region or page is read (`test_n10_*`, `test_sc04_v1_the_replies_of_pages_1_and_2_exist_before_page_3_fails`).
- **Limit.** `len(reply.encode()) > 1_048_576` → `missing`/`too_large`, no file; R-EDGE (exactly 1 MiB) is kept (SC-05.3, through `chunked_model`). Any write error → `missing`/`write_failed`, the `.pending` leftover removed, one log line (run id, error class).
- **Record.** Built from `result.json` read through `read_result`, so the verdicts equal the load path's. A photo-path entry is written only after `FORMAT_PARSERS["v7-lines"]` run on the kept in-memory reply (its attempt, the page's numbering, tables numbered across regions) gives exactly the page's lines and model grids; a mismatch or any error means no record and one log line `stage record not written run=<id> error=<Class>`, and the reading publishes unchanged (FR-17). `handoff: ran` is attested by running `evidence_lines` and `context_tables` on the reading. `not_run` stages have no `version` key. Image stages carry `model_id`, `prompt_version`, `attempt`, and `raw_reply` = `{status, reason?, file?, bytes?}` (file and size only when kept).
- **Read functions.** `record(store, run_id)` → the dict or `None` (no file, unreadable, wrong schema or run id: logged by class only); `raw_replies(store, run_id)` → `[{page, region, attempt, status: "kept", bytes}]` where `bytes` is the file's exact bytes, listing only kept replies the record names whose file exists, `[]` without a record.
- **Removal.** `discard(folder, run_id)` removes only names matching `OWN_FILE` directly in the folder (never `page-N/`), tries every file, logs one line per call for the first failure (run id, error class), never raises. `ACTIVE`, `active_run` and `sweep` are SL-07's and not built.
- **Cap.** The new files sit where `glob("*/*")` looks; the cap check itself is untouched (SC-19 and the CH-7 replay pass).

## Judgement calls

1. **SC-04-V2 (cancel, GR-1).** The contract holds page 2's request with `response_gate` and cancels. I wrap `ReceiptService.child` so the run's `Work` is cancelled when page 2's child starts, after page 1's reply was kept: deterministic, same end state (`cancelled`, page 1's reply removed). The manager's own `work.check()` after a cancelled run raises `Cancelled` out of the future, which the test helper suppresses (existing behaviour).
2. **C-GONE.** The contract's "no file contains `ZQX-RAW-`/`ZQX-LINE-` except prepared.json/preview images" would also catch `result.json`, which today's code leaves when a run fails at publish or is cancelled after it was written (and `page-N/result.json` of a group). The helper exempts `result.json` and `prepared.json` and checks the folder against CH-3's listing where CH-3 has the case (SC3-PDF, PH-1/R-BAD+R-BAD).
3. **`raw_replies` returns `bytes` as the reply's content** (the contract's placeholder `{page, region, attempt, status, bytes}` compared "bytes = R-MAIN byte for byte"); the size is in the record.
4. **An autouse fixture in `tests/test_reading_stages_unchanged.py`** (an addition; no assertion changed) makes the characterization's folder listings leave the feature's two kinds of file out. Without it SL-05's `-k photo` CH-2 tests (which compare the run folder with CH-2's listing) fail on the new files, 62 + 3 cases. The new files are asserted by name and against CH-3's listing plus exactly the new files in `test_reading_stages.py` (C-FOLDER). If the orchestrator would rather edit the baseline's `listing`, that is a one-line move; I did not touch `tests/reading_stages_baseline.py`.
5. **Plan wording `transcribe_preview(replies, page)`** is `transcribe_preview(folder, config, work=None, replies=None, page=1)`; the call sites pass the keeper and page positionally.
6. **`shared_page` version** in the record is `"1"` (`str(SHARED_PAGE_VERSION)`), as P8 says.
7. SC-04-V3 uses a wrapper on `receipt_service.transcribe_preview` that alters `input_hash` in `result.json` after the real call, as the plan says; the record is written (and then removed by the handler) before `publish` refuses it.

## Not in this slice / open issues

- SC-16's full leak matrix, SC-20 – SC-22, `ACTIVE`, `sweep`, `active_run`, the `app/manager.py` call and the SC-21-(c) removal double (call counts 2 and 1) belong to SL-07; `discard`'s single-log-line and keeps-other-files behaviour is unit-tested here.
- SC-13, SC-17 (retention) are SL-08. Docs are SL-09: `docs/documents.md "Reading documents"` should describe the replies, record, `discard` and that nothing reads them in the app.
- `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified in the tree: not mine, unstaged.
