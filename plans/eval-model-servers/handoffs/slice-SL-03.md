---
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 82d3622
end_head: e933335
commit: e933335
checks:
  - command: ".venv/bin/python -m pytest tests/test_spotting.py -q -k \"sc12 or sc13\"   # 24 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py -q -k sc09   # 11 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_reading_formats.py tests/test_reading_stages_unchanged.py tests/test_eval_model_servers_ch.py -q   # 117 passed, 271 s"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_eval_tasks.py -q -k formats   # 7 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_spotting.py tests/test_shared_page.py tests/test_evals.py tests/test_eval_tasks.py -q -x   # 263 passed (extra: READING_FORMATS now has a fifth key, which report.py and receipt_layout.py iterate)"
    exit_code: 0
escalations:
  - "SC-13.1 / SC-13.6 / SC-13.8 (blank half) contradict the code: an empty or whitespace-only spotting reply never reaches the parser. See 'Escalation'."
---

# SL-03 handoff: the spotting reader and the `--formats` refusal

Commit `e933335` (`eval-model-servers: SL-03 spotting reader, --formats refusal`). `plans/eval-model-servers/progress.yaml` was already modified when I started (the orchestrator's `in_progress`
entry); I did not touch or stage it. No change to the spec, test contract, plan, `approvals/` or SL-01's CH captures. No helper subagent was used.

## Changed files
- `src/home_manager/models/vision.py`: `READING_FORMATS["spotting"] = "receipt-vision-spotting-1"`; `spotting_size(w, h)` (the U-2 rule as written, side-under-28 and aspect-over-200 rules included;
  the latter raises `ValueError(SPOTTING_ASPECT)`, a fixed message with no size in it); `spotting_sent_size(w, h)` (doubles when both sides are under 1500, then `spotting_size`);
  `spotting_png(bytes) -> (png, (w, h))` (Pillow with decompression-bomb warnings as errors, LANCZOS doubling, RGB, BICUBIC, default PNG encode, nothing on disk); `_transcribe_spotting`
  (one user message, **image part first**, then `{"type": "text", "text": "Spotting:"}`; no system message, no `response_format`, `max_tokens` 8192, parsed by `parse_reply("spotting", MAIN, …)`,
  no rescue, errors pass through); `FORMAT_READERS["spotting"]`. `transcribe` and `transcribe_preview` are untouched, so the v7-lines request bytes are too.
- `evals/run.py`: `VARIANT_FORMATS = ("v7-lines", "v6-text", "layout-text", "spans")`, `SPOTTING_PER_CANDIDATE`; `check_formats` lists `VARIANT_FORMATS` in "Choose from" and refuses a list that
  names `spotting`; the `--formats` help says "Known: v7-lines, v6-text, layout-text, spans (spotting is set per candidate)".
- `evals/tasks/runner.py`: the `--formats` help the same way (imports `VARIANT_FORMATS` from `..run`; the unused `READING_FORMATS` import is gone).
- `evals/graders.py`: `failure_kind` returns `parse_fail` for `SPOTTING_NO_LOCATION` (imported from `format_parsers`), beside `json_invalid`. `FAILURE_KINDS` is unchanged.
- `tests/test_reading_formats.py`: the two additive edits only, `:92` (the "Choose from" text gains `spotting`) and `:142-143` (`READING_FORMATS` gains the fifth entry).
- `tests/test_spotting.py`: SC-14.1 tightened (`READING_FORMATS["spotting"] ==`, no `None` allowed). `sent_size()` replaced by the real `spotting_sent_size`. New: `sc12_*`, `sc13_*`, `sc21_5`, `sc21_7`.
  `SENT_SIZES` is a literal copy of the contract's table; no SC-12 assertion calls `spotting_size`.
- `tests/test_eval_model_servers_config.py` (new): `sc09_*`.

## What the tests cover
- SC-12.1: for each of the six FX-IMG sizes, through `transcribe_preview` on a hand-built prepared folder: exact top-level keys, no `response_format`, no `chat_template_kwargs`, one user message, image part then `Spotting:`,
  `image_url` holds only `url`. SC-12.2: the PNG's size is read from its IHDR bytes and also by decoding it; area ≤ 1,605,632. SC-12.3: the folder holds the same bytes plus `result.json`.
  SC-12.4: `length` then `stop` gives a second request that differs only in `max_tokens` (16,384); two `length` replies give `truncated` (through `recording`, as a run does). SC-12.5/13.6: one request for
  `no-loc`, `only-blank` and `begin-end`. SC-12.6: `transcribe(config, path)`. Also a check of the pixel content against the U-2 steps and of the aspect error.
- SC-13.2, .3, .4, .5, .7, .8 (the `only-blank` half), .9, and SC-21.5, .7. SC-13.7 runs a documents run (`vision_only`, FX-SUB's two photos) and a `transcription` task run through a candidate dict that carries
  `reading_format: "spotting"` (the keys the runners already honour); `no-loc` gives `read_failed`/`parse_fail`, counted under `parse_fail` in `summary.json`, and `failure == "parse_fail"` in the task line.
- SC-09: `run`, a dry run and `run_tasks` (all tasks and `transcription`) for four lists naming `spotting`; both CLIs for `v7-lines,spotting` and `spotting`; nothing contacted (guard and probe patched to record),
  corpus C-TREE unchanged, no output folder; `--formats nope` still ends with `Choose from: v7-lines, v6-text, layout-text, spans.`; both `--help` texts.

## Escalation: SC-13.1, SC-13.6 and the blank half of SC-13.8 contradict the code
The contract says a blank (`""`) or whitespace-only reply fails with `BLANK_RESPONSE`, in one chat, and is classified as CH-7 records. Through the real transport it does not:
`model_stream.read_completion` (`model_stream.py:86-87`) raises `EmptyCompletion` for any reply empty after `strip()`, and `request_completion` (`model_client.py:281-287`) then asks once more with 16,384 tokens and raises
"The model's final response was empty; it did not return JSON even with a larger output budget…". So for `blank` and whitespace the reader makes **two** requests (8,192 then 16,384, no rescue) and the failure is that
message, which `failure_kind` reads as `truncated` once the attempts are recorded (documents `read_failed`/`truncated`, task `failed`/`truncated`), not CH-7's `other`. `BLANK_RESPONSE` is what the **parser** says for those
strings (asserted in `test_sc14_the_three_failures…` and again in `test_sc13_1…`), and it is what the reader says for `only-blank` (c), where the stream is not empty. CH-7's own blank reply is a parsed one
(`vision_answer("   ")`), so it matches `only-blank`, not `blank`. A v7-lines reply of `""` ends the same way today.

I could only fix this by changing `model_client.py`/`model_stream.py` (SL-04's and FR-20's byte-identical app), or the contract, so I did neither. `test_sc13_1_…` and the `blank` rows of the two SC-13.7/.8 run tests
**pin what the code does** and say so in comments. The orchestrator should decide between amending SC-13.1/.6/.8 to say that an empty stream is the app's empty-completion failure (two requests, `truncated`),
or asking for a code change; if the contract is amended, nothing in this commit needs to change.

## Decisions the plan or contract left open
- **`check_formats` tests `spotting` before unknown names**, so `--formats nope,spotting` gets the per-candidate message. Its text: `The spotting format is set per candidate (reading_format = "spotting" in models.toml), not by --formats. Choose from: v7-lines, v6-text, layout-text, spans.`
- **SC-21.5 and SC-21.7 live in `tests/test_spotting.py`**, not in `tests/test_eval_model_servers_app.py` (SL-04's file, which does not exist yet and which the SL-03 row does not name). SL-04 may repeat them.
- **`spotting_size` for a side under 28** follows PaddleX/Qwen's `smart_resize`: `round(other * 28 / side)`, tested only at the aspect-ratio error (2100×10), since the contract's table has no such input.
- **`prepare()` in `tests/test_spotting.py`** writes a `prepared.json` of no regions and no lines (a valid `ReceiptResult`), enough for `transcribe_preview`.
- The app stays byte-identical: `tests/test_reading_stages_unchanged.py` and `tests/test_eval_model_servers_ch.py` pass; `vision.py` changes only add names and the `FORMAT_READERS` entry (`transcribe`'s default path is not edited).

## Not done, by the plan's own split
- Capture and replay do not yet call `spotting_sent_size`/`spotting_png` (SL-09, P3/P6). The per-candidate config key `reading_format` is not validated here (SL-05); the SC-13.7 tests set it on a candidate dict directly.
- `docs/evals.md` ("Reading formats" row, server setup) is SL-11's.

## Open issues
- The regression run (`test_reading_stages_unchanged.py`) takes about 4.5 minutes here.
- `READING_FORMATS` now has five keys, and `evals/report.py` (`ENUM_VALUES`, `:575`, `:534`) and `evals/tasks/receipt_layout.py` (`:190`) iterate it; tests pass, and SL-09/SL-10 own the spotting rows there.
