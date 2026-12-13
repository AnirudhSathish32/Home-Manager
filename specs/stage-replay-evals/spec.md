# Stage replay evals: capture every reading stage, replay one stage on saved inputs, and report per stage
Feature: stage-replay-evals

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: nothing approved. This is feature 2 of the four decided in `specs/reading-stages/interview.md` (D13), and it
builds on the approved and built `specs/reading-stages`. It changes the eval suite only (`evals/`, its tests and
`docs/evals.md`); the app's behaviour, saved data and API do not change. Source requirements: `docs/open-work.md`
"Models and evals", item 2 "`stage-replay-evals`" (working-tree version).

## Decisions already made (not to be re-asked)
From `specs/reading-stages/interview.md` (numbers are the interview's):
- **D8 Capture and replay location.** Synthetic runs always capture. Donated-corpus runs capture only with an explicit
  flag, into `results/<run_id>/stages/` inside the corpus. A donor's withdrawal deletes their captured outputs from every
  run. Replay reads only from a run folder, never from the app's library.
- **D9 Goals.** (1) Compare vision and reasoning models, each at its own stage. (2) Inform improving each stage
  iteratively. (3) Run on the user's own receipts donated through the Donate tab.
- **D10 Reports.** Vision candidates scored at the reading/shared-page boundary; reasoning candidates replayed on the same
  saved handoff. One-stage A/B with paired per-case changes against a baseline, with denominators. A synthetic per-stage
  scorecard against known truth, plus known-good-input runs. A private where-to-look list in `report.md`: plausible
  stages with evidence, never "this stage caused it". On the corpus, paired counts in `summary.json`, within its
  allowlist and small-cell suppression.
- **D11 Corpus selection.** Nothing new: today's Donate bundle → `evals/intake.py` (second check, dev/test split) →
  `evals/run.py --case`.
- **D1/D6 Shadow only.** Engine amounts on photos are measured, never recorded; going live is a later decision from
  this feature's numbers.
- **Out of this feature (D12/D13):** servers other than LM Studio, per-candidate URL/provider/sampling/reading format,
  thinking off, and the `spotting` format are feature 3 (`eval-model-servers`). Raw replies in donations are feature 4.


Decided in the spec review (2026-12-06; not to be re-asked):
- **OD-1 → FR-04.** A corpus is synthetic only by the marker in `corpus.json` that `python -m evals.synthetic` writes;
  intake refuses bundles into it and refuses donor id `synthetic`; `evals.synthetic` never adds the marker to an
  existing corpus (G-1).
- **OD-2 → FR-21.** A code-stage A/B compares the baseline's captured artifacts with the current checkout's code; each
  side's stage versions are recorded; there is no registry of alternative parsers or engines.
- **OD-3 → FR-30.** A vision-only capture option stops after the handoff.
- **OD-4 → FR-15.** Truth files for the existing 68 cases only; `receipt_layout` stays in the task suite.
- **OD-5 → FR-05.** An artifact over 16 MiB is `missing`/`too_large`; raw replies follow the app's 1 MiB limit.
- **R1 – R5 accepted** → FR-31 – FR-35 and SC-23 – SC-27.
- **Gaps G-1 – G-18** from the round-1 test contract are settled under "Gap resolutions" at the end of this spec.

Decided after code review round 1 (2026-12-13, E3; not to be re-asked):
- **FR-25 complementary suppression.** A group of the new summary counts with any suppressed cell is suppressed whole;
  the pre-existing summary groups keep today's per-cell rule, and what that leaves derivable (their own cells, new cells
  from the old exact counts beside them, differencing across runs) is listed in `docs/open-work.md`.
- **FR-09 second exception.** A `reasoning` replay copies the case's original read-only into a temporary
  workspace outside the corpus (as built per plan P9.4); a gone original is `missing: original_absent`.

## Goal / users / scope / non-goals
**Goal.** When an eval score changes, say which stage of the reading chain plausibly changed it, and let the developer
change one stage and measure only that change, on the same saved inputs, without calling the earlier models again.

**User.** The developer, in their own terminal. A coding agent may run and inspect everything on synthetic data only.

**Scope.**
- Capture of every stage's output per case and repeat in the documents suite (`python -m evals.run`).
- Replay of one stage (format parser, PDF extraction, converter/shared page, engines, handoff, reasoning) from a saved run.
- Per-boundary measures, a synthetic per-stage scorecard with known truth and known-good inputs, one-stage A/B reports,
  the shadow engine on `spans` photo pages, a where-to-look list, and new `summary.json` counts.
- Text PDFs and images both.
- Withdrawal and privacy rules for every new artifact.

**Non-goals.**
- No change to the app (`src/home_manager`) behaviour, saved data, API or UI. Small, behaviour-neutral hooks the eval needs
  (for example, exposing the request messages a reasoning attempt sent to an eval-only recorder) are allowed only if the
  reading-stages byte-identity baselines (`tests/test_reading_stages_unchanged.py`) still pass.
- No new corpus selection, intake change or donation change (D11, feature 4).
- No other model servers, no `spotting`, no per-candidate sampling or format (feature 3).
- No replay of the image reader itself: a vision model's reading can only come from a new capture run (it is a model
  call). Vision candidates are compared by capturing each on the same cases.
- No ranking or winner from stage reports; the existing decision rule (`evals/decision.py`) is unchanged.
- Task suite (`python -m evals.tasks`) unchanged, including `receipt_layout` and `transcription`, except where it reuses
  shared graders.

## Existing behavior (verified paths, assumptions, unknowns)
Verified:
- `evals/run.py` `pipeline`: each case runs capture → reading → extraction in a throwaway library through `Manager`;
  `run_case` wraps it in `model_client.recording`, which records each attempt's output text, finish reason, status and
  params, but **not the request messages** (`src/home_manager/models/model_client.py` `_record_attempt`, lines 220–232).
  So the exact handoff sent to reasoning is not captured today.
- `--keep-outputs` writes `outputs.jsonl` (every model answer as text, private). `--formats` runs each candidate once per
  reading format as `<name>@<format>`; `--compare-schema` adds `@no-schema` variants. Results go to
  `<corpus>/results/<run_id>/` (`run.json`, `results.jsonl`, `report.md`, `summary.json`).
- The no-model readers already run on the saved reading inside `pipeline`: `table_readers`, `pay_readers`,
  `bill_readers`, `receipt_table_readers`, `investment_table_readers`, `receipt_readers` (`evals/run.py`).
- `evals/report.py`: `summary.json` built from an allowlist (`allowed_keys`, `check_summary`), `MIN_CELL = 3`,
  `regression_diff` against the previous run, `rebuild(corpus, folder)`.
- `evals/intake.py` `withdraw`: deletes the donor's case folders and their lines in each run's `results.jsonl` and
  `outputs.jsonl`, rebuilds reports, then records the donor as withdrawn. It does not know any `stages/` folder.
- `evals/synthetic.py`: 68 cases, donor and bundle `"synthetic"`, all admitted to the test split; each document's printed
  `lines` are known to the generator but not written to the case folder. Case ids and answers are pinned by hash tests
  (`tests/test_evals.py` lines ~523–560).
- Built by `reading-stages` (`docs/documents.md` "Reading documents"): `documents/shared_page.py` (`SharedPage`,
  `SHARED_PAGE_VERSION` 1), `documents/page_converters.py` (`pdf-converter-1`, `saved-image-converter-1`,
  `ConversionError`), `documents/format_parsers.py` (`parse_reply`, `FORMAT_PARSERS`: `v7-lines-parser-1`,
  `spans-parser-1`, `v6-text-parser-1`, `layout-text-parser-1`), `documents/layout_context.py` (`HANDOFF_VERSION =
  "handoff-1"`, `project_page`, `evidence_lines`, `context_tables`), `documents/shadow_engine.py` `shadow_engine_rows`
  (eval-only), and `documents/reading_stages.py` (raw replies `raw-reply-page-N[-region-M]-main|rescue.txt` and
  `stage-record.json` in each reading's run folder; readers `record(store, run_id)`, `raw_replies(store, run_id)`).
- `evals/layout_grading.py` `grade_reading` (rows whole/split/merged/missing, money on its row, indent, cells, boxes) and
  `evals/tasks/transcription.py` grade readings; `evals/graders.py` grades records and the table readers.
- `evals/guard.py`: loopback LM Studio only, never the relay; `install_network_guard` blocks non-loopback connections.
- `evals/corpus.py` `Corpus.create` (lines 98–103) keeps an existing `corpus.json` as it is.
- `evals/intake.py` `withdraw` (lines 127–147) derives the donor's case ids from their case folders and deletes the donor
  folder **first**; `tuned` (line 122) sets `used_for_tuning` **and** moves the case to `dev`. `evals/run.py` (line 672)
  refuses only cases with `split == "test"` and `used_for_tuning`.
- `evals/report.py` `previous_run` (line 221) skips runs whose `finished_at` is null; `LABEL` (line 50) and `PATHLIKE`
  decide what counts as a plain label in `summary.json` (`check_summary`, `safe_label`).
- Regions: `documents/receipt_worker.py` (lines 70–77) splits an image into regions with `documents/regions.py`, from
  pixels, with no model; `tests/test_reading_stages.py` `test_sc07_v2_…` drives a two-region image with stub replies.

Assumptions:
- A capture run's throwaway library holds the reading's run folder (raw replies, stage record) until the case ends, so
  the eval can copy them before the library is deleted. (The plan verifies how.)
- Extraction can be driven from a saved reading in a throwaway library without a vision call (the app extracts from a
  saved reading today). How the eval seeds that library is a plan decision.

Unknowns (the plan resolves, not the spec):
- Whether the reasoning request body can be captured without any app change, or needs a behaviour-neutral hook.
- The exact file names inside a case/repeat folder and the `stages.json` schema (the spec fixes what they hold).

## Terms
- **Stage**, in chain order: `reader` (image reader or PDF extraction), `parser` (format parser or PDF converter),
  `shared_page`, `engine` (table engines; on a `spans` photo page, the shadow engine), `handoff`, `reasoning`, `final`.
- **Artifact:** one stage's saved output for one candidate variant, case, repeat and page (or region).
- **Candidate variant:** one entry of a run's candidate list as `evals.run` names it: `<name>`, `<name>@<format>`
  (`--formats`) or `<name>@no-schema` (`--compare-schema`).
- **Marked synthetic corpus:** a corpus whose `corpus.json` carries the synthetic marker (FR-04). Every other corpus is
  **unmarked** and treated as donated, whatever its donors are called.
- **Capture run:** an `evals.run` run that saves artifacts. **Replay run:** a run that recomputes one stage (and the code
  stages after it) from a capture run's artifacts.
- **Code stage:** parser, shared page, engine, handoff (and PDF extraction, which calls no model). **Model stage:** image
  reader, reasoning.
- **Baseline:** the capture (or replay) run a replay run is compared with; its id is the replay's `replay_of`.
- **Original capture:** the capture run at the end of a `replay_of` chain.
- **Not applicable:** a replay stage that does not exist for a page (parser replay of a text-PDF page, `pdf` replay of
  a photo page). Counted apart from `missing` and `incompatible`.

## Functional requirements
| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | A capture run saves, per candidate variant, case, repeat and page (region where the reading has regions), each stage's artifact under `<run folder>/stages/<variant>/<case_id>/<run_index>/`, where `<variant>` is the candidate variant's full name (`<name>`, `<name>@<format>`, `<name>@no-schema`) made path-safe by a fixed, reversible encoding the plan names, and `stages.json` records the unencoded name. The artifacts: the raw reader reply (photo pages) or PDF extraction output (text pages), the parsed output, the shared page, the engine rows (or `not_run` with its reason), the handoff (`handoff-1` projection: lines and table cells) and its size in characters (and tokens when the server reports them), every reasoning attempt's exact HTTP request body as sent and its reply text, and the final output (normalized record(s), review status and review reasons). | On the synthetic corpus with a stub model, each variant/case/repeat folder holds one artifact per stage; two variants never share a folder; the handoff artifact equals `evidence_lines`/`context_tables` of the saved reading; each stored reasoning request body equals, byte for byte, the body the stub server received for that attempt. |
| FR-02 | Each variant/case/repeat folder has a stage index (`stages.json`) naming every stage's version (reader prompt version, parser/converter version, `SHARED_PAGE_VERSION`, engine identity, `HANDOFF_VERSION`, `EXTRACTION_VERSION`), status (`ran`, `not_run` with reason, `missing` with reason), the candidate variant name, the vision and reasoning model identity (as `run.json` records it), sampling, preprocessing (rotation, scaling, image size sent), the coordinate transform from the reader's frame to the shared page, and the case's split and `used_for_tuning` at capture time. It holds no document text. | Schema-validated index for every captured case; a test seeds private text into every artifact and finds none of it in `stages.json`. |
| FR-03 | Capture policy. A run on a marked synthetic corpus always captures. A run on an unmarked corpus captures only with `--capture-stages`; without it no `stages/` folder and no new content-bearing file is written, and `results.jsonl`, `report.md`, `summary.json` and terminal output are as today. | Unmarked corpus run without the flag: folder listing and stripped contents equal today's; with the flag: `stages/` exists. Synthetic run without the flag: `stages/` exists. |
| FR-04 | A corpus is synthetic only when its `corpus.json` carries the synthetic marker, written only by `python -m evals.synthetic` when it creates a new corpus. `evals.synthetic` refuses a root that already holds a `corpus.json` without the marker (it never adds the marker to an existing corpus) and writes nothing there. Intake refuses to add a bundle to a marked corpus, and refuses donor id `synthetic` (from `--donor` or the bundle). | Intake into a synthetic corpus fails with a clear error and writes nothing; donor id `synthetic` is refused; `evals.synthetic` on an existing unmarked corpus fails and leaves it byte-identical; a corpus whose cases merely have donor `synthetic` but no marker does not capture without the flag. |
| FR-05 | An artifact that cannot be captured is recorded `missing` with a reason in `stages.json`: `write_failed` (write error, or its resolved path would leave the run folder, FR-36), `too_large` (one artifact over 16 MiB; a raw reply over the app's `RAW_REPLY_LIMIT`, 1 MiB), `not_produced` (the stage did not run because an earlier one failed). No partial artifact file is left. If `stages.json` itself cannot be written, the variant/case/repeat folder is removed, and the run's report and summary count that case as `missing: index_write_failed` for every stage; replay treats a case with no `stages.json` the same way. The case's grades and status are unchanged by any capture failure. | Simulated write failure: the case result line equals the same case without capture; `stages.json` says `missing` with the reason. 16 MiB exactly is saved, one byte more is `too_large`; 1 MiB raw reply saved, one byte more `too_large`. Index write failure: no folder for that case, counted `index_write_failed`, grades unchanged. |
| FR-06 | `python -m evals.replay` (name per plan) replays one named stage from a capture run folder: `parser` (saved raw replies → current format parser → shared page), `pdf` (the case's original text PDF → current PDF extraction → converter; no model), `shared_page`/`engine`/`handoff` (saved earlier artifact → current code), or `reasoning` (saved reading/handoff → reasoning candidates from a config). A code-stage replay also recomputes every later code stage; reasoning runs only when the replay names reasoning candidates. Every captured candidate variant is replayed apart. | Replays of each stage on a synthetic capture run produce a replay run folder; the stages before the replayed one are not recomputed (their artifacts are referenced, not rewritten). |
| FR-07 | No replay calls a vision model. A reasoning replay calls only the named reasoning model(s), through the same `check_server` guard and network guard as `evals.run`. Code-stage replays call no model at all. | Stub server request log: zero requests for a code-stage replay; for a reasoning replay, only chat requests naming the reasoning model, none carrying an image; a non-loopback or relay server is refused before any request. |
| FR-08 | Reasoning candidates replayed on one capture run see the same handoff: before a case is scored, the recomputed handoff must equal the captured handoff artifact; if not, the case is reported `incompatible`, not sent and not scored. | A replay with a changed handoff version reports every affected case `incompatible` with zero requests for them; matching cases are scored. |
| FR-09 | Replay reads only from a run folder whose resolved path is under `<corpus>/results/<run_id>/`, whose `run.json` has the run format, `finished_at` set, and whose `stages/` exists. Two read-only exceptions read each case's original from that case's folder in the same corpus (`donors/…/<case_id>/`): a `pdf` replay, and a `reasoning` replay, which copies the original into a temporary workspace outside the corpus to rebuild the previews the extraction checks (E3). Neither modifies the original; a case whose original is gone is counted `missing: original_absent`. It refuses an app library, a path outside a corpus's `results/`, a run captured without stages, an unfinished baseline, and, as a whole run, any baseline whose `stages/` holds a case id that is no longer in the corpus or belongs to a donor with a pending withdrawal (FR-26); the message tells the developer to run `withdraw` again. | Each refusal: non-zero exit, a message with no document text, nothing written. |
| FR-10 | Missing, incompatible and not-applicable artifacts are reported as such, never scored and never counted correct: an artifact `missing` in the baseline (or absent from the whole `replay_of` chain, FR-11); an artifact whose stage version the current code does not accept (for example a shared page of an unknown version; no conversion by guessing) is `incompatible`; a stage that does not exist for a page is `not_applicable`. Each is counted by reason with its denominator, apart from the others. | A synthetic capture run with one artifact removed and one with an unknown version: the replay report lists `missing: 1`, `incompatible: 1` and scores the rest; a parser replay counts every text-PDF page `not_applicable`. |
| FR-11 | A replay writes a new run folder (`results/<replay_run_id>/`) with `run.json` naming `replay_of` (its direct baseline's run id), the replayed stage, the current versions of every recomputed stage and the git revision; `results.jsonl`, `report.md`, `summary.json`, and its own `stages/` holding only the recomputed artifacts. The baseline folder is never modified. A replay of a replay finds each artifact it needs in its direct baseline first and then follows `replay_of` back to the original capture; an artifact found nowhere on the chain is `missing: not_in_chain`. | Baseline folder bytes before and after a replay are equal; an engine replay of a parser replay uses the parser replay's shared pages and the original capture's raw replies. |
| FR-12 | Repeats: capture keeps each repeat's artifacts apart (`run_index`); a replay replays every captured repeat and reports per repeat and pass^N/pass@N as the documents suite does. | Synthetic capture with `--repeat 2`: replay results carry run indexes 0 and 1. |
| FR-13 | Parser fidelity is measured against the reader's own reply, separately from accuracy against the source: text in the reply missing from or added to the shared page, reading order, boxes kept usable and transformed into the shared page's frame correctly, rows split or merged by the parser. Committed raw-response fixtures with known parses (at least one per format parser, including boxes with rotation and scaling for `spans`) score fidelity with no model. | Fixture suite reports zero fidelity errors on known-good fixtures and the exact seeded count on fixtures with planted defects. |
| FR-14 | Reading accuracy against the source (synthetic only) reuses `evals/layout_grading.py` and the transcription grader: missing/extra text, order, rows whole/split/merged/missing, money on its own row, indent, cells and columns where truth exists, box usability and overlap where boxes are known. | Scorecard rows use those graders' counts; a measure without truth reads `not checked`. |
| FR-15 | Synthetic truth. `python -m evals.synthetic` also writes, per case of the existing 68, a truth file of the printed lines in order per page (and, where the generator knows them, row amounts, cells and boxes). Case ids, originals and `answers.json` of the 68 cases are unchanged. The task suite's `receipt_layout` receipts get no truth file in the documents corpus. | Existing hash pins in `tests/test_evals.py` pass; every case has a truth file; `python -m evals.tasks` is unchanged. |
| FR-16 | The shared page and handoff are measured for what they preserve, omit or change relative to their input: lines, text, indent, cells; every citation the handoff offers resolves to a line of the shared page (traceable); input size (characters, tokens when known). | A synthetic case with a planted handoff omission reports it as omitted; citation failures are counted with their denominator. |
| FR-17 | Engines: per case, rows placed, amounts placed right against the answers, unplaced lines, and `not_run` / unsupported reasons (`no_positions`, `untrusted_positions`, `model_tables_preferred`, engine cannot read the layout) are counted separately; unsupported is never counted as correct or wrong. The existing text-PDF table-reader counts (`table_readers` … `investment_table_readers`) are reused, and the old-versus-new statement reader comparison is kept. | Synthetic aligned PDFs report the same engine counts as today's run; a page the engine refuses is counted under its reason. |
| FR-18 | Shadow engine on photos. For a photo page whose shared page has boxes (a `spans` reading), the eval runs `shadow_engine_rows` and compares its amounts with the reasoning model's recorded amounts and with the answers: engine-only right, model-only right, both right, both wrong, not placed. Without a reasoning output (vision-only capture, FR-30) the model comparison reads `not checked`. Nothing from it reaches a record. | Synthetic run with a stub `spans` reply with known boxes: the comparison counts match the fixture's planted agreements and disagreements. |
| FR-19 | PDF errors are separated from later stages: for text-PDF cases, the scorecard counts a missing or wrong value at the PDF extraction boundary when the truth line is absent from the extraction output, at the converter/shared page boundary when present in extraction but absent or changed on the shared page, at the engine boundary when on the shared page but not placed or misplaced, and at the handoff/reasoning boundary otherwise; a value that diverges at several boundaries is counted at each (FR-23). Labels say "counted at", never "caused by". | Synthetic aligned PDFs with planted defects at each boundary report each at its boundary. |
| FR-20 | Known-good inputs (marked synthetic corpus only; refused on an unmarked corpus). A run option feeds a known-good reading built from the truth file (a `v7-lines` reply of the printed lines, and a `spans` reply where boxes are known) or the known-good shared page, through the later stages, so errors that persist without reader mistakes are visible. Reported as its own variant, never ranked, never fed to `evals/decision.py`. | Known-good variant on the synthetic corpus with a stub reasoning model: zero vision requests; reader-stage measures read zero errors; later-stage counts are reported; on an unmarked corpus the option is refused and nothing is written. |
| FR-21 | One-stage A/B report: for each replay against its baseline (the baseline's captured artifacts versus the current checkout's code, each side's stage versions shown; no registry of variants), per candidate variant, case and measure, `better`, `worse`, `same`, or `not comparable` (with reason: `missing`, `incompatible`, `not_applicable`, `error`), with the denominator for every count, regressions listed by case id, and breakdowns by document type, source kind and tags (photo condition). The measures are the FR-22 scorecard measures of the replayed stage and every later stage; on an unmarked corpus, measured against the answers and the previous stage's output (no truth). Groups below 3 cases are marked "few". | Replay with a planted parser improvement on 2 of N synthetic cases reports `better: 2 of N`. |
| FR-22 | Synthetic per-stage scorecard: one table per stage (reader, parser fidelity, shared page, engine, handoff, reasoning/final) against truth, with denominators, `not checked`, `unsupported` and `not_applicable` shown apart from wrong, plus the final measures: checked fields and rows, missing/extra items, wrong-column and wrong money values, citation failures, review flags, processing failures and latency. | Scorecard section present in `report.md` of a synthetic capture or replay run with every listed measure. |
| FR-23 | Where-to-look list in `report.md` (private): for each failing case, every stage whose artifact diverges from truth (synthetic) or from the answers or the previous stage's output (unmarked corpus), with the evidence counts. It never names a single cause when more than one stage diverges, and neither it nor the scorecard says a stage caused the result. | A synthetic case with divergences at two stages lists both; a text scan of the section and the scorecard finds no causal wording. |
| FR-24 | Vision candidates are compared at the reading/shared-page boundary: a capture run with several vision candidates (and `--formats`) reports per-variant reader and parser measures on the same cases, before reasoning; reasoning candidates are compared by reasoning replays on one capture run's handoffs. Both comparisons name no winner. | Report shows per-variant boundary tables and the "no model is ranked" note. |
| FR-25 | `summary.json` gains only counts, shares and enum labels for the new measures (stage names, statuses, missing/incompatible/not-applicable reasons, better/worse/same/not comparable, `replay_of` run id, stage version labels), each added to the allowlist; every count cell below `MIN_CELL` is suppressed. Complementary suppression (E3): the new keys' counts form groups, each the count cells of one object (one stage's `ran`/`not_run`/`missing`; one A/B measure's `better`/`worse`/`same`/`not_comparable`/`of`; one scorecard measure's counts, and the whole `shadow` measure object, whose measures split one denominator; in a replay run, the candidate's `status` and `replay` together, the `replay` cells breaking down `not_scored` and every `status` cell there being a count cell; outside a replay run, a candidate's `replay`), nested reason counts included; if any cell of a group is suppressed, the whole group is written `{"suppressed": true}`, its total included, so no suppressed count can be derived from its own group. The summary groups that predate this feature keep today's per-cell rule (their complementary suppression, a new group's cell derivable from the pre-existing exact counts beside it — `runs`, `cases`, a capture's `status`, `failures` — and differencing across runs stay in `docs/open-work.md`). No text, line id, amount, box, path, hash or model reply. | `check_summary` passes on synthetic capture and replay summaries; leak tests seeding private values into every artifact, error and path find none in `summary.json`; a group with one count below `MIN_CELL` is written suppressed as a whole. |
| FR-26 | Withdrawal. `python -m evals.intake withdraw` first records the donor and their case ids durably as a pending withdrawal in `corpus.json`, then deletes the donor's cases' folders under `stages/<variant>/` in every run (capture and replay), their lines in every run's `results.jsonl` and `outputs.jsonl`, rebuilds reports, deletes the donor folder last, and finally records the donor as withdrawn and clears the pending entry. If any deletion fails, the command fails with the donor not recorded withdrawn and the pending entry kept; a second `withdraw` of the same donor uses the recorded case ids and completes. | Withdraw on a fixture corpus with capture and replay runs: no file of that donor's case ids remains under `results/`; simulated failure then retry ends in the same state as an uninterrupted withdrawal. |
| FR-27 | Held-out cases. A replay uses each case's **current** split and `used_for_tuning` (from `case.json`) and reports dev and test results apart. It refuses, as `evals.run` does and with its message, a case that is a test case marked `used_for_tuning`, and any case that was a test case at capture (FR-02) and is now marked `used_for_tuning` (for example moved to dev by `intake tuned` after the baseline). | Replay over a tuned test case: refused with the existing message; replay over a case tuned with `intake tuned` after capture: refused likewise; nothing written. |
| FR-28 | `--dry-run` on capture and replay reports cases, repeats, candidate variants, stages to recompute, artifacts missing, incompatible and not applicable (code stages are recomputed in memory to find incompatible handoffs), and model calls it would make (zero vision calls for every replay; reasoning calls exclude incompatible cases), and writes nothing. A capture dry run prints this report only when capture is explicitly requested (`--capture-stages` or `--vision-only`); a dry run on a synthetic corpus without either flag prints exactly today's lines, although an actual run there still captures (FR-03). | Dry run leaves the corpus unchanged and prints the counts. |
| FR-29 | Docs: `docs/evals.md` gains a section on capture, replay, the scorecard, the where-to-look list, the new summary keys, the synthetic marker, the private-run acknowledgement and "one capture, replay or withdrawal at a time per corpus"; `evals/README.md` gains the commands; `docs/open-work.md` item 2 is removed and whatever is not built stays there. | Docs present; headings cited by code comments exist. |
| FR-30 | Vision-only capture (OD-3). A capture option (name per plan) stops each case after the handoff: reader to handoff are captured and measured; `reasoning` and `final` are `not_run: vision_only`; no reasoning model is needed in the candidate and none is called. | Stub request log shows zero chat requests; `stages.json` shows `reasoning`/`final` `not_run: vision_only`; dry run reports zero reasoning calls. |
| FR-31 | Private-run acknowledgement (R1). A replay of a run on an unmarked corpus is refused unless run with an explicit acknowledgement flag (name per plan, e.g. `--private`). On an unmarked corpus, the new terminal output of capture (`--capture-stages`) and of every replay prints counts, stage names, reasons and run ids only: no document text, no case id, no path inside the corpus, no model reply. | Without the flag: refused, nothing written; with it: runs; captured stdout/stderr hold no seeded private marker and no case id. |
| FR-32 | Withdrawal versus a running run (R2). `withdraw` refuses, deleting and recording nothing, while any run folder in the corpus has `finished_at` null and `started_at` less than 1 hour ago; at 1 hour or more such a folder is treated as abandoned and withdrawal proceeds (it covers that folder too). | `started_at` 59 min ago: refused, corpus unchanged; exactly 60 min and older: proceeds. |
| FR-33 | Disk estimate (R3). A replay dry run, or a capture dry run with capture explicitly requested (FR-28), prints the number of artifacts it would write (variants × cases × repeats × pages × stages written) and an estimated size: the mean size per stage of the most recent finished capture or replay in the corpus that has those stages, or "size unknown" when there is none. Nothing is pruned automatically. | Flagged capture dry run and replay dry run on a synthetic corpus: printed count equals the formula; with a prior capture the size equals that run's per-stage means times counts; without one it reads "size unknown". |
| FR-34 | Test-split notice (R4). A replay whose cases include test cases prints "N test cases included" with the exact N, and its `report.md` states "Test cases inspected here count as tuning if you change code from them." No case is flagged automatically. | Printed N equals the test cases replayed; the sentence is present; every `case.json` is byte-identical after the replay. |
| FR-35 | Labels in the summary (R5). `summary.json` takes stage names, statuses, reasons and versions only from fixed enums or code constants, and model identities only when they are plain labels (`LABEL`, not `PATHLIKE`), as candidate names today; any other value is written as `unlabelled`. `rebuild` reads `stages.json` only for statuses, reasons and versions, never for transforms, sampling or preprocessing values. | A model id with a path or spaces, and a transform value, seeded into `stages.json`: neither appears in `summary.json`; `unlabelled` does; `check_summary` passes. |
| FR-36 | Write boundary. Capture and replay write only inside `<corpus>/results/<run_id>/`, judged on resolved real paths (symlinks followed; case-insensitive comparison on Windows). Before writing anything they check where the corpus root lies, both as given (made absolute, not resolved) and as its resolved real path; if either lies inside the checkout, the in-checkout rule below applies to it (so a symlink inside the repo pointing at an outside corpus is refused). Outside the repository checkout: allowed. Inside the checkout: allowed only when the corpus carries the synthetic marker (FR-04) **and** its resolved root is the checkout's `.runtime/` folder or below it (`.runtime/` is gitignored; the documented location is `.runtime/synthetic-corpus`). Every other corpus inside the checkout is refused: an unmarked corpus at any in-checkout path (including under `.runtime/`), and a marked corpus outside `.runtime/`. Whether a path is ignored is decided by this fixed `.runtime/` path check, not by calling `git`. The same placement rule applies to the resolved run folder `<corpus>/results/<run_id>/`, so a `results/` symlinked from an allowed corpus into another part of the checkout is refused before writing. An artifact whose resolved path would leave the run folder is not written and is `missing: write_failed`. | Marked corpus at `.runtime/synthetic-corpus`: capture and replay succeed, every new file is under its `results/`, `git status --porcelain` unchanged. Marked corpus at a tracked in-repo path (outside `.runtime/`): refused, nothing written. Unmarked corpus inside the repo, including under `.runtime/`: refused, nothing written. Corpus symlinked into the repo: refused, nothing written; a `stages/` subfolder replaced by a symlink pointing outside: no file written outside, artifact `missing: write_failed`. |

## Invariants, privacy, security and data retention
- **CLAUDE.md boundary.** Everything here is built and tested on synthetic fixtures in Git. Nothing under
  `P:\EvalCorpus` is read by an agent; the user runs corpus capture and replay in their own terminal.
- **What leaves the machine:** nothing. Capture and replay make no network request except to the loopback LM Studio
  allowed by `evals/guard.py`; the network guard is installed for replay as for `evals.run` (FR-07).
- **Content-bearing artifacts** (raw replies, parsed output, shared pages, engine rows, handoffs, reasoning request
  bodies and replies, final records) stay inside the corpus run folder. Only `summary.json` may be shown to an agent, and
  only within its allowlist (FR-25, FR-35). Terminal output on an unmarked corpus holds counts only (FR-31).
- **No artifact in the repo** (FR-36): nothing capture or replay writes can be committed. The one in-checkout location
  allowed is a marked synthetic corpus under the gitignored `.runtime/` (made-up documents only); a donated (unmarked)
  corpus is never inside the checkout.
- **App unchanged.** `tests/test_reading_stages_unchanged.py` and the existing eval tests pass; a run without capture on
  an unmarked corpus writes the same files as today (FR-03).
- **Baseline immutable.** A replay never modifies its baseline run or any run on its `replay_of` chain (FR-11).
- **Withdrawal covers every new artifact** (FR-26), and is retry-safe. The consent text needs no change: the artifacts
  are measurement of the donated documents, kept with them.
- **Engine amounts on photos are never recorded** (D1); the eval's throwaway libraries are deleted after each case.

## Errors, recovery, duplicates, restart behavior
- A capture failure never changes a case's grades (FR-05).
- A replay case whose artifacts are missing, incompatible or not applicable is reported, not scored (FR-08, FR-10); the
  rest of the run continues. A capture or replay case that raises is recorded as `error` with its exception class only,
  like `evals.run`; its later stages are `missing: not_produced`; the exception message appears in no output file.
- An interrupted capture or replay leaves a folder with `finished_at` null; reports skip it as the previous run, replay
  refuses it as a baseline (FR-09), and withdrawal treats it per FR-32. Replaying again creates a new replay run; it
  never appends to an old one.
- Replaying the same stage of the same baseline twice gives two replay runs with byte-equal artifacts and equal results
  for code stages (code stages are deterministic; tested).
- A replay of a replay is allowed from a finished run with `stages/`; its `replay_of` names its direct baseline, and
  missing artifacts are looked up along the chain (FR-11).
- Concurrency: no locking. Each capture or replay writes only its own new run folder, so two at once do not overwrite each
  other; withdrawal refuses while a recent run is unfinished (FR-32). The docs say to run one capture, replay or
  withdrawal at a time per corpus (FR-29). Nothing else is guaranteed for concurrent runs.
- Refusals (FR-04, FR-09, FR-20, FR-27, FR-31, FR-32, FR-36) exit non-zero with a message holding no document text and
  write nothing.

## Nondeterministic outputs and how they are verified
- **Model outputs** (vision replies, reasoning replies) are never asserted from a live model. Tests use the existing
  `local_model` stub server (`tests/test_evals.py`) with fixed replies, including planted defects, and assert counts.
  Request bodies are compared with the bytes a recording wrapper around the stub received.
- **Code stages** are deterministic: replaying them twice gives byte-equal artifacts (tested).
- **Run ids, timestamps, latency** are checked for shape and presence only. Time-based checks (FR-32) use a `started_at`
  written into the fixture relative to the current clock, with a margin of at least one minute on each side of the boundary
  except at the exact boundary, where the clock is patched.
- **Token counts** are reported when the server gives them, else marked partial, as today.
- **Shadow engine and parser outputs** on fixed fixture replies are exact.
- **Size estimates** (FR-33) are exact arithmetic on the prior run's file sizes.

## Scenarios (expanded in test-contract.md)
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01, FR-02, FR-03, FR-05, FR-12, FR-30 | Synthetic corpus (marked), stub vision and reasoning models | `evals.run --repeat 2` (no flag); variants with regions, `--formats`, vision-only | `stages/<variant>/<case>/<0,1>/` for every case with one artifact per stage and a `stages.json` with versions, identities, transforms, split and no text; reasoning request bodies equal what was sent; regions and variants kept apart; vision-only stops after the handoff |
| SC-02 | FR-03, FR-04 | Fixture donated-style corpus (unmarked), stub models | `evals.run` without `--capture-stages`; then with it | First run: same files as today, no `stages/`; second: `stages/` present |
| SC-03 | FR-04 | Synthetic corpus; unmarked corpus; a fixture bundle | `evals.intake add` into the synthetic corpus; donor id `synthetic` into the unmarked one; `evals.synthetic` on the unmarked corpus | All refused, nothing written |
| SC-04 | FR-05 | Synthetic corpus, artifact writes made to fail for one case; oversized artifacts; index write failure | `evals.run` | That case's result line equals a no-capture run's; `stages.json` says `missing`/`write_failed`/`too_large`; index failure counted `index_write_failed` |
| SC-05 | FR-06, FR-07, FR-10, FR-11, FR-21 | SC-01 capture run; parser code with a planted change | `evals.replay --stage parser` | New replay folder with `replay_of`; zero model requests; A/B shows the planted changes as better/worse with denominators; text-PDF pages `not_applicable`; baseline bytes unchanged |
| SC-06 | FR-06, FR-07, FR-08, FR-24 | SC-01 capture run; config with two reasoning candidates | `evals.replay --stage reasoning` | Only reasoning requests, no images; both candidates scored on equal handoffs; no winner named |
| SC-07 | FR-08, FR-10 | Capture run with one artifact deleted and one shared page of an unknown version | `evals.replay --stage engine` | Report: `missing: 1`, `incompatible: 1`, the rest scored |
| SC-08 | FR-09 | A non-results path, an app-library-like folder, a run with no `stages/`, an unfinished run, a run holding a withdrawn or pending-withdrawal donor's case | `evals.replay` on each | Each refused, nothing written |
| SC-09 | FR-13 | Committed raw-reply fixtures per parser, some with planted defects | Fixture fidelity test | Zero errors on good fixtures; exact planted counts otherwise |
| SC-10 | FR-14, FR-15, FR-22 | Synthetic corpus with truth files | Capture run with stub replies matching and deviating from truth | Scorecard tables per stage with denominators, `not checked` shown apart; existing case hashes unchanged |
| SC-11 | FR-09, FR-16, FR-19 | Synthetic text-PDF cases with planted defects at extraction, converter, engine and handoff | Capture + replays (`pdf` reads the case original) | Each defect counted at its boundary; citation failures counted; absent original counted `missing: original_absent` |
| SC-12 | FR-17, FR-18 | Synthetic photo case read with a stub `spans` reply with known boxes; aligned PDFs | `evals.run --formats v7-lines,spans` | Engine counts on PDFs as today; shadow vs model vs answers counts on the `spans` page; `v7-lines` pages counted `not_run: no_positions` |
| SC-13 | FR-20 | Synthetic corpus; unmarked corpus | Known-good-input run | Reader errors zero; later-stage counts reported as a separate unranked variant; refused on the unmarked corpus |
| SC-14 | FR-23 | Synthetic case with divergences at two stages | Capture run | Where-to-look lists both stages with evidence; no causal wording in it or the scorecard |
| SC-15 | FR-25 | Capture and replay runs with private values seeded in every artifact, error and path | Rebuild reports | `check_summary` passes; no seeded value in `summary.json`; cells under 3 suppressed, and any group holding one is suppressed whole |
| SC-16 | FR-26 | Fixture corpus with two donors, capture and replay runs | `intake withdraw` one donor; then with a simulated deletion failure and retry | No artifact or line of that donor remains; failure leaves the donor pending, not withdrawn; retry completes |
| SC-17 | FR-27 | Capture run including test cases, one later flagged `used_for_tuning` by hand, one by `intake tuned` | `evals.replay` | Both refused with the existing message; current split shown in reports |
| SC-18 | FR-28, FR-30 | Synthetic capture run | `--dry-run` for capture with `--capture-stages`, vision-only capture, capture with no flag, and each replay stage | Counts printed (flagged capture and replays), zero vision calls for replays, unflagged capture prints exactly today's lines, nothing written |
| SC-19 | Invariants | Current HEAD | Full test suite | `tests/test_reading_stages_unchanged.py` and existing eval tests pass unchanged |
| SC-20 | FR-09, FR-11, Errors | SC-01 capture run | Parser replay twice; an interrupted replay; an engine replay of the parser replay; a replay of the interrupted folder | Two equal, distinct replay folders; the interrupted folder is skipped as previous run and refused as baseline; the chained replay uses artifacts from along the chain and counts the rest `missing: not_in_chain` |
| SC-21 | Errors, FR-25 | SC-01 capture run; a recomputed stage patched to raise with a private message | `evals.replay` | That case `error` with the exception class only; the message appears in no output file; other cases scored |
| SC-22 | FR-07, Invariants | SC-01 capture run; a config naming a remote server or the relay | Reasoning replay; replay with the network guard on | Refused before any request, nothing written; a non-loopback socket inside the replay is blocked |
| SC-23 | FR-31 | Capture run on an unmarked corpus with private markers seeded | `evals.replay` without, then with, the acknowledgement flag | Refused, then runs; terminal output holds counts only |
| SC-24 | FR-32 | Unmarked corpus with an unfinished run folder | `intake withdraw` with the run 59 min old, 60 min old | Refused with nothing changed, then proceeds |
| SC-25 | FR-33 | Synthetic corpus with and without a prior capture run | Capture `--dry-run --capture-stages` and replay `--dry-run` | Exact artifact count; size from the prior run or "size unknown"; nothing written or pruned |
| SC-26 | FR-34 | Capture run over test cases | `evals.replay` | "N test cases included" with exact N; report sentence present; no `case.json` changed |
| SC-27 | FR-35 | Capture run whose `stages.json` holds a path-like model id and transform values | `rebuild` | Neither value in `summary.json`; `unlabelled` present; `check_summary` passes |
| SC-28 | FR-36 | Corpus symlinked into the repo; a `stages/` subfolder symlinked outside; a marked corpus under `.runtime/`; a marked corpus at a tracked in-repo path; an unmarked corpus in the repo (also under `.runtime/`) | Capture and replay | Symlinked corpus, marked corpus at a tracked path and unmarked corpus in the repo: refused before writing. Marked corpus under `.runtime/`: runs, files only under its `results/`, `git status` unchanged. No file outside the run folder; escaping artifact `missing: write_failed` |

## Out of scope
Not in this feature: servers other than LM Studio, `spotting`, per-candidate sampling/format (feature 3); raw replies in
donations (feature 4); going live with engine amounts on photos; moving the source viewer to the shared page; locking
for concurrent runs on one corpus; automatic pruning of captured artifacts; a registry of alternative stage code.

## Gap resolutions (round-1 test contract; settled, not open)
- **G-1** `evals.synthetic` refuses a root holding a `corpus.json` without the synthetic marker; it never marks an existing corpus (FR-04).
- **G-2** `withdraw` records the donor's case ids as pending in `corpus.json` before deleting anything and deletes the donor folder last; a retry uses the recorded ids (FR-26).
- **G-3** Withdrawal normally leaves no stage folder behind; if one is found (interrupted withdrawal, manual copy) for a case no longer in the corpus or pending withdrawal, the whole replay is refused with a "run withdraw again" message (FR-09).
- **G-4** The case's current split governs; replay refuses any case that was a test case at capture and is now `used_for_tuning`, and any test case marked tuned (FR-27).
- **G-5** A stage that does not exist for a page is a third reason, `not_applicable`, counted apart from `missing` and `incompatible` and listed as a `not comparable` reason in the A/B (FR-10, FR-21).
- **G-6** A replay of a replay follows `replay_of` back to the original capture for artifacts its direct baseline lacks; still-missing ones are `missing: not_in_chain` (FR-11).
- **G-7** Artifacts live under `stages/<variant>/<case_id>/<run_index>/`, the variant being the full candidate name including `@format`/`@no-schema`, path-encoded; `stages.json` records the name (FR-01, FR-02).
- **G-8** `pdf` replay is one of FR-09's two read-only exceptions to "reads only from a run folder" (the other, E3: a `reasoning` replay): it reads the case original from the same corpus, read-only; an absent original is `missing: original_absent` (FR-09).
- **G-9** If `stages.json` cannot be written, that case's stage folder is removed and the case counts `missing: index_write_failed` for every stage; grades unchanged (FR-05).
- **G-10** SC-20 – SC-22 added to the scenario table.
- **G-11** "Outside" is judged on resolved real paths (symlinks followed, case-insensitive on Windows); a corpus inside the repo is refused unless it carries the synthetic marker and resolves to `.runtime/` or below (gitignored; fixed path check, not `git`), and the same rule applies to the resolved run folder; an escaping artifact path is `missing: write_failed` (FR-36).
- **G-12** The reasoning artifact stores each attempt's HTTP request body exactly as sent; "byte for byte" compares it with the bytes the stub received (FR-01).
- **G-13** FR-19 says "counted at the … boundary"; the causal-wording scan covers the scorecard as well as the where-to-look list (FR-19, FR-23).
- **G-14** Regions come from `documents/regions.py` on the image pixels, with no model, so a stub run on a two-region image produces them; SC-01-V3 uses such an image.
- **G-15** The A/B measures are the FR-22 scorecard measures of the replayed stage and every later stage (against answers and the previous stage on an unmarked corpus) (FR-21).
- **G-16** The known-good option is refused on an unmarked corpus, nothing written (FR-20).
- **G-17** Dry-run reasoning call counts exclude incompatible cases; the dry run recomputes code stages in memory to know them (FR-28).
- **G-18** No locking: each run writes only its own new folder; FR-32 guards withdrawal; the docs say one capture, replay or withdrawal at a time per corpus. Nothing else is guaranteed or tested for concurrent runs.

No open decisions remain.
