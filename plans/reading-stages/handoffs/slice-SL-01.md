```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 8c25cb7
end_head: 0b8cdce          # the code + data commit; this handoff is committed on top in a separate commit
commit: 0b8cdce          # fixtures + script + data; the handoff is committed on top
changed_files:
  - tests/reading_stages_fixtures.py   # chunked_model double added (E1)
  - tests/reading_stages_baseline.py   # ch3 uses chunked_model; E1 neutrality premise; ch2 format_inputs port masked
  - tests/reading_stages_data/**       # new, written by the script: 76 files, 16,884,123 bytes (17 MB on disk)
  - plans/reading-stages/handoffs/slice-SL-01.md
  # No src/, evals/, scripts/ change. tests/model_server.py, .gitattributes, docs/open-work.md, progress.yaml untouched.
checks:
  - command: ".venv/bin/python -I tests/reading_stages_baseline.py"
    exit_code: 0     # full run; wrote tests/reading_stages_data (680 generated cases, 30 eval PDFs, 62 image cases, 13 saved readings)
  - command: ".venv/bin/python -I tests/reading_stages_baseline.py /tmp/rs_scratch/second"
    exit_code: 0     # second full run into a scratch folder; `diff -r` against the first: byte-identical (all 76 files, sha256 of each equal)
  - command: "git diff --quiet b98b017 -- src evals scripts"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_pdf.py tests/test_document_groups.py tests/test_regions.py -q"
    exit_code: 0     # 19 passed
  - command: "git diff --quiet b98b017 HEAD -- src evals scripts   # resume precondition, before any edit"
    exit_code: 0     # and `git diff --name-only b98b017 HEAD -- tests` listed only the two SL-01 files
escalations: []
```

## Result

Every premise held; the script exited 0 and wrote `tests/reading_stages_data/**`. Two full runs (run in parallel, each
about 35 min) are byte-identical.

## Previous attempt (summary of E1)

The first worker built the fixtures and the script (89556d8) but R-HUGE and R-EDGE (1 MiB replies) could not pass
`tests/model_server.py`, which sends a reply as one SSE line while the client refuses lines over 64 KiB
(`models/model_stream.py:74-76`). No data was written. The human chose option B; the contract and plan were amended
and re-approved (E1): a `chunked_model` double in the fixtures file, used only for R-HUGE, R-EDGE and a new R-MAIN
neutrality premise in CH-3.

## What changed in this attempt

- `tests/reading_stages_fixtures.py`: `start_chunked_model()` / `chunked_model()` (a context manager). A loopback server on its
  own port (`ModelServer`, port 0), `GET /v1/models` with the same `models` and `model_meta` as `local_model`, request
  bodies appended to `state["requests"]`, replies from `state["raw_outputs"]` (else `json.dumps(state["output"])`), each sent as
  8,000-character SSE `delta.content` events with `finish_reason` `stop` on the last only, then `[DONE]`. `state["config"]` is a
  `VisionConfig` (`synthetic-vision`). Stopped by `stop()` / the context-manager exit. `tests/model_server.py` unchanged.
- `tests/reading_stages_baseline.py`: `ch3(model, chunked)`: R-HUGE and R-EDGE read through `chunked_model`; a new case
  `PH-1/R-MAIN via chunked_model`. New premises: it is `succeeded`, its stripped `result_json` equals PH-1 R-MAIN through
  `local_model`, and its vision requests and line ids are equal too. The R-HUGE/R-EDGE premises are unchanged (read; `result_json` equals R-MAIN's).
- Determinism: the first double run found one difference, in `ch2.json` `format_inputs/*`: `options.vision.base_url` and
  `engine.base_url` held the real loopback port (the masked copy was used only for the comparison with the committed
  `v7_*` files). Fixed in the script by capturing the masked text (port masking is in the contract's stripped list). Both runs were then
  repeated in full after the fix; the figures above are from those. Everything else was identical in the first double run.

## Open issues for the orchestrator

1. `.gitattributes` has `tests/reading_format_data/** -text` but nothing for `tests/reading_stages_data/**`. It is outside
   this slice's file list, so I did not edit it. A `-text` line should be added so a Windows checkout cannot rewrite the JSON (the `.gz` files are binary).
2. `plans/reading-stages/progress.yaml` and `docs/open-work.md` show as modified in the working tree; I did not touch either and did not stage them.
3. The data is 17 MB (CH-1 is 15 MB of it, gzip). The first handoff estimated about 14 MB; the SL-02 and later review may want to know.
4. Choices listed in the first attempt's handoff (bounded captures, a generic reasoning stub for the 62 image cases, the stripped
   `model_identity`, `check_pins()` left for SL-02) still apply and are unchanged.
