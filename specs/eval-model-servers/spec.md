# Eval model servers: candidates on any local server, and the `spotting` reading format
Feature: eval-model-servers

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: nothing approved. This is feature 3 of the four decided in `specs/reading-stages/interview.md` (D12, D13). It
builds on the approved and built `specs/reading-stages` (shared page, format parsers, raw replies) and
`specs/stage-replay-evals` (capture, replay, scorecard), which deferred per-candidate servers, thinking off and
`spotting` to this feature (`specs/stage-replay-evals/spec.md:29`). It changes the eval suite; the shared model code it
touches is listed in FR-20 and must leave the app byte-identical. Source requirements: `docs/open-work.md` "Models and
evals", item 3 "`eval-model-servers`, with the `spotting` format" (`docs/open-work.md:110-145`). Written against HEAD
`6605121`.

## Decisions already made (not to be re-asked)
From `specs/reading-stages/interview.md`:
- **D2.** The app reads photos with `v7-lines` only. `spans` and `spotting` are eval-only (`interview.md:17`).
- **D12.** Models on other local servers are compared in the eval suite only: per-candidate server URL and provider,
  LM Studio unloaded before another server is called, model identity for other servers, thinking off per candidate,
  per-candidate reading format and sampling, and `spotting` as an eval-only format beside `spans` with its own prompt
  version and a location-token parser into the shared page type, so PaddleOCR-VL on `llama-server` can be scored. App
  support for other servers stays in open work (`interview.md:27`).
- **D13.** Order 1 → 2 → 3; this is 3. Its own spec, approval, plan and approval (`interview.md:28`).
- **Feature 4 (`donate-raw-replies`) is out of scope** (`specs/reading-stages/spec.md:79-80`).
From the brief for this spec:
- **Eval suite only.** The app keeps LM Studio and `v7-lines`; every change to shared code (`models/vision.py`,
  `documents/format_parsers.py`, `models/model_client.py`, `models/residency.py`) is inert unless an eval selects it.
From the human's review of the first draft and of `test-contract.md` (2026-12-14):
- **OD-1 to OD-7** are decided by the human, each as its recommended default (see "Decisions made by the human").
- **R-3 is accepted** (FR-23, SC-23). R-1 and R-4 stand as written; R-2 and R-5 become doc notes (FR-21).
- **The gaps G-1 to G-14 and GR-1 to GR-5** found by `design-tests` are settled as listed under "Gaps from the test contract".
From the plan (`plans/eval-model-servers/plan.md` "Points where the approved spec needs changing", 2026-12-14):
- **S-1 to S-6 are settled** as listed under "Amendments from the plan". U-1 to U-4 are settled by the plan's "Upstream
  facts" and recorded below.

## Goal / users / scope / non-goals
**Goal.** Score a vision model that does not run in LM Studio, PaddleOCR-VL-1.8 on `llama-server` reading with its own
text-spotting mode, on the same runs, graders and stage captures as the LM Studio candidates, so the app's image reader
can later be chosen from numbers (`docs/open-work.md:113-122`).

**User.** The developer, in their own terminal. A coding agent may run and inspect everything on synthetic data and
fake loopback servers only (CLAUDE.md "Donated document corpus").

**Scope.**
1. Per-candidate servers: each candidate's vision and reasoning models may name their own loopback URL and provider,
   as decision models already do with `decision_url` and `decision_provider` (`evals/run.py:86`, `evals/run.py:109-112`).
2. LM Studio unloaded before any request to a server that is not LM Studio.
3. `run.json` (and the stage index) identity for models on servers that are not LM Studio.
4. Thinking switchable off per candidate and role (`chat_template_kwargs: {"enable_thinking": false}`).
5. A reading format and a temperature per candidate in `models.toml`.
6. The `spotting` reading format: its reader in `models/vision.py` beside `spans`, its format parser in
   `documents/format_parsers.py`, and its place in capture, replay, measures, grading and reports.
7. Docs: the `llama-server` setup and the order to run it in `docs/evals.md`; `docs/open-work.md` item 3 replaced by
   what is left.

**Non-goals.**
- Any app change: the app's settings, Settings page, API, saved data, residency and photo reader (D2, D12). App support
  for Ollama, vLLM or `llama-server` stays in open work (`docs/open-work.md:146-153`, the "App: model servers other than
  LM Studio" item).
- PaddleOCR-VL's document-parsing mode (PP-DocLayoutV4 regions); only text spotting is read (`docs/open-work.md:113-118`).
- Raw replies in donations (feature 4, `donate-raw-replies`).
- Choosing the app's image reader, or ranking formats (`docs/evals.md:479-484`).
- Tilt or perspective correction beyond what `build_rows` already does (`docs/open-work.md` "Tilt and perspective").
- Managing `llama-server`'s own residency (it serves one model per process and has no unload API); see OD-4.
- TeleOCR (named in `docs/open-work.md:122` as a later comparison); it fits the same mechanism but is not set up here.
- A registry of alternative parsers (`docs/open-work.md:96-97`).

## Existing behavior (verified paths, assumptions, unknowns)
Verified (read for this spec):
- **One server per run.** `load_config` reads one `[server] base_url` (`evals/run.py:91`) and a candidate is only
  `{name, vision, reasoning}` plus optional `decision`, `decision_provider` (`lmstudio` or `systemone`) and
  `decision_url` defaulting to the run's URL (`evals/run.py:93-112`). The example config says both models are "served
  by LM Studio on this computer" (`evals/models.toml:1-7`) and shows a decision model on its own port
  (`evals/models.toml:49-53`).
- **Where the URL is used.** The documents pipeline configures vision and reasoning on the one `base_url`
  (`evals/run.py:579-580`); the task runner does the same in `task_config` except for decision models
  (`evals/tasks/runner.py:54-62`). The task runner already guards a decision URL that differs from the run's on its own
  (`evals/tasks/runner.py:122-128`) and identifies a decision model on its own URL (`evals/tasks/runner.py:162`).
- **The guard.** `check_server` accepts `endpoint_url`'s form `http://127.0.0.1:PORT/v1` (`src/home_manager/models/vision.py:45-60`),
  refuses the relay's port and role aliases, and probes `/api/v1/models` for the relay's marker (`evals/guard.py:29-48`);
  `install_network_guard` allows loopback connections only (`evals/guard.py:51-75`). Any loopback port but the relay's
  is already accepted.
- **Residency.** `load_models` calls `ensure_loaded` for the candidate's vision then reasoning model on the run's URL
  (`evals/run.py:668-678`). `ensure_loaded` asks LM Studio's native `/api/v1/models`, unloads every other generative
  model and loads the target (`src/home_manager/models/residency.py:72-104`); a server without that API is remembered
  and left to JIT loading with a log line "relying on JIT loading" (`residency.py:86-89`). It runs before every chat
  request (`src/home_manager/models/model_client.py:264-271`). So with a candidate on another server, LM Studio's
  last-loaded model stays on the GPU beside it.
- **Identity.** `model_identity` fingerprints the `/v1/models` entry and adds LM Studio's `/api/v0/models/<id>` details
  when present (`model_client.py:137-158`); `evals/run.py` `identity` reads quantization, architecture and context
  length only from those details (`evals/run.py:187-192`), so another server records `unknown` for all three.
  `run.json` holds one `base_url` and per-candidate identity on that URL (`evals/run.py:763-773`).
- **Sampling.** `[sampling]` is one run-wide `Sampling` (`evals/run.py:89-90`; `vision.py:63-83`), whose unset fields
  are dropped from every dump so saved settings and run options stay byte-identical (`vision.py:64-80`).
  `apply_sampling` sets `temperature` (default 0.1, `model_client.py:29`), `seed` and `stream` on every request
  (`model_client.py:240-249`). Only `--compare-schema` varies sampling per candidate (`evals/run.py:125-130`, `167-169`).
  No request ever carries `chat_template_kwargs` (repository-wide search: the term appears only in `docs/open-work.md`).
- **Reading formats.** `READING_FORMATS` maps four names to prompt versions and `DEFAULT_FORMAT = "v7-lines"`
  (`vision.py:36-39`). The format is a process-wide choice, never a `VisionConfig` field, so `PUT /api/vision-settings`
  cannot change it (`vision.py:166-194`). `transcribe` sends the image file's bytes as they are and dispatches
  non-default formats through `FORMAT_READERS` (`vision.py:314-325`). Every reader sends a `response_format` JSON
  schema (`vision.py:271-311`, `343-358`) with `max_tokens` 8192 and a rescue call; the stream reader keeps the
  `delta.content` text exactly (`src/home_manager/models/model_stream.py:47-58`).
- **`--formats`.** `format_variants` runs every candidate once per named format as `<name>@<format>`
  (`evals/run.py:146-150`); both runners call it (`evals/run.py:702`, `evals/tasks/runner.py:98-99`). A candidate with a
  `reading_format` is compared, never ranked (`evals/report.py:773`, `787-792`; `evals/tasks/report.py:76`, `157-163`).
- **Format parsers.** `parse_reply` dispatches on `READERS` (`src/home_manager/documents/format_parsers.py:167-179`);
  `FORMAT_PARSERS` holds one versioned `FormatParser` per format (`format_parsers.py:264-267`). `spans` pieces are
  `(text, [left, top, right, bottom], handwritten)` and rows come from `vision_layout.build_rows`
  (`format_parsers.py:85-107`; `src/home_manager/documents/vision_layout.py:137-149`), which uses only relative
  positions, so pixels or 0–1000 build the same rows (`docs/evals.md:404-406`). A positioned page needs a frame;
  `positions` is used only when `format == "spans"` (`format_parsers.py:226-230`).
- **Format names in the eval code.** Code keyed on `spans` that a positioned format must reach: capture's positioned page
  (`evals/stages/capture.py:323-327`), replay's (`evals/stages/recompute.py:331`), stage measures
  (`evals/stages/measures.py:104-128` `reply_rows`, which raises "Unknown reading format." for any other name, and its
  `spans` checks at `188`, `211`), the grader's format lists (`evals/layout_grading.py:21-22`, `31`, `387`), the
  transcription task's no-tables rule for `spans` (`evals/tasks/transcription.py:88`), known-good inputs
  (`evals/stages/truth.py:74`, `83`: `spans` or `v7-lines` only, unchanged here), the stage version labels and summary
  allowlist (`evals/report.py:445-446`, `533-536`, `575`). Capture records the reader and parser versions from the
  format (`evals/stages/capture.py:278-281`); a parser replay re-parses the saved replies by format
  (`evals/stages/recompute.py:298-299`).
- **Docs that say "LM Studio only".** `docs/evals.md` "Architecture" ("One model at a time", "Sampling", "Results"),
  "Reading formats" ("The guard is unchanged: LM Studio on this computer only", under "Running it") and "The private
  corpus" ("Local-only guard") describe one LM Studio server. The judge builds its config on the run's URL
  (`evals/judge.py`).
- **Tests that pin today's behaviour.** `tests/test_reading_formats.py` (prompt versions, "a format is never a
  setting", each format's schema and prompt), `tests/test_receipt_layout_task.py`, `tests/test_eval_tasks.py:547-630`
  and `tests/test_evals.py:1294-1376` (`--formats`), `tests/test_evals.py:226-239` (guard), `tests/test_evals.py:466`
  (load failure), `tests/test_residency.py`, `tests/test_reading_stages_unchanged.py` (app characterization),
  `tests/test_stage_replay_*.py`. Spans fixtures to model spotting ones on: `tests/model_server.py:35` `spans_answer`,
  `tests/stage_replay_fixtures.py:349` `spans_reply`, `tests/reading_stages_data/pins/spans-parser/`,
  `tests/stage_replay_data/fidelity/spans/`.
- **The app path.** The app's reader records `READING_FORMATS[active_format()]` (`vision.py:412`,
  `src/home_manager/documents/reading_stages.py:81`) and parses with `FORMAT_PARSERS["v7-lines"]` only
  (`reading_stages.py:117`).
- **Fake servers for tests.** `tests/model_server.py:44` `start_model_server(port=0)` serves `/v1/models` and, when its
  native API is on, `/api/v1/models` (`tests/model_server.py:71-73`); `tests/conftest.py:125` exposes it as
  `local_model`. Two instances on two ports, one without the native API, stand in for LM Studio and `llama-server`.
  Existing coverage: `tests/test_residency.py` (load/unload, JIT fallback), `tests/test_evals.py` (guard, `--formats`
  on the documents suite), `tests/test_eval_tasks.py` (`--formats` on the task suite, decision models),
  `tests/test_stage_replay_capture.py`, `tests/test_reading_stages_shadow.py` (format parser pages).

Assumptions and unknowns (to settle in the plan, by reading `paddlex` and `llama.cpp` sources or docs, never a live run
on private data):
- **U-1 Reply layout.** The exact text of a spotting reply (whether text precedes or follows its eight `<|LOC_n|>`
  tokens, and the separator between pieces) is as `paddlex` `post_process_for_spotting` parses it. The plan pins it with
  a fixture reply; this spec fixes only the content: each piece is its text and eight tokens, x then y, for the corners
  TL, TR, BR, BL, each 0–1000 of the image sent (`docs/open-work.md:114-117`, `129-131`).
- **U-2 Resize rule.** "Double an image under 1500 px on both sides and cap it at 2048×28×28 pixels, as `paddlex`
  `pre_process_for_spotting` does" (`docs/open-work.md:127-128`). Rounding (for example to multiples of 28) is as
  `paddlex` does it; the plan states it and the tests fix expected sizes from that statement.
- **U-3 Special tokens on the wire.** Whether `llama-server` streams `<|LOC_n|>` as text in `delta.content` by default,
  or needs a flag, is unverified. FR-12 makes a reply without any location token a visible failure, and the docs
  (FR-21) state the server setting that keeps them.
- **U-4 Identity on `llama-server`.** What its `/v1/models` entry reports (size, parameter count, and so on) is
  unverified; FR-05 records whatever it reports and never invents a quantization.

**Settled by the plan** (`plans/eval-model-servers/plan.md` "Upstream facts (U-1 – U-4), with sources"): **U-1** the
text precedes its eight `<|LOC_n|>` tokens, with any separator; PaddleX's annotated form
(`<|TEXT_START|>…<|TEXT_END|>` with `<|LOC_BEGIN|>`…`<|LOC_END|>`) is also accepted (FR-12, FR-13). **U-2** the sizes
in the plan's U-2 table (FR-12, SC-12). **U-3** a stock `llama-server` drops the tokens: it must run with `--special`,
which also emits other control markers, and the `mmproj` pixel limit is raised to 1,605,632 (FR-13, FR-21). **U-4** the
listing entry's fields as the plan states them (FR-06).

## Terms
- **Provider** of a role: `lmstudio` (LM Studio, with its native load/unload and model-details API) or `openai`, any
  other OpenAI-compatible chat-completions server on a loopback port (`llama-server` is the documented one). Decision
  models keep their own providers (`lmstudio`, `systemone`) unchanged.
- **Role server**: the (URL, provider) a candidate's vision or reasoning model is called on.
- **LM Studio servers of a run**: every distinct URL with provider `lmstudio` among the run's role servers, the
  `[server] base_url` (always treated as LM Studio, whether or not any role uses it; G-13), and the `decision_url` of
  each `lmstudio` decision model the run calls (a task run that includes `decisions`). A decision URL is only counted
  when the run calls it, because only then does the guard check it (`evals/tasks/runner.py:126-128`).
- **Emptying** an LM Studio server: unloading every loaded model on it that is not an embedding model, through its
  native API (`residency.py:90-98`), so none is left loaded.
- **Own format**: a `reading_format` set on a candidate in `models.toml`, as opposed to a `--formats` variant.

## Functional requirements
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | A `[[candidate]]` may set `vision_url`, `vision_provider`, `reasoning_url`, `reasoning_provider`. URLs default to `[server] base_url`, providers to `lmstudio`. A provider other than `lmstudio` or `openai`, or a URL not of the form `http://127.0.0.1:PORT/v1`, is refused by `load_config` with a message naming the candidate and key. One URL has one provider in a run: since `[server] base_url` is always LM Studio (G-13), a role with provider `openai` whose URL is the `[server] base_url`, or the URL of any `lmstudio` role or `lmstudio` decision model of the config, is refused, naming the candidate, the key and the URL. A config with none of these keys loads to exactly the candidate dicts it loads to today, with no defaulted key added. | Unit tests on `load_config`: defaults, each refusal (including `vision_url` equal to `base_url` with `vision_provider = "openai"`), and equality of today's example config's result before and after. |
| FR-02 | Every role server and decision URL of a run is checked by the guard (loopback, not the relay's port, not the relay by probe) and every model is checked listed on its own role server, before any run folder is created or any model request is sent. A refusal names the role server, never a document. `[server] base_url` goes through the same guard as today, whether or not any role uses it (`check_server(config["base_url"], …)`, `evals/run.py:720`, `evals/tasks/runner.py:135`, `evals/replay.py:211`). Today the guard refuses a URL not of the form `http://127.0.0.1:PORT/v1` (`evals/guard.py:31-34`), the relay's port (`:35-36`) and a server whose `/api/v1/models` listing carries the relay's marker (`:40-47`). Its probe treats a connection error or an HTTP error as "not the relay" (`except (OSError, ValueError)`, `:44-45`; `ModelHTTPError` is a `ValueError`, `model_client.py:70`), so a closed port or a server without the native API passes the guard. So a relay-port `base_url` is refused before anything is written, and a closed or non-LM Studio `base_url` that passes the guard is left to FR-05. Models are listed on their own role servers, so a `base_url` that no role (and no judge, FR-03) uses has no model listed on it (GR-4). | Test with a fake server per role: a relay-port URL, a non-loopback URL and an unlisted model are each refused, no `results/<run_id>/` (or `<out>/<run_id>/`) exists, and the fake servers saw no `/chat/completions`. The same holds for `[server] base_url` on the relay's port with no role on it. |
| FR-03 | Each request goes to its role's server: the documents suite's vision and reasoning calls, and the task suite's vision, reasoning and reviewer tasks. Decision models keep `decision_url`/`decision_provider` as today. The judge (`--judge`) stays on `[server] base_url`. Only the task runner has a judge (`evals/tasks/runner.py:191-193`); the documents runner has none (`evals/run.py:681-682`, S-6). | With two fake servers, a run whose candidate has vision on server B and reasoning on server A records every vision `/chat/completions` on B and every reasoning call on A, in both runners. |
| FR-04 | Before every model request to a role server whose provider is `openai`, each LM Studio server of the run (Terms, including `[server] base_url` and called `lmstudio` decision URLs) is emptied: it has no loaded generative model (embedding models are left, as `residency.py:23`, `90` do). Requests to an `lmstudio` role server keep today's `ensure_loaded` behaviour, which loads the target again when it was unloaded. The only requests other than chat completions that an `openai` server may receive are the plain listings the guard, identity and residency already send: `GET /v1/models` (`model_client.py:145`) and `GET /api/v1/models` (the guard's relay probe, `evals/guard.py:41-46`; the residency listing, `residency.py:48`). No `POST /api/v1/models/load` or `/unload` and no `/api/v0/` request is ever sent to an `openai` server (G-7). That includes the identity lookups the app's own reading and reasoning code makes inside the pipelines (`model_identity`, `model_client.py:137-158`, through `resolve_identity`, for example `receipt_service.py:66`): inside an eval scope they skip LM Studio's details request for a server the scope names as `openai` (FR-20, S-1). | Fake LM Studio A (native API on) with a loaded model, and fake `openai` server B: the unload reaches A before the B request in the request log, for every case of a mixed candidate (vision `openai`, reasoning `lmstudio`); B's log holds only `/v1/chat/completions`, `GET /v1/models` and `GET /api/v1/models`, with no `/api/v0` request from the run's own identity step or from the pipelines' identity lookups. With `[server] base_url` on a third fake LM Studio that no role uses, it is emptied too. |
| FR-05 | If an LM Studio server of the run cannot be emptied, the request to the `openai` server is not sent: the case (a documents case, a task case, or a reasoning-replay case under FR-19) is recorded with status `load_fail` and failure `load_fail` (`evals/graders.py:31`), with the error's first 300 characters, which name the LM Studio server's URL and never a document. The run then continues with the next case. "Cannot be emptied" means any of these: it does not answer (connection refused or timeout), it has no native load/unload API (`/api/v1/models` answers 404, 405 or 501, `residency.py:48-51`), or an unload is refused or fails. That covers `[server] base_url` when nothing listens there or it is not LM Studio: such a `base_url` passes the guard (FR-02), so the run starts and each case that needs it emptied is `load_fail`. A run with an `openai` role needs LM Studio running at `[server] base_url` (G-13), and the docs say so (FR-21). This is the same in all three runners (G-8). Today's JIT fallback (`residency.py:86-89`) still applies to requests to `lmstudio` role servers. | Fake LM Studio whose unload returns 500, in a documents run, a task run and a reasoning replay: each case line has `load_fail`, the `openai` server saw no chat request for it, and later cases run. Same result with `[server] base_url` pointing at a closed loopback port, and at a fake server without the native API. |
| FR-06 | `run.json` (documents suite, task suite and reasoning replay) changes only as listed here (G-2). Each `candidates[i]` entry gains: (a) `roles`, with one object for each of `vision` and `reasoning` that names a model, holding `url`, `provider` and `thinking` (`true`, `false`, or `null` when unset); (b) `sampling`, the candidate's effective sampling: the run's top-level `sampling` with the candidate's `temperature` applied (FR-08). (c) `identity.<role>` stays where it is today, now taken from the role's own server. For an `openai` server it is the fingerprint of its `/v1/models` entry (volatile fields dropped as `model_client.py:32`) and the entry's reported fields. `quantization`, `architecture` and `context_length` come only from what that server reports, otherwise `unknown`, and `/api/v0` is never asked, by the run's identity step or by any `model_identity` call inside the eval scope (FR-20's `model_identity` skip, S-1). (d) The candidate's own config keys appear under their own names, as every loaded candidate key does today (`run.json` copies the loaded dict, `evals/run.py:769-772`, `evals/tasks/runner.py:161`), so a candidate that sets none adds no such key. Nothing else changes: top-level keys (`base_url`, `sampling` and the rest) are unchanged, and the decision role keeps its own `decision_url`/`decision_provider`. The stage index (`stages.json`) carries the same identity per role, and records `thinking` and the effective sampling in its `sampling`. | Fake `openai` server listing `{"id", "owned_by", "meta": {...}}`: `run.json` identity has its fingerprint, `quantization: "unknown"`, and no `/api/v0` request was made to it; a stage index of the same run holds the same identity. Today's example config: each entry gains exactly `roles` (both roles `lmstudio`, `[server] base_url`, `thinking: null`) and `sampling`, and no other key differs. |
| FR-07 | A candidate may set `vision_thinking = false` and/or `reasoning_thinking = false`. Every request of that role then carries `"chat_template_kwargs": {"enable_thinking": false}`, on any provider. Unset (the default) sends a request body byte-identical to today's. `true` is accepted and sends `{"enable_thinking": true}`. A non-boolean is refused by `load_config`. The setting is recorded (G-4): per role in `run.json` (FR-06; `null` when unset); in the stage index's `sampling` when stages are captured; and in each recorded attempt's `params` (`model_client.py:230-231`), only when set. Those params are the only attempt params that exist today. They live in memory for the eval recorders and are saved nowhere, since result lines keep only attempt counts (`evals/run.py:233`, `evals/tasks/runner.py:90`). So no result line gains the setting. A captured request body (`reasoning/attempt-<n>.request.json`) shows it as sent. | Request bodies captured by the fake server: present with `false` exactly as above, absent byte-for-byte when unset; `run.json` and `stages.json` show `false`/`null`; the recorded attempts' `params` hold it when set and have today's keys when unset; result lines are unchanged. |
| FR-08 | A candidate may set `temperature` (0 to 2, as `Sampling`, `vision.py:69`). It overrides `[sampling] temperature` for every request of that candidate, both roles. `run.json` keeps the run-wide `sampling` and adds the candidate's effective sampling to its entry (FR-06). The stage index (`stages.json` `sampling`) carries the candidate's effective sampling, and each recorded attempt's in-memory `params` hold the `temperature` sent (`model_client.py:230-231`, as today). Result lines are unchanged and gain no sampling field (G-4, GR-1): today's lines hold none (`evals/run.py:818-823`, `evals/tasks/runner.py:184-185`), and a config without `temperature` still writes today's lines. The dry run (FR-18) and `report.md` show a candidate's temperature only when it differs from the run's `[sampling]` temperature (G-6). An out-of-range value is refused by `load_config`. | Two candidates, one with `temperature = 0`: their requests carry 0 and the run's value respectively; `run.json`, `stages.json` and the recorded attempts' `params` agree, and result lines have exactly today's keys; the dry run and `report.md` show 0 for the first and no temperature for the second. |
| FR-09 | A candidate may set `reading_format` (a name in `READING_FORMATS`; unknown refused by `load_config` with the known list). It reads every image in that format under its own name, with no `@` suffix. `--formats` expands only candidates with no own format; a candidate with one runs once. Every result line and `run.json` entry carries the format and its prompt version as format variants do today. | Config with candidate A (no format) and P (`reading_format = "spotting"`) run with `--formats v7-lines,spans`: variants are `A@v7-lines`, `A@spans`, `P`; P's requests are spotting requests; its lines say `spotting` and its prompt version. |
| FR-10 | `spotting` is selectable only as an own format: `--formats` naming `spotting` is refused before the guard and any server contact, with a message saying it is set per candidate. The "Choose from" list of `--formats` refusals (`evals/run.py:133-143`) names only the formats `--formats` accepts, which are today's four. A candidate with own format `spotting` gets no `@no-schema` variant under `--compare-schema` (it sends no schema), and the dry run says so. `--known-good` ignores own formats (it reads no image), as it does for `--formats` today. | Refusal test with no request on the fake server; `--formats nope` still lists exactly `v7-lines, v6-text, layout-text, spans`; `--compare-schema` run lists no `P@no-schema`; dry-run line present. |
| FR-11 | A candidate is ranked in either suite's decision only if it reads in `v7-lines` and is not a `--formats` variant. That means it has no reading format, or its own `reading_format` is `v7-lines`; schema and known-good variants stay unranked as today. A candidate with an own format other than `v7-lines`, and every `--formats` variant including `<name>@v7-lines`, is measured and compared, never ranked (G-9). `--formats` variants stay as today, which `tests/test_eval_tasks.py:596`, `:638` and `tests/test_evals.py:1321` pin and FR-20 keeps. **Change from today:** the code skips every candidate that has any `reading_format` (`evals/report.py:773`, `evals/tasks/report.py:76`). An own `reading_format = "v7-lines"` is new and is ranked, so the reports must tell an own format from a variant. When no candidate is ranked for this reason (every candidate is a format variant or has an own format other than `v7-lines`), the documents report prints today's "Format comparison: no model is ranked." (`evals/report.py:784-793`). Otherwise the decision ranks the ranked ones and lists the others as "compared, not ranked". | Report tests on synthetic results: a mixed run ranks only the candidates with no format or own `v7-lines` and names the others; an all-variant run prints today's line; the existing `--formats` tests pass unchanged. |
| FR-12 | The `spotting` reader (`models/vision.py`, in `FORMAT_READERS` beside `spans`, prompt version `receipt-vision-spotting-1` in `READING_FORMATS`) sends one user message with an image part and the text part `Spotting:`. It sends no system message and no `response_format`, with `max_tokens` 8192 and the app's one larger retry (`model_client.py:281-287`). The image is the prepared image resized per U-2 (doubled when under 1500 px on both sides, capped at 2048×28×28 pixels, with PaddleX's rounding to multiples of 28; the exact sizes are the plan's U-2 table, `plans/eval-model-servers/plan.md` "Upstream facts", for example 600×1200 → 868×1764 and 4000×3000 → 1456×1092) and sent as PNG, as a `data:image/png;base64,` URL in the same `image_url` part shape `spans` uses (G-14). `spans` sends the prepared `preview.png` or `region-<n>.png` bytes unchanged (`vision.py:254-256`, `322`, `393`), and those files are written as PNG (`src/home_manager/documents/receipt_worker.py:62-63`); spotting encodes its resized image as PNG. The preview on disk is unchanged. There is no rescue call (OD-3). **Reply layout (U-1, settled by the plan).** Each piece is its text followed by its eight `<\|LOC_n\|>` tokens, with any separator (a newline or none) between pieces; PaddleX's annotated form, `<\|TEXT_START\|>text<\|TEXT_END\|>` with `<\|LOC_BEGIN\|>` + eight `<\|LOC_n\|>` + `<\|LOC_END\|>`, its texts and location blocks paired by index, is also accepted (`paddlex` `post_process_for_spotting`, as the plan cites it). **When a spotting reply fails to parse** (G-10): (a) it is blank or whitespace only → the empty stream fails as for every format: the app's one larger retry, then its empty-completion error (E1); (b) it is non-blank and holds no `<\|LOC_n\|>` token → a distinct fixed message saying the server dropped the location tokens; (c) it holds tokens but no piece has non-blank text under FR-13's text rule → `BLANK_RESPONSE`, as `spans` (`format_parsers.py:98-99`). No other reply fails: malformed token groups give unusable boxes (FR-13). Neither message quotes the reply. Both suites classify (b) as failure kind `parse_fail` (`failure_kind`, `evals/graders.py:126-150`, recognises its fixed message; today it would fall to `other`), (a) as `truncated`, as an empty final response is classified today (E1), and (c) as `BLANK_RESPONSE` is classified today. `FAILURE_KINDS` is unchanged. | Fake server: the request body has exactly those messages and keys and a `data:image/png;base64,` image of exactly the U-2 table's size for each of a 600×1200, a 1600×900 and a 4000×3000 synthetic PNG (868×1764, 1596×896, 1456×1092); a blank reply gives the empty-completion error after the larger retry (E1); a token-free reply gives the location-token message and `parse_fail` in a documents run; a reply whose only piece has blank text gives `BLANK_RESPONSE`; no message contains the reply's text. |
| FR-13 | `parse_reply("spotting", ...)` and `FORMAT_PARSERS["spotting"]` (name `spotting-parser`, version `spotting-parser-1`) turn a reply into pieces `(text, box, handwritten=False)`. The box is the axis-aligned `[left, top, right, bottom]` enclosing the four corners. Rows, indent and alignment come from `build_rows`, with no tables, as for `spans`. Both U-1 layouts of FR-12 are read. **Control markers (U-3, S-4).** `llama-server --special` emits every control token, so before splitting the parser drops every `<\|NAME\|>` marker that is not a location value `<\|LOC_n\|>` (`<\|LOC_BEGIN\|>`, `<\|LOC_END\|>`, `<\|TEXT_START\|>`, `<\|TEXT_END\|>` and any other) and one trailing `</s>`; neither counts as a location token or reaches a piece's text, and a reply whose only tokens are such markers is FR-12 (b). Pieces follow the `spans` rules (G-11). A piece's text has CR and LF replaced by spaces and is stripped, and a piece whose text is then blank is dropped (`format_parsers.py:94-96`). A piece whose tokens are not exactly eight integers in 0–1000 is kept with an unusable box. So is a piece whose enclosing box has zero width or height (a zero-area quad), because `usable()` needs right > left and bottom > top (`vision_layout.py:51-57`, `format_parsers.py:233-234`). An unusable piece makes a row of its own after the piece before it (`vision_layout.py:141`) and gets the `vision_positions_unusable` note (`docs/evals.md:406-409`). Attempt `rescue` is parsed exactly as `main`: spotting has no rescue shape and its reader only records `main`. Pure: the same reply gives the same page. | Unit tests on fixed reply strings (U-1 layout): a two-row receipt gives two rows with the item and price in one row; a piece with seven tokens is unusable and noted; a zero-area quad is unusable; a blank-text piece is dropped; a piece text with CR/LF reads with spaces; a tilted quad gets its enclosing box; parsing twice gives equal pages; tables are empty; the annotated form and a plain reply carrying `<\|LOC_BEGIN\|>`/`<\|LOC_END\|>`, other `<\|NAME\|>` markers and a trailing `</s>` give the same page as the plain reply without them. |
| FR-14 | With a frame, a `spotting` shared page has pieces, positioned lines and a text block like a `spans` page, with boxes on the saved preview: 0–1000 of the image sent, carried to preview pixels (including a region's offset). **Reference (G-5):** each box lands within 1 preview pixel of the box computed directly on the preview from the same corners. A check against the drawn boxes of a synthetic receipt applies only to previews under 1800 px on the long side. Integer tokens on the 0–1000 grid quantize a position to steps of (preview side ÷ 1000) px, so rounding alone can be off by up to half a step: 0.9 px at 1800 px. Larger previews can miss a drawn box by more than 1 px with correct code. Without a frame, or with no usable box, the page is `no_positions` as `spans` is. | Every piece's preview box is within 1 px of the box computed directly on the preview from its corners, for a whole image and for a region with an offset; on a synthetic receipt from `evals/receipt_layouts.py` under 1800 px on the long side, with a reply built from its drawn boxes, every box is also within 1 px of the drawn box's enclosing box. |
| FR-15 | Capture and replay treat `spotting` as a positioned format: the stage index records reader version `receipt-vision-spotting-1` and parser version `spotting-parser-1`; `shared_page/*.json` holds the positioned page; a parser or later-stage replay of a spotting capture re-parses with the spotting parser and the index's frame; the stage measures and the per-stage scorecard report boxes, rows and indent for it as for `spans`, and handwriting as not reported. | Capture a synthetic `receipt_layout`-style case with a stubbed spotting reply on the fake server; `stages.json`, the positioned page and a parser replay match; measures show boxes and `unsupported` for handwriting. |
| FR-16 | `receipt_layout` and `transcription` treat `spotting` like `spans` (no tables asked, table cases graded on text, `evals/tasks/transcription.py:88`). `receipt_layout` grades `spotting` like `spans` for rows, money, indent, cells, alignment and positions (usable-box share, median overlap with drawn boxes, `docs/evals.md:441-444`); handwriting precision and recall show "not reported" for `spotting`. | Grader test on a fixed spotting output: counts present for rows, money, indent, cells, alignment and positions; handwriting "not reported". |
| FR-17 | `summary.json` accepts `spotting` as a `reading_format` label (the allowlist is `READING_FORMATS`, `evals/report.py:575`) and gains nothing else from this feature (OD-6). No reply text, piece text or box reaches `summary.json`. | Summary test with seeded private strings in a spotting run's outputs: none appear in `summary.json`; the label is `spotting`. |
| FR-18 | The dry run of each runner prints, for each candidate that sets any key of FR-01, FR-07, FR-08 or FR-09, one extra line, after today's lines: its role servers (URL and provider), its reading format, each role's thinking setting when set, and its temperature only when it differs from the run's `[sampling]` temperature (G-6, as FR-08). For every LM Studio server it would empty before an `openai` request, it prints a line saying so. A candidate that sets none of these keys gets no extra line, so a config without the new keys prints exactly today's lines. | Dry-run output tests: the extra lines for a mixed config, with no temperature on a candidate whose temperature equals the run's; today's output unchanged for today's example config. |
| FR-19 | Reasoning replay (`evals/replay.py`, `load_config(reasoning_only=True)`) honours `reasoning_url`, `reasoning_provider`, `reasoning_thinking` and `temperature` of the replay config, with FR-02, FR-04, FR-05 (`load_fail`, G-8) and FR-06 applying. | Replay on a synthetic capture with reasoning on an `openai` fake server: requests go there, LM Studio is emptied first, the replay's `run.json` records the identity; with LM Studio's unload answering 500, each case is `load_fail` and the `openai` server saw no chat request. |
| FR-20 | **App unchanged.** The only shared-code changes are: `models/vision.py` (the `spotting` entry in `READING_FORMATS` and `FORMAT_READERS`, its reader and image resize); `documents/format_parsers.py` (`spotting` in `READERS` and `FORMAT_PARSERS`, its parser, positions for `spotting`); `models/model_client.py` (sending `chat_template_kwargs`, and recording it in attempt params, only when an eval asks; and `model_identity`, `model_client.py:149-152`, skipping the LM Studio details request `/api/v0/models/<id>` for a server that the active eval scope names as `openai`, for any caller, and only inside an eval scope (S-1): the fingerprint is then computed as today without `details`; outside a scope `model_identity` is byte-identical to today, and the app never takes that path because it never enters an eval scope); `models/residency.py` (emptying LM Studio before an `openai` request only when an eval asks). **Scope (S-3).** The eval settings scope is process-wide, following the existing `reading_format` scope (`vision.py:166-185`: a scope lock held for the whole block, so scopes in different threads take turns, and threads started inside a block see it; `tests/test_reading_formats.py:109`). Eval scopes in different threads take turns and restore today's behaviour on exit, and an app read outside any scope equals today's. An app read in the same process during an active eval scope is out of scope, as it is today for the reading format. The thinking and provider settings are never fields the app's settings API accepts or saves (as reading formats are not, `vision.py:166-167`). The app's request bodies, saved settings, run options, `result.json`, stage records, raw replies and API responses are byte-identical for every input. **Existing tests (G-12):** `tests/test_reading_formats.py` may change its pinned format list from four formats to five (`:91`, the "Choose from" message of `reading_format`, and `:142-143`, `READING_FORMATS`). The reading-stages guard `test_ck_static_5` (`tests/test_reading_stages_static.py`), which lists in `EDITED_TESTS` the existing test files allowed to differ from `b98b017`, may gain an entry for `tests/test_reading_formats.py` whose rule allows only those two `spotting` additions (amendment E3); its existing entries and rules are unchanged. The code also forces edits the brief did not foresee. Adding `spotting` to `FORMAT_PARSERS` changes tests that pin or iterate the parser set. `tests/test_shared_page.py:626-628` pins the parsers' names, versions and set, and may gain the `spotting` entry. `tests/test_shared_page.py:584` expects `table_issue` false for `spans` only, and may extend that to `spotting`, which asks for no tables either. The shared test data those generic tests read may gain `spotting` entries: `PIN_REPLIES` (`tests/reading_stages_fixtures.py:753`), pin goldens under `tests/reading_stages_data/pins/spotting-parser/` (made by `parser_pin_cases`, `:766-770`, whose frame condition at `:769`, today `frame if name == "spans"`, may also pass the frame to `spotting`, so its pins carry mapped boxes as `spans`' do; GR-3), and fidelity fixtures under `tests/stage_replay_data/fidelity/spotting/` (required by `tests/test_stage_replay_measures.py:195-199`). Every edit is additive: no existing expectation of another format changes. Every other existing test passes unchanged. | Characterization tests: today's v7-lines request body bytes from a fixed image and config are unchanged; `VisionConfig`/`ReasoningConfig` dumps unchanged; `PUT /api/vision-settings` and the reasoning settings route refuse a body with `thinking`/`provider`/`chat_template_kwargs` keys as unknown fields; `READING_FORMATS["v7-lines"]` and `FORMAT_PARSERS["v7-lines"].VERSION` unchanged; outside any scope, `model_identity`'s requests (`GET /v1/models`, then `GET /api/v0/models/<id>`) and result are unchanged against the characterization (on LM Studio and on a server without the native API alike); inside a scope naming B `openai`, `model_identity` sends B no `/api/v0` request while LM Studio still gets its details request; the full existing suite passes, with a diff of `tests/` showing only the edits named here. |
| FR-21 | `docs/evals.md` gains a section on model servers. It covers: the per-candidate keys, providers, thinking, temperature and own format; that LM Studio is emptied before another server is called; that LM Studio must be running at `[server] base_url` for any run with an `openai` role, or every such case is `load_fail` (FR-05, G-13); and that `llama-server` keeps its model loaded until stopped, so stop it before LM Studio-only runs (OD-4). It gives the `llama-server` setup: `PaddlePaddle/PaddleOCR-VL-1.8-GGUF` (BF16, 936 MB model and 882 MB `mmproj`), an alias, `--ctx-size 16384`, a loopback port, the setting that keeps special tokens in the output (`--special`, U-3), and the GGUF card's `mmproj` pixel-limit setting for spotting (`clip.vision.image_max_pixels` 1,605,632, U-3). It adds an example `[[candidate]]` and the order to run it (FR-22). It also carries these notes: **context size** (R-2): a 2048×28×28-pixel image is about 2,048 image tokens plus a long reply, so a long receipt can run out at 16,384, and the `truncated` failure kind is the signal. **Thinking on LM Studio** (R-5): the recorded `thinking` is what was requested, and LM Studio may ignore `chat_template_kwargs`, where its own per-model setting governs. **Timing** (OD-7): a mixed candidate's wall time includes a model reload per case, and its documents report says so (FR-23). **Server setup (U-3, settled by the plan):** `llama-server` must be started with `--special`, or it drops the `<\|LOC_n\|>` tokens (a stock server emits them as empty text); and the `mmproj` pixel limit `clip.vision.image_max_pixels` is raised from the published 1,003,520 to 1,605,632 (the 2048×28×28 cap of FR-12), as the PaddleOCR-VL GGUF card's spotting setting does, since `llama-server` reads that limit from the GGUF. The reply layout the parser reads is U-1's (FR-12). "Reading formats" gains the `spotting` row and says it is set per candidate. The "LM Studio only" sentences in "Architecture", "Reading formats" and "The private corpus" ("Local-only guard") say any loopback server but the relay. `evals/models.toml` comments show the new keys commented out. `docs/open-work.md` item 3 is replaced by what is left (for example TeleOCR, numbers from the corpus). Code comments cite `docs/evals.md "<Heading>"`. | Doc review against this list; `tests/test_evals.py:499` (example config valid) still passes with the commented keys. |
| FR-22 | The order to run it is documented as: (1) `python -m evals.tasks --tasks receipt_layout` with the spotting candidate beside the same vision model's `v7-lines` and `spans` variants, reading usable boxes, overlap with drawn boxes, rows split or merged and money on its own row; (2) the synthetic documents suite (`python -m evals.run` on the corpus from `python -m evals.synthetic`); (3) the donated corpus, in the developer's own terminal, sharing only `summary.json`. | Doc review; the commands in the section run as dry runs on synthetic data and fake servers (an agent may check that, never step 3). |
| FR-23 | **Server change in the regression diff** (R-3). When a documents or task report has a previous run (`evals/report.py:251-265`, `evals/tasks/report.py:95-105`), it notes each candidate name present in both runs whose `vision` or `reasoning` role changed server URL or provider. The note names the role, the old URL and provider, and the new ones. It sits on that candidate's "Compared with" line (`evals/report.py:1091-1094`). The task report has one "compared with" line per (candidate, task) (`evals/tasks/report.py:201-204`); the plan picks whether the note goes on each of the candidate's lines or on one of them (GR-5). That line is printed whenever a note applies, even when nothing newly fails or passes. A previous `run.json` without per-role `url`/`provider` (written before this feature) is read as that run's top-level `base_url` and `lmstudio`. So a `[server] base_url` change alone is noted for every role that used it, and today's run compared with a run of this feature on the same server and provider gives no note. Thinking and temperature changes are not noted. Reasoning replays still have no regression diff (`evals/report.py:247`). `summary.json` is unchanged by the note. **Mixed-candidate timing (OD-7, S-5).** In a documents run's `report.md`, a candidate whose roles are split across LM Studio and an `openai` server (one role's provider `lmstudio`, the other's `openai`) gets one sentence in its section saying that its wall time includes a model reload per case, because LM Studio is emptied before each request to the `openai` server's URL (wording per the plan, P8). No other candidate gets it, so a report without such a candidate, including every report of today's configs, is byte-identical to today's. A reasoning replay sends no vision requests and its report never carries the sentence. `summary.json` is unchanged by it. | Two documents runs with candidate `X`, vision on A `lmstudio` then on B `openai`: the second report's `X` line notes vision A/`lmstudio` → B/`openai`. A run by today's code vs a run on `[server] base_url` and `lmstudio`: no note. Only `[server] base_url` changed: a note for each role on it. The task report's "compared with" line carries the same note. `summary.json` is identical with and without the note. A documents run with mixed candidate `M` (vision `openai`, reasoning `lmstudio`) and LM Studio-only `L`: `M`'s section has the reload sentence naming B's URL, `L`'s has none; a run of today's config gives today's `report.md`. |

## Invariants, privacy, security and data retention
- **Loopback only.** Every new URL passes the same guard as today; the process-wide network guard is unchanged
  (`evals/guard.py:51-75`). No request leaves the computer; no model is downloaded by the suite (the developer fetches the
  GGUF files themselves, FR-21).
- **No private data in agent work.** Tests and validation use synthetic receipts, synthetic documents and fake servers.
  Nothing reads `P:\EvalCorpus`, `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or their equivalents (CLAUDE.md).
- **Replies are private like `spans` replies.** A spotting reply holds the document's text and positions; it is kept,
  captured, withdrawn and summarised under exactly the rules for other replies (`docs/evals.md` "Stage capture and
  replay", "Private runs"). Error messages never quote a reply (FR-12, `format_parsers.py:8`).
- **`summary.json` allowlist** gains only the `spotting` label (FR-17, OD-6).
- **App invariant** FR-20. The app never selects `spotting`, never sends `chat_template_kwargs`, never empties LM Studio
  for another server, and never skips `model_identity`'s `/api/v0` request (it never enters an eval scope, S-1).
- **One model resident per LM Studio** during evals, as today; the `openai` server's own model is the developer's
  responsibility (OD-4).

## Errors, recovery, duplicates, restart behavior
- **Config errors** (FR-01, FR-07–FR-10, including one URL given two providers) are refused before the guard, any write or any request.
- **Guard and listing errors** (FR-02) are refused before the run folder exists.
- **LM Studio cannot be emptied** (FR-05): unreachable, no native API, or an unload refused, for any LM Studio server
  of the run including `[server] base_url`: that case is `load_fail` in every runner (documents, tasks, reasoning
  replay), the `openai` server gets no request for it, and the run continues.
- **The `openai` server stops mid-run:** the attempt fails with error category `connection` (`model_client.py:384-385`), which today's `failure_kind` maps to failure kind `model_connection` (`evals/graders.py:141`); the run continues.
- **`chat_template_kwargs` rejected by a server** (HTTP 400/422): the attempt fails with error category `http_4xx`, i.e. `http_400` or `http_422` (`f"http_{error.status}"`, `model_client.py:377`), which today's `failure_kind` maps to failure kind `model_http` (`evals/graders.py:142`); nothing retries
  without it (the developer turns the setting off).
- **Spotting reply without location tokens** (FR-12): failure kind `parse_fail` with its own fixed message, counted,
  never silently read as unpositioned text. A reply whose pieces all have blank text is `BLANK_RESPONSE`; an empty or whitespace-only stream is the app's
  empty completion, retried once with the larger budget and then `truncated`, as for every format (E1).
- **Truncation:** the app's one larger retry applies (`model_client.py:281-287`); a reply that runs out again is
  `truncated` as for other formats (`docs/evals.md:450-455`).
- **Restart:** runs are not resumable today; nothing changes. A run interrupted while LM Studio was emptied leaves it
  empty; the next request to it reloads its target (`residency.py:99-102`).
- **Duplicates:** candidate names stay unique after variants (`evals/run.py:115-116`); an own-format candidate named like
  another candidate's `@` variant is refused by the existing variant-name check.

## Nondeterministic outputs and how they are verified
- **Model replies** are never asserted from a live model. Every test uses the fake loopback servers
  (`tests/model_server.py`) returning fixed spotting, spans and v7 replies; spotting fixture replies are built from the
  synthetic receipts' drawn boxes (`evals/receipt_layouts.py`, `evals/stages/truth.py` already builds spans replies from
  them, `truth.py:78-83`).
- **Image resize** is deterministic and asserted exactly against the rule stated in the plan (U-2).
- **Box mapping** uses a tolerance of 1 preview pixel (FR-14).
- **Identity fingerprints, run ids and timestamps** are asserted by presence and shape, not value, except that the same
  fake listing gives the same fingerprint.
- **Live numbers** (the order to run it, FR-22) are the developer's to collect; no acceptance criterion depends on them.

## Scenarios (expand into test-contract.md with design-tests)
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01, FR-06, FR-20 | Today's `evals/models.toml` | `load_config`; a dry run; a real documents and task run (fake LM Studio) | Candidate dicts equal to today's; the dry run prints exactly today's lines and writes no `run.json` and no run folder (a dry run returns before the folder is made, `evals/run.py:740-758`) (G-1); the real runs' `run.json` equals today's except that each candidate entry gains exactly `roles` (both roles `url` = `[server] base_url`, `provider: "lmstudio"`, `thinking: null`) and `sampling` (FR-06) |
| SC-02 | FR-01 | Config with `vision_provider = "vllm"`, another with `vision_url = "http://10.0.0.2:8080/v1"` | `load_config` | Each refused naming the candidate and key; no request |
| SC-03 | FR-02 | Candidate with vision on the relay's port; another with a model not listed on its role server | `python -m evals.run` (fake servers) | Refused; no `results/<run_id>/`; fake servers saw no chat request |
| SC-04 | FR-03, FR-04, FR-06, FR-09 | Fake LM Studio A (native API, reasoning model loaded), fake `openai` B; candidate with vision on B reading in `spotting` (own `reading_format = "spotting"`, G-3), reasoning on A | Documents run on the synthetic corpus, 2 cases | Every vision request on B is a spotting request, reasoning on A; before each B request A received an unload; B received only chat requests and plain `GET` listings (FR-04), no load/unload or `/api/v0`, including from the pipelines' own identity lookups (S-1); `run.json` has per-role `url`, `provider`, `thinking`, identity, B's `quantization: "unknown"`; the judge check runs in a task run, since only the task runner has a judge (S-6) |
| SC-05 | FR-05 | As SC-04, A's unload answers 500 | Documents run; task run; reasoning replay | In each runner the case is `load_fail`, B saw no request for it; next case runs (G-8) |
| SC-06 | FR-07 | Candidate with `vision_thinking = false` | Task run `transcription`, 1 case; a captured documents run | Vision request bodies contain `chat_template_kwargs.enable_thinking: false`; reasoning-free; `run.json` records `thinking: false` for vision and `null` for the rest, `stages.json` `sampling` and the recorded attempts' `params` record it, result lines are unchanged (G-4); a second candidate without it sends byte-identical bodies to today |
| SC-07 | FR-08 | `[sampling] temperature = 0.1`; candidate P `temperature = 0`, candidate L none | Documents run; dry run; a task run with `--judge` (S-6) | P's requests carry 0, L's 0.1; `run.json`, `stages.json` and the recorded attempts' `params` agree; result lines of both have exactly today's keys (no sampling field, GR-1); the dry run and `report.md` show P's temperature and show none for L (G-6); the task run's judge requests carry 0.1 |
| SC-08 | FR-09, FR-11 | Candidates A (no format), P (`reading_format = "spotting"`) | `python -m evals.tasks --tasks receipt_layout --formats v7-lines,spans` | Variants `A@v7-lines`, `A@spans`, `P`; P's requests are spotting requests; report ranks none and compares all three |
| SC-09 | FR-10 | Any config | `--formats v7-lines,spotting` | Refused before any server contact; message says spotting is set per candidate |
| SC-10 | FR-10 | P with own format spotting | `--compare-schema` dry run | No `P@no-schema`; dry run says why |
| SC-11 | FR-11 | Candidates A (no format), B (no format), P (spotting) | Documents run on synthetic corpus | Decision ranks A and B only; P listed "compared, not ranked" |
| SC-12 | FR-12 | Fake server returning a fixed spotting reply; 600×1200, 1600×900, 4000×3000 synthetic PNGs | Spotting read of each | Request: one user message, image as `data:image/png;base64,` (G-14) + `Spotting:`, no system, no `response_format`; exact sent sizes from the plan's U-2 table (S-2): 600×1200→868×1764, 1600×900→1596×896, 4000×3000→1456×1092, 1499×1499→1260×1260, 1500×1000→1512×1008, 1499×1500→1260×1260; preview unchanged |
| SC-13 | FR-12 | Fake server returns blank, then a token-free non-blank reply, then a reply whose only piece has blank text | Spotting read; one documents run case with the token-free reply | the empty-completion error after the larger retry (E1); then the location-token message; then `BLANK_RESPONSE`; none quotes the reply; no rescue call; the documents case's failure is `parse_fail` (G-10) |
| SC-14 | FR-13 | Fixed replies: two-row receipt; a seven-token piece; a zero-area quad; a blank-text piece; a piece text with CR/LF; a tilted quad; the two-row receipt in the annotated form, and with `--special` markers and a trailing `</s>` | `FORMAT_PARSERS["spotting"]` | Rows as built by `build_rows`; seven-token and zero-area pieces unusable and noted; blank piece dropped; CR/LF read as spaces (G-11); enclosing box; same reply twice gives equal pages; `rescue` parses as `main`; no tables; the annotated and marker-carrying replies give the two-row page, and markers alone are the location-token failure (S-4) |
| SC-15 | FR-14 | Synthetic receipt under 1800 px on the long side with drawn boxes, reply built from them; also a region with an offset | Parse with frame | Every preview box within 1 px of the box computed directly on the preview from the same corners, and within 1 px of the drawn box's enclosing box (G-5) |
| SC-16 | FR-15 | Synthetic case, stubbed spotting reply | Capture, then parser replay | `stages.json` versions `receipt-vision-spotting-1`/`spotting-parser-1`; positioned page saved; replay page equals captured; handwriting `unsupported` |
| SC-17 | FR-16 | Fixed spotting output on a `receipt_layout` case | Grade | Rows, money, indent, cells, alignment, positions counted; handwriting "not reported" |
| SC-18 | FR-17 | Spotting run with seeded private strings | Rebuild summary | `summary.json` holds `spotting` label, none of the strings |
| SC-19 | FR-18 | Mixed config (one candidate with new keys and the run's temperature, one without new keys) | Dry run of each runner | Extra line for the first: server, provider, format, thinking, no temperature; no extra line for the second; emptying line for A; today's config prints today's lines (G-6) |
| SC-20 | FR-19 | Synthetic capture; replay config with reasoning on fake `openai` B | Reasoning replay; then with A's unload answering 500 | Requests on B; A emptied first; replay `run.json` identity per role; with the failing unload each case is `load_fail` and B saw no chat request (G-8) |
| SC-21 | FR-20 | Fixed image, today's settings; the existing test suite | App reading through `transcribe_preview` (fake server) and settings routes; `model_identity` outside and inside an eval scope; full test run | Request body bytes, `result.json`, stage record equal to the characterization fixture; eval scopes in two threads take turns and an app read outside any scope equals the fixture (S-3); outside a scope `model_identity`'s requests and result equal the characterization, inside a scope naming B `openai` it sends B no `/api/v0` (S-1); settings routes refuse the new keys; every existing test passes, and the diff of `tests/` holds only the additive edits FR-20 names (G-12) |
| SC-22 | FR-21, FR-22 | Built feature | Read `docs/evals.md`; run its synthetic commands as dry runs on fake servers | Section present with every item of FR-21; dry runs succeed |
| SC-23 | FR-23 | Two finished documents runs on the synthetic corpus, candidate `X`: run 1 vision on A `lmstudio`, run 2 vision on B `openai`; also a run 1 made by today's code (no `roles`); a documents run with mixed `M` and LM Studio-only `L` | Build run 2's report; build a task report the same way; build the mixed run's report | `X`'s "Compared with" line notes vision A/`lmstudio` → B/`openai`; against today's run on the same server and provider: no note; only `[server] base_url` changed: a note per role on it; `summary.json` unchanged; `M` gets the reload-per-case sentence and `L` none, and today's config's `report.md` is unchanged (S-5) |
| SC-24 | FR-01, FR-02, FR-04, FR-05 | Candidate with vision on `openai` B, reasoning on LM Studio A2 (another port); `[server] base_url` A with a loaded model and no role on it | Documents run; then with `base_url` on a closed loopback port; then on a fake without the native API; then on the relay's port; config with `vision_url` = `base_url` and `vision_provider = "openai"` | A and A2 both emptied before each B request; each case `load_fail` with the closed port and with the missing native API, B saw no chat request (neither is refused by the guard, GR-4); on the relay's port the guard refuses before any run folder exists; the config is refused by `load_config` naming the candidate, key and URL (G-13) |
| SC-25 | FR-09, FR-11 | Candidates O (`reading_format = "v7-lines"`), A (no format), P (spotting) | Documents run; then a task run with `--formats v7-lines` | Documents decision ranks O and A, lists P "compared, not ranked"; the task run has `O`, `A@v7-lines`, `P`, ranks only `O`, and `A@v7-lines` is "not ranked" (G-9) |

`test-contract.md` expands this table (written by `design-tests`); its `[G-n]` gaps are settled in "Gaps from the
test contract" below, and its R-3 section becomes SC-23. The contract is revised to match before approval.

## Out of scope / product decisions requiring approval
### Decisions made by the human
All seven were decided by the human on 2026-12-14, each as the recommended default. They are not to be re-asked.
- **OD-1 Provider names.** Decided: `lmstudio` and `openai` (any other OpenAI-compatible loopback server). Servers are
  not named (`llama-server`, `ollama`, `vllm`): nothing in this feature differs between them, and names would promise
  behaviour (Ollama's `num_ctx`, vLLM's memory share) that is open work.
- **OD-2 Per-role thinking keys.** Decided: `vision_thinking` / `reasoning_thinking`, not one `thinking` per candidate.
  PaddleOCR has no thinking, while a Qwen3.5 reasoner may want it on.
- **OD-3 No rescue call for `spotting`.** Decided: none. The rescue exists to drop a JSON shape a model can't keep, and
  spotting has no JSON; an identical second call at temperature 0 would repeat the answer and double the time.
- **OD-4 `llama-server` residency.** Decided: the docs say its model stays loaded until the developer stops it, and that
  LM Studio candidates run after it share the GPU with it; nothing detects it. A run that lists an `openai` server
  beside LM Studio-only candidates is not refused: PaddleOCR-VL is small (about 1.8 GB) and the mixed candidate
  (PaddleOCR vision, LM Studio reasoner) needs both.
- **OD-5 Per-candidate sampling breadth.** Decided: `temperature` only (the brief and `docs/open-work.md:136-137`).
  `seed` and `schema_enforced` stay run-wide; there is no `[candidate.sampling]` table.
- **OD-6 What `run.json` and `summary.json` gain.** Decided: `run.json` gains what FR-06 lists (per-role `url`,
  `provider`, `thinking`, and the candidate's effective `sampling`); `summary.json` gains only the `spotting` label.
  Provider, thinking and per-candidate temperature are not put in `summary.json`.
- **OD-7 Timing with a mixed candidate.** Decided: with PaddleOCR vision on `llama-server` and a reasoner on LM Studio,
  the reasoner is unloaded before every case's vision call and reloaded for its reasoning call, so wall time includes a
  model load per case. It is reported as it is, and the report (FR-23, S-5) and docs (FR-21) say so. Reading all vision first and
  reasoning after would change the documents suite's per-case flow and belongs to a later feature.

### Domain risk pass (settled)
- **R-1 Server drops the location tokens** (U-3): every reading would silently lose positions and score as unpositioned
  text. Accepted as written: FR-12's distinct `parse_fail` message covers it.
- **R-2 Context overflow on large images.** A 2048×28×28-pixel image is about 2,048 image tokens plus a long spotting
  reply, so with `--ctx-size 16384` a long receipt may truncate. Settled as a doc note (FR-21). The `truncated`
  failure kind is the signal; no code.
- **R-3 Stale `run.json` comparisons.** Accepted (orchestrator's recommendation, no objection from the human): FR-23,
  SC-23. The regression diff notes a candidate that kept its name but changed a role's server URL or provider.
- **R-4 Same model ID on two servers.** As written: nothing beyond FR-06's per-role URL in the identity. The fingerprint
  already includes `base_url` (`model_client.py:157`).
- **R-5 Thinking on for an LM Studio role.** LM Studio may ignore `chat_template_kwargs`, so a recorded "thinking off"
  could be untrue. Settled as a doc note (FR-21): the recorded `thinking` is what was requested, and LM Studio's own
  per-model setting governs there.

### Gaps from the test contract (settled)
`design-tests` found these in `test-contract.md`. Each was settled by the human and checked against the code here.
- **G-1** SC-01 checks the dry run's printout. A dry run writes no `run.json` (`evals/run.py:740-758`).
- **G-2** FR-06 lists every `run.json` addition. Unset thinking is `null`.
- **G-3** SC-04's server-B model reads in `spotting`.
- **G-4** FR-07: thinking goes in `run.json` and the stage index, and in attempt `params` only where those exist
  today, which is in memory (`model_client.py:230-231`). Result lines gain nothing.
- **G-5** FR-14: the reference is the box computed directly on the preview, within 1 px. The drawn-box check applies
  only under 1800 px on the long side, because of the 0–1000 quantization step.
- **G-6** FR-08 and FR-18 agree: a temperature is shown only when it differs from the run's `[sampling]`.
- **G-7** FR-04: plain `GET /v1/models` and `GET /api/v1/models` to an `openai` server are allowed. Load, unload and
  `/api/v0` are not.
- **G-8** FR-05 and FR-19: `load_fail` is the same in the documents suite, the task suite and reasoning replay.
- **G-9** FR-11: ranked only with no format or own `v7-lines`. `--formats` variants stay unranked, as existing tests
  pin, and an own `v7-lines` is the one change from today.
- **G-10** FR-12 defines exactly when a spotting reply fails to parse. The token-free reply is `parse_fail` with its
  own message.
- **G-11** FR-13 applies `spans`' rules to zero-area boxes, blank pieces and CR/LF, with citations.
- **G-12** FR-20. The fix as briefed was too narrow: changing only `tests/test_reading_formats.py` is not enough.
  Adding `spotting` to `FORMAT_PARSERS` (FR-13, needed by capture and replay) also reaches
  `tests/test_shared_page.py:584` and `:626-628`, and needs `spotting` entries in the shared test data the generic
  parser tests iterate. FR-20 names these additive edits, and every other existing test passes unchanged. The
  `--formats` list stays four names (FR-10), so `tests/test_eval_tasks.py:544` and `tests/test_evals.py:1356` are
  unchanged.
- **G-13** Terms, FR-01, FR-04, FR-05: `[server] base_url` is always LM Studio and is emptied too. If it is unreachable
  or can't be emptied, the case is `load_fail`. Called `lmstudio` decision URLs are emptied too, and a URL can't be
  both `openai` and LM Studio.
- **G-14** FR-12: PNG in a `data:image/png;base64,` URL, as `spans` sends (`vision.py:254-256`).
- **GR-1** FR-08, SC-07: result lines are unchanged and gain no sampling field, as G-4 says for thinking. The effective
  sampling is in `run.json` (FR-06), the stage index and the in-memory attempt `params`.
- **GR-2** Errors: the failure kinds are `model_connection` and `model_http`, mapped from the attempt error categories
  `connection` and `http_4xx` (`evals/graders.py:141-142`).
- **GR-3** FR-20: `parser_pin_cases` (`tests/reading_stages_fixtures.py:769`) may pass the frame to `spotting` as to
  `spans`, an additive edit.
- **GR-4** FR-02, FR-05: `[server] base_url` goes through the guard as today, so a relay-port `base_url` is refused
  before anything is written. A closed or non-LM Studio `base_url` passes the guard (`evals/guard.py:44-45`) and gives
  `load_fail` when it has to be emptied.
- **GR-5** FR-23: in the task report, the plan picks which of the candidate's per-task "compared with" lines carry the
  note (each of them or one).

### Amendments from the plan (settled)
The plan (`plans/eval-model-servers/plan.md` "Points where the approved spec needs changing") raised these after the
first approval; each is settled here, and the approval is voided for re-approval.
- **S-1** FR-20 gains `model_identity`'s skip of `/api/v0/models/<id>` for a server the active eval scope names as
  `openai`, only inside an eval scope; FR-04 and FR-06 say the pipelines' own identity lookups are covered (SC-04, SC-21).
- **S-2** SC-12 asserts the exact sent sizes of the plan's U-2 table; the contract's impossible "1499×1499 is doubled"
  clause is dropped. Doubling is shown by 600×1200 → 868×1764 (588×1204 without it).
- **S-3** FR-20: the eval settings scope is process-wide like `reading_format` (`vision.py:166-185`). SC-21 means eval
  scopes in different threads take turns and app reads outside any scope match the characterization; an app read during
  an active eval scope is out of scope, as it is today for the reading format.
- **S-4** FR-13: the parser drops non-location `<|NAME|>` markers and a trailing `</s>` (U-3). FR-12 records the U-1
  layout, FR-21 the `--special` and `mmproj` pixel-limit requirement (SC-14).
- **S-5** FR-23: a candidate split across LM Studio and an `openai` server gets one reload-per-case sentence in its
  documents report; no other report changes (SC-23).
- **S-6** The judge checks of SC-04 and SC-07 run in the task suite, the only runner with a judge (FR-03).

Not in this feature: app server support, TeleOCR setup, document-parsing mode, ranking formats, donations of raw replies,
tilt correction, a parser registry.
