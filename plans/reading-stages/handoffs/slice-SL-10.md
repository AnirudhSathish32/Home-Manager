```yaml
slice: SL-10
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: afde4c7
end_head: 54ab7c9
commit: 54ab7c9
changed_files:
  - src/home_manager/documents/reading_stages.py     # R1
  - src/home_manager/documents/layout_context.py     # R2
  - src/home_manager/documents/reasoning.py          # R2
  - tests/test_reading_stages.py                     # R1 tests, R3 helper and test
  - tests/test_reading_stages_saved.py               # R2 tests
  - tests/test_reading_stages_retention.py           # R4
  - plans/reading-stages/handoffs/slice-SL-10.md
  # docs/open-work.md, progress.yaml, spec, contract, plan, approvals, .gitattributes, tests/reading_stages_data/** untouched; page_converters.py not needed.
checks:
  - command: "pytest tests/test_reading_stages.py -k r1  (src R1 change stashed)"
    exit_code: 1     # 4 failed, 2 passed
  - command: "pytest tests/test_reading_stages.py -k r1"
    exit_code: 0     # 6 passed
  - command: "pytest tests/test_reading_stages_saved.py -k r2  (layout_context.py and reasoning.py stashed / restored)"
    exit_code: 1     # before: 2 failed; after: 2 passed (exit 0)
  - command: "pytest tests/test_reading_stages.py tests/test_reading_stages_retention.py tests/test_reading_stages_leaks.py tests/test_reading_stages_recovery.py tests/test_reading_stages_shadow.py tests/test_reading_stages_storage.py tests/test_reading_stages_concurrency.py tests/test_extraction.py tests/test_layout_consumers.py tests/test_text_index.py -q"
    exit_code: 0     # 154 passed
  - command: "pytest tests/test_evals.py tests/test_reading_stages_saved.py tests/test_reading_stages_static.py tests/test_table_finder_sites.py tests/test_reasoning.py tests/test_vision_tables.py -q"
    exit_code: 0     # 181 passed
  - command: "pytest tests/test_reading_stages_unchanged.py -k 'handoff or api or photo' -q"
    exit_code: 0     # 18 passed (includes all 62 CH-2 image cases)
  - command: "pytest tests/test_bill_split.py tests/test_investment_engine.py tests/test_bill_engine.py tests/test_receipt_engine.py tests/test_bill_engine_record.py tests/test_paystub_engine_record.py tests/test_table_finder_record.py tests/test_receipt_side_lines.py tests/test_receipt_engine_record.py tests/test_investment_engine_record.py -q   # engine and finance tests importing evidence_lines"
    exit_code: 0     # 1275 passed
  - command: "one-off /tmp/sl10/handoff680.py: all 680 CH-1 generator cases, handoff_differences vs ch1/<generator>.json.gz (run on the final code)"
    exit_code: 0     # 680 cases, 0 differences
  - command: ".venv/bin/python -m ruff check <changed src and test files>"
    exit_code: 0
  - command: "git diff --quiet afde4c7 -- tests/reading_stages_data   # SC-14.4"
    exit_code: 0
escalations: []
```

# SL-10: fixes for code review round 1 (R1 - R4)

## R1 (FR-13, C-REC): a photo with pipe tables keeps its record

`reading_stages._photo_pages` compared the parser's tables with `shared.tables` of the loaded reading. `read_result` runs `restore_text_tables`, which gives a page with
no saved tables the `text_separators` tables its pipe rows make (`embedded_tables`); the parser never makes those, so the comparison raised and the record was skipped.

- **Change:** new `_restored(lines, grids, regions, prefix)`: when the parser gave no tables and the page is not a region's, the parser-side tables are the ones
  `embedded_tables(parsed lines, prefix)` makes, converted by `vision_grids` (`text_separators` origin); the same rule and the same two restrictions as
  `restore_text_tables` (a page that already has tables, or has regions, is left as it is; a `ValueError` leaves it as it is). The table prefix is the line prefix without `line-`
  (`""` for an image, `page-N-` for a scanned page), the one `restore_text_tables` uses. The restoration is derived from the *parsed lines*, which were first compared with
  the reading's lines, so `ran` is still proven by the parser's output, not assumed. The check is **not** weakened to lines only: the tables are still compared, with the restored ones.
- The reading's own output (`result.json`, `parse_runs`, GET, handoff) is untouched; only the record builder changed.
- **Regression tests** (`tests/test_reading_stages.py`): `test_r1_a_photo_with_pipe_rows_has_a_complete_record`, `..._a_rescue_reply_with_pipe_rows...`,
  `..._a_scanned_pdf_page_with_pipe_rows...` (MX-1 with a pipe reply), `..._a_combined_image_page_with_pipe_rows...` (GR-1 page 1): each asserts the loaded reading's tables are `text_separators`,
  a complete record (C-REC checks), `raw_reply: kept` and `raw_replies` equal to the reply bytes. A fifth, `test_r1_a_reply_that_is_not_the_reading_still_gets_no_record`, shows the check
  still refuses a reply that parses to other lines (passes before and after).
- **Fail before:** `pytest tests/test_reading_stages.py -k r1`: 4 failed (the four above, `record is None`, log `stage record not written ... ValueError`), 2 passed (the guard and an
  unrelated `-k r1` match, `rg1`). **Pass after:** 6 passed.

## R2 (FR-04, D3): the handoff and the legacy reasoning path read the shared page

- `layout_context.evidence_lines` now reads every page through `pages_of` (an image reading too) and takes `shared.lines` where it took `page.lines` / `evidence.lines`, so an
  unknown saved `parser_version` raises `ConversionError`. `citation_lines` and `viewer_context` follow (they call it).
- A bare namespace of lines (no `pages`, no `parser_version`: what `evals/run.py::receipt_readers` and the PDF chunks of `interpret` pass) still gives its `lines`; every real saved reading
  has a `parser_version`, so none can bypass the converter. (A first version broke `tests/test_evals.py::test_receipt_readers_read_prices_...`; found by the wider run, fixed here.)
- `reasoning.py`: `interpret` (legacy single-image path) reads `evidence_lines(result)` instead of `result.lines` (`validate_interpretation` already did). `ReasoningService.run` catches `ConversionError` and raises `reading_unavailable(parse_run_id, exc)`: the
  FR-06 message and log line, no text.
- `reasoning.py` **is** reachable from the app (`Manager.reason_and_file` -> `ReasoningService.run`). CK-STATIC and `tests/test_table_finder_sites.py` pass unedited.
- **Regression tests** (`tests/test_reading_stages_saved.py`): `test_r2_the_handoff_lines_of_an_image_reading_the_converter_refuses_are_not_passed_on` (`evidence_lines`, `citation_lines`, `context_tables` raise);
  `test_r2_the_legacy_reasoning_path_refuses_an_unconvertible_image_reading_before_asking_the_model` (`interpret` raises `ConversionError`, no model request; `ReasoningService.run` fails
  with `This reading can't be shown: stage converter failed for reading <id>.`, the log names run/stage, no secret text anywhere).
- **Fail before** (src stashed): both failed (`DID NOT RAISE ConversionError`; the model was called). **Pass after:** 2 passed.
- **Byte-identical for valid readings:** one-off script `/tmp/sl10/handoff680.py` (not committed): all **680** CH-1 generator cases, `handoff_differences` vs `ch1/<generator>.json.gz`: **680 cases, 0 differences**.
  The 62 CH-2 image cases: `test_photo_ch2_every_image_eval_case_reads_and_records_as_it_did` (every case, none sampled; 62 cases) passes, with the other `-k "handoff or api or photo"` tests (18 passed).

## R3 (FR-18, C-GONE): `gone()` scans `result.json`

`gone` still allows the line text (`ZQX-LINE-`) in `result.json` and `prepared.json` (today's behaviour) but fails on `ZQX-RAW-` in any file, `result.json` included.
Test: `test_r3_gone_fails_on_a_reply_only_marker_in_result_json_and_allows_the_lines_there`. **Fail before:** with the old helper body `DID NOT RAISE AssertionError`; **after:** passes.

## R4 (FR-19, SC-17.3): a PDF is recorded successfully before, and after restore or share

`test_reading_stages_retention.py`: `Source` now records TP-1 with the existing statement-grade stub (`test_table_engine_record.replies(test_table_engine_generator.record_spec(case 0))`; `tp1_stub`),
on the generator's own page with the `$` footer (`with_dollar_footer`), because without a `$` the record is `blocked` on currency and publishes nothing. The premise asserts both records `succeeded`.
`check_restored` (backup and `.hmshare`) now compares the stored PDF extraction run in both libraries and the Record made again in each: equal fields and ledger, `status == succeeded`,
a non-empty `transactions` ledger and a `publication` that is not `blocked`. The SC-13.4 family test uses `Source(..., record_pdf=False)`, so CH-5's cited-originals oracle is unchanged.
**Evidence:** the old SC-17 tests passed with a PDF whose Record fails on both sides (HEAD file: 2 passed); with `tp1_stub` mutated back to the generic stub the new tests fail (`'failed' == 'succeeded'`), the file restored passes (9 passed).
(A test-only fix: there is no failing-before behaviour of the app, the mutation is the evidence.)

## Judgement calls
- R1: `_restored` uses `embedded_tables` on the parser's lines instead of copying the loaded tables, so a wrong restoration would still be detected.
- R4: TP-1 in the retention `Source` is the footer variant of TP-1 (a different PDF from `write_tp1`), only in that file; nothing else uses it.
