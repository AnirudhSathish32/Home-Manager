# Test contract: eval-model-servers
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature eval-model-servers --stage spec`.
It isn't copied here, because writing it in would change it.

Round 2. Written against the revised, uncommitted `specs/eval-model-servers/spec.md` on HEAD `6605121` (FR-01 – FR-23,
SC-01 – SC-25, U-1 – U-4). The human decided OD-1 – OD-7 as their recommended defaults and accepted R-3 (now FR-23,
SC-23). R-1 and R-4 stand as written, and R-2 and R-5 are doc notes (FR-21). The round-1 gaps G-1 – G-14 are settled in
the spec ("Gaps from the test contract"), and the checkpoints that cite `(G-n)` follow the settled wording. Expected
values come from `spec.md`. For "as today" and "byte-identical" requirements (FR-01, FR-06, FR-07, FR-12 blank replies,
FR-18, FR-20, FR-23), they come from today's behaviour, captured **before any `evals/` or `src/home_manager/` change**
(characterization, CH below). None comes from running the changed code. The gaps found in round 2 were reported under
"Gaps (round 2)" and were settled in the spec as GR-1 – GR-5 (its "Gaps from the test contract"); the checkpoints that
cite `GR-n` follow the settled wording.

Round 3 (amendment). The plan's points S-1 – S-6 (`plans/eval-model-servers/plan.md` "Points where the approved spec
needs changing") are settled in the spec ("Amendments from the plan"), and U-1 – U-4 are settled by the plan's
"Upstream facts". Changed here: CH-5 (identity requests), FX-SPOT (`annotated`, `markers`, `begin-end`), SC-04.4, .5,
.8 and V1, SC-07.5, SC-12.2, SC-14.12 (new), SC-21.2, .9 and .10 (new), SC-23.9 (new), and the index tables. No
checkpoint ID changed.

Round 4 (amendment). The plan's point S-7 (review F-18) is settled here. It was approved by the orchestrator under the
human's go-ahead for the S-series fixes, and the human re-approves the whole bundle. The judged task runs of SC-04.8
(SC-04-V1's run) and SC-07.5 chose only tasks without a rubric (`transcription,receipt_layout`; `transcription`), so
`judge_run` raised "This run has no task with a rubric to judge." (`evals/judge.py:103-105`). Both runs now also run
`describe` (1 case, a reasoning task with a rubric), as `tests/test_eval_tasks.py:477-488` judges `payees,describe`.
Both checkpoints also assert that at least one judge request reached the judge's server, so a test that only caught the
error can't pass. Changed here: SC-04.8 and V1, SC-07.5, and the FR-03 and FR-08 index rows. No checkpoint ID changed,
and the spec's rows name no task list, so `spec.md` is unchanged.

Round 7 (amendment E3, approved by the human 2026-12-15: "amend and reapprove"). SL-10 found that SC-08.5, SC-11.4 and
SC-25.3 expected a weighted accuracy from a task run of `receipt_layout` alone, a task that is measured but never ranked,
so no candidate could have one. Those runs now use `transcription,receipt_layout`, as the SL-10 tests already do. SL-11
found that the reading-stages guard `test_ck_static_5` (`tests/test_reading_stages_static.py`) fails on the additive
`tests/test_reading_formats.py` edit FR-20 allows, because its `EDITED_TESTS` list predates this feature. FR-20 and
SC-21.8 now allow an additive guard entry that permits only those two `spotting` additions. No checkpoint ID changed.

Round 6 (amendment E2, approved by the human 2026-12-15: "amend and reapprove"). SL-09 found two checkpoints the code
cannot meet without changing the app or a public contract: SC-16-V1 expected a saved `reader` artifact for a reply that
fails to parse, but the app keeps raw replies only for parsed readings (`reading_stages.py:3`); and FX-MARK seeded a
plain-label marker into B's model id, which `summary.json` keeps by design (`evals/report.py:460-465`). SC-16-V1 now
states the not-produced capture, and FX-MARK seeds the model id in a path-like form that must become `unlabelled`.
No code or test change; the SL-09 tests already assert both.

Round 5 (amendment E1, approved by the human 2026-12-15: "amend the contract then reapprove"). SL-03 found that SC-13.1,
.6 and the blank half of .8 contradict the shared request path, which FR-20 keeps byte-identical. A stream that is empty
after `strip()` never reaches a parser, in any reading format: `read_completion` raises `EmptyCompletion`
(`src/home_manager/models/model_stream.py:86-87`); `request_completion` asks once more with `max_tokens` raised to
`min(16384, max(8192, budget * 4))`, 16384 for spotting's 8192, and then raises "The model's final response was empty; …"
(`src/home_manager/models/model_client.py:281-287`). The failed attempt's category is `invalid_or_truncated_output`
(`model_client.py:389`) at `RETRY_BUDGET` 16384, so `failure_kind` returns `truncated` (`evals/graders.py:36`, `:140-141`).
So an empty or whitespace-only spotting stream now fails as every format's empty stream does today: two chats, the
empty-completion error, failure kind `truncated`. `BLANK_RESPONSE` stays the parser's answer to such a string (SC-14) and
the reader's answer to `only-blank`, a non-empty stream whose pieces are all blank, which still matches CH-7. CH-7's own
blank reply is a parsed one (`vision_answer("   ")`, `tests/eval_model_servers_baseline.py:219`), the counterpart of
`only-blank`. Changed here: SC-13.1, .6, .8, SC-13's environment line and the failure-variant row. In `spec.md`, FR-12's
(a) clause, its classification sentence and its blank-reply check, and the SC-13 row's first outcome, say the same. No
checkpoint ID changed, and no code or test changes: the checkpoints say what `tests/test_spotting.py` already asserts.

## Conventions for every scenario
- **Environment.** `tmp_path` corpora only: `evals.synthetic.create(tmp_path / "synthetic")` and, for the task suite,
  the built-in synthetic task cases (`receipt_layout`, `transcription`). Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`,
  `P:\EvalCorpus` or a Linux equivalent. No test takes a corpus or library path from the environment. The autouse
  fixture that blocks non-loopback sockets stays on. `network_guard=False` is used as in today's eval tests, except
  where the guard is under test (SC-03, SC-20-V2, SC-24.6). App tests use the app's synthetic test library in `tmp_path`
  and never a real profile.
- **Entry points (real, public).**
  - Documents suite: `evals.run.load_config(path)`, `evals.run.run(corpus, config, …)` (signature as `evals/run.py:681-682`)
    and the CLI `python -m evals.run …` (`main(argv)`).
  - Task suite: `evals.tasks.runner` `run`/`main(argv)` (`python -m evals.tasks --tasks … [--formats …]`).
  - Reasoning replay: `python -m evals.replay` / its `main(argv)` with `--config`, which calls
    `load_config(reasoning_only=True)` (`evals/replay.py:509`).
  - Reading: `models.vision.transcribe(config, image_path)` and `transcribe_preview(folder, config, …)` inside
    `reading_format("spotting")`, the way the evals select a format today.
  - Parsing: `documents.format_parsers.parse_reply("spotting", attempt, text)` and `FORMAT_PARSERS["spotting"](reply, …, frame=…)`.
  - Reports: `evals.report.rebuild(corpus, folder)`, `check_summary(data)`, `allowed_keys()`; task report through the task runner.
  - Failure kinds: `evals.graders.failure_kind(error, attempts)`, `FAILURE_KINDS`.
  - Grading: `evals.layout_grading` on a `receipt_layout` case output; `evals.tasks.transcription` grading.
  - Recorded attempts: the in-memory attempts the eval recorders receive through `model_client.recording(callback)`
    (`model_client.py:230-231`). They are saved nowhere.
  - App: the FastAPI test client on `PUT /api/vision-settings` and `PUT /api/reasoning-settings`, and the app's photo
    reading through `transcribe_preview` with no eval scope active.
- **Doubles.**
  | Component | Double | Rule |
  |---|---|---|
  | LM Studio "A" | `start_model_server(port=0)` with `state["native"] = {"loaded": {...}, "types": {...}, "calls": []}` (`tests/model_server.py:72-100`) | Native API on. Lists the candidate's reasoning model, an LM Studio vision model, and an embedding model `synthetic-embed` of type `embedding`. Starts with the reasoning model loaded. It is `[server] base_url` unless a scenario says otherwise. |
  | `openai` server "B" (stands in for `llama-server`) | A second `start_model_server(port=0)` with `native` unset (so `/api/*` answers 404, `tests/model_server.py:80-82`) | Lists `paddle-ocr-vl` with `model_meta` `{"owned_by": "llamacpp", "meta": {"n_params": 958000000, "size": 1818000000}}`. It never offers load/unload. |
  | Second LM Studio "A2" (SC-04-V3, SC-24) | Like A, on a third port | Holds a loaded generative model. |
  | Decision LM Studio "A3" (SC-24.7) | Like A, on a fourth port | Lists and holds loaded a `lmstudio` decision model. |
  | Unreachable `[server] base_url` (SC-05-V6, SC-24) | A loopback port taken from a socket that was bound and then closed | Nothing listens. |
  | `[server] base_url` without the native API (SC-05-V7, SC-24) | `start_model_server(port=0)` with `native` unset | `/api/v1/models` answers 404. |
  | Cross-server order log | **C-ORDER**: the `recording_model()` idea (`tests/stage_replay_fixtures.py:387-410`) extended to every started server, with one shared lock and one shared counter. Each entry is `(seq, server label, method, path, body bytes)`. It records every request, GET included. | One log for all servers, in arrival order. Start every server before any request is sent, because starting one clears `residency._unsupported` (`tests/model_server.py:140-142`). |
  | Unload/listing failure (FR-05) | A fault knob in that wrapper on any LM Studio double: `unload_status = 500` with a fixed 1000-character body `"E"*1000`, `listing_status = 500`, or `stop()` between two cases | `tests/model_server.py` itself stays unchanged. The plan chooses how the knob is added. |
  | Model replies | Scripted `outputs` / `by_schema` / `raw_outputs`, built by `vision_answer`, `spans_answer`, and a new **`spotting_answer(pieces)`** | `spotting_answer` takes `(text, [x1,y1,x2,y2,x3,y3,x4,y4])` pieces (corners TL, TR, BR, BL, 0–1000) and writes them in the layout the plan fixes for U-1. It never comes from a live model. |
  | Raw request bytes | `recording_model()` | Used where a requirement says "byte-identical" or "body". |
  | Clock, run ids, fingerprints | Real | Shape and presence only. A run id matches `^\d{8}T\d{12}Z-[0-9a-f]{6}$` and a fingerprint is 64 hex characters. The same fake listing gives the same fingerprint, and the same id on A and on B gives different ones (R-4). |
  | Image resize (U-2) | None (deterministic) | Exact sizes come from the plan's U-2 table (`plans/eval-model-servers/plan.md` "Upstream facts"), computed from PaddleX's written rule, never from running the code (SC-12.2). |
- **Shared checks** (referenced by id).
  - **C-TREE(root)**: sorted `(relative path, sha256)` of every file under a root. "Nothing written" means equal before
    and after.
  - **LM Studio servers of a run** (spec "Terms"): every distinct URL with provider `lmstudio` among the run's role
    servers, plus `[server] base_url` whether or not a role uses it, plus the `decision_url` of each `lmstudio` decision
    model the run calls (a task run that includes `decisions`).
  - **C-ORDER-EMPTY(L…, B)**: replay C-ORDER to rebuild the loaded set of each listed LM Studio server `L` over time.
    Start from the fake's initial `loaded`, then apply every `load`/`unload` that answered 2xx. At the `seq` of **every**
    `POST /v1/chat/completions` on B, each listed server holds no model of a type other than `embedding`. Between any
    load or chat on a listed server and the next B chat, that server has at least one 2xx `unload`, or it held no
    generative model at that point. `synthetic-embed` stays loaded throughout. Every scenario lists **all** the LM Studio
    servers of its run.
  - **C-B-ONLY(B)**: every C-ORDER entry on B is one of `POST /v1/chat/completions`, `GET /v1/models` or
    `GET /api/v1/models` (FR-04, G-7). In particular there is no `/api/v1/models/load`, no `/api/v1/models/unload` and no
    `/api/v0/…` request on B.
  - **C-REFUSE**: non-zero exit (CLI) or `ValueError`/`SystemExit` (API). The message names what the scenario says and
    holds no case id, no document text and no reply text. C-TREE of the corpus and of the results root is unchanged, and
    C-ORDER holds no `POST` on any server.
  - **C-NOTEXT(file)**: none of the FX-MARK markers occurs in the file's bytes, UTF-8 or JSON-escaped.
  - **C-IDX(spotting)**: a `stages.json` with `versions.reader == "receipt-vision-spotting-1"`, `versions.parser ==
    "spotting-parser-1"`, and per-unit `preprocessing.image_size` equal to the size of the image actually sent (SC-12).
    Its `transform` maps a box, through the parser, onto the preview within 1 px (SC-15), and its per-role `identity`
    equals `run.json`'s.
  - **C-ROLES(entry, vision=(url, provider, thinking), reasoning=(…))**: `entry["roles"]` has exactly one key per role
    that names a model, and each value has exactly the keys `url`, `provider`, `thinking`, with those values (`thinking`
    is `true`, `false` or `null`) (FR-06 (a)).
- **Test files (proposed; the plan may rename them but may not drop checkpoints).** `tests/eval_server_fixtures.py`
  (multi-server fixture, C-ORDER wrapper, fault knob, `spotting_answer`, markers); `tests/eval_model_servers_data/ch/`
  (characterization); `tests/eval_model_servers_data/spotting/` (fixed replies, U-1 layout);
  `tests/test_eval_model_servers_config.py` (SC-01, SC-02, SC-09, SC-10, SC-19); `tests/test_eval_model_servers_run.py`
  (SC-03 – SC-08, SC-20, SC-24, SC-25); `tests/test_eval_model_servers_report.py` (SC-11, SC-23); `tests/test_spotting.py`
  (SC-12 – SC-15); `tests/test_spotting_stages.py` (SC-16 – SC-18); `tests/test_eval_model_servers_app.py` (SC-21);
  `tests/test_eval_model_servers_docs.py` (SC-22).
- **Command.** `python -m pytest tests/test_eval_model_servers_*.py tests/test_spotting*.py tests/test_evals.py tests/test_eval_tasks.py tests/test_residency.py tests/test_reading_formats.py tests/test_reading_stages_unchanged.py tests/test_shared_page.py tests/test_stage_replay_*.py -q`.
  SC-21.8 also runs the full suite, `python -m pytest -q`.
- **Cleanup.** `tmp_path` only. Stop every fake server (A, A2, A3, B, and any `base_url` double). Nothing outside
  `tmp_path` is written. `git status` after the suite shows no new untracked file outside `tests/` and `specs/`.

## Characterization first (FR-01, FR-06, FR-07, FR-12, FR-18, FR-20, FR-23)
Captured by the first slice **before any change** to `evals/` or `src/home_manager/`, committed under
`tests/eval_model_servers_data/ch/`, and never regenerated by later slices.
- **CH-1 configs.** `load_config` results, dumped as JSON with sorted keys, for: today's `evals/models.toml`; a synthetic
  config with a decision model on its own port (`decision_provider = "lmstudio"`, `decision_url` set); the same with
  `systemone`; and a `reasoning_only=True` load of a replay config.
- **CH-2 runs.** A documents run on FX-SUB with A only and today's example-style config (one candidate, `repeat=1`), and a
  task run (`transcription`, `receipt_layout`, 1 case each). Kept: `run.json` with `run_id`, `started_at`, `finished_at`,
  `git` and identity `fingerprint` values replaced by `<fp>`; `results.jsonl` with run id, timestamps and latency fields
  stripped; `summary.json` stripped as in stage-replay CH-1; `report.md` with run id, dates, git and latency lines masked.
  The run folders themselves are also kept (as `run.json` + `results.jsonl`) as the "run by today's code" of SC-23.2.
- **CH-3 dry runs.** The echo lines of both runners' dry runs on FX-SYN for today's example config: plain, with
  `--formats v7-lines,spans`, and with `--compare-schema`.
- **CH-4 request bytes.** `recording_model()` bytes of every POST in CH-2's runs (vision v7-lines, vision spans with
  `--formats spans`, reasoning, and a rescue triggered by a scripted bad first reply), with the base64 image replaced
  by its sha256 (as `tests/reading_format_fixtures.py:93`).
- **CH-5 app.** On a synthetic photo document (fixed PNG, fixed `VisionConfig`/`ReasoningConfig`): the request body bytes
  of the app's `transcribe_preview` read (image replaced by sha256); the `result.json`; the stage record and raw-reply
  files as the reading-stages characterization keeps them; `VisionConfig().model_dump()` / `ReasoningConfig().model_dump()`
  (default and with every field set); the saved settings files and the `GET` responses after a valid `PUT` to both
  settings routes; and the 422 response bodies of both `PUT` routes for a body with an unknown key `thinking`. **Identity (S-1):** for the
  fixed `VisionConfig` pointed at A (native API on) and at B (no native API), the C-ORDER `(method, path)` log of one
  `model_client.model_identity(config)` call and its returned `(fingerprint, metadata)`: today, `GET /v1/models` then
  `GET /api/v0/models/<id>` on each, with `details` present on A and absent on B. Also the C-ORDER `(method, path)` log
  of every request the app's photo read above sends, its identity lookups included.
- **CH-6 constants.** `READING_FORMATS["v7-lines"]`, `FORMAT_PARSERS["v7-lines"].VERSION`, `VISION_VERSION`,
  `DEFAULT_FORMAT`, `DEFAULT_TEMPERATURE`, `VOLATILE_METADATA`, `FAILURE_KINDS`, `allowed_keys()`.
- **CH-7 blank replies.** For a v7-lines candidate whose vision reply is blank: the documents-suite line's
  `status`/`details.failure` and the task-suite line's `status`/`failure`. This is "as `BLANK_RESPONSE` is classified
  today" for FR-12 (a) and (c).
- **CH-8 recorded attempts.** The key set of each in-memory attempt `params` dict recorded for CH-2's requests (FR-07:
  "today's keys when unset").

## Fixtures
- **FX-SYN** `evals.synthetic.create(tmp_path/"synthetic")` (68 cases, marked synthetic).
- **FX-SUB** Two photo receipts (`scan`) from FX-SYN chosen by attribute (case ids `c1`, `c2` in arrival order) and one
  `native_pdf` case `c3` (sends no vision request). "2 cases" in SC-04/SC-05 means `c1`, `c2`. `c3` is added where a
  scenario says so, to show that a text PDF sends no vision request to B.
- **FX-CFG-TODAY** A copy of `evals/models.toml` with its server URL pointed at A.
- **FX-CFG-MIX** `[server] base_url = A`; `[sampling] temperature = 0.1`; candidates:
  - `M` (mixed): `vision = "paddle-ocr-vl"`, `vision_url = B`, `vision_provider = "openai"`, `vision_thinking = false`,
    `reading_format = "spotting"`, `temperature = 0`, `reasoning = "synthetic-reasoner"` (on A, `lmstudio` by default).
  - `L` (LM Studio only): `vision = "synthetic-vision"`, `reasoning = "synthetic-reasoner"`; no new keys.
- **FX-CFG-FMT** Candidates `A` (no format), `P` (`reading_format = "spotting"`, vision on B `openai`) and `O`
  (`reading_format = "v7-lines"`, vision on A), plus `B2` (no format) for SC-11. (Candidate `A` is not server A; the
  spec reuses the letter.) Each scenario says which of them it uses.
- **FX-SPOT** Fixed spotting replies in the U-1 layout (`tests/eval_model_servers_data/spotting/`):
  - `two-rows`: `("Bottled Water", TL(50,100) TR(400,100) BR(400,130) BL(50,130))`,
    `("2.50", (800,102)(900,102)(900,128)(800,128))`, `("Total", (50,200)(160,200)(160,230)(50,230))`,
    `("2.50", (800,200)(900,200)(900,230)(800,230))`.
  - `seven-tokens`: `two-rows` plus `("Tip", seven tokens)`, placed between the two rows.
  - `bad-tokens`: one piece each with nine tokens, a value `1001`, and a non-integer token text.
  - `zero-area`: `two-rows` plus `("Void", (300,300)(300,300)(300,340)(300,340))` (all x equal: zero width).
  - `blank-piece`: `two-rows` plus a piece whose text is `"  "`, with valid tokens.
  - `only-blank`: a single piece whose text is `" \r\n "`, with valid tokens.
  - `crlf`: `("Bottled\r\nWater", the first `two-rows` corners)`.
  - `tilted`: `("Total", TL(100,200) TR(300,180) BR(305,230) BL(105,250))` → enclosing box `[100,180,305,250]` (0–1000).
  - `no-loc`: the non-blank text `Bottled Water 2.50` with no `<|LOC_n|>` token. `blank`: `""` and whitespace only.
  - `annotated` (U-1): `two-rows` in PaddleX's annotated form, each piece `<|TEXT_START|>text<|TEXT_END|>` and
    `<|LOC_BEGIN|>` + its eight tokens + `<|LOC_END|>`.
  - `markers` (U-3, S-4): `two-rows` in the plain layout with every token group wrapped in `<|LOC_BEGIN|>`…`<|LOC_END|>`,
    a `<|TEXT_START|>`/`<|TEXT_END|>` pair and another control marker such as `<|IMAGE_END|>` around a text, and a
    trailing `</s>`.
  - `begin-end`: the non-blank text `Bottled Water 2.50` with `<|LOC_BEGIN|><|LOC_END|>` and no location value.
- **FX-RL** A synthetic receipt from `evals.receipt_layouts.draw(receipt)` → `(image, boxes)` (boxes in final-image
  pixels, `receipt_layouts.py:538`), with the image **under 1800 px** on its long side (FR-14, G-5). Its reply,
  `spotting_answer`, is built from those boxes: the corners are the box's four corners and each token is
  `round(px * 1000 / side)`.
- **FX-RL-BIG** The same, drawn or scaled so its long side is 3000 px (SC-15.8 only).
- **FX-RL-REG** FX-RL placed as region 2 of a two-region prepared folder (`prepared.json` with region bboxes, region 2 at
  offset `(37, 412)`), built the way `tests/test_reading_stages.py` builds its two-region fixture.
- **FX-IMG** Synthetic PNGs: 600×1200, 1600×900, 4000×3000, plus boundary sizes 1499×1499, 1500×1000 and 1499×1500.
- **FX-MARK** Private markers `PRIVATE-<case>-<n>`, seeded into every spotting piece text, the no-loc reply, the
  candidate's vision model id on B, and the corpus path (`tmp_path/"corpus-PRIVATE-PATH-7"`). The model id carries its
  marker in a path-like form (for example `paddle-ocr-vl/../PRIVATE-B-model-1`): `summary.json` keeps a plain-label model
  id by design (`plain_label`, `evals/report.py:460-465`, FR-35 of stage-replay-evals), so the check is that a path-like
  id becomes `unlabelled` (E2).

## SC-01 — today's config loads and runs as today
Requirement IDs: FR-01, FR-06, FR-08, FR-20
Environment: FX-CFG-TODAY; A only; CH-1 – CH-4.
Actions/checkpoints:
1. `load_config(FX-CFG-TODAY)` and each CH-1 config → JSON dump equals CH-1 exactly. No candidate dict gains a key
   (no defaulted `vision_url`, `vision_provider`, `reasoning_url`, `reasoning_provider`, `*_thinking`, `temperature` or
   `reading_format`).
2. A documents run and a task run as in CH-2 → `summary.json` and `report.md` (stripped or masked) equal CH-2.
   `run.json` equals CH-2's except that each `candidates[i]` gains exactly two keys (FR-06, G-2):
   - `roles`, passing C-ROLES(vision=(A, `"lmstudio"`, `null`), reasoning=(A, `"lmstudio"`, `null`));
   - `sampling`, equal to the run's top-level `sampling` (no candidate `temperature` is set).
   `identity.vision` and `identity.reasoning` stay where they are and equal CH-2's (fingerprints by shape). Top-level
   keys are unchanged. The key sets are compared exactly: no other key is added or removed.
3. `results.jsonl` (stripped) equals CH-2, and the key set of every line (top level and `details`) equals CH-2's
   exactly: no sampling or temperature field, and no `thinking`, `chat_template_kwargs`, `provider` or `url` key
   (FR-07, FR-08, G-4, GR-1).
4. The request bytes of both runs equal CH-4 (no `chat_template_kwargs`, temperature 0.1).
5. A dry run (`dry_run=True`, and `--dry-run` through both CLIs) of FX-CFG-TODAY → the printout equals CH-3 line for
   line (no extra line, FR-18). C-TREE of the results root and of the corpus are unchanged: no `run.json` and no run
   folder is written (`evals/run.py:740-758`) (G-1). C-ORDER holds no `POST`.
Expected final state: one documents and one task run folder, identical in content to CH-2 apart from the keys in .2.
Evidence: diffs against CH-1, CH-2, CH-3, CH-4.
Cleanup: `tmp_path`, stop A.

## SC-02 — bad server keys are refused at load
Requirement IDs: FR-01, FR-07, FR-08, FR-09 (config refusals)
Environment: synthetic configs in `tmp_path`; A and B running but expected to receive nothing.
Actions/checkpoints (each a separate config; each → C-REFUSE from `load_config`, naming the candidate and the key):
1. `vision_provider = "vllm"` → refused. The message names the candidate, `vision_provider`, and the allowed `lmstudio`,
   `openai`. The same for `reasoning_provider = "llama-server"`.
2. `vision_url = "http://10.0.0.2:8080/v1"`, `reasoning_url = "http://localhost:8080/v1"`, `vision_url =
   "http://127.0.0.1:8080"` (no `/v1`) and `vision_url = "https://127.0.0.1:8080/v1"` → each refused, naming the key.
3. `vision_thinking = "false"` (string) and `reasoning_thinking = 0` → refused (FR-07). `true` and `false` → accepted.
   A single `thinking = false` key is not one of the spec's keys, so whether it is refused or ignored is not asserted.
4. `temperature = -0.1`, `temperature = 2.1` and `temperature = "0"` → refused. `0` and `2` → accepted (FR-08, bounds
   inclusive as `Sampling`).
5. `reading_format = "nope"` → refused, and the message lists the known names, `spotting` included (FR-09).
6. Defaults: a candidate with only `vision_url = B` loads with vision provider `lmstudio` and reasoning URL `[server]
   base_url`. A run started with it uses those defaults, so B (no native API) gets the LM Studio path for vision: today's
   JIT fallback, and no emptying of A, because vision isn't `openai`. Asserted by C-ORDER (no unload on A before B's chat).
7. An own-format candidate named `X@spans`, run with candidate `X` and `--formats spans` → refused by the existing
   "Candidate names must be different." check before the guard.
8. **One URL, one provider (FR-01, G-13).** Each refused by `load_config`, and the message names the candidate, the key
   and the URL:
   - `vision_url` = `[server] base_url` with `vision_provider = "openai"` (also SC-24.5);
   - `vision_url = B`, `vision_provider = "openai"`, while another candidate has `reasoning_url = B` with the default
     `lmstudio` provider;
   - `reasoning_url = B`, `reasoning_provider = "openai"`, while a candidate's `decision_url = B` with
     `decision_provider = "lmstudio"` (refused even if the run would not call the decision model: "of the config").
   The same URL given `openai` by two roles or two candidates → accepted.
Expected final state: no run folder, and nothing in C-ORDER for any refused config.
Cleanup: `tmp_path`.

## SC-03 — each role server passes the guard before anything starts
Requirement IDs: FR-02
Environment: FX-SYN; A and B. `network_guard=True` where the process guard is part of the check.
Actions/checkpoints (each through `run(...)` and through the CLI; each → C-REFUSE):
1. Vision URL on the relay's port (`evals/guard.py` relay port) → refused. The message names the role server (role
   `vision` and its URL) and names no case or document.
2. Vision URL on B, but B's listing lacks the candidate's vision model (A lists it) → refused as unlisted on **its own
   role server**. The message names B's URL and the model id, and no case.
3. A reasoning URL that is loopback but on a port where nothing listens → refused before the run folder exists.
4. A decision URL on the relay port alongside valid role servers (task run with `decisions`) → refused (unchanged
   behaviour, now checked together).
5. A role server whose `/api/v1/models` answers with the relay's marker → refused by probe.
6. Task runner: steps 1 and 2 with `python -m evals.tasks` → same refusals; no `<out>/<run_id>/`.
7. After every refusal: no `results/<run_id>/` (or `<out>/<run_id>/`), and C-ORDER holds no `POST` (no chat, no load,
   no unload) on A or B.
Expected final state: corpus C-TREE unchanged.
Cleanup: `tmp_path`.

## SC-04 — a mixed candidate: requests, order and residency across two servers
Requirement IDs: FR-03, FR-04, FR-06, FR-09
Environment: FX-SUB (`c1`, `c2`, then `c3` in .7); A (reasoning model loaded at start, plus `synthetic-embed`), which is
`[server] base_url`; B; C-ORDER on both. Candidate `M` of FX-CFG-MIX with `temperature` and `vision_thinking` removed, so
that servers and the own format are under test: vision `paddle-ocr-vl` on B `openai` reading in `spotting` (own
`reading_format = "spotting"`, G-3), reasoning on A `lmstudio`. B is scripted with `spotting_answer` built from FX-SPOT
`two-rows`, re-sent until the run ends. Reasoning is scripted with a valid receipt reply.
Nondeterministic components: models stubbed; fingerprints by shape.
Actions/checkpoints:
1. `run(corpus, config, repeat=1)` → it finishes, with one `results.jsonl` line per case and a status of `ok` or a graded
   status (not `load_fail`, and no `model_connection` failure).
2. **Routing (FR-03).** Every chat in C-ORDER that has an `image_url` part is on B, and is a spotting request (SC-12.1
   shape). Every chat without one is on A. B's vision chat count equals the number of photo pages of `c1` + `c2`
   (spotting has no rescue, OD-3). A's chat count equals the reasoning attempts recorded for the two cases.
3. **Emptying (FR-04).** C-ORDER-EMPTY(A, B) holds. For each case, the ordered sub-sequence of management calls and chats
   is: `unload(reasoner)` on A → B vision chat(s) → `load(reasoner)` on A → A reasoning chat(s). The next case starts
   again with `unload` on A (OD-7: a reload per case). A's `native.calls` agrees with C-ORDER.
4. **B gets only chats and plain listings.** C-B-ONLY(B), over the whole run: this covers the run's own identity step
   and every identity lookup the app's pipeline code makes inside the case scope (`resolve_identity` →
   `model_identity`, for example `receipt_service.py:66`, `:210`; `reasoning.py:259`), which skip `/api/v0` for B (FR-04,
   FR-20, S-1).
5. **`run.json` (FR-06).** `candidates[0]` passes C-ROLES(vision=(B, `"openai"`, `null`), reasoning=(A, `"lmstudio"`,
   `null`)), has `sampling` equal to the top-level `sampling`, and keeps `reading_format: "spotting"` and its prompt
   version as format variants do today (FR-09). Its `identity`:
   - `identity.vision` has `model = "paddle-ocr-vl"`, a 64-hex `fingerprint`, `quantization`, `architecture` and
     `context_length` all `"unknown"`, and B's reported entry fields (`owned_by`, `meta`; key name per plan, U-4);
   - `identity.reasoning` is as today's `identity(A, model)`, so `quantization` and the rest come from A's `/api/v0`
     details when the fake offers them.
   C-ORDER holds no `GET /api/v0/…` on B at any point of the run. A still receives `GET /api/v0/models/<reasoner>` (the
   skip is per server, S-1).
6. **Stage index.** The same run with `capture_stages=True` → every `stages.json` has a per-role `identity` equal to
   `run.json`'s (the C-IDX identity clause).
7. With `c3` (native PDF) added → `c3` sends no request to B. An `unload` on A for it is neither required nor forbidden.
8. **Judge (FR-03), in the task suite (S-6, S-7).** The documents runner has no judge (`evals/run.py:681-682`), so this
   runs as SC-04-V1's task run with `--judge synthetic-judge` (listed on A). That run includes `describe` (1 case, S-7),
   scripted on A with a valid describe reply so its line has status `ok`, and the judge with a valid score reply. →
   the run finishes without an error; C-ORDER on A holds **at least one** chat whose `model` is `synthetic-judge`
   (asserted before the checks below, so an empty set can't pass them vacuously), and
   `<out>/<run_id>/judge/synthetic-judge.jsonl` has one line for `describe` with a numeric `score`; every judge chat is
   on A, none is on B, and each carries the run-wide temperature.
9. **Fingerprints (R-4).** B listing `synthetic-reasoner` too: the identity fingerprint for that id on B ≠ the one on A.
   Two runs against the same B listing give equal B fingerprints.
Expected final state:
- Files: `results/<run_id>/{run.json, results.jsonl, report.md, summary.json}` (+ `stages/` in .6).
- Fake state at the end: A holds the reasoner loaded (the last case's reasoning reloaded it) and `synthetic-embed`. B is
  unchanged.
Failure/retry/restart variants:
- **SC-04-V1 task suite.** The same candidate in `python -m evals.tasks --tasks transcription,receipt_layout,describe`
  (1 case each; `describe` added by S-7 so the judge has a rubric task): .2 – .5 hold for the vision, reasoning and
  reviewer tasks (C-B-ONLY(B) included), and `run.json` has per-role identity as in .5. `describe` is a reasoning task,
  so its chats are on A and count among .2's reasoning attempts; the judge's chats (model `synthetic-judge`, after the
  last case) are on A but are not reasoning attempts, so .2's A count excludes them. .8 is checked in this run.
- **SC-04-V2 reverse mix.** Vision on A (`lmstudio`, no own format), reasoning on B (`openai`): C-ORDER-EMPTY(A, B) at
  every reasoning chat on B. A's vision model is reloaded before each case's vision chat (today's `ensure_loaded`), then
  unloaded before that case's reasoning chat on B.
- **SC-04-V3 two LM Studio servers.** `[server] base_url = A`, `M`'s reasoning on A2 (`lmstudio`), vision on B →
  C-ORDER-EMPTY(A, A2, B): neither A nor A2 holds a generative model at any B chat. A is emptied though no role uses it.
- **SC-04-V4 after an interrupted empty.** Run `M` and then `L` in one run (FX-CFG-MIX order). `L`'s first vision chat
  on A is preceded by a `load(synthetic-vision)` on A, and no chat on A ever happens while A's rebuilt loaded set lacks
  the target. This is the "next request reloads" behaviour of the spec's "Restart"; no extra recovery is asserted.
- **SC-04-V5 B stops mid-run.** After `c1`, stop B → `c2`'s vision attempt has error category `connection` and the case
  has failure kind `model_connection` (category from `model_client.py:384-385`, mapped by `evals/graders.py:141`), not
  `load_fail`. The run finishes, and `summary.json` counts it under `model_connection` (GR-2).
- **SC-04-V6 `chat_template_kwargs` rejected.** `vision_thinking = false`; B answers 422 to any body with
  `chat_template_kwargs` → each case's vision attempt fails with error category `http_422` (the `http_4xx` family,
  `f"http_{error.status}"`, `model_client.py:377`) and failure kind `model_http` (`evals/graders.py:142`, GR-2), and C-ORDER shows no second B chat without the key for that attempt (nothing retries without it).
- **SC-04-V7 an `openai` server beside LM Studio-only candidates (OD-4).** A run listing `M` and `L` is not refused,
  and `L` sends nothing to B.
Evidence: C-ORDER dump per case; `run.json`.
Cleanup: `tmp_path`, stop A, B.

## SC-05 — LM Studio can't be emptied: `load_fail` in every runner
Requirement IDs: FR-05, FR-19
Environment: as SC-04 (`c1`, `c2`, `repeat=1`), fault knob on A.
Actions/checkpoints:
1. A's `unload` answers 500 with body `"E"*1000` for `c1` only (the knob resets after its first use) → `c1`'s line has
   `status == "load_fail"` and `details.failure == "load_fail"`. `details.error` has at most 300 characters, is a prefix
   of the full error text the emptying raised, names A's URL, and holds no reply text, case id or document name.
2. C-ORDER: no B chat between the failed `unload` and the next successful empty. B saw **no** vision chat for `c1`, and
   A saw no reasoning chat for `c1`.
3. `c2` runs normally (C-ORDER-EMPTY holds for it) and has a graded status.
4. `summary.json` and `report.md` count one `load_fail` (`failures == {"load_fail": 1}` among failures), and the run's
   `finished_at` is set.
Failure variants:
- **SC-05-V1 A stopped.** A is stopped (`stop()`) after `c1` finishes → `c2` is `load_fail` (not `model_connection`, and
  not silently sent): no B chat for `c2`. Today's `loaded_models` returns silently on a connection error
  (`residency.py:82-83`); the emptying must not.
- **SC-05-V2 listing answers 500.** `GET /api/v1/models` on A answers 500 at emptying time → `load_fail`, no B chat.
- **SC-05-V3 every case.** Unload always answers 500 → every case is `load_fail`, B's chat count is 0, and the run
  finishes. The summary counts `load_fail` per case × repeat (`repeat=2` → 4).
- **SC-05-V4 task suite.** V3 in the task runner → every task line has `status == "load_fail"` and `failure ==
  "load_fail"`, with an `error` of at most 300 characters naming A's URL. B saw no chat, and later cases run (G-8).
- **SC-05-V5 later emptying in the same case.** `M` reversed (SC-04-V2): the vision on A ran, then the unload before the
  reasoning chat on B fails → the case is `load_fail`, and B saw no reasoning chat for it. The vision chat on A is in
  C-ORDER (allowed).
- **SC-05-V6 `[server] base_url` unreachable.** `[server] base_url` on a closed loopback port that no role uses (vision B
  `openai`, reasoning on A2) → every case is `load_fail`, the error names the `base_url`, and B saw no chat (G-13; also
  SC-24.3).
- **SC-05-V7 `[server] base_url` without the native API.** As V6, with `base_url` on a fake whose `/api/v1/models`
  answers 404 → every case is `load_fail`, and B saw no chat (also SC-24.4).
- **SC-05-V8 reasoning replay.** As SC-20-V1: unload 500 in a reasoning replay → each case is `load_fail` and B saw no
  chat (G-8).
Expected final state: run folder complete; fake A's loaded set at the end is whatever the failed unload left.
Cleanup: `tmp_path`, stop every server.

## SC-06 — thinking off per role
Requirement IDs: FR-07
Environment: task suite, `transcription` 1 case; A and B with `recording_model()`; candidate `T` with `vision` on B
`openai` and `vision_thinking = false`; candidate `U` with the same models and no thinking keys. Also a captured
documents run (`capture_stages=True`, FX-SUB `c1`) of candidate `R` with `reasoning_thinking = false`. Attempts are
collected through `model_client.recording`.
Actions/checkpoints:
1. Every vision request body of `T` parses to the CH-4-equivalent body plus exactly one top-level key,
   `"chat_template_kwargs": {"enable_thinking": false}`. This holds for every attempt: first, budget retry, and any
   rescue for formats that have one.
2. `T`'s reasoning-role requests, where its tasks have any, carry no `chat_template_kwargs`.
3. `U`'s request bodies equal, byte for byte, the bodies the same task sends with today's code (CH-4 for that task, image
   sha-replaced), and so contain no `chat_template_kwargs`.
4. `reasoning_thinking = false` with `vision_thinking` unset → only reasoning requests carry the key.
   `vision_thinking = true` → the key with `true`.
5. The key is sent on A (`lmstudio`) as well when set there ("on any provider").
6. **Recorded (G-4).**
   - `run.json`: `T` passes C-ROLES with vision `thinking: false` and reasoning (when named) `thinking: null`. `U` has
     `null` for both. `R` in the documents run has vision `null` and reasoning `false`.
   - `stages.json` of `R`'s capture: its `sampling` records the thinking setting (reasoning `false`; key per plan).
   - In-memory attempts: every recorded attempt of a role with the setting has it in `params`. Every attempt of a role
     without it has exactly CH-8's key set.
   - `R`'s captured `reasoning/attempt-<n>.request.json` shows `"chat_template_kwargs": {"enable_thinking": false}` as
     sent.
   - Result lines: the task lines of `T` and `U` have equal key sets, and the documents lines of `R` and of a run without
     the setting have equal key sets. No line contains `thinking` or `chat_template_kwargs`.
Expected final state: one task run folder and one documents run folder; nothing else.
Cleanup: `tmp_path`, stop servers.

## SC-07 — temperature per candidate
Requirement IDs: FR-08
Environment: FX-SUB `c1`; A; `[sampling] temperature = 0.1`; candidates `P0` (`temperature = 0`) and `L` (none).
Actions/checkpoints:
1. Documents run with `capture_stages=True` → every `P0` request (vision, reasoning, rescue, budget retry) carries
   `"temperature": 0`, and every `L` request carries `0.1`. Seed handling is unchanged (run-wide).
2. `run.json` top-level `sampling` equals today's run-wide value (CH-2 form). `candidates[P0].sampling` is the top-level
   `sampling` with `temperature: 0`, and `candidates[L].sampling` equals the top-level `sampling` (FR-06 (b)).
3. Result lines are unchanged (FR-08, GR-1): every `results.jsonl` line of `P0` and of `L` has exactly the key set of
   a line written by today's code for the same case (CH-2's key sets, top level and `details`), with no sampling or
   temperature field, so `P0`'s and `L`'s lines have equal key sets. `stages.json` `sampling` of `P0` has temperature 0,
   and of `L` has 0.1. Every recorded in-memory attempt's `params["temperature"]` is 0 for `P0` and 0.1 for `L`, and
   each `params` has exactly CH-8's key set.
4. Dry run of the same config: `P0`'s extra line shows temperature 0, and `L` has no extra line (it sets no new key).
   `report.md` shows `P0`'s temperature 0 and shows no temperature for `L` (G-6).
5. **Judge, in the task suite (S-6, S-7).** The documents runner has no judge, so a task run (`transcription,describe`,
   1 case each; `describe` added by S-7 so the judge has a rubric task) of the same config with `--judge synthetic-judge`
   (listed on A), with A scripted so both candidates' `describe` lines have status `ok` → the run finishes without an
   error; A received **at least one** chat whose `model` is `synthetic-judge` (asserted first, so an empty set can't pass
   the next check vacuously), and `<out>/<run_id>/judge/synthetic-judge.jsonl` has a line for each candidate's
   `describe`; every judge request carries the run-wide 0.1, not `P0`'s, while `P0`'s task requests (`describe`
   included) carry 0 and `L`'s carry 0.1.
6. `temperature = 2` → requests carry 2.
Cleanup: `tmp_path`.

## SC-08 — own reading format beside `--formats` variants
Requirement IDs: FR-09, FR-11
Environment: task suite `receipt_layout` (synthetic cases, 1 case); A serves `A`'s vision model, B serves `P`'s;
candidates `A` and `P` of FX-CFG-FMT; B scripted with FX-RL replies; A with `vision_answer`/`spans_answer` replies.
Actions/checkpoints:
1. `python -m evals.tasks --tasks receipt_layout --formats v7-lines,spans` → the variant names in `run.json`
   `candidates` are exactly `["A@v7-lines", "A@spans", "P"]`, in that order (config order, variants expanded in place).
2. `P`'s requests in C-ORDER (all on B) are spotting requests (SC-12.1 shape). `A@v7-lines` sends the v7-lines request,
   and `A@spans` the spans schema request.
3. Every result line and `run.json` entry of `P` carries `reading_format: "spotting"` and prompt version
   `receipt-vision-spotting-1`. The `A@*` entries carry their formats as today.
4. The task report ranks none of the three: each shows "not ranked", with no accuracy rank and no winner line.
5. Without `--formats`, a run of `--tasks transcription,receipt_layout` (`receipt_layout` is measured but never
   ranked, so a weighted accuracy needs a ranked task beside it; amendment E3): candidates `["A", "P"]`. `A` has a weighted accuracy (ranked, no format), `P` shows "not ranked"
   (own format other than `v7-lines`), and the decision section is not the format-comparison block.
Expected final state: one task run folder.
Cleanup: `tmp_path`.

## SC-09 — `spotting` can't be a `--formats` variant
Requirement IDs: FR-10
Environment: FX-SYN; FX-CFG-TODAY; **no** server listening on its base_url (a closed port), so any contact would fail
differently.
Actions/checkpoints:
1. `run(..., formats=["v7-lines","spotting"])` and `python -m evals.run --formats v7-lines,spotting` → refused with a
   message saying `spotting` is set per candidate (`reading_format` in `models.toml`). It is not a connection error, so
   it is raised before the guard (C-REFUSE; C-ORDER empty).
2. The same with `python -m evals.tasks --formats spotting` → same refusal.
3. `--formats spotting` alone → same refusal.
4. `--formats nope` (both runners) → today's refusal, whose "Choose from" list is exactly `v7-lines, v6-text,
   layout-text, spans` (no `spotting`; FR-10, G-12). `tests/test_eval_tasks.py:544` and `tests/test_evals.py:1356` pass
   unchanged.
Cleanup: `tmp_path`.

## SC-10 — no `@no-schema` for a spotting candidate; `--known-good` ignores own formats
Requirement IDs: FR-10
Environment: FX-SYN; A and B; candidates `A` and `P` of FX-CFG-FMT.
Actions/checkpoints:
1. `--compare-schema --dry-run` → the variants listed are `A`, `A@no-schema`, `P` (no `P@no-schema`), and a line names
   `P` and says it sends no schema. C-TREE unchanged.
2. The same as a real run → `run.json` candidates `["A", "A@no-schema", "P"]`.
3. `--known-good` on FX-SYN with `P` in the config → `P` runs as `P@known-good` (as any candidate, `evals/run.py:690`).
   C-ORDER holds no vision chat on B (it reads no image) and no spotting request, and `P@known-good`'s lines carry the
   known-good format, not `spotting`.
Cleanup: `tmp_path`.

## SC-11 — documents report: rank only `v7-lines` readers that aren't variants
Requirement IDs: FR-11
Environment: synthetic `results.jsonl` written by the test (no model), rebuilt with `evals.report.rebuild`. The
`run.json` candidate entries are copied from `run.json` files the changed runner wrote on fake servers (SC-25's runs,
and an SC-08.1-style `--formats` run). This way the report tells an own format from a variant by what the runner records,
not by a test-made shape.
Actions/checkpoints:
1. Candidates `A`, `B2` (no format) and `P` (`reading_format: "spotting"`) → the Decision section ranks `A` and `B2`
   only. `P` appears under the literal "compared, not ranked", and `decision_rows` holds no row for `P`.
2. Every candidate a format variant or an own format other than `v7-lines` (`A@v7-lines`, `A@spans`, `P`) → the Decision
   section is today's "**Format comparison: no model is ranked.**" block, byte-equal to `format_decision()` today.
3. **Fixed in round 2 (G-9).** Own `reading_format = "v7-lines"` candidate `O` beside `A` → **both are ranked**:
   `decision_rows` has a row for `O` and for `A`, and neither is listed "compared, not ranked". (Round 1 asserted the
   opposite.)
4. The same cases in the task report, from task runs of `--tasks transcription,receipt_layout` (amendment E3): .1 – .3
   hold, with the task report's "not ranked" wording for unranked candidates and a weighted accuracy for ranked ones.
5. `O` and `P` only → not the format-comparison block: `O` is ranked and `P` is "compared, not ranked" (FR-11: today's
   line only when **no** candidate is ranked).
6. `O` beside `A@v7-lines` (a `--formats` variant with the same format) → `O` ranked, `A@v7-lines` "compared, not ranked".
Cleanup: `tmp_path`.

## SC-12 — the spotting request
Requirement IDs: FR-12
Environment: B with `recording_model()`; FX-IMG; a prepared folder per image for `transcribe_preview`; inside
`reading_format("spotting")`.
Actions/checkpoints:
1. For each FX-IMG image, the request body parses to exactly these top-level keys: `model`, `messages`, `max_tokens`
   (8192), `stream`, `stream_options` and `temperature`, plus `seed` only if the sampling sets one. There is no
   `response_format` and no `chat_template_kwargs` (thinking unset). `messages` has length 1 with role `user`, and its
   content holds exactly one `image_url` part and one text part equal to `Spotting:` (part order as the plan fixes it,
   from paddlex). The `image_url` part has the same shape `spans` sends (`vision.py:254-256`), and its URL starts with
   `data:image/png;base64,` (G-14). There is no system message.
2. The base64 payload decodes to a PNG (signature `\x89PNG\r\n\x1a\n`) whose size, read from its header, is exactly the
   plan's U-2 table (`plans/eval-model-servers/plan.md` "Upstream facts", U-2; width×height, S-2):
   | Input | Sent |
   |---|---|
   | 600×1200 | 868×1764 |
   | 1600×900 | 1596×896 |
   | 4000×3000 | 1456×1092 |
   | 1499×1499 | 1260×1260 |
   | 1500×1000 | 1512×1008 |
   | 1499×1500 | 1260×1260 |
   Doubling is shown by 600×1200: doubled it is sent as 868×1764, undoubled it would be 588×1204. (1499×1499 is sent as
   1260×1260 with or without doubling, so it does not show doubling.) Every sent area is ≤ 2048 × 28 × 28 = 1,605,632.
3. The preview or region file on disk is byte-identical before and after (sha256).
4. Truncation: the first reply ends with `finish_reason: length` → one second request with the larger budget
   (`model_client.py:281-287`), and the same body otherwise. A second `length` → `truncated`.
5. No rescue: a reply that fails to parse produces **no** second request with another prompt or schema (OD-3).
6. `transcribe(config, image_path)` (not preview) → the same request shape, resize and PNG encoding.
Cleanup: `tmp_path`.

## SC-13 — the three ways a spotting reply fails to parse
Requirement IDs: FR-12, R-1
Environment: as SC-12, one image. B returns, in turn, FX-SPOT `blank` (and a whitespace-only stream, E1), `no-loc` (with
FX-MARK text) and `only-blank`.
Actions/checkpoints:
1. (a) Blank (`""`, and whitespace only; E1) → the stream is empty after `strip()`, so the reading fails as every
   format's empty stream does today (`model_stream.py:86-87`, `model_client.py:281-287`): two chats, with `max_tokens`
   8192 then 16384, and the error starts "The model's final response was empty". It
   quotes nothing (no `<|`). The parser alone still answers `BLANK_RESPONSE` for the same strings (SC-14).
2. (b) `no-loc` → the reading fails with the new fixed location-token message, which says the server dropped the
   location tokens. It is a `FormatError` (a `ValueError`), ≠ `BLANK_RESPONSE`, and ≠ "The reply did not fit the format.".
3. (c) `only-blank` (tokens present, but no piece has non-blank text after FR-13's text rule) → `BLANK_RESPONSE`, as
   `spans` (`format_parsers.py:98-99`).
4. No other reply fails to parse: FX-SPOT `bad-tokens`, `seven-tokens` and `zero-area` each parse to a page (SC-14.5).
5. No message contains any FX-MARK marker or any substring of the reply, in `str()` and `repr()`.
6. C-ORDER: exactly one chat per reading for `no-loc` and `only-blank` (no rescue, OD-3). For (a) blank (E1), exactly
   the two chats of .1, the app's one larger retry, and no rescue.
7. **Failure kinds (G-10).** `failure_kind(<location-token message>) == "parse_fail"`. In a documents run, a case whose
   reply is `no-loc` has `details.failure == "parse_fail"`, is not graded as unpositioned text, and is counted under
   `parse_fail` in `summary.json`. In a task run (`transcription`) the same reply's line has `failure == "parse_fail"`.
8. In both suites, a case whose reply is `only-blank` has the status and failure that CH-7 records for a blank
   v7-lines reply today (`read_failed`/`other`; `failed`/`other`), counted under `other` in `summary.json`. A case
   whose reply is `blank` (E1) is the empty-stream failure of .1: in a documents run `read_failed` with
   `details.failure == "truncated"`, counted under `truncated` in `summary.json`; in a task run (`transcription`)
   `failed` with `failure == "truncated"` (`failure_kind`, `evals/graders.py:140-141`).
9. `FAILURE_KINDS` equals CH-6's (nothing added).
Cleanup: `tmp_path`.

## SC-14 — the spotting parser, unit level
Requirement IDs: FR-13
Environment: FX-SPOT replies; no server.
Actions/checkpoints:
1. `FORMAT_PARSERS["spotting"].NAME == "spotting-parser"`, `.VERSION == "spotting-parser-1"`, and
   `READING_FORMATS["spotting"] == "receipt-vision-spotting-1"`.
2. `parse_reply("spotting", "main", two-rows)` → 4 pieces `(text, box, False)` in reply order, with boxes equal to the
   enclosing boxes `[50,100,400,130]`, `[800,102,900,128]`, `[50,200,160,230]` and `[800,200,900,230]`. Rows: 2;
   row 1 = `Bottled Water` + `2.50`, row 2 = `Total` + `2.50`.
3. **Cross-format equivalence.** The spotting page's lines, rows, indent and alignment equal those of
   `parse_reply("spans", …)` on the spans reply with the same texts and boxes (built by `spans_answer`). Both go through
   `build_rows`, so the expected values come from today's spans path.
4. `tilted` → box `[100,180,305,250]`.
5. **Unusable boxes (G-11).** `seven-tokens` → `Tip` is kept with an unusable box. It is on a row of its own, placed after
   the piece before it in the reply (`vision_layout.py:141`), and the `vision_positions_unusable` note is present (as
   for spans). The other pieces are as in .2. Each `bad-tokens` piece (nine tokens, `1001`, non-integer) → kept and
   unusable, the same way. `zero-area` → `Void` is kept and unusable (`usable()` needs right > left and bottom > top,
   `vision_layout.py:51-57`).
6. **Text rule (G-11).** `blank-piece` → the blank piece is dropped, and the page equals `two-rows`' page. `crlf` → the
   piece's text is `Bottled  Water` with CR and LF each replaced by a space and the result stripped
   (`format_parsers.py:94-96`). `only-blank` → `FormatError` matching "blank" (SC-13.3).
7. Parsing the same reply twice → equal pages (deep equality), with no shared mutable state between calls.
8. `parse_reply("spotting", "rescue", r) == parse_reply("spotting", "main", r)` for every FX-SPOT reply that parses, and
   a rescue page's `table_issue` is false.
9. Tables: empty for every reply. `handwritten` is `False` for every piece.
10. An error raised for any reply never quotes it (FX-MARK in the text, C-NOTEXT on the message).
11. The generic parser tests that iterate `FORMAT_PARSERS` (`tests/test_shared_page.py`, `:574-623` and `:697-698`) pass
    with `spotting` included, given the additive data of SC-21.8. In particular, every JSON-shaped reply in
    `test_parser_err_a_reply_that_does_not_fit…` raises a `FormatError` quoting nothing (they hold no location token).
12. **Layouts and control markers (U-1, U-3, S-4).** FX-SPOT `annotated` and `markers` each → a page equal to `two-rows`'
    (pieces, boxes, lines and rows), and no piece text holds `<|`, `|>` or `</s>`. `two-rows` with nothing between one
    piece's last token and the next piece's text → the same page. `begin-end` → the location-token `FormatError` of
    SC-13.2: `<|LOC_BEGIN|>` and `<|LOC_END|>` are not location values.
Cleanup: none.

## SC-15 — box geometry on the preview (1 px)
Requirement IDs: FR-14
Environment: FX-RL (under 1800 px); FX-RL-REG; FX-RL-BIG; the frame built as capture builds it
(`ImageFrame.of(size, 0, scale, offset)`), with the scale between the sent (resized) image and the preview as the plan
states.
Actions/checkpoints:
1. Whole image: parse the FX-RL reply with the frame → the page is positioned (`eligibility == "eligible"`), with
   pieces, positioned lines and a text block like a spans page.
2. **Reference (G-5).** For every piece, each of the four edges of the preview box is within 1 px of the **direct**
   box `[min x/1000 · W_prev, min y/1000 · H_prev, max x/1000 · W_prev, max y/1000 · H_prev] + offset`, which the test
   computes from the same tokens.
3. **Drawn boxes, under 1800 px only.** For FX-RL (long side < 1800 px), every piece's preview box is also within 1 px on
   each edge of the enclosing box of its drawn box from `receipt_layouts.draw`.
4. Region: FX-RL-REG region 2, with the reply built in 0–1000 of the region → each preview box is within 1 px of the
   direct box with offset `(37, 412)`, and (region under 1800 px) of `drawn box + (37, 412)`.
5. The sent image's size differs from the preview's (FX-RL with a side under 1500 px, so it is doubled) → .2 and .3
   still hold. This catches a mapping that uses the preview's size for the sent image's units, or the other way round.
6. No frame → `no_positions`. Frame given, but every box unusable → `no_positions`.
7. Some boxes unusable → `untrusted_positions` and the note, as spans does.
8. FX-RL-BIG (3000 px) → only .2 is asserted. No drawn-box assertion is made: at that size a correct mapping can miss a
   drawn box by more than 1 px through the 0–1000 grid alone (FR-14).
Cleanup: none.

## SC-16 — capture and replay of a spotting case
Requirement IDs: FR-15
Environment: FX-SUB `c1` (photo) with `P` (vision B `openai` spotting, reasoning on A); B scripted with a spotting reply
built from the case's truth lines with known boxes (as `truth.py:77-89` builds spans replies); `capture_stages=True`.
Actions/checkpoints:
1. `stages.json` passes C-IDX(spotting).
2. The `reader` artifact equals the raw reply bytes B sent, `<|LOC_n|>` tokens included.
3. `parser/<stem>.json` equals `parse_reply("spotting", …)` of that reply.
4. `shared_page/*.json` holds the positioned page (pieces with boxes, `to_preview` = the index's transform), and its
   boxes satisfy SC-15.2.
5. Parser replay `python -m evals.replay … --stage parser` → the replay's `shared_page` equals the captured one (deep
   equality), C-ORDER has zero new requests, and the replay's `stages.json` keeps both versions.
6. Later-stage replay (shared_page, then engine) → it runs, and the engine is not `not_run: no_positions` for a page with
   usable boxes.
7. Measures (`stage-measures.jsonl`, scorecard): `boxes_unusable` and `boxes_transformed` are counted (not
   `unsupported`), rows and indent are counted, and handwriting is `unsupported` / "not reported".
   `measures.reply_rows("spotting", reply)` returns rows (it no longer raises "Unknown reading format.").
8. Stage version labels in `report.md` and `summary.json` show `receipt-vision-spotting-1` and `spotting-parser-1`,
   never `unlabelled`.
Failure variants: **SC-16-V1** capture of a `no-loc` reply → the case line is `read_failed` with failure `parse_fail`
and the location-token message (SC-13.7); the app keeps a raw reply only once it parses
(`src/home_manager/documents/reading_stages.py:3`), so, as for a failed `v7-lines` or `spans` reply today, no stage
artifact is captured (every stage `missing`, `not_produced`), no positioned page exists, and no reply text appears in any
captured file or message (E2).
Cleanup: `tmp_path`.

## SC-17 — grading a spotting output
Requirement IDs: FR-16
Environment: a `receipt_layout` case with drawn boxes; a fixed spotting output from FX-RL; a `transcription` case with a table.
Actions/checkpoints:
1. `receipt_layout` grade → counts are present (numbers, not "not reported") for rows, money, indent, cells, alignment
   and positions (usable-box share, median overlap with drawn boxes). Handwriting precision and recall show
   "not reported".
2. The same output as a parsed spans page with the same boxes → equal counts for rows, money, indent, cells, alignment
   and positions.
3. `transcription` on the table case with a spotting output → tables are not asked for, table checks are
   `NOT_PRODUCED`, and the case is graded on text, as for spans (`evals/tasks/transcription.py:88`).
Cleanup: none.

## SC-18 — `summary.json` gains only the label
Requirement IDs: FR-17, Invariants (privacy)
Environment: a capture run as in SC-16, with FX-MARK seeded in every spotting piece text and in B's model id, plus a
`no-loc` case.
Actions/checkpoints:
1. `rebuild` → `summary.json` passes `check_summary`, and its `reading_format` value for `P` is `spotting`.
2. C-NOTEXT(`summary.json`) and C-NOTEXT(terminal output of a private-style run). `allowed_keys()` after the change
   equals CH-6's set exactly (OD-6: no provider, thinking or per-candidate temperature).
3. No list of four numbers (a box) appears anywhere in `summary.json` (structural scan).
4. `check_summary` with `reading_format: "nope"` still refuses.
Cleanup: `tmp_path`.

## SC-19 — dry runs show servers, format, thinking, temperature and emptying
Requirement IDs: FR-18, FR-08
Environment: FX-SYN; A and B. **FX-CFG-MIX-19**: FX-CFG-MIX with `M`'s `temperature` set to `0.1` (equal to the run's).
Also FX-CFG-TODAY.
Actions/checkpoints:
1. `run(..., dry_run=True)` with FX-CFG-MIX-19 → the printout is today's lines for this config followed by:
   - exactly one extra line for `M`, naming vision B + `openai`, reasoning A + `lmstudio`, format `spotting` and thinking
     `vision false`, with **no** temperature (it equals the run's, G-6);
   - **no** extra line for `L` (it sets none of the new keys);
   - one line saying A will be emptied before requests to B.
   The extra lines come after today's lines.
2. The same with `M`'s `temperature = 0` → `M`'s line also shows temperature 0, and nothing else changes.
3. The same in `python -m evals.tasks --dry-run`.
4. FX-CFG-TODAY (plain, `--formats`, `--compare-schema`) → lines exactly CH-3, in both runners.
5. The SC-24 config (vision B `openai`, reasoning A2, `base_url` A) → one emptying line for A and one for A2.
6. C-TREE unchanged after every dry run, and C-ORDER holds no `POST`.
Cleanup: `tmp_path`.

## SC-20 — reasoning replay on another server
Requirement IDs: FR-19 (with FR-02, FR-04, FR-05, FR-06, FR-07, FR-08)
Environment: a synthetic capture made with A only (`L`); A (the reasoner loaded); B lists `synthetic-reasoner-b`; replay
config `[server] base_url = A`, candidate `R` with `reasoning = "synthetic-reasoner-b"`, `reasoning_url = B`,
`reasoning_provider = "openai"`, `reasoning_thinking = false`, `temperature = 0`.
Actions/checkpoints:
1. `python -m evals.replay … --stage reasoning --config replay.toml` → every reasoning chat is on B, C-ORDER-EMPTY(A, B)
   holds, and C-B-ONLY(B) holds.
2. Every B request carries `chat_template_kwargs.enable_thinking: false` and `temperature: 0`.
3. The replay's `run.json` entry for `R` passes C-ROLES(reasoning=(B, `"openai"`, `false`)) (plus vision if the replay
   names one) and has `sampling` with temperature 0. Its `identity.reasoning` is B's (`quantization: "unknown"`), and no
   `/api/v0` request reached B.
Failure variants:
- **SC-20-V1** A's unload answers 500 → each case is not sent to B and is recorded with status `load_fail` and failure
  `load_fail` (FR-05, G-8). B saw no chat, and later cases run.
- **SC-20-V2** `reasoning_url` on the relay port → C-REFUSE before the replay folder exists.
Cleanup: `tmp_path`.

## SC-21 — the app is byte-identical
Requirement IDs: FR-20
Environment: CH-5, CH-6; synthetic test library in `tmp_path`; A (native on) as the app's server.
Actions/checkpoints:
1. The app's photo reading through `transcribe_preview`, with no eval scope → the request bytes equal CH-5 (no
   `chat_template_kwargs`, no `Spotting:`, v7-lines schema), and `result.json`, the stage record and the raw-reply files
   equal CH-5.
2. **Process-wide scope (S-3).** The eval settings scope is process-wide, following `reading_format`
   (`vision.py:166-185`).
   - Two eval scopes entered from two threads (one sets `spotting`, thinking off and B as `openai`; the other sets
     other values) take turns: the second enters only after the first exits, each sees its own values for its whole
     block, and today's defaults are back after both, as `tests/test_reading_formats.py:109` shows for the reading
     format.
   - The app read of .1, run in the same process after those scopes exited, and from a thread with no eval scope while
     no scope is active → still equal to CH-5 (request bytes and the request log).
   - An app read while an eval scope is active in another thread is out of scope and not asserted, as it is today for
     the reading format.
3. `VisionConfig().model_dump()` / `ReasoningConfig().model_dump()` (default and all-set) equal CH-5. Neither model has a
   field named `thinking`, `provider`, `chat_template_kwargs`, `url` or `reading_format`.
4. `PUT /api/vision-settings` and `PUT /api/reasoning-settings` with a valid body plus `thinking: false`, plus
   `provider: "openai"`, plus `chat_template_kwargs: {...}` (each alone) → 422, with response bodies equal in shape to
   CH-5's unknown-key response. The saved settings files are byte-identical before and after, and the `GET` responses
   equal CH-5.
5. CH-6 constants are unchanged: `READING_FORMATS["v7-lines"]`, `FORMAT_PARSERS["v7-lines"].VERSION`, `VISION_VERSION`,
   `DEFAULT_FORMAT == "v7-lines"`, `DEFAULT_TEMPERATURE`, `VOLATILE_METADATA`.
6. App residency: the app's `ensure_loaded` against B (no native API) keeps today's JIT fallback (it logs "relying on JIT
   loading") and sends no unload to A. `tests/test_residency.py` passes unchanged.
7. `active_format()` outside any eval scope is `v7-lines`, and `reading_stages.py` still parses with
   `FORMAT_PARSERS["v7-lines"]` only (static check: no `spotting` literal under `src/home_manager/app/` or in
   `documents/reading_stages.py`).
8. **Full suite and the allowed test edits (G-12).** `python -m pytest -q` passes. The diff of `src/home_manager/`
   touches only `models/vision.py`, `documents/format_parsers.py`, `models/model_client.py` and `models/residency.py`.
   `git diff --stat` of `tests/test_reading_stages_unchanged.py tests/reading_stages_baseline.py` is empty, and so is
   the diff of `tests/reading_stages_data/` apart from new files under `pins/spotting-parser/`. In `git diff HEAD --
   tests/`, the **modified** existing files are only these, and each change is additive:
   - `tests/test_reading_formats.py`: the "Choose from" message at `:91` names the five formats, and the
     `READING_FORMATS` pin at `:142-143` gains the `spotting` entry. No other expectation in the file changes.
   - `tests/test_reading_stages_static.py` (amendment E3): the reading-stages guard `test_ck_static_5` lists the
     existing test files allowed to differ from `b98b017` in `EDITED_TESTS`. It gains an entry for
     `tests/test_reading_formats.py`, checked by a rule that allows only the two lines above: each changed `assert`
     line equals its base line with `spotting` added (`, spotting` in the "Choose from" message, and
     `"spotting": "receipt-vision-spotting-1"` in the pin). Any other change to that file still fails the guard, and the
     existing entries and their rules are unchanged.
   - `tests/test_shared_page.py`: `:584` expects `table_issue` false for `spotting` as for `spans`, and `:626-628` pins
     gain `"spotting": ("spotting-parser", "spotting-parser-1")` and `"spotting"` in the set.
   - `tests/reading_stages_fixtures.py`: `PIN_REPLIES` (`:753`) gains `("spotting", "main")` and `("spotting", "rescue")`,
     and `parser_pin_cases` (`:769`) may pass the frame to `spotting` as it does to `spans` (today
     `frame if name == "spans" else None`; for example `name in ("spans", "spotting")`), so `spotting`'s pins carry
     mapped boxes. The frame and the other formats' arguments are unchanged (GR-3).
   The **added** files are only the pin goldens under `tests/reading_stages_data/pins/spotting-parser/` (made by
   `parser_pin_cases`, `:766-770`), the fidelity fixtures under `tests/stage_replay_data/fidelity/spotting/` (at least
   one `good*` and one `planted*` or `newline_in_a_line`, as `tests/test_stage_replay_measures.py:195-199` requires),
   and this feature's own new test files and data. "Additive" is checked in the diff: every removed line is replaced by
   a line holding the same expectations for the other formats plus `spotting`. `tests/test_eval_tasks.py` and
   `tests/test_evals.py` are unmodified, which includes the four-name "Choose from" lists at `:544` and `:1356`
   (SC-09.4).
9. **Identity outside a scope (S-1).** With no eval scope active, `model_identity` for CH-5's configs on A and on B → the
   C-ORDER `(method, path)` log and the returned `(fingerprint, metadata)` equal CH-5's identity capture: both still ask
   `GET /api/v0/models/<id>`. The same after an eval scope naming B `openai` has exited. CH-6's `VOLATILE_METADATA` is
   unchanged (.5). The app's photo read of .1 sends the request log CH-5 recorded, identity lookups included.
10. **Identity inside a scope (S-1).** Inside an eval scope that names B as `openai` and A as LM Studio: `model_identity`
    on B sends B only `GET /v1/models` (no `/api/v0` request) and returns CH-5's B result (B has no details today
    either); `model_identity` on A in the same scope still sends `GET /api/v0/models/<id>` and returns CH-5's A result.
    The same holds for a call from a worker thread started inside the scope.
Cleanup: `tmp_path`, stop A.

## SC-22 — docs and the order to run it
Requirement IDs: FR-21, FR-22
Environment: built feature; FX-SYN; A and B.
Actions/checkpoints (CK-DOCS):
1. `docs/evals.md` has a model-servers section naming: `vision_url`, `vision_provider`, `reasoning_url`,
   `reasoning_provider`, `vision_thinking`, `reasoning_thinking`, `temperature`, `reading_format`; the providers
   `lmstudio` and `openai`; that LM Studio is emptied before another server is called; that LM Studio must be running at
   `[server] base_url` for any run with an `openai` role, or every such case is `load_fail` (G-13); that `llama-server`
   keeps its model loaded until stopped and should be stopped before LM Studio-only runs (OD-4); the `llama-server`
   setup with `PaddlePaddle/PaddleOCR-VL-1.8-GGUF`, BF16, 936 MB model and 882 MB `mmproj`, an alias,
   `--ctx-size 16384`, a loopback port, the special-token setting (U-3) and the `mmproj` pixel-limit setting; an example
   `[[candidate]]`; and the order to run it.
2. The three notes are present: **context size** (R-2: about 2,048 image tokens plus a long reply can run out at 16,384,
   and `truncated` is the signal); **thinking on LM Studio** (R-5: the recorded `thinking` is what was requested, and
   LM Studio's per-model setting governs there); **timing** (OD-7: a mixed candidate's wall time includes a model reload
   per case).
3. "Reading formats" has a `spotting` row and says it is set per candidate. The "LM Studio only" sentences in
   "Architecture", "Reading formats" and "The private corpus" ("Local-only guard") say any loopback server but the
   relay (text scan: no remaining "LM Studio on this computer only").
4. `evals/models.toml` shows the new keys commented out. `tests/test_evals.py:499` passes, and `load_config` of the file
   equals CH-1 (the comments change nothing).
5. Every `docs/<doc>.md "Heading"` citation in changed code resolves to an existing heading (scan).
6. The order (FR-22): step (1), the `python -m evals.tasks --tasks receipt_layout …` command, and step (2), the
   `python -m evals.synthetic` + `python -m evals.run …` commands, copied from the doc, run with `--dry-run` on FX-SYN
   with the doc's example candidate pointed at A and B → exit 0. Step (3) is **never run** by a test or agent.
7. `docs/open-work.md` item 3 is replaced by what is left (for example TeleOCR and corpus numbers); checked at validation.
Cleanup: `tmp_path`.

## SC-23 — a server change is noted in the regression diff
Requirement IDs: FR-23 (was "Conditional: R-3"; R3-1 – R3-5 are now .1 – .5)
Environment: FX-SUB `c1`, `c2`; A, B; candidate `X` (vision `synthetic-vision`, reasoning `synthetic-reasoner`). Runs
are made one after another in the same corpus, with the same split, so the later run's `previous_run`
(`evals/report.py:251-265`) is the earlier one. The CH-2 run folder serves as "a run by today's code".
Actions/checkpoints:
1. Run 1: `X` vision on A `lmstudio`. Run 2: `X` vision on B `openai` (vision model listed on B). `rebuild` run 2 →
   `X`'s "Compared with <run 1>" line in `report.md` carries a note naming the role `vision`, the old URL A and provider
   `lmstudio`, and the new URL B and provider `openai`, in that order (exact wording per plan). There is no note for
   `reasoning` (unchanged).
2. Previous = the CH-2 run (no `roles` in `run.json`), current = a run of this feature with every role on the same
   `[server] base_url` and `lmstudio` → no note. Missing per-role keys are read as that run's top-level `base_url` and
   `lmstudio`.
3. Previous = the CH-2 run, current = a run whose `[server] base_url` alone changed (both roles default; A moved to a new
   port) → a note for **each** role on it (`vision` and `reasoning`), each naming old URL/`lmstudio` → new URL/`lmstudio`.
4. `summary.json` of run 2 is byte-identical with and without the note. Build it from the same results once with
   previous = run 1 and once with no previous run (or with previous = a run on the same servers). `allowed_keys()`
   equals CH-6's.
5. Task suite: two task runs (`transcription`, 1 case) in one `--out` folder, the first with `X` vision on A `lmstudio`
   and the second on B `openai` → the second report's "compared with" line(s) for `X` carry the same note. Either form
   passes: the note on each of `X`'s per-task lines, or on one of them; the plan picks which (FR-23, GR-5). This holds
   **even when nothing newly fails or passes**. Today that line is printed only when there is a diff
   (`evals/tasks/report.py:201-204`), and FR-23 prints it whenever a note applies. In the documents report the line is
   always printed when a previous run exists (`evals/report.py:1091-1094`); this stays so.
6. Not noted: `X` keeps its servers but changes `vision_thinking` (unset → `false`) and `temperature` (unset → 0) → no
   note. A candidate present in only one of the runs → no note and no error.
7. A provider-only change (same URL, `lmstudio` → `openai`; the earlier run used that URL as `lmstudio`, the later one as
   `openai`) → a note naming the provider change.
8. Reasoning replays still have no regression diff (`evals/report.py:247`): a replay's report has no "Compared with"
   line and no note.
9. **Mixed-candidate timing sentence (OD-7, S-5).** A documents run of FX-CFG-MIX on FX-SUB (`M`: vision B `openai`,
   reasoning A `lmstudio`; `L`: LM Studio only) → `report.md` holds the reload-per-case sentence (wording per the plan,
   P8) exactly once, in `M`'s section, naming B's URL; `L`'s section has none. A candidate whose roles are all
   `lmstudio`, or all `openai`, gets none, and a reasoning replay's report (SC-20) has none. `summary.json` is
   byte-identical with and without the sentence. A run of today's config gives `report.md` equal to CH-2 (SC-01.2).
Expected final state: run folders only; no change to any earlier run's files (C-TREE of run 1 and of the CH-2 copy are
unchanged after building run 2's report).
Cleanup: `tmp_path`, stop A, B.

## SC-24 — `[server] base_url` and called decision URLs are LM Studio servers
Requirement IDs: FR-01, FR-02, FR-04, FR-05, FR-18
Environment: candidate `M2`: vision `paddle-ocr-vl` on B `openai`, reasoning on A2 (`lmstudio`, another port);
`[server] base_url` = A, with a loaded generative model and no role on it. FX-SUB `c1`, `c2`; C-ORDER on all servers.
Actions/checkpoints:
1. Documents run → C-ORDER-EMPTY(A, A2, B): before each B chat, both A and A2 hold no generative model. A's loaded model
   is unloaded though no role uses A. C-B-ONLY(B).
2. A is never asked to `load` anything during the run (no role uses it, so nothing reloads it).
3. `[server] base_url` on a closed loopback port (A2 and B as before) → the run is **not** refused by the guard: the
   guard still checks it (FR-02), but its relay probe treats a connection error as "not the relay"
   (`evals/guard.py:44-45`), and no model is listed on `base_url` since no role or judge uses it (FR-02, GR-4). The run
   folder is created. Each case is `load_fail`, with an error naming the `base_url`. B saw no chat, and the run
   finishes (also SC-05-V6).
4. `[server] base_url` on a fake without the native API (`/api/v1/models` → 404) → not refused by the guard either (the
   404 is a `ModelHTTPError`, a `ValueError`, `model_client.py:70`, swallowed at `evals/guard.py:44-45`). Each case is
   `load_fail`, B saw no chat (also SC-05-V7).
5. Config with `vision_url` = `[server] base_url` and `vision_provider = "openai"` → refused by `load_config`, naming
   the candidate, `vision_url` and the URL (C-REFUSE; also SC-02.8).
6. `[server] base_url` on the relay's port, no role on it → refused by the guard (`evals/guard.py:35-36`) with a
   `GuardError`, as today (`check_server(config["base_url"], …)`, `evals/run.py:720`; FR-02, GR-4): no
   `results/<run_id>/` exists, and no fake server saw a `/chat/completions` or an `unload` (`network_guard=True` here).
   The same for a `base_url` whose `/api/v1/models` listing carries the relay's marker (`evals/guard.py:46-47`).
7. **Called decision URLs (task suite).** Candidate with vision on B `openai` and an `lmstudio` decision model on A3
   (its own `decision_url`, model loaded):
   - `--tasks transcription,decisions` (the run calls the decision model) → C-ORDER-EMPTY(A, A3, B) at every B chat;
   - `--tasks transcription` (the decision model is not called) → A3 is not emptied: C-ORDER holds no request on A3 at
     all (the guard does not check it either, `evals/tasks/runner.py:126-128`).
8. Dry run of the config in .1 → one emptying line for A and one for A2 (SC-19.5). For .7 with `decisions`, a line for
   A3 too; without `decisions`, none for A3.
Expected final state: run folders only; with .3 and .4 the run folder exists, and every line is `load_fail`.
Cleanup: `tmp_path`, stop every server.

## SC-25 — an own `v7-lines` is ranked, `--formats` variants are not
Requirement IDs: FR-09, FR-11
Environment: FX-SYN subset (FX-SUB) on A and B; task suite `receipt_layout` (1 case); candidates `O`
(`reading_format = "v7-lines"`, vision on A), `A` (no format) and `P` (spotting on B) of FX-CFG-FMT.
Actions/checkpoints:
1. Documents run with `O`, `A`, `P` → `run.json` candidates `["O", "A", "P"]`, and `O` runs once under its own name with
   v7-lines requests. The documents Decision section ranks `O` and `A` (each has a `decision_rows` row) and lists `P`
   under "compared, not ranked". It is not the format-comparison block.
2. `O`'s result lines and `run.json` entry carry `reading_format: "v7-lines"` and `READING_FORMATS["v7-lines"]` as the
   prompt version.
3. Task run `python -m evals.tasks --tasks transcription,receipt_layout --formats v7-lines` (amendment E3) with `O`, `A`, `P` → `run.json` candidates
   `["O", "A@v7-lines", "P"]` (`O` and `P` are not expanded; FR-09). The task report gives `O` a weighted accuracy (the
   only ranked candidate), and `A@v7-lines` and `P` each show "not ranked" (G-9).
4. The existing `--formats` tests (`tests/test_eval_tasks.py:596`, `:638`; `tests/test_evals.py:1321`) pass unchanged.
Cleanup: `tmp_path`, stop A, B.

## Decided defaults (formerly the OD dependency index)
All seven open decisions were decided as their recommended defaults, so no row here is conditional any more. This table
only shows where each decision is checked.
| Decision | Checked in |
|---|---|
| OD-1 providers `lmstudio`/`openai` | SC-02.1, .6, .8; SC-22.1; every fixture's provider strings |
| OD-2 per-role thinking keys | SC-02.3; SC-06; SC-19.1; SC-22.1 |
| OD-3 no rescue for spotting | SC-04.2; SC-12.5; SC-13.6 |
| OD-4 no detection of `llama-server` residency | SC-04-V7; SC-22.1 |
| OD-5 `temperature` only per candidate | SC-02.4; SC-07 |
| OD-6 `run.json` gains `roles` + `sampling`; `summary.json` only the label | SC-01.2; SC-06.6; SC-07.2; SC-18.2; SC-23.4 |
| OD-7 a reload per case, reported as is | SC-04.3; SC-22.2; SC-23.9 (report sentence, S-5) |

## Failure, retry and duplicate variants (summary)
| Variant | Where |
|---|---|
| Config refusals (provider, URL, thinking, temperature, format, duplicate names, one URL with two providers) | SC-02, SC-24.5 |
| Guard / listing refusals per role server; `base_url` on the relay port | SC-03, SC-20-V2, SC-24.6 |
| LM Studio unload 500, listing 500, stopped; every case; task suite; mid-case; replay | SC-05, SC-05-V1 – V8, SC-20-V1 |
| `[server] base_url` unreachable or without the native API | SC-05-V6, V7, SC-24.3, .4 |
| `openai` server stops mid-run | SC-04-V5 |
| `chat_template_kwargs` rejected, no retry without it | SC-04-V6 |
| Blank (empty-stream) reply and its budget retry (E1), token-free reply, all-blank pieces, truncation and budget retry, no rescue | SC-13, SC-12.4, SC-12.5 |
| Malformed location tokens, zero-area quad | SC-14.5 |
| Restart: interrupted while LM Studio was empty | SC-04-V4 |
| Duplicates: own-format name colliding with a variant | SC-02.7 |
| Concurrency: eval scopes in two threads take turns; app reads outside any scope (process-wide scope, S-3) | SC-21.2 |
| Retry of a whole run | Not resumable (spec "Restart"); nothing tested |

## Traceability
| Requirement | Scenarios / checks | Test file (proposed) |
|---|---|---|
| FR-01 | SC-01.1, SC-02.1, .2, .6, .8, SC-24.5, CH-1 | test_eval_model_servers_config.py |
| FR-02 | SC-03, SC-20-V2, SC-24.3, .4, .6 | test_eval_model_servers_run.py |
| FR-03 | SC-04.2, .8 (task suite, S-6; with `describe`, S-7), SC-04-V1 | test_eval_model_servers_run.py |
| FR-04 | SC-04.3, .4, .5, SC-04-V2 – V4, SC-20.1, SC-24.1, .2, .7, SC-21.10 | test_eval_model_servers_run.py, test_eval_model_servers_app.py |
| FR-05 | SC-05, SC-05-V1 – V8, SC-20-V1, SC-24.3, .4 | test_eval_model_servers_run.py |
| FR-06 | SC-01.2, SC-04.5, .6, .9, SC-06.6, SC-07.2, SC-20.3 | test_eval_model_servers_run.py |
| FR-07 | SC-02.3, SC-06, SC-04-V6, SC-20.2, SC-01.3, CH-8 | test_eval_model_servers_run.py |
| FR-08 | SC-02.4, SC-07 (.5 in the task suite, S-6; with `describe`, S-7), SC-19.1, .2, SC-20.2, SC-01.3 | test_eval_model_servers_run.py |
| FR-09 | SC-02.5, .7, SC-04.5, SC-08.1 – .3, SC-25.1 – .3 | test_eval_model_servers_run.py |
| FR-10 | SC-09, SC-10 | test_eval_model_servers_config.py |
| FR-11 | SC-08.4, .5, SC-11, SC-25 | test_eval_model_servers_report.py, test_eval_model_servers_run.py |
| FR-12 | SC-12, SC-13, CH-7 | test_spotting.py |
| FR-13 | SC-14 (.12 layouts and markers, S-4) | test_spotting.py |
| FR-14 | SC-15 | test_spotting.py |
| FR-15 | SC-16 | test_spotting_stages.py |
| FR-16 | SC-17 | test_spotting_stages.py |
| FR-17 | SC-18 | test_spotting_stages.py |
| FR-18 | SC-19, SC-01.5, SC-07.4, SC-24.8, CH-3 | test_eval_model_servers_config.py |
| FR-19 | SC-20, SC-05-V8 | test_eval_model_servers_run.py |
| FR-20 | SC-21 (.2 scope S-3; .9, .10 identity S-1), SC-04.4, .5, SC-01.4, SC-09.4, SC-14.11, CH-4 – CH-6 | test_eval_model_servers_app.py + full suite |
| FR-21 | SC-22.1 – .5, .7 | test_eval_model_servers_docs.py + validation |
| FR-22 | SC-22.6 | test_eval_model_servers_docs.py |
| FR-23 | SC-23 (.9 mixed-candidate sentence, S-5) | test_eval_model_servers_report.py |
| Invariants (loopback, privacy, one model per LM Studio) | SC-03, SC-04.3, SC-13.5, SC-14.10, SC-18, SC-24.1 | as above |
| Errors section | SC-02, SC-03, SC-04-V4 – V6, SC-05, SC-12.4, SC-13 | as above |
| R-1 | SC-13 | test_spotting.py |
| R-2 | SC-22.2 (docs only) | validation |
| R-3 → FR-23 | SC-23 | test_eval_model_servers_report.py |
| R-4 | SC-04.9 | test_eval_model_servers_run.py |
| R-5 | SC-06.6, SC-22.2 | test_eval_model_servers_run.py |

Scenario coverage: SC-01 – SC-25 each have their own section with numbered checkpoints above.

## Gaps (round 2)
GR-1 – GR-5 are settled in the spec ("Gaps from the test contract") and their checkpoints updated (SC-01.3, SC-04-V5,
SC-04-V6, SC-07.3, SC-21.8, SC-23.5, SC-24.3, .4, .6). No spec gap is open.

### Untestable / flagged acceptance criteria
- **FR-22 step (3)** (donated corpus) is never run by a test or agent; only its text is checked.
- **U-1 – U-4** are settled by the plan from the `paddlex` and `llama.cpp` sources ("Upstream facts"). SC-12.2's exact
  sizes are its U-2 table, `spotting_answer` writes its U-1 plain layout and FX-SPOT `annotated` its annotated one, and
  the identity field names (SC-04.5) are its U-4 statement. Real `llama-server` behaviour (U-3 token streaming with
  `--special`, U-4 listing) isn't asserted by any test.
- **R-5** "what was requested" for LM Studio can't be checked against LM Studio. Only the recorded value and the doc
  sentence are testable.
- **FR-21 open-work replacement** is checked at validation (doc review), not by a unit test.
- **OD-7 timing** (wall time includes a reload) is documented, not asserted numerically. Its order is asserted in
  SC-04.3.
