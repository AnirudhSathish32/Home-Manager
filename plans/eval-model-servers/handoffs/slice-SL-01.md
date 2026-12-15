---
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 112cbbf
end_head: 5757858
commit: 5757858
checks:
  - command: ".venv/bin/python -I tests/eval_model_servers_baseline.py   # run twice; the second run left tests/ byte-identical"
    exit_code: 0
  - command: "git diff --quiet 6605121 -- evals src"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_ch.py -q   # 36 passed"
    exit_code: 0
  - command: "git diff --quiet 6605121 -- evals src tests   # precondition, at start (tests had no change since 6605121)"
    exit_code: 0
escalations: []
---

# SL-01 handoff: characterization captures, before any code change

Commit `5757858` (`eval-model-servers: SL-01 characterization captures CH-1 – CH-8 and shared server fixtures`). No change under `evals/` or `src/`. The checkout's
`plans/eval-model-servers/progress.yaml` shows as modified; I did not touch it and did not stage it.

## Changed files
- `tests/eval_server_fixtures.py`: `servers(labels, fixed)` starts the labelled doubles A, B, A2, A3 and N (a `[server] base_url` without the native API) all together before any
  request; `Order` is C-ORDER (one lock and counter, `(seq, label, method, path, body)`, GET included, plus `status[seq]`); `Knob` is the fault knob (`Server.fail(unload_status,
  listing_status, once)`, a fixed `"E"*1000` body; `Server.stop()` is idempotent); `loaded_over_time` is the C-ORDER-EMPTY replay; `spotting_answer(pieces, layout, separator)` has the
  `plain`, `annotated` and `markers` layouts; `CH5_PORTS` (A 18651, B 18652); FX-SYN, FX-SUB (`sub_cases`, `make_sub`), FX-CFG-TODAY (`config_today`), FX-IMG (`make_images`), FX-MARK
  and C-TREE (re-exported from `stage_replay_fixtures`); the CH strip and mask rules (`strip`, `strip_lines`, `mask_report`, `hash_images`, `keep`).
- `tests/eval_model_servers_baseline.py`: the one-off script, `PY -I`, two captures compared, nothing written on a difference or when a file already holds different content.
- `tests/eval_model_servers_data/ch/`: `ch1.json` – `ch8.json` and `ch2_runs/{documents,tasks}/{run.json,results.jsonl}` (the two runs kept with fixed ids and times).
- `tests/test_eval_model_servers_ch.py`: 36 tests. The files exist and parse, the premises hold from the files (both identity logs end in `GET /api/v0/models/<id>`, A's result has
  `details` and B's has none, the photo-read log holds the identity lookups, B is never asked to load or unload, the 422s), and the fixtures work.
- `.gitattributes`: `tests/eval_model_servers_data/** -text`.

## What the captures hold
- CH-1: `load_config` of `evals/models.toml`, a decision model on its own port (lmstudio, systemone), and a `reasoning_only` replay config.
- CH-2: a documents run on FX-SUB (two photo receipts `c1`, `c2`; A only; FX-CFG-TODAY; repeat 1) and a task run (`transcription`, `receipt_layout`, 1 case each): stripped
  `run.json`, `results.jsonl`, `summary.json` (documents only: the task runner writes none), masked `report.md`, the folder's file names and each line's key sets.
- CH-3: both runners' dry-run echo lines on FX-SYN: plain, `--formats v7-lines,spans`, `--compare-schema` (API echo; the CLIs print the same lines).
- CH-4: every chat POST body of four runs (documents v7-lines, tasks v7-lines, documents `spans`, a rescue after a bad first reply), each image replaced by its sha256.
- CH-5: at the fixed ports, `model_identity` on A (synthetic-vision) and B (paddle-ocr-vl): `(method, path)` log, fingerprint and metadata; the app's photo read (the committed
  `reading_format_data/inputs/receipt.png`) on each: request bytes, the stored `result.json`, `stage-record.json`, raw-reply file, the run row and the C-ORDER log; the model dumps
  (default and every field set); the saved settings files; `GET /api/settings`; the two valid `PUT`s; and the 422 for an unknown key `thinking`.
- CH-6 constants, CH-7 (blank vision reply: documents `read_failed` / `other`, tasks `failed` / `other`), CH-8 (every attempt's `params` key set: `max_tokens`, `schema_enforced`,
  `seed`, `temperature`).

## Decisions the contract left open
- **FX-SUB** is `c1`, `c2` only (two photo receipts, the first two `scan` receipts in case order). `c3` (the first `native_pdf`) is added with `make_sub(..., with_pdf=True)`.
  CH-2's documents run uses the two-case form, so SC-01 should too.
- **Reasoning replies in CH-2/CH-4** are the stub's default output, as in the stage-replay capture fixture. No extraction is accepted, so the documents lines end `extract_failed` /
  `schema_fail`. The reasoning requests are still recorded.
- **A's models:** `synthetic-vision`, `synthetic-reasoner`, `synthetic-judge`, and the two models of today's `evals/models.toml`. It starts with `synthetic-reasoner` and
  `synthetic-embed` loaded. A serves `GET /api/v0/models/<id>` through the wrapper (the stock double does not), with fixed details and no `state`, which `VOLATILE_METADATA` drops.
- **B's listing** uses `model_meta = {"n_params": 958000000, "size": 1818000000}`, so the entry's `meta` is that. The stock double fixes `owned_by` to `"synthetic"`; the contract's
  `"llamacpp"` is not reproduced. Nothing in SL-01 asserts it, but SC-04.5 names `owned_by` among the reported fields.
- **CH-5's B identity** uses model `paddle-ocr-vl`, because B lists only that model. A "fixed `VisionConfig`" on B with `synthetic-vision` would not be listed and gives no `/api/v0` request.
- **Determinism fix found while capturing:** the documents report holds a "median 0.4 s, 95th percentile 0.4 s" line. `mask_report` now masks every `<n> s` and `<n> ms`. Twelve
  consecutive captures were byte-identical after that.

## Open issues
- **Platform-dependent image hashes in CH-4.** The synthetic corpus draws its photos with `arial.ttf` when it exists, else Pillow's default font (`evals/synthetic.py:489`). The
  image sha256 in `ch4.json` was taken on this Linux machine. A comparison on Windows may differ in those hashes only. CH-5's image (`receipt.png`) has no font, so it is
  unaffected. The contract asks for the sha256 form, so I kept it; a later test that compares CH-4 on another platform should compare bodies with the image hash masked.
- The checkout's `progress.yaml` was already modified when I finished; it is not part of my commit.
- `ch5.json`'s settings capture and `get_settings` hold the app's current defaults (for example `tax_engine`); a later slice that changes an app default would show there.
