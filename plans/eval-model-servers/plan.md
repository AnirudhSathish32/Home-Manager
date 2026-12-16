# Eval model servers — implementation plan
Spec: specs/eval-model-servers/spec.md (+ specs/eval-model-servers/test-contract.md)
Spec sha256: 7164cdddc3c46bc1c49b6a8b9a0efa6018d81141cec26c023f185e9d3c4fb1e7
Review-Risk: HIGH
Review-Risk-Rationale: it changes four shared app modules (model transport, residency, the image reader, the format parsers) that
must stay byte-identical for the app, adds code that unloads models on the user's LM Studio, and changes the public `run.json`
and report contracts that the regression diff and `summary.json` read; a mistake there silently changes the app or mis-scores runs.

<!-- Approval lives in approvals/eval-model-servers.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/eval-model-servers/progress.yaml, never in this file. -->

## Decisions for the human at plan approval
- **Size.** 23 FRs and 11 slices, above the plan-feature guide (~10 FRs / ~5 slices). The spec is approved as one feature,
  so the plan keeps it whole, in three groups that each leave the suite green and could be approved as separate
  milestones: **A** characterization and the `spotting` format (SL-01 – SL-04), **B** per-candidate servers in the three
  runners (SL-05 – SL-08), **C** stages, reports and docs (SL-09 – SL-11). If the human prefers a split spec, these are
  the boundaries.
- **S-1 to S-6 are settled in the spec** (round 3 of the contract; spec "Decisions already made"). Nothing in the plan
  waits on them. See "Points where the approved spec needs changing" for what each became.
- **S-7 is settled in the test contract** (round 4, review F-18): both judged task runs (SC-04.8 in SC-04-V1's run,
  SC-07.5) also run `describe` (1 case), and both assert that at least one judge request reached A. It was approved by the
  orchestrator under the human's go-ahead for the S-series fixes; the human re-approves the whole spec bundle
  (`9c94e7b5…`) with this plan.
- **U-1 to U-4 and GR-5** are settled below (P1, P2, P3, P5 and P8), from upstream sources.

## Upstream facts (U-1 – U-4), with sources
Read by a helper on 2026-12-14. PaddleX `release/3.8` @ `3ea596013bb90ae001ee4aa706814559a3432e3e`; llama.cpp `master` @
`6db3c5787faacdde60a9701c62ee6f317bb6f673`; Hugging Face `PaddlePaddle/PaddleOCR-VL-1.8-GGUF` @ `160d75ae…`,
`PaddlePaddle/PaddleOCR-VL-1.5-GGUF` @ `cc977c16…`, `PaddlePaddle/PaddleOCR-VL-1.8` @ `104b2c07…`.

- **U-1 Reply layout** (`paddlex/inference/pipelines/paddleocr_vl/utils.py` L1038-1111, `post_process_for_spotting`;
  call site `pipeline.py` L741-745). Two layouts are parsed:
  - *Annotated:* `<|TEXT_START|>text<|TEXT_END|>` and `<|LOC_BEGIN|>` + eight `<|LOC_n|>` + `<|LOC_END|>`, matched by
    index (`ANNOT_TEXT_RE = r"<\|TEXT_START\|>(.*?)<\|TEXT_END\|>"`, `LOC_BLOCK_RE = r"<\|LOC_BEGIN\|>(.*?)<\|LOC_END\|>"`).
  - *Plain (the fallback):* the text **precedes** its eight `<|LOC_n|>` tokens. The text is whatever lies between the
    previous group's last token and this group's first one, stripped, so any separator (a newline or none) works
    (`text_span = input_str[last_end : group[0].start()]`, `i += 8`).
  - The values are x1,y1,…,x4,y4, read as four points `pts = [(vals[j], vals[j+1]) for j in range(0, 8, 2)]`, 0–1000
    (`<|LOC_0|>`…`<|LOC_1000|>`, token ids 100297–101297). Pixels are `p/1000 * w` of the **original crop**
    (`block_img`), not of the doubled or resized image. PaddleX does not name the corners; the spec's TL, TR, BR, BL
    (`docs/open-work.md:116`) is kept. The enclosing box doesn't depend on corner order.
- **U-2 Resize rule** (`utils.py` L1044-1058; `pipeline.py` L449-454; `paddlex/inference/models/doc_vlm/processors/paddleocr_vl/_siglip.py`
  L59-109, L174, L183-193; the 1.8 card's Transformers snippet agrees). Three steps:
  1. If `w < 1500 and h < 1500`, resize to `(2w, 2h)` with `LANCZOS`.
  2. Convert to RGB.
  3. Run `smart_resize(h, w, factor=28, min_pixels=112896, max_pixels=1605632)`, then resize to it with `BICUBIC`:
     - If a side is under 28, it becomes 28 and the other side is scaled with `round`.
     - An aspect ratio over 200 is an error.
     - Otherwise `h̄ = round(h/28)*28`, `w̄ = round(w/28)*28` (Python's `round`).
     - If `h̄·w̄ > max`: `β = sqrt(h·w/max)`, `h̄ = floor(h/β/28)*28`, `w̄ = floor(w/β/28)*28`.
     - If `h̄·w̄ < min`: `β = sqrt(min/(h·w))`, `h̄ = ceil(h·β/28)*28`, `w̄ = ceil(w·β/28)*28`.
  The sent sizes (width×height) this rule gives for SC-12's inputs, computed with the rule as written:

  | Input | Sent |
  |---|---|
  | 600×1200 | 868×1764 |
  | 1600×900 | 1596×896 |
  | 4000×3000 | 1456×1092 |
  | 1499×1499 | 1260×1260 |
  | 1500×1000 | 1512×1008 |
  | 1499×1500 | 1260×1260 |

- **U-3 Special tokens on the wire.** A stock `llama-server` drops them.
  - `--special`/`-sp` defaults to off (`common/arg.cpp` L1887-1891; `common.h` L593).
  - `tools/server/server-context.cpp` L4816-4819 and L4901 pass `accept_special_token` to `common_token_to_piece`, and
    `src/llama-vocab.cpp` L4112-4114 returns an empty piece for a CONTROL token unless special output is on.
  - The published GGUFs (1.5 and 1.8) mark `<|LOC_*|>`, `<|LOC_BEGIN|>`/`<|LOC_END|>` and `<|TEXT_START|>`/`<|TEXT_END|>`
    as CONTROL (token_type 3). The converter marks every `<|…|>` token that way (`conversion/base.py` L2160, L2820).
  - Nothing per request overrides this. `server-common.cpp` L1754-1756 erases a request's `preserved_tokens`, and
    `skip_special_tokens` appears nowhere in `tools/server`.
  - **So `llama-server` must be started with `--special`.** With it, the other control tokens are emitted too: the wrapper
    markers, and possibly an end-of-sequence text (unverified). The parser therefore drops every non-LOC `<|NAME|>` marker
    and a trailing `</s>` (P2).
  - Both published `mmproj` files carry `clip.vision.image_max_pixels = 1003520`. The 1.5 card's spotting setting raises
    it: `gguf_set_metadata.py <mmproj> clip.vision.image_max_pixels 1605632 --force`. In llama.cpp, PaddleOCR-VL reads
    its pixel limits from the GGUF (`tools/mtmd/mtmd-model.cpp` L1288-1295), so `--image-max-tokens` has no effect here
    (inferred from code).
- **U-4 `GET /v1/models` on `llama-server`** (`server-context.cpp` L5629-5687). Each `data` entry is
  `{"id", "aliases", "tags", "object": "model", "architecture": {"input_modalities", "output_modalities"},
  "created": <time(0) on every call>, "owned_by": "llamacpp", "meta": {"vocab_type", "n_vocab", "n_ctx", "n_ctx_train",
  "n_embd", "n_params", "size", "ftype"}}`. There is also a top-level `models` array (Ollama-style), which is not used.
  `created` and `object` are already in `VOLATILE_METADATA` (`model_client.py:32`).

## Verified repository integration points
Read for this plan at HEAD `6605121`:
- `evals/run.py`:
  - `load_config` (`:72-118`). Candidate dicts are built key by key, and decision keys are added only when `decision`
    is set.
  - `check_formats` (`:133-143`): its "Choose from" list is `", ".join(READING_FORMATS)`. `format_variants` is at
    `:146-150`.
  - `candidate_format` and `candidate_prompt_version` (`:153-160`), `format_context` (`:163-165`), `candidate_sampling`
    and `candidate_sampling_of` (`:168-175`), `effective_sampling` (`:178-181`).
  - `identity` (`:188-193`). It reads the details only from `model_identity`, which always tries `/api/v0`
    (`model_client.py:149-152`).
  - `run_case` (`:219-...`) wraps `pipeline` in `recording(...)` and `format_context(candidate)`. `pipeline`
    (`:563-...`) configures vision and reasoning on one `base_url` (`:579-580`). `load_models` (`:668-678`) gives a
    per-candidate `load_fail`.
  - `run` (`:681-...`): guard at `:720`; listing check `:721-724`; dry-run lines `:740-758`; `run.json` candidates
    `:767-772`; the `CaseCapture(... identity=described["identity"], sampling=candidate_sampling_of(...))` call
    `:788-790`; result line `:818-823`.
  - `main`'s `--formats` help lists `READING_FORMATS` (`:878`).
- `evals/tasks/runner.py`:
  - `task_config` (`:54-62`), `run_one` (`:65-90`).
  - `run_tasks`: guard and listing `:122-140`; dry run `:144-152`; `run.json` identity on `base_url` except decision
    `:163-165`; `load_models` per candidate `:170`.
  - The judge runs once, after all cases (`:191-193`), with a `VisionConfig` (`evals/judge.py:108`, `:165`).
- `evals/replay.py`: guard `:211`, identity `:375`, and `reasoning_case` → `run_case({"name", "vision": "",
  "reasoning"}, base_url, …)` at `:427`. The role keys are not passed on today.
- `src/home_manager/models/model_client.py`:
  - `_record_attempt` params (`:230-231`) and `apply_sampling` (`:240-249`).
  - `request_completion` (`:264-287`) calls `ensure_loaded` before every chat.
  - `model_identity` (`:137-158`): `/v1/models`, then `/api/v0/models/<id>`.
- `src/home_manager/models/residency.py`: `loaded_models` (`:41-70`) and `ensure_loaded` (`:73-104`). `_lock` is
  process-wide; `_unsupported` makes later calls return early.
- App identity calls that reach the vision or reasoning server:
  - `receipt_service.py:66`, `:210` (`resolve_identity(self.store, vision)`);
  - `receipt_batch.py:47`;
  - `reasoning.py:259`;
  - `warranty.py:364` (not reached by the evals' tasks).
- `src/home_manager/models/vision.py`:
  - `READING_FORMATS` and `DEFAULT_FORMAT` (`:36-39`).
  - The `reading_format` scope and its process-wide lock (`:155-185`).
  - `_image_message` puts the text part first (`:246-248`). `FORMAT_READERS` is at `:314`.
  - `transcribe` base64-encodes the file and dispatches non-default formats (`:317-325`).
  - `transcribe_preview` records `READING_FORMATS[active_format()]` (`:412`).
- `src/home_manager/documents/format_parsers.py`: `READERS` (`:167-170`), `ImageFrame` (`:185-200`, a frozen dataclass
  whose `to_preview` is any six-number affine), `FormatParser.page` (`:226-230`: positions only for `spans`), `usable`
  (`:233-234`), `positions` (`:237-260`) and `FORMAT_PARSERS` (`:264-267`). `FormatParser.__call__` collapses every
  error into one of two fixed messages (`:216-221`).
- `evals/stages/`:
  - `capture.py`: the frame is `ImageFrame.of(size, 0, 1.0, offset)` in `unit_entry` (`:248-260`) and `shared_pages`
    (`:316-331`, `spans` only). Reader and parser versions come from the format (`:278-281`).
  - `index.py`: `Preprocessing` (`:74-77`, a single `scale` float), `Unit.transform` (6 floats, `:86`), `Sampling`
    (`:122-125`, `extra="forbid"`).
  - `recompute.py`: `unit_objects` (`:251-280`), parser replay (`:285-298`), `step_shared_page` (`:328-336`, `spans`
    only).
  - `measures.py`: `reply_rows` (`:104-128`; json-only, raises for other names) and the `format != "spans"` box branch
    (`:211`).
  - `truth.py:74-89` builds `spans` replies from drawn boxes.
- `evals/graders.py`: `failure_kind` (`:126-152`) maps `"switching models"` to `load_fail`, a `failed` attempt's
  category through its table, and otherwise falls to `other`. `FAILURE_KINDS` is at `:30-31`.
- `evals/layout_grading.py`: `CELL_FORMATS`, `POSITION_FORMATS` and `INDENT_FORMATS` (`:21-31`); handwriting is counted
  under `position_reported` (`:386-388`).
- `evals/tasks/receipt_layout.py`: `run` sends the drawn image as it is and returns the reading's rows and pieces
  (`:42-49`). `format_of` (`:81-87`). The report's handwriting cell is gated on `position_reported` (`:140-147`).
- `evals/tasks/transcription.py:88`: no tables for `spans`.
- `evals/report.py`:
  - `previous_run` (`:250-265`), `STAGE_VERSION_LABELS` (`:445-446`, built from `READING_FORMATS` and
    `FORMAT_PARSERS`), and the summary's `reading_format` check (`:533-536`).
  - `ENUM_VALUES["reading_format"] = set(READING_FORMATS)` (`:575`).
  - `decision_rows` (`:767-781`), `format_run` and `format_decision` (`:784-793`), the "Compared with" line
    (`:1091-1094`).
- `evals/tasks/report.py`: `decision_rows` (`:69-90`), `previous_run` (`:93-102`), the leaderboard's "not ranked"
  (`:157-164`) and the per-(candidate, task) "compared with" line (`:201-204`).
- Tests and fixtures:
  - `tests/model_server.py` (`start_model_server`, `native` state; untouched by this feature).
  - `tests/stage_replay_fixtures.py:387` `recording_model`.
  - `tests/reading_stages_fixtures.py:753-770` (`PIN_REPLIES`, `parser_pin_cases`).
  - `tests/test_shared_page.py:584`, `:626-628`; `tests/test_stage_replay_measures.py:195-199`.
  - `tests/test_reading_formats.py:91`, `:142-143`; `tests/test_evals.py:499`.
- The precedent for characterization by a one-off script run at the start head: `tests/stage_replay_baseline.py`.
- Pillow is a runtime dependency (`pyproject.toml:12`, `pillow==12.3.0`).

## Architecture, contracts, data flow and decisions

### P1. The `spotting` reader (`models/vision.py`; FR-12, U-2)
- `READING_FORMATS["spotting"] = "receipt-vision-spotting-1"`, and `FORMAT_READERS["spotting"] = _transcribe_spotting`.
- `VARIANT_FORMATS = ("v7-lines", "v6-text", "layout-text", "spans")`, the tuple `--formats` accepts, lives in
  **`evals/run.py`** beside `check_formats`, not in shared code (FR-20's list names no such constant; review F-07). Both
  runners' "Choose from" lists and `--formats` help use it (P5).
- `spotting_size(width, height) -> (width, height)` is a pure function of the U-2 rule exactly as written, including the
  side-under-28 and aspect-over-200 rules (the latter raises `ValueError(SPOTTING_ASPECT)`, a fixed message).
  Capture and replay import it (P6), so there is one statement of the rule.
- `spotting_png(image_bytes) -> (png_bytes, (w, h))`:
  1. Open with Pillow, with decompression-bomb warnings as errors (as `receipt_worker.py:44` does).
  2. Double with `LANCZOS` when both sides are under 1500.
  3. Convert to `RGB`.
  4. Resize with `BICUBIC` to `spotting_size` of the doubled size, then encode PNG with Pillow's defaults.
  Nothing is written to disk; the preview and region files are never touched.
- `_transcribe_spotting(config, encoded, work)` decodes the bytes `transcribe` already read, then sends
  `{"max_tokens": 8192, "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url":
  "data:image/png;base64,…"}}, {"type": "text", "text": "Spotting:"}]}]}` through `request_completion`.
  - The **image part comes first**, then the text. That is the order of PaddleOCR-VL's chat template examples. `spans`
    puts text first (`vision.py:246-248`), but the spec fixes only the part shape (G-14).
  - There is no system message, no `response_format` and no rescue (OD-3). `request_completion` keeps the one larger
    retry (`:281-287`).
  - The reply is parsed with `parse_reply("spotting", MAIN, raw)` and returned with `_reading(...)`.
  - Errors pass through unchanged: `BLANK_RESPONSE`, `SPOTTING_NO_LOCATION` (P2) and `SPOTTING_ASPECT`. None quotes the
    reply.
- `transcribe` itself is unchanged: the existing `name != DEFAULT_FORMAT` dispatch reaches the reader. The app never
  selects `spotting` (D2).

### P2. The `spotting` parser (`documents/format_parsers.py`; FR-13, FR-14, U-1)
- **Messages.** `SPOTTING_NO_LOCATION = "The model server dropped the location tokens (<|LOC_n|>) from the reply: start
  llama-server with --special."` is a fixed text. `FormatParser.__call__` passes it through like `BLANK_RESPONSE`:
  `BLANK_RESPONSE if … else SPOTTING_NO_LOCATION if SPOTTING_NO_LOCATION in str(exc) else "The reply did not fit the
  format."`. Its first two branches are unchanged for the other formats.
- **`spotting_pieces(text) -> [(text, box_or_None, False)]`.** Pure; the box is in 0–1000 as answered.
  1. Blank or whitespace only → `ValueError(BLANK_RESPONSE)` (FR-12 a).
  2. No match of `LOC_VALUE` (step 4) → `ValueError(SPOTTING_NO_LOCATION)` (FR-12 b).
  3. **Annotated layout**, only when the reply is wholly annotated: it has at least one `ANNOT_TEXT_RE` match, and
     removing every `ANNOT_TEXT_RE` match, every `LOC_BLOCK_RE` match, every marker of step 4 and a trailing `</s>`
     leaves only whitespace. Texts from `ANNOT_TEXT_RE` and location blocks from `LOC_BLOCK_RE` are then paired by index
     as PaddleX does. Extra texts have no tokens; extra blocks are dropped. A reply that merely holds a
     `<|TEXT_START|>`/`<|TEXT_END|>` pair around one of its texts, as FX-SPOT `markers` does, is plain (SC-14.12): pairing
     its one annotated text with the first block would lose the other pieces.
  4. **Plain layout** otherwise. First remove every marker that is not a location value: the pattern
     `r"<\|(?:LOC_BEGIN|LOC_END|(?!LOC_)[A-Za-z_][A-Za-z0-9_]*)\|>"`, which covers `<|LOC_BEGIN|>`, `<|LOC_END|>`,
     `<|TEXT_START|>`, `<|TEXT_END|>` and any other `<|NAME|>`, plus one trailing `</s>`. Then split on maximal runs of
     location tokens `LOC_VALUE = r"<\|LOC_(?!BEGIN\|>|END\|>)[^<>|]*\|>"`, with only whitespace between the tokens. A
     piece is the text before a run plus that run, so nothing (or any separator) between one piece's last token and the
     next piece's text gives the same pieces. Text after the last run is a piece with no tokens. (Review F-04: the
     begin/end markers are never counted as values; FX-SPOT `begin-end`, SC-14.12.)
     Step 2's "any location token" test uses `LOC_VALUE` too, so a reply holding only `<|LOC_BEGIN|>`/`<|LOC_END|>` is
     the location-token failure.
  5. Each piece's text gets the `spans` rule: CR and LF become spaces, then strip; a piece that is then blank is dropped
     (`format_parsers.py:94-96`). The box is the enclosing `[min x, min y, max x, max y]` only when there are exactly
     eight tokens, each matching `\d+` with a value of at most 1000. Otherwise the box is `None` (unusable), so nine,
     seven, `1001` and `LOC_x` all give an unusable piece.
  6. No pieces left → `ValueError(BLANK_RESPONSE)` (FR-12 c).
  A zero-area quad has a box, but one that `usable()` rejects (FR-13).
- **`_spotting_reply(format, attempt, text)`** returns a `ParsedReply` with `lines`, `rows` and `notes` from
  `spans_rows(pieces)` (that is, `build_rows`; no tables) and `spans=[{"text", "box", "handwritten": False}]`. `rescue`
  parses exactly as `main`. It goes in `READERS["spotting"]`.
- **`FORMAT_PARSERS["spotting"] = FormatParser("spotting", "spotting-parser", "spotting-parser-1")`.**
- **Positions.** `FormatParser.page` computes positions when `self.format in ("spans", "spotting") and frame is not
  None`.
  - `positions(parsed, lines, prefix, frame, unit=1.0)` gains one keyword. For `spotting`, the caller passes
    `unit=(frame.width / 1000, frame.height / 1000)`. Ownership (which row holds a piece) is computed in the answered
    units, exactly as now. Each `Piece.box` and `text_size` is then multiplied per axis, so pieces are in pixels of the
    image sent. That is the frame's `width`×`height`, and `coordinate_system` stays `"image_pixels"`.
  - With the default `unit` the function is byte-for-byte today's for `spans`.
- **Rows don't depend on the units:** `build_rows` divides x by a character width and y by a text height, each measured
  on its own axis (`vision_layout.py:160-165`). So a per-axis scale (0–1000 against pixels) builds the same rows.

### P3. The frame of a spotting unit (capture and replay; FR-14, FR-15)
For a photo unit whose preview (or region) is `Wp×Hp` at offset `(ox, oy)`:
- The sent size is `(Ws, Hs) = spotting_size(*doubled(Wp, Hp))`. `doubled` is the U-2 step 1 size rule, exposed beside
  `spotting_size` as `spotting_sent_size(Wp, Hp)`.
- The frame is `ImageFrame(Ws, Hs, (Wp/Ws, 0, 0, Hp/Hs, ox, oy))`, built directly; the dataclass is unchanged.
- A token `x` lands at preview `x/1000·Ws·(Wp/Ws) + ox = x/1000·Wp + ox` (exact up to float rounding). That is
  SC-15.2's "direct box", so the 1 px tolerance is met by construction, and SC-15.5 (sent size ≠ preview size) holds.
- The index entry records `preprocessing = {"clockwise_rotation": unit.rotation, "scale": Wp/Ws, "image_size": [Ws,
  Hs]}`, the size actually sent (C-IDX). `scale` is the x scale; the y scale lives in `transform`, which is the frame's
  six numbers.
- `recompute` rebuilds a spotting frame from the index: `ImageFrame(*image_size, tuple(transform))`, never by
  recomputing sizes. `unit_objects` keeps `entry.transform` on the unit (a new optional `Unit.transform` attribute in
  `capture.py`).

### P4. Inert shared hooks (`model_client.py`, `residency.py`; FR-04, FR-05, FR-07, FR-20, S-1)
Each hook is a process-wide scope with its own `RLock`, like `reading_format` (`vision.py:155-185`): a thread started
inside sees it, and overlapping scopes in two threads run one after the other. Outside a scope every function behaves
exactly as today.
- **Two locks per hook, as `reading_format` has.** The scope `RLock` is held for the whole `with` block. A separate short
  state lock guards the current value. `apply_sampling`, `_record_attempt`, `model_identity` and `ensure_loaded` read the
  value under the **short lock only**, never the scope lock. The runner's thread holds the scope lock while it waits on
  `manager.future.result` (`evals/run.py:587`), so a worker that waited for the scope lock would deadlock (review F-09).

- **`model_client.eval_requests(template_kwargs=None, plain_servers=())`**, a context manager.
  - `plain_servers` is given as URLs and converted to netlocs (`urlsplit(url).netloc`) on entry, as `empty_before`
    does; every comparison is netloc against netloc (review F-12).
  - `template_kwargs` is a callable `config -> dict | None`. `apply_sampling` adds `payload["chat_template_kwargs"] =
    value` **after** today's keys, only when the callable returns a dict. With no scope, or `None`, the body is
    byte-identical to today's.
  - `_record_attempt` adds `"chat_template_kwargs"` to `params` only when the payload has it, so today's attempts keep
    CH-8's key set.
  - **S-1 (FR-20, as amended):** `model_identity` skips the `/api/v0/models/<id>` details request when
    `urlsplit(config.base_url).netloc` is in the active scope's `plain_servers`. The fingerprint is then computed
    exactly as today with no `details`. This is how the app's own pipeline sends no `/api/v0` request to an `openai`
    server (FR-04, C-B-ONLY). The skip sits in `model_identity` itself, so it covers **every caller of
    `model_identity` inside an eval scope**: for example `receipt_service.py:66`, `:210`, `receipt_batch.py:47`,
    `reasoning.py:259`, `:300`, `extraction.py:5341`, `:5895` and `finance/assistant.py:147` (reached by the `assistant`
    task) (review F-08, F-16).
    - The skip is per server: inside the same scope, a call on an LM Studio URL still sends its details request and
      returns today's result (SC-21.10, SC-04.5).
    - The value is read under the short state lock, so a worker thread started inside the scope sees it (SC-21.10).
    - Outside any scope, and after one exits, `model_identity` sends today's requests in today's order and returns
      today's result on A and on B alike (SC-21.9, against SL-01's CH-5 identity capture).
    - The network-guard alternative is rejected (see "Risks, unresolved decisions, alternatives").
- **`residency.empty_before(openai_urls, lmstudio_urls)`**, a context manager that yields an `Emptying` object
  (`.failure: str | None`).
  - **At the top of `ensure_loaded`**, before the `_settings`, model and remote checks: when a scope is active and
    `urlsplit(config.base_url).netloc` is one of its `openai` netlocs, `ensure_loaded` calls `scope.empty(work)` and
    returns. So nothing is ever loaded on, unloaded from or probed on an `openai` server.
  - **`empty`:**
    1. If `failure` is already set, it raises at once (sticky for the scope, which is one case, P5).
    2. Otherwise, holding `_lock`, it handles each LM Studio URL in order. `loaded_models` is called with a connection
       error, timeout or HTTP error **not** swallowed. A `None` (no native API) or `MANAGED_MARKER` listing is a
       failure, and so is an unload that raises. It unloads every loaded item whose type is not in `EMBEDDING_TYPES`.
    3. On failure it sets `failure` to the fixed text `f"LM Studio at {url} could not be emptied before a request to
       {openai_url}: {reason}."` and raises `ValueError(failure)`. `reason` is one of "it did not answer", "it has no
       load/unload API", "its model listing failed (HTTP <status>)" and "it refused to unload a model (HTTP <status>)".
       No server body is ever included.
  - `_unsupported` is neither read nor written by `empty`, so a server without the native API fails every time.
    `ensure_loaded` for `lmstudio` role servers keeps today's JIT fallback (FR-05 last sentence).
- Because `ensure_loaded` raises before `_exchange`, the `openai` chat is never sent and no attempt is recorded.

### P5. Per-candidate servers in the runners (FR-01 – FR-11, FR-18, FR-19; new module `evals/servers.py`)
- **Config (`load_config`).** New optional keys are read only when present, so a config without them yields today's
  dicts (CH-1).
  - `vision_url`/`reasoning_url` go through `endpoint_url`.
  - `vision_provider`/`reasoning_provider` must be `lmstudio` or `openai`.
  - `vision_thinking`/`reasoning_thinking` must be booleans (`isinstance(v, bool)`).
  - `temperature`: first an explicit `isinstance(v, (int, float)) and not isinstance(v, bool)` check, which refuses
    `"0"` and `true`, because `Sampling` is lax and would coerce them. Then `Sampling(temperature=v)` checks the
    `[0, 2]` range (review F-15).
  - `reading_format` must be in `READING_FORMATS`; the message lists all five names (SC-02.5).
  - Each message names the candidate and the key.
  - **One URL, one provider.** LM Studio URLs of the config are the `base_url`, every role URL whose provider is
    `lmstudio` (explicit or defaulted), and every `decision_url` with `decision_provider = "lmstudio"`. An `openai` role
    whose URL is in that set is refused, naming the candidate, key and URL.
    - URLs are compared by `urlsplit(endpoint_url(u)).netloc`, `base_url` included, which is also the key residency
      uses (review F-06). So `…/v1/` and `…/v1` are one server.
    - A `base_url` or `decision_url` that `endpoint_url` refuses is skipped by this check and left to the guard, as
      today. `load_config` never validated `decision_url`, and the documents runner never uses it (review F-14).
    - All checks run before `run` is called, so before the guard.
- **`evals/servers.py`** (eval code only):
  - `role_server(candidate, role, base_url) -> (url, provider)` and `role_url(...)`.
  - `lmstudio_servers(config, candidates, calls_decisions) -> [url]`, in a fixed order: `base_url` first, then each
    distinct `lmstudio` role URL, then each called `lmstudio` decision URL. These are the "LM Studio servers of a run"
    (Terms).
  - `openai_servers(candidates)`.
  - `pick_thinking(candidate) -> callable`: `VisionConfig` → `vision_thinking`; `ReasoningConfig`, and so
    `ReviewerConfig`, → `reasoning_thinking`; each mapped to `{"enable_thinking": bool}` or `None`.
  - `case_scope(candidate, lmstudio, openai)`, a context manager. It enters, in this fixed order, `format_context`, then
    `model_client.eval_requests(pick_thinking, plain_servers=openai)`, then `residency.empty_before(openai, lmstudio)`,
    and yields the `Emptying` object. A run with no `openai` role enters `empty_before` with an empty `openai` set, which
    makes it a no-op.
  - The judge exists only in the task runner, and runs once after all cases (`evals/tasks/runner.py:191-193`), outside
    any case scope. So it never gets a candidate's thinking or temperature. The documents runner has no judge (review
    F-05; S-6, settled: SC-04.8 and SC-07.5 run in the task suite).
- **Guard (FR-02).** Both runners and the replay call `servers.check_servers(config, candidates, judge, decision_urls,
  probe)` before any folder is made:
  - `check_server(url, models_on_url, probe)` once per distinct role server, plus `base_url` with the judge's model or
    none.
  - `check_connection(VisionConfig(base_url=url, model=m))` per (url, model).
  - A `GuardError` or `ValueError` is re-raised as `f"{role} server {url}: {message}"` (role `vision`, `reasoning`,
    `[server] base_url` or `decision`). The message holds no case id.
  - Today's single `check_server(config["base_url"], …)` call becomes the `base_url` entry of this loop, which keeps its
    refusal unchanged (SC-24.6).
- **Routing (FR-03).**
  - `pipeline` configures `VisionConfig(base_url=role_url(candidate, "vision", base_url), …)` and the same for
    reasoning.
  - `task_config` uses `role_url` per role (reviewer tasks are the reasoning role).
  - `load_models(candidate, base_url)` loads only roles whose provider is `lmstudio`, each on its own URL.
  - `reasoning_case` passes the replay candidate's role keys (`reasoning_url`, `reasoning_provider`,
    `reasoning_thinking`, `temperature`) through to `run_case`.
- **Reasoning replay (FR-19; review F-01).**
  - **Sampling.** `reasoning_replay` computes the sampling **per reasoning candidate**, in place of today's one
    `candidate_sampling({}, …)` (`evals/replay.py:363`):
    - the `sampling` sent (`:427`) is `candidate_sampling(candidate, config["sampling"])`;
    - the stage index's `sampled` (`:421`) is `candidate_sampling_of(candidate, config)`, which also carries
      `thinking`, so a replay with `reasoning_thinking = false` records it (FR-06 via FR-19; review F-13). SL-08's
      `sc20` checks the replay's `stages.json` `sampling.thinking`.
  - **`run.json`.** Each replay entry (`:370-375`) still copies the baseline entry's other keys. It drops the
    baseline's `roles`, `sampling`, `temperature`, `reasoning_url`, `reasoning_provider` and `reasoning_thinking`, and
    takes those from the replay candidate:
    - the candidate's own keys, under their names;
    - `roles.reasoning` from the candidate's reasoning server;
    - `roles.vision`, which is the baseline's `roles.vision`, or `{url: <baseline base_url>, provider: "lmstudio",
      thinking: null}` for a baseline written before this feature; the vision role names the model that made the saved
      reading;
    - `sampling`, the replay's effective sampling for that candidate.
    So a replay never records settings it did not send.
- **Per case (FR-04, FR-05).**
  - `run_case` and `run_one` wrap their work in `case_scope` (in place of `format_context`).
  - Afterwards, if `scope.failure` is set, the case becomes `load_fail`. The documents line gets today's load-fail
    shape, `status "load_fail"`, `details {"failure": "load_fail", "error": failure[:300]}` (`evals/run.py:794`). The
    task line gets today's load-fail fields (`runner.py:176-178`) with `error = failure[:300]`. The run then goes on to
    the next case.
  - `CaseCapture.finish("load_fail", None)` is called as for today's load failures.
- **Temperature (FR-08).** `candidate_sampling` adds `{"temperature": candidate["temperature"]}` when set, so the
  request, `candidate_sampling_of` (`stages.json`) and the in-memory attempt `params` all carry it. The judge and the
  top-level `sampling` keep the run's value.
- **Own format (FR-09, FR-10).**
  - `format_variants` expands only candidates without `reading_format`.
  - `check_formats` checks against `VARIANT_FORMATS`; its "Choose from" list is the four names, so CH and
    `tests/test_evals.py:1356` and `tests/test_eval_tasks.py:544` are unchanged. A `spotting` name gets the fixed
    message "`spotting` is set per candidate (reading_format in models.toml), not with --formats."
  - `schema_variants` skips a candidate whose `reading_format` is `spotting`.
  - `--known-good` drops an own `reading_format` along with the vision model.
  - The variant-name check (`evals/run.py:115-116`) runs after expansion, as today (SC-02.7).
- **`run.json` (FR-06).** Each candidate entry is `{**candidate, "prompt_version"?, "roles": {...}, "sampling": ...,
  "identity": {...}}`.
  - `sampling` follows FR-06(b) literally: `effective_sampling(config["sampling"])` with the candidate's `temperature`
    applied. A `@no-schema` variant's entry therefore keeps the run's `schema_enforced`, while its existing
    `schema_enforced: false` key is still copied from the variant dict (review F-10). `stages.json` keeps today's
    `candidate_sampling_of`, which already folds in the schema override, plus the temperature.
  - `roles` holds `vision`/`reasoning` only when the role names a model: `{"url", "provider", "thinking": bool|None}`.
  - `identity.<role>` comes from `servers.identity(url, provider, model)`. For `lmstudio` it is today's
    `identity(url, model)`.
  - For `openai` it is `model_identity` inside `eval_requests(plain_servers=[url])`, giving `{"model", "fingerprint",
    "quantization", "architecture", "context_length", "reported"}`. `reported` is the listing entry minus
    `VOLATILE_METADATA`, the key named for U-4 (SC-04.5).
  - For `openai`, `quantization` is `meta.ftype` when it is a non-empty string, else `"unknown"`. `context_length` is
    `meta.n_ctx` when it is a positive int, else `"unknown"`. `architecture` is always `"unknown"`, because
    `llama-server`'s `architecture` is a modality list, not an architecture name. With the contract's fake listing all
    three are `"unknown"`.
  - Replay `run.json` follows the same rules (FR-19).
- **Stage index (FR-06, FR-07, FR-08).**
  - `index.py` `Sampling` gains an optional `thinking: dict[str, bool | None] | None = None`, set only when a role of
    the candidate sets thinking (e.g. `{"vision": null, "reasoning": false}`).
    - A `model_serializer(mode="wrap")` drops `thinking` when it is `None`, as `vision.Sampling.omit_unset_sampling`
      does (`vision.py:72-80`). `dumps` (`index.py:169`) dumps without `exclude_none`, so without the serializer every
      index would gain `"thinking": null` (review F-02).
    - So indexes of configs without thinking are byte-identical, and `tests/test_stage_replay_capture.py:478`
      (`found.sampling.model_dump() == manifest["sampling"]`) passes unchanged.
  - The candidate's effective temperature comes from `candidate_sampling_of`.
  - Per-role identity is the `described["identity"]` already passed to `CaseCapture`.
- **Dry runs (FR-18, FR-10).** These lines are printed after every existing line, including the capture lines, in both
  runners:
  - For each candidate that sets a key of FR-01/07/08/09: `  <name>: vision <url> (<provider>), reasoning <url>
    (<provider>); reading format <fmt>[; thinking vision off|on, reasoning off|on][; temperature <t>]`. Each part is
    printed only for roles that name a model. Thinking parts appear only when set, and the temperature only when it
    differs from the run's `[sampling]` temperature, or the default `DEFAULT_TEMPERATURE`.
  - For each LM Studio server, when the run has any `openai` role: `  LM Studio at <url> is emptied before every
    request to <openai urls>.`
  - With `--compare-schema`, for each spotting candidate: `  <name>: no <name>@no-schema variant: spotting sends no
    schema.`
  - The task runner counts a called `lmstudio` decision URL only when `decisions` is among the chosen tasks
    (SC-24.7/.8).

### P6. Spotting through capture, replay, measures, grading and the summary (FR-15 – FR-17)
- **`capture.py`.**
  - `unit_entry` and `shared_pages` handle `self.reading_format in POSITIONED_FORMATS = ("spans", "spotting")`, with the
    P3 frame for `spotting`.
  - Reader and parser versions already come from `READING_FORMATS` and `FORMAT_PARSERS` (`:278-281`), giving
    `receipt-vision-spotting-1` and `spotting-parser-1`.
- **`recompute.py`.** `step_shared_page` handles `POSITIONED_FORMATS` with the index's frame (P3). The parser replay
  already re-parses by format (`:298`).
- **`measures.py`.**
  - `reply_rows("spotting", reply)` returns `([], [(text, box) for text, box, _ in spotting_pieces(reply)])` without
    `json.loads`. Its `ValueError` messages are the parser's fixed ones.
  - `fidelity` builds its units and rows from the pieces when `format in POSITIONED_FORMATS` (`:188`, today `== "spans"`).
    Without this, a spotting reply would score text, order and split/merged as 0 of 0 (review F-03).
  - The `format != "spans"` branch (`:211`) becomes `format not in POSITIONED_FORMATS`, so boxes are counted for
    `spotting`.
  - **`photo_page`'s `rows_known = format == "spans"` (`:259`) stays `spans`-only.** A spotting parser artifact holds
    0–1000 boxes, not preview pixels, so comparing them with drawn boxes would be wrong. For spotting, `box_overlap` is
    `not_checked`.
  - The rule at `:362` (`boxes_transformed` is `NOT_CHECKED` when there is no positioned page) is widened to
    `POSITIONED_FORMATS`, so a spotting unit without a positioned page reads the same way a spans unit does.
  - The planted fidelity fixtures under `fidelity/spotting/` state their expected counts from the planted defect (one
    piece dropped, one row split), written by hand, not by running the code.
  - Handwriting is `unsupported` for `spotting`: a new `HANDWRITING_FORMATS = ("spans",)` wherever the measures report
    handwriting.
- **`layout_grading.py`.** `CELL_FORMATS`, `POSITION_FORMATS` and `INDENT_FORMATS` gain `spotting`, and
  `HANDWRITING_FORMATS = ("spans",)` is new. The grade's check keys are unchanged, so task lines keep CH-2's keys.
- **`receipt_layout.py`.**
  - When `active_format() == "spotting"`, `run` maps every cell and piece box from 0–1000 to the drawn image's pixels
    (`x·W/1000`, `y·H/1000`, with `W×H = draw(receipt)[0].size`), so the overlap with the drawn boxes compares like
    with like.
  - The report's handwriting cell is "not reported" unless the format is in `HANDWRITING_FORMATS`.
- **`transcription.py:88`.** `format in ("spans", "spotting")`.
- **`graders.failure_kind`.** `if SPOTTING_NO_LOCATION in error: return "parse_fail"` is checked before the attempts
  (the attempt succeeded, so nothing else would classify it). `FAILURE_KINDS` is unchanged.
- **Summary.** `ENUM_VALUES` and `STAGE_VERSION_LABELS` derive from `READING_FORMATS` and `FORMAT_PARSERS`, so
  `spotting` and its versions are allowed with no allowlist edit (FR-17). `allowed_keys()` is unchanged (CH-6).

### P7. Ranking (FR-11)
- `format_ranked(candidate, manifest)` is true when:
  - `reading_format` is absent; or
  - `reading_format == "v7-lines"` and the candidate is not a `--formats` variant, i.e. not
    (`manifest["formats"]` is non-empty and the name ends with `"@v7-lines"`).
- The documents `decision_rows` and the task `decision_rows` use `format_ranked` in place of
  `candidate.get("reading_format")`. Schema variants and `@known-good` stay unranked.
- `format_run(manifest)` is true when every candidate has a `reading_format` and none is `format_ranked`. That prints
  today's "Format comparison: no model is ranked." block.
- When some candidates are ranked and others are unranked because of their format, the decision section ends with
  `Compared, not ranked: <names> (a reading format other than v7-lines, or a --formats variant).` In the task report,
  those candidates show "not ranked" in the leaderboard, as today's variants do.
- Today's runs have no own-format candidates, so their reports are unchanged.
- Known limit: an own `v7-lines` candidate whose name ends in `@v7-lines`, in a run with `--formats`, reads as a
  variant (recorded under Risks).

### P8. Server-change note (FR-23; GR-5 settled)
- `roles_of(entry, manifest)` returns `entry["roles"]` when present. Otherwise each role that names a model maps to
  `{"url": manifest["base_url"], "provider": "lmstudio"}`.
- A note is made for each role present in both runs whose `(url, provider)` differ: `Servers changed: vision from
  http://127.0.0.1:A/v1 (lmstudio) to http://127.0.0.1:B/v1 (openai); reasoning from … .` Roles are joined with `;`,
  in the order vision, then reasoning.
- **Documents report.** The note is appended to the candidate's "Compared with …" line, which is printed whenever a
  previous run exists (`:1091-1094`).
- **Task report (GR-5): one line.** The note goes on the candidate's "compared with" line in the **first task section,
  in `manifest["tasks"]` order, in which the candidate has results**. That line is printed whenever a note applies,
  with "newly failing none; newly passing none" when nothing changed. Its other task lines are unchanged.
  - Rationale: a server change belongs to the candidate, not to a task. Repeating it on every task line would add
    noise, and SC-23.5 accepts either form.
- Thinking and temperature are not compared. Replays have no previous run (unchanged). `summary.json` doesn't read the
  note.
- **Mixed candidates (OD-7, S-5, FR-23, SC-23.9).** A candidate whose roles are split, one role's provider `lmstudio`
  and the other's `openai` (read through `roles_of`), gets one sentence in its documents report section: "Wall time
  includes a model reload per case: LM Studio is emptied before each request to <openai url>." It is printed exactly
  once per such candidate.
  - Never for a candidate whose roles are all `lmstudio` or all `openai`, or that names one role only.
  - **Never in a replay's report:** the sentence is gated on `not stage_run(manifest)` (`evals/report.py:246-248`).
    A reasoning replay's entry carries the baseline's `roles.vision` (`lmstudio`) beside the replay candidate's
    reasoning role (P5 "Reasoning replay"), so without the gate an `openai` reasoning replay would read as split.
  - The task report never carries it. `summary.json` doesn't read it. No existing report has such a candidate, so
    today's `report.md` is byte-identical (CH-2).

## Error handling, idempotency and recovery
- **Before any write.** These are all refused before the guard or anything else: config errors (P5), `--formats`
  naming `spotting` or an unknown name, and the variant-name collision.
- **Guard and listing errors** are refused per role server before the run folder exists. C-REFUSE holds no `POST` on
  any server, because the guard and listing only `GET`.
- **An LM Studio server can't be emptied.** The case is `load_fail` with error ≤ 300 characters naming the LM Studio
  URL. The `openai` request is never sent. Later requests of the same case fail fast without contacting anything
  (sticky), and the next case starts a new scope.
- **The `openai` server stops.** The error category is `connection`, which maps to `model_connection` (today's code).
  **A 400/422 for `chat_template_kwargs`** maps to `http_4xx` → `model_http`. Nothing retries without the key: the
  structured-output retry in `request_completion` fires only when the body has `response_format`, and spotting and
  thinking requests to a reader without a schema have none. With a v7 schema request the retry would `unenforce_schema`
  but keep `chat_template_kwargs`, so it is still never dropped.
- **Interrupted runs** are not resumable (unchanged). An emptied LM Studio is reloaded by the next `lmstudio` request's
  `ensure_loaded` (SC-04-V4).
- **Concurrency.** The scopes are process-wide, like `reading_format`. The evals run cases one at a time, and the app
  never enters a scope.

## Privacy/security and migration impact
- Loopback only. Every new URL passes `endpoint_url` and the guard, and `install_network_guard` is unchanged.
- The emptying error names only the LM Studio and `openai` URLs. Server bodies are never quoted (`server_error`
  discards them already).
- Spotting replies are kept, captured, withdrawn and summarised exactly like `spans` replies. Parser messages are fixed
  texts.
- `summary.json` gains only the `spotting` label (the enum derives from `READING_FORMATS`). Thinking, provider,
  temperature, URLs and `reported` never reach it, and `check_summary` would refuse them (`allowed_keys()` is
  unchanged).
- No storage migration. `run.json` gains `roles`, `sampling` and, for `openai` roles, `identity.<role>.reported`. Old
  `run.json` files are read through `roles_of` (P8). The stage index gains an optional `sampling.thinking`.
- The app: no settings field, API or saved data changes. The hooks are inert outside an eval scope (FR-20, SC-21).

## Vertical slices
`PY` is `.venv/bin/python`. Slices run in order; each depends on the one before it. No slice's check runs the full suite.

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | CH-1 – CH-8 (the oracles for FR-01, FR-06, FR-07, FR-12, FR-18, FR-20, FR-23); fixtures FX-SYN, FX-SUB, FX-CFG-TODAY, FX-IMG, FX-MARK; doubles A, B, A2, A3, closed port, no native API; C-ORDER, fault knob | none. Precondition: `git diff --quiet 6605121 -- evals src tests` | `tests/eval_server_fixtures.py`: `servers()` starts the labelled doubles **before** any request; C-ORDER is a `recording_model()`-style wrapper over every server with one lock and counter; the fault knob (`unload_status`, `listing_status`, once/always) is a handler wrapper; `spotting_answer(pieces, layout="plain")` (P2 plain layout: `text` + eight `<|LOC_n|>`, pieces joined by `\n`); marker helpers. `tests/eval_model_servers_baseline.py`: run once at HEAD; writes CH-1 – CH-8 to `tests/eval_model_servers_data/ch/` with the contract's strip/mask rules (reusing `stage_replay_fixtures` `stripped`, `mask_report`); exits 1 and writes nothing when two captures differ. **CH-5's doubles A and B run on fixed loopback ports** (`CH5_PORTS` in `tests/eval_server_fixtures.py`, passed to `start_model_server(port=…)`), because `model_identity`'s fingerprint hashes `base_url` (`model_client.py:155`) and the port also reaches a reading's engine; this is the precedent of the dining-receipt baseline (`tests/model_server.py:44-46`). SL-04's `sc21_1`, `sc21_9` and `sc21_10` start A and B on the same ports and compare fingerprints exactly (review F-19). **CH-5 is the extended one (S-1):** besides the app read's bytes, files, dumps and settings responses, it records (a) for the fixed `VisionConfig` pointed at A (native API on) and at B (no native API), the C-ORDER `(method, path)` log of one `model_client.model_identity(config)` call and its returned `(fingerprint, metadata)` (`GET /v1/models` then `GET /api/v0/models/<id>` on each; `details` on A, none on B), and (b) the C-ORDER `(method, path)` log of every request the app's `transcribe_preview` photo read sends, its identity lookups included. `tests/test_eval_model_servers_ch.py`: the files exist (CH-5's identity logs for A and B and the photo-read log included), the premises hold at HEAD (both identity logs end in `GET /api/v0/models/<id>`; A's result has `details`, B's has none), and the fixtures' C-ORDER, knob and `spotting_answer` work. **No `evals/` or `src/` change.** STOP if the capture fails | `PY -I tests/eval_model_servers_baseline.py` (exit 0); `git diff --quiet 6605121 -- evals src`; `PY -m pytest tests/test_eval_model_servers_ch.py -q` |
| SL-02 | FR-13, FR-14 (parser half), FR-20 (parser edits G-12, GR-3); SC-14 (.1 – .12; .12 layouts and markers, U-1/U-3/S-4), SC-15.1 – .2, .4, .6 – .8 (frame built as P3, by hand), SC-13.4, SC-14.11 | SL-01 | `src/home_manager/documents/format_parsers.py` (P2: `SPOTTING_NO_LOCATION`, `spotting_pieces`, `_spotting_reply`, `READERS`/`FORMAT_PARSERS["spotting"]`, `positions(unit=…)`, the positions condition); `evals/stages/measures.py` (`reply_rows("spotting")`, `POSITIONED_FORMATS` at `:188`, `:211`, `:362`, `photo_page` kept spans-only, handwriting `unsupported`), needed by the fidelity tests that iterate `FORMAT_PARSERS`. Test data: `tests/eval_model_servers_data/spotting/*.txt` (every FX-SPOT reply, including `annotated` (PaddleX's annotated form), `markers` (plain layout with `<|LOC_BEGIN|>`…`<|LOC_END|>` around each token group, a `<|TEXT_START|>`/`<|TEXT_END|>` pair and an `<|IMAGE_END|>` around a text, a trailing `</s>`) and `begin-end`); `tests/reading_stages_fixtures.py` (`PIN_REPLIES` spotting main and rescue; `parser_pin_cases` passes the frame for `name in ("spans", "spotting")`); `tests/reading_stages_data/pins/spotting-parser/*` (new goldens); `tests/stage_replay_data/fidelity/spotting/{good*,planted*}.json`; `tests/test_shared_page.py` (`:584` and `:626-628` additive edits); `tests/test_spotting.py` (`sc14`, with `sc14_12`: `annotated` and `markers` each give `two-rows`' page (pieces, boxes, lines, rows) and no piece text holds `<|`, `|>` or `</s>`; `two-rows` with no separator gives the same page; `begin-end` raises the SC-13.2 location-token `FormatError`; `sc15_parser`) | `PY -m pytest tests/test_spotting.py -q -k "sc14 or sc15_parser"`; regression `PY -m pytest tests/test_shared_page.py tests/test_reading_stages_shadow.py tests/test_stage_replay_measures.py tests/test_reading_stages_unchanged.py tests/test_eval_model_servers_ch.py -q` |
| SL-03 | FR-12, FR-10 (`--formats` refusal and list), FR-20 (reader edits G-12); SC-12 (.2 asserts the exact U-2 table, all six inputs, sizes read from the sent PNG's header, every area ≤ 1,605,632; S-2), SC-13.1 – .3, .5 – .9, SC-09, SC-21.5, .7 | SL-02 | `src/home_manager/models/vision.py` (P1: `READING_FORMATS["spotting"]`, `spotting_size`, `spotting_sent_size`, `spotting_png`, `_transcribe_spotting`, `FORMAT_READERS`); `evals/run.py` (`VARIANT_FORMATS`; `check_formats` on it with the spotting message; `--formats` help); `evals/tasks/runner.py` (`--formats` help); `evals/graders.py` (`failure_kind` → `parse_fail`); `tests/test_reading_formats.py` (`:91`, `:142-143` additive edits); `tests/test_spotting.py` (`sc12` with the table written out as literals from the contract, never computed by `spotting_size`; `sc13`); `tests/test_eval_model_servers_config.py` (`sc09`) | `PY -m pytest tests/test_spotting.py -q -k "sc12 or sc13"`; `PY -m pytest tests/test_eval_model_servers_config.py -q -k sc09`; regression `PY -m pytest tests/test_reading_formats.py tests/test_reading_stages_unchanged.py tests/test_eval_model_servers_ch.py -q`; regression `PY -m pytest tests/test_evals.py tests/test_eval_tasks.py -q -k formats` |
| SL-04 | FR-20 (hooks inert, the S-1 identity skip, the S-3 process-wide scope), FR-07 (transport half), FR-04/FR-05 (residency half); SC-21.1 – .4, .6, .9, .10, SC-06.1 at the unit level, SC-05-V1/V2 at the unit level | SL-03 | `src/home_manager/models/model_client.py` (P4 `eval_requests`, `apply_sampling`, `_record_attempt`, `model_identity` skip); `src/home_manager/models/residency.py` (P4 `empty_before`, `Emptying`, the `ensure_loaded` preamble); `tests/test_eval_model_servers_app.py` (SC-21: app bytes vs CH-5; .2 two scopes from two threads take turns, each sees its own values, defaults back after both, and the app read after them and from a scope-free thread equals CH-5's bytes and request log; settings routes 422 with CH-5's shape; residency JIT unchanged; constants vs CH-6; `sc21_9`: outside a scope, and after a scope naming B `openai` exits, `model_identity` on A and on B gives CH-5's identity logs and results, and the app read's log equals CH-5's; `sc21_10`: inside a scope naming B `openai` and A LM Studio, B gets only `GET /v1/models` and CH-5's B result, A still gets `GET /api/v0/models/<id>` and CH-5's A result, and the same from a worker thread started inside the scope) and unit tests of both hooks (body bytes with and without the key; `params` key sets vs CH-8; emptying order, failure texts ≤ 300, sticky failure, no `_unsupported` writes, embedding kept, no request to the `openai` netloc) | `PY -m pytest tests/test_eval_model_servers_app.py -q`; regression `PY -m pytest tests/test_residency.py tests/test_reading_stages_unchanged.py tests/test_reading_formats.py tests/test_eval_model_servers_ch.py -q` |
| SL-05 | FR-01, FR-07/FR-08/FR-09 (config), FR-10 (`--compare-schema`, `--known-good`), FR-18; SC-01.1, .5, SC-02, SC-10, SC-19 (+ SC-24.8 dry-run lines) | SL-04 | `evals/run.py` (`load_config` keys and refusals; `format_variants`; `schema_variants` skip; known-good drops the own format; dry-run lines P5); `evals/servers.py` (new: `role_server`, `lmstudio_servers`, `openai_servers`, dry-run line builders); `evals/tasks/runner.py` (dry-run lines, decisions counted only when called); `tests/test_eval_model_servers_config.py` (`sc01_config`, `sc02`, `sc10`, `sc19`, `sc24_dry`) | `PY -m pytest tests/test_eval_model_servers_config.py -q`; regression `PY -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_eval_model_servers_ch.py -q` |
| SL-06 | FR-02, FR-03, FR-06, FR-09 (run half) in the documents suite; SC-01.2 – .4 (documents half), SC-03 (documents), SC-04.1, .2, .5 (the `run.json` identity fields only; its no-`/api/v0`-on-B clause needs the case scope and is checked in SL-07), .7, .9, SC-24.5, .6 | SL-05 | `evals/servers.py` (`check_servers`, `identity`, `roles` entry); `evals/run.py` (guard per role server, `pipeline` and `load_models` per role URL, `run.json` `roles`/`sampling`/identity); `evals/stages/capture.py` (nothing beyond identity passing; verified by test); `tests/test_eval_model_servers_run.py` (`sc01_documents`, `sc03_documents`, `sc04_routing`, `sc24_guard`) | `PY -m pytest tests/test_eval_model_servers_run.py -q -k "sc01_documents or sc03_documents or sc04_routing or sc24_guard"`; regression `PY -m pytest tests/test_evals.py tests/test_stage_replay_capture.py tests/test_eval_model_servers_ch.py -q` |
| SL-07 | FR-04, FR-05, FR-07, FR-08 in the documents suite (+ stage index); SC-04.3, .4 (C-B-ONLY(B) over the whole run, the run's identity step and the pipelines' `resolve_identity` → `model_identity` lookups included), .5 in full (no `GET /api/v0/…` on B at any point; A still gets `GET /api/v0/models/<reasoner>`), .6, SC-04-V2 – V7, SC-05 (+V1 – V3, V5 – V7), SC-06 (documents half), SC-07.1 – .4, .6, SC-24.1 – .4 | SL-06 | `evals/servers.py` (`case_scope`, `pick_thinking`); `evals/run.py` (`run_case` scope and `load_fail` override; `candidate_sampling` temperature; `candidate_sampling_of` thinking); `evals/stages/index.py` (`Sampling.thinking` with its omit-when-None serializer); `tests/test_eval_model_servers_run.py` (`sc04_order` (.3), `sc04_b_only` (.4, .5's run-wide clause), `sc21_2_case_scope` (SC-21.2 repeated with two real `case_scope`s from two threads: they take turns and restore the defaults; review F-20), `sc04_v`, `sc05_documents`, `sc06_documents`, `sc07`, `sc24_empty`) | `PY -m pytest tests/test_eval_model_servers_run.py -q -k "sc04_order or sc04_b_only or sc21_2_case_scope or sc04_v or sc05_documents or sc06_documents or sc07 or sc24_empty"`; regression `PY -m pytest tests/test_evals.py tests/test_stage_replay_capture.py tests/test_residency.py -q` |
| SL-08 | FR-02 – FR-08 in the task suite, FR-19 (reasoning replay); SC-01.2 – .4 (task half), SC-03.4, .6, SC-04-V1 (the task run of `transcription,receipt_layout,describe`: .2 – .5 with C-B-ONLY(B), no `/api/v0` to B from the run or the pipelines while A still gets its own, per-role identity in `run.json`), SC-04.8 (judge on A, never B, run-wide temperature; in SC-04-V1's run) and SC-07.5 (judge temperature, task run of `transcription,describe`), both in the task suite (S-6) and with `describe` (1 case, S-7, settled), so `judge_run` has a rubric to judge. `describe` is scripted with a valid reply on A so its line is `ok`, and the judge with a valid score. Each test first asserts at least one chat with `model = synthetic-judge` on A and the expected `judge/synthetic-judge.jsonl` lines (SC-04.8: one; SC-07.5: one per candidate), then where the judge chats went and their temperature (review F-18). In `sc04_tasks`, `describe`'s chats count as reasoning attempts for .2 and the judge's chats are excluded, SC-05-V4, V8, SC-06 (task half), SC-20 (+V1, V2), SC-24.7 | SL-07 | `evals/tasks/runner.py` (guard per role server and called decision URL; `task_config` per role; `run_one` scope and `load_fail`; `run.json` roles, sampling, identity); `evals/replay.py` (guard per role; identity; per-candidate sampling for requests and `sampled`; the replay entry's `roles`/`sampling`/role keys from the replay candidate (P5 "Reasoning replay"); role keys passed to `run_case`; `load_fail` lines); `tests/test_eval_model_servers_run.py` (`sc01_tasks`, `sc03_tasks`, `sc04_tasks`, `sc04_judge_tasks`, `sc07_judge_tasks`, `sc05_tasks`, `sc05_replay`, `sc06_tasks`, `sc20`, `sc24_decision`) | `PY -m pytest tests/test_eval_model_servers_run.py -q -k "tasks or replay or sc20 or sc24_decision"`; regression `PY -m pytest tests/test_eval_tasks.py tests/test_stage_replay_replay.py -q` |
| SL-09 | FR-14 (frame), FR-15, FR-16, FR-17, FR-09 (task run with own spotting); SC-15.3, .5 (capture frame), SC-16 (+V1), SC-17, SC-18, SC-08.1 – .3 | SL-08 | `evals/stages/capture.py` (`POSITIONED_FORMATS`, the P3 frame and `preprocessing`, `Unit.transform`); `evals/stages/recompute.py` (P3 frame from the index; `step_shared_page`); `evals/layout_grading.py` (format tuples, `HANDWRITING_FORMATS`); `evals/tasks/receipt_layout.py` (box mapping for spotting, handwriting cell); `evals/tasks/transcription.py:88`; `tests/test_spotting_stages.py` (`sc15_capture`, `sc16`, `sc17`, `sc18`); `tests/test_eval_model_servers_run.py` (`sc08_run`) | `PY -m pytest tests/test_spotting_stages.py -q`; `PY -m pytest tests/test_eval_model_servers_run.py -q -k sc08_run`; regression `PY -m pytest tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_measures.py tests/test_receipt_layout_task.py -q` |
| SL-10 | FR-11, FR-23 (with the S-5 mixed-candidate sentence), FR-08 (`report.md` temperature); SC-11, SC-23 (.1 – .9), SC-25, SC-08.4 – .5, SC-07.4 (report half) | SL-09 | `evals/report.py` (`format_ranked`, `decision_rows`, `format_run`, the "Compared, not ranked" line, `roles_of`, the note on "Compared with", the temperature line, the mixed-candidate sentence gated on split roles and `not stage_run(manifest)` (P8)); `evals/tasks/report.py` (the same rules; P8 one-line note); `tests/test_eval_model_servers_report.py` (`sc11`, `sc23`, and `sc23_9`: a documents run of FX-CFG-MIX on FX-SUB has the sentence exactly once, in `M`'s section, naming B's URL, none in `L`'s; an all-`lmstudio` and an all-`openai` candidate get none; a reasoning replay (SC-20) whose reasoning role is `openai` has none; `summary.json` byte-identical with and without the sentence; today's config gives CH-2's `report.md`); `tests/test_eval_model_servers_run.py` (`sc25`, `sc08_report`, `sc07_report`) | `PY -m pytest tests/test_eval_model_servers_report.py -q`; `PY -m pytest tests/test_eval_model_servers_run.py -q -k "sc25 or sc08_report or sc07_report"`; regression `PY -m pytest tests/test_evals.py tests/test_eval_tasks.py tests/test_eval_model_servers_ch.py -q` |
| SL-11 | FR-21, FR-22; SC-22 | SL-10 | `docs/evals.md`: a new "Model servers" section under "Architecture" with every FR-21 item, the R-2, R-5 and OD-7 notes, the `llama-server` command (`--model`, `--mmproj`, `--alias`, `--ctx-size 16384`, `--host 127.0.0.1 --port <port>`, `--special` (U-3: a stock server emits the `<|LOC_n|>` tokens as empty text), the `mmproj` `clip.vision.image_max_pixels` step from the published 1,003,520 to 1,605,632 (U-3)), the U-1 reply layout the parser reads (both forms), the OD-7 timing note saying a mixed candidate's documents report says so (FR-23), an example `[[candidate]]` and "The order to run it"; the `spotting` row in "Reading formats"; the three "LM Studio only" sentences reworded. `evals/models.toml`: the new keys, commented out. `docs/open-work.md`: item 3 replaced by what is left (TeleOCR; corpus numbers; app support stays in its own item). Code comments cite `docs/evals.md "Model servers"`. `tests/test_eval_model_servers_docs.py` (`sc22`: items present, citation scan, synthetic dry runs of the doc's commands on fakes) | `PY -m pytest tests/test_eval_model_servers_docs.py -q`; regression `PY -m pytest tests/test_evals.py -q -k example_config`; `grep -rhoE 'docs/[a-z-]+\.md "[^"]+"' evals src \| sort -u` — each heading exists |

## Final verification
Run once, after SL-11:
1. `.venv/bin/python -m pytest tests/test_eval_model_servers_*.py tests/test_spotting*.py tests/test_evals.py tests/test_eval_tasks.py tests/test_residency.py tests/test_reading_formats.py tests/test_reading_stages_unchanged.py tests/test_shared_page.py tests/test_stage_replay_*.py -q`
   (the contract's command).
2. `.venv/bin/python -m pytest -q`, the full suite (SC-21.8).
3. `git diff --stat 6605121 -- src/home_manager` lists only `models/vision.py`, `documents/format_parsers.py`,
   `models/model_client.py` and `models/residency.py`. `git diff 6605121 -- tests/test_reading_stages_unchanged.py
   tests/reading_stages_baseline.py tests/test_evals.py tests/test_eval_tasks.py` is empty, and the modified existing
   test files are only those SC-21.8 names (checked by `tests/test_eval_model_servers_app.py::test_sc21_8_test_diff`,
   which compares `git diff --name-status 6605121 -- tests` with the allowlist).
4. `git status --porcelain` shows no untracked file outside `tests/`, `specs/`, `plans/`, `docs/`, `evals/` and
   `approvals/`.

## Requirements & scenarios coverage matrix
| Req | Scenarios / checkpoints | Slice |
|---|---|---|
| FR-01 | SC-01.1, SC-02.1/.2/.6/.8, SC-24.5, CH-1 | SL-05, SL-06 |
| FR-02 | SC-03, SC-20-V2, SC-24.3/.4/.6 | SL-06, SL-08 |
| FR-03 | SC-04.2, SC-04.8 (task suite, S-6; with `describe`, S-7), SC-04-V1 | SL-06, SL-07, SL-08 |
| FR-04 | SC-04.3/.4/.5 (no `/api/v0` to B), SC-04-V1 – V4, SC-20.1, SC-21.10, SC-24.1/.2/.7 | SL-04, SL-07, SL-08 |
| FR-05 | SC-05 (+V1 – V8), SC-20-V1, SC-24.3/.4 | SL-04, SL-07, SL-08 |
| FR-06 | SC-01.2, SC-04.5 (identity fields SL-06, run-wide clause SL-07)/.6/.9, SC-06.6, SC-07.2, SC-20.3 | SL-06, SL-07, SL-08 |
| FR-07 | SC-02.3, SC-06, SC-04-V6, SC-20.2, SC-01.3, CH-8 | SL-04, SL-05, SL-07, SL-08 |
| FR-08 | SC-02.4, SC-07 (.5 in the task suite, S-6; with `describe`, S-7), SC-19.1/.2, SC-20.2, SC-01.3 | SL-05, SL-07, SL-08, SL-10 |
| FR-09 | SC-02.5/.7, SC-04.5, SC-08.1 – .3, SC-25.1 – .3 | SL-05, SL-06, SL-09, SL-10 |
| FR-10 | SC-09, SC-10 | SL-03, SL-05 |
| FR-11 | SC-08.4/.5, SC-11, SC-25 | SL-10 |
| FR-12 | SC-12 (.2 the exact U-2 table, S-2), SC-13 (.2 also by `begin-end`, SC-14.12; .1, .6, .8 amended by E1: an empty stream is the app's empty-completion failure, two chats, `truncated`), CH-7 | SL-02, SL-03 |
| FR-13 | SC-14 (.12 layouts and control markers, U-1/U-3/S-4) | SL-02 |
| FR-14 | SC-15 | SL-02, SL-09 |
| FR-15 | SC-16 | SL-09 |
| FR-16 | SC-17 | SL-09 |
| FR-17 | SC-18 | SL-09 |
| FR-18 | SC-19, SC-01.5, SC-07.4, SC-24.8, CH-3 | SL-05 |
| FR-19 | SC-20, SC-05-V8 | SL-08 |
| FR-20 | SC-21 (.2 process-wide scope S-3; .9, .10 identity S-1), SC-04.4/.5, SC-01.4, SC-09.4, SC-14.11, CH-4 – CH-6 (CH-5 with the identity and photo-read request logs) | SL-01 – SL-04, SL-07, final verification |
| FR-21 | SC-22.1 – .5, .7 (with the U-1/U-3 server setup: `--special`, the `mmproj` pixel limit, the reply layout) | SL-11 |
| FR-22 | SC-22.6 | SL-11 |
| FR-23 | SC-23 (.9 mixed-candidate sentence, S-5) | SL-10 |
| U-1 – U-4 | P1 – P5; fixtures in SL-01/SL-02 (FX-SPOT `annotated`, `markers`, `begin-end`); recorded in FR-12, FR-13, FR-21 | SL-01 – SL-03, SL-11 |

Every SC-01 – SC-25 appears in the slice table, and every CH is in SL-01.

## Test environments, data, stubs for nondeterministic components, final-state oracle
- Synthetic only: `evals.synthetic.create(tmp_path/...)`, the built-in task cases, the receipts from
  `evals/receipt_layouts.py`, FX-IMG drawn with Pillow in `tmp_path`, and the app's synthetic test library in
  `tmp_path`. No test reads an environment path. The autouse loopback-only socket fixture stays on.
- Model servers are `tests/model_server.py` doubles only (unchanged), wrapped by `tests/eval_server_fixtures.py` for
  C-ORDER, raw bytes and faults. Every server is started before the first request (starting one clears
  `residency._unsupported`). Spotting replies come from `spotting_answer` and the FX-SPOT files, and FX-RL replies are
  built from drawn boxes as `round(px·1000/side)`.
- The final-state oracles are those the contract names:
  - C-TREE hashes for "nothing written";
  - C-ORDER-EMPTY replayed from the request log, independently of the code under test;
  - CH files for "as today";
  - `stages.json`, `run.json` and `results.jsonl` read back from disk;
  - the U-2 table for sizes, decoded from the request's PNG header.
- Unit (pure) tests: SC-14, SC-15 parser half, SC-17, SC-11 and the `load_config` refusals. Integration with fake
  servers: SC-03 – SC-08, SC-12, SC-13, SC-16, SC-19 – SC-25. App: SC-21. Docs: SC-22.
- Fingerprints, run ids and timestamps are checked by shape and by equality across two reads of the same fake listing
  only.

## Points where the approved spec needs changing
S-1 – S-7 are settled. The plan's S-1 – S-6 were accepted by the human and applied by the spec writer (round 3 of the contract;
spec bundle `7b7e316f…`); S-7 was applied in round 4 (spec bundle `9c94e7b5…`). For the record, what each became:
- **S-1, settled.** FR-20 lets `model_identity` skip `/api/v0/models/<id>` for a server the active eval scope names as
  `openai`, for any caller, only inside a scope; FR-04 names the pipelines' identity lookups. Tests: SC-04.4, .5,
  SC-04-V1, SC-21.9, .10, against CH-5's identity capture. The plan's route (P4) is the approved one.
- **S-2, settled.** SC-12.2 asserts the exact U-2 table (SL-03).
- **S-3, settled.** FR-20 and SC-21.2 state the process-wide scope: scopes in two threads take turns; an app read
  during another thread's active scope is out of scope (P4, SL-04).
- **S-4, settled.** FR-12, FR-13 and FR-21 record U-1 and U-3: both layouts, dropping non-LOC markers and a trailing
  `</s>` (P2); SC-14.12 with FX-SPOT `annotated`, `markers`, `begin-end` (SL-02).
- **S-5, settled.** FR-23 carries the reload sentence in a documents `report.md`, for split candidates only and never
  in a replay; SC-23.9 (P8, SL-10).
- **S-6, settled.** SC-04.8 and SC-07.5 run in the task suite (SL-08).

- **S-7, settled (review F-18).** Both judged task runs chose only tasks without a rubric (SC-04-V1:
  `transcription,receipt_layout`; SC-07.5: `transcription`); neither task defines `RUBRIC`
  (`evals/tasks/transcription.py:19`, `evals/tasks/receipt_layout.py:22`), and `judge_run` raises "This run has no task
  with a rubric to judge." (`evals/judge.py:103-105`) when `run_tasks` calls it after the cases
  (`evals/tasks/runner.py:191-193`). Contract round 4 adds `describe` (1 case) to both runs, as
  `tests/test_eval_tasks.py:477-488` judges `payees,describe`. `describe` is a reasoning task (`evals/tasks/describe.py:14`)
  and `M`, `P0` and `L` all have their reasoning model on A, so it adds only reasoning chats on A; SC-04-V1's .2 counts
  them as reasoning attempts and excludes the judge's chats. Each checkpoint first asserts at least one chat with
  `model = synthetic-judge` on A and a `judge/synthetic-judge.jsonl` line per `ok` `describe` line (`judge.py:110`), so a
  test that only caught the error fails. SL-08 tests it.

## Risks, unresolved decisions, alternatives
- **R-A Upstream reply layout.** The 1.8 model's actual layout (annotated or plain) through `llama-server --special` is
  unverified on a live model. The parser accepts both. A wrong guess shows up as unusable boxes or `parse_fail` in the
  developer's step-1 run, never silently.
- **R-B Pillow resampling** differs slightly from PaddleX's (cv2 or PIL in the processor). Only sizes are asserted, and
  the pixels don't affect any test.
- **R-C The thinking hook is chosen by config class** (`VisionConfig` → vision; `ReasoningConfig`/`ReviewerConfig` →
  reasoning). If the app ever sent a vision-role request with another class, the key would be missing. SC-06.1 – .4
  check every recorded attempt of both roles, so that would show.
- **R-D The own-`v7-lines` name edge** in `--formats` runs (P7). Accepted; documented in `docs/evals.md`.
- **R-E Process-wide scopes** follow the `reading_format` precedent, as FR-20 now states (S-3).
- **Alternative rejected:** emptying LM Studio once per case in the runner, instead of before every `openai` request.
  It would leave a reasoning reload between a case's two vision pages unhandled, and FR-04 says "before every model
  request".
- **Alternative rejected:** a `[candidate.sampling]` table (OD-5 decided `temperature` only).
- **Alternative rejected (S-1):** an eval-only wrapper on `http.client.HTTPConnection.request`, installed with
  `install_network_guard`, refusing an `/api/v0` path to a registered `openai` port. It would patch the standard library
  and act only with `network_guard=True`; FR-20 as amended approves the `model_identity` skip instead (P4).
- **New dependencies:** none (Pillow is already a runtime dependency).
