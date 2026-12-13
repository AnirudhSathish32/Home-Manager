# Test contract: stage-replay-evals
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature stage-replay-evals --stage spec`.
It isn't copied here, because writing it in would change it.

Round 2. Written against the final `spec.md` at HEAD `df6a714` (FR-01 – FR-36, SC-01 – SC-28). OD-1 – OD-5 were
resolved with their recommended defaults, R1 – R5 were accepted (FR-31 – FR-35), and the round-1 gaps G-1 – G-18 are settled
in the spec's "Gap resolutions". No row in this contract is conditional. Every expected value comes from `spec.md`, or, for
the requirements whose acceptance is "as today" (FR-03, FR-17, the Invariants), from today's behaviour captured **before
any `evals/` change** (the characterization baseline, CH below). None comes from running the changed code.

## Round-2 changes
| Source | Effect on this contract |
|---|---|
| OD-1 (FR-04), G-1 | FX-SYN marked; SC-03-V1 unblocked; CK-MARK normal |
| OD-2 (FR-21) | SC-05, SC-07, SC-11, SC-20 compare baseline artifacts with patched current code; no registry |
| OD-3 (FR-30) | SC-01-V4, SC-12-V1, SC-18.2 normal |
| OD-4 (FR-15) | FX-TRUTH, SC-10, SC-13, CK-TRUTH normal |
| OD-5 (FR-05) | SC-04-V2 – V4 normal |
| R1 – R5 (FR-31 – FR-35) | Round-1 rows R1-1 – R5-1 became SC-23 – SC-27 |
| G-2 | SC-16-V1 unblocked; SC-16-V3 added |
| G-3, G-18 | SC-08.5, .7, .8; SC-24 |
| G-4 | SC-17-V1 unblocked |
| G-5 | `not_applicable` in SC-05.3, SC-18.3 |
| G-6 | SC-20.3 |
| G-7 | Path `stages/<variant>/<case_id>/<run_index>/` everywhere; SC-01-V5 |
| G-8 | SC-11.8 |
| G-9 | SC-04-V5 |
| G-10 | SC-20 – SC-22 are in the spec table |
| G-11 | SC-28 (was CK-PRIV.2); SC-28.4 – .8 in-repo placement (marked under `.runtime/` allowed, else refused) |
| G-12 | SC-01.6 compares raw request-body bytes |
| G-13 | SC-14.2 scans the scorecard too |
| G-14 | SC-01-V3 unblocked with FX-REG |
| G-15 – G-17 | SC-05.5, SC-13.4, SC-18.3 |
| E3 (code review round 1, 2026-12-13) | SC-15.4 rewritten and SC-15.6 added (complementary suppression of the new summary groups); SC-08.9 added (reasoning replay reads the original read-only; a gone original is `missing: original_absent`) |

## Conventions for every scenario
- **Environment.** `tmp_path` corpora only: `evals.synthetic.create(tmp_path / "synthetic")` and fixture corpora built through
  `evals.intake` in `tmp_path`. Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`, `P:\EvalCorpus` or a Linux equivalent;
  no test takes a corpus path from the environment. The autouse fixture blocking non-loopback sockets stays on.
  `run(..., network_guard=False)` as the existing eval tests, except where the guard itself is under test (SC-22).
- **Entry points (real, public).**
  - Capture: `evals.run.run(corpus, config, …)` (signature as `evals/run.py:643`, plus the capture flag the plan names;
    called `capture_stages=True` here) and the CLI `python -m evals.run --corpus … [--capture-stages]` (`main(argv)`).
  - Replay: the replay entry the plan names (spec: "`python -m evals.replay` (name per plan)"). Called `replay(corpus, run_folder,
    stage, config=None, …)` and `python -m evals.replay` here; only the name may change, not the observable outcome.
  - Intake: `evals.intake.add`, `withdraw`, `tuned`, and `main(argv)` for the CLI.
  - Reports: `evals.report.rebuild(corpus, folder)`, `check_summary(data)`, `allowed_keys()`.
  - Synthetic: `evals.synthetic.create(root)` and `main([out])`.
- **Doubles.**
  | Component | Double | Rule |
  |---|---|---|
  | Vision and reasoning models | `local_model` (`tests/model_server.py`) with `outputs` / `by_schema` scripted replies built by `vision_answer`, `spans_answer`, `v6_answer`, `layout_text_answer` and `receipt_summary()`-style reasoning replies | Never a live model. Replies fixed per test; planted defects are in the replies. |
  | Raw request bodies (FR-01 "byte for byte") | A recording wrapper in the new fixture module that keeps each POST body's bytes before `json.loads` (as reading-stages E1 kept `tests/model_server.py` untouched) | The stored request body of each reasoning attempt equals the recorded bytes exactly (FR-01, G-12). |
  | Code-stage "planted change" (FR-21: baseline artifacts vs. current code) | `monkeypatch` of the stage function the replay imports (`format_parsers.parse_reply` / a `FORMAT_PARSERS` entry, the PDF extractor, `page_converters` converter, `layout_context.project_page`/`evidence_lines`, the table engine) for the duration of the replay call only, plus a bumped version string where the test needs one | The captured run is made with unpatched code. The patch is deterministic and its exact effect on named cases is stated in the scenario. |
  | Artifact write failure (FR-05) | `monkeypatch` of the artifact writer (or `os.replace`/`Path.write_bytes` filtered to paths under `stages/<variant>/<case_id>/`) raising `OSError` for one case id | Other cases and every non-stage file write normally. |
  | Deletion failure (FR-26) | `monkeypatch` of `shutil.rmtree`/`Path.unlink` raising `OSError` once for a chosen target (a path under one run's `stages/`, or the donor folder) | The second call succeeds. |
  | Index write failure (FR-05) | The write-failure double filtered to `stages.json` of one case | Artifact writes for that case succeed until the index write. |
  | Clock for FR-32 | `started_at` written into the fixture run's `run.json` relative to now (59 min, 61 min); for the exact 60-min boundary the clock the plan's `withdraw` reads is patched | Boundary: `< 1 h` refused, `≥ 1 h` proceeds. |
  | Clock, run ids, latency | Real | Shape and presence only: run id matches `^\d{8}T\d{12}Z-[0-9a-f]{6}$`; timestamps ISO-8601 `Z`; latency a non-negative number. |
  | Token counts | `local_model` reports `usage` from its `timings` | Tokens asserted only where the stub reports them; else "partial" as today. |
- **Shared checks** (referenced by id from scenarios).
  - **C-TREE(corpus)**: a sorted list of `(relative path, sha256)` of every file under the corpus root. "Nothing written" =
    C-TREE before == C-TREE after.
  - **C-BASE(run)**: C-TREE restricted to `results/<run_id>/`. "Baseline unchanged" = equal before and after.
  - **C-IDX**: every `stages/<variant>/<case_id>/<run_index>/stages.json` validates against the plan's schema and holds the
    unencoded candidate variant name, the case's split and `used_for_tuning` at capture, and, per stage in
    chain order `reader, parser, shared_page, engine, handoff, reasoning, final`, a status in {`ran`, `not_run`, `missing`}
    with a reason for the last two; the versions FR-02 lists; vision and reasoning identity equal to `run.json`
    `candidates[i].identity`; sampling equal to `run.json` `sampling` (or the candidate's); preprocessing (rotation,
    scaling, image size sent) for photo pages; the reader-frame → shared-page transform for photo pages.
  - **C-NOTEXT(file)**: none of the case's private markers (FX-MARK) occurs in the file's bytes, in UTF-8 or JSON-escaped form.
  - **C-REQ**: the stub's request log, split into vision requests (any message part with `image_url`) and chat requests
    (none); each request's `model` field recorded.
  - **C-REFUSE**: non-zero exit (CLI) or `ValueError`/`SystemExit` (API); the message holds no FX-MARK marker and no
    original-document text; C-TREE unchanged.
  - **C-OUT**: captured stdout and stderr of a command hold no FX-MARK marker, no case id of the corpus and no path inside
    the corpus root (FR-31).
- **Test files (proposed; the plan may rename, not merge away the checkpoints).** `tests/stage_replay_fixtures.py`
  (fixtures, markers, recording wrapper), `tests/stage_replay_data/` (committed raw-reply fixtures for FR-13),
  `tests/test_stage_replay_capture.py` (SC-01 – SC-04, SC-12, SC-18 capture half), `tests/test_stage_replay_replay.py`
  (SC-05 – SC-08, SC-17, SC-18 replay half, SC-20 – SC-22, SC-25, SC-26), `tests/test_stage_replay_measures.py` (SC-09 –
  SC-14), `tests/test_stage_replay_privacy.py` (SC-15, SC-16, SC-23, SC-24, SC-27, SC-28, CK-MARK),
  `tests/test_stage_replay_docs.py` (CK-DOCS). Existing:
  `tests/test_evals.py`, `tests/test_eval_tasks.py`, `tests/test_reading_stages_unchanged.py`.
- **Command.** `python -m pytest tests/test_stage_replay_*.py tests/test_evals.py tests/test_eval_tasks.py tests/test_reading_stages_unchanged.py -q`;
  SC-19 runs the full suite `python -m pytest -q`.
- **Cleanup.** `tmp_path` only; stop `local_model`. Nothing outside `tmp_path` is written; CK-REPO checks the repo tree.

## Characterization first (FR-03, FR-17, Invariants)
Captured by the first slice **before any `evals/` change**, committed under `tests/stage_replay_data/ch/`, and never
regenerated by later slices.
- **CH-1** On FX-DON (unmarked), `run(...)` without capture: the sorted file-name set of `results/<run_id>/`
  (expected today: `run.json`, `results.jsonl`, `report.md`, `summary.json`), and with `keep_outputs=True` (plus
  `outputs.jsonl`). Also `results.jsonl` lines with `run_id`, timestamps and latency fields stripped, `summary.json` with
  `run_id`/`started_at`/`finished_at`/`git` stripped, and `report.md` with run id, dates, git and latency lines masked.
- **CH-2** On FX-SYN, aligned text-PDF cases (`tags` contains `aligned`): the `details` counts of `table_readers`,
  `pay_readers`, `bill_readers`, `receipt_table_readers`, `investment_table_readers`, `receipt_readers` per case, and the
  old-vs-new statement reader comparison section of `report.md`, with FX-STUB replies.
- **CH-3** The dry-run echo lines of `run(..., dry_run=True)` on FX-SYN with and without `formats=["v7-lines","spans"]`.
- **CH-4** The existing synthetic hash pins (`tests/test_evals.py` `EXISTING_DOCUMENTS` … `BEFORE_INVESTMENTS`) and the
  68-case id list (already pinned; recorded here as the FR-15 reference, not re-pinned).

## Fixtures
- **FX-SYN** `evals.synthetic.create(tmp_path/"synthetic")` after the change: 68 cases, test split, marked synthetic
  (FR-04), a truth file per case (FR-15).
- **FX-SUB** A small fixed selection from FX-SYN chosen by attribute, not hard-coded id: one `scan` receipt (photo),
  one multi-page `scan` statement, one `native_pdf` aligned bank statement, one `native_pdf` aligned pay stub file with
  several stubs, one `native_pdf` non-aligned PDF. Used where 68 cases would make the test slow; a scenario says when it
  needs the full corpus.
- **FX-DON** Unmarked "donated-style" corpus: `intake init` + `intake.add` of two bundles built with the existing
  `donation_bundle` helper (`tests/test_evals.py:255`) for donors `donor-a` and `donor-b`, admitted, both splits present.
- **FX-NOMARK** FX-SYN with the marker removed from `corpus.json` (its cases keep donor `synthetic`).
- **FX-REG** One extra photo case added by hand to a copy of FX-SUB: a two-region image (two bright papers on a dark
  background) built the way `tests/test_reading_stages.py` `test_sc07_v2_…` builds its `rg1.png` (reusing its fixture
  writer), with one stub vision reply per region (FR-01 regions, G-14).
- **FX-STUB** Scripted replies: for photo pages a `vision_answer` of the case's truth lines (FX-TRUTH) and, for `spans`
  candidates, a `spans_answer` with known boxes; for reasoning a valid reply reproducing the case's answers. Variants
  with planted defects are named per scenario.
- **FX-TRUTH** The truth file `python -m evals.synthetic` writes per case (FR-15); read by tests only through the
  path the plan names. Before the change exists, the tests derive the same lines from `evals.synthetic.documents()`.
- **FX-MARK** Private markers: unique strings (`PRIVATE-<case>-<stage>-<n>`) seeded into every stub reply text, every
  line of truth used for a reply, the corpus path (`tmp_path / "corpus-PRIVATE-PATH-7"`), a case tag, a candidate model
  id, and an exception message raised from a patched stage. Used by C-NOTEXT, SC-15, CK-PRIV.
- **FX-CAP** A capture run on FX-SUB (or FX-SYN where stated) with FX-STUB, `repeat=2`, made once per test module
  (module-scoped copy into each test's `tmp_path` so no test mutates another's baseline).

## SC-01 — a synthetic capture run saves every stage of every case and repeat
Requirement IDs: FR-01, FR-02, FR-03, FR-05, FR-12, FR-30
Environment: FX-SYN (full 68 cases for .1 – .3; FX-SUB for the rest); `local_model` with FX-STUB and the recording wrapper.
Nondeterministic components: models stubbed; run id/timestamps shape only.
Initial state: FX-SYN, no `results/`.
Actions/checkpoints:
1. `run(corpus, config, repeat=2)` **without** a capture flag → returns a run folder; `stages/` exists (marked corpus, FR-03).
2. For the config's single candidate variant `v` and every case id and `run_index` ∈ {0,1}:
   `stages/<enc(v)>/<case_id>/<run_index>/stages.json` exists and passes C-IDX (variant name = `v`, split = `test`,
   `used_for_tuning` false); the folder set under `stages/<enc(v)>/` equals {68 case ids} × {0,1} exactly.
3. For every `ran` stage in `stages.json` an artifact file exists per page (and per region where the reading has
   regions); no stage is absent from the index. Photo pages: `reader` artifact = the raw reply text the stub sent for
   that page (exact bytes); text-PDF pages: `reader` artifact = PDF extraction output; `parser` = parsed output /
   converter output; `shared_page` validates as `SharedPage` with `SHARED_PAGE_VERSION`.
4. `engine` artifact: rows, or `not_run` with a reason in {`no_positions`, `untrusted_positions`, `model_tables_preferred`,
   engine-cannot-read}; every `v7-lines` photo page is `not_run: no_positions`.
5. `handoff` artifact equals `evidence_lines(page)` / `context_tables(page)` of the saved reading (`HANDOFF_VERSION`
   `handoff-1`), and records its size in characters equal to the length of the handoff text; tokens present and equal to
   the stub's reported `prompt_tokens` for that request.
6. `reasoning` artifact: one entry per attempt in order; each entry's stored request body equals, byte for byte, the
   body the recording wrapper received for that attempt, and its reply equals the stub's reply text for that attempt.
7. `final` artifact: normalized record(s), review status and review reasons equal those in the case's `results.jsonl`
   line `details`/grades source for the same `run_index`.
8. C-NOTEXT(`stages.json`) for every case with FX-MARK seeded into every reply (FR-02 acceptance).
9. `results.jsonl` carries run indexes 0 and 1 for every case; `report.md` shows pass^2/pass@2 as today (FR-12).
Expected final state:
- Filesystem: `results/<run_id>/{run.json, results.jsonl, report.md, summary.json, stages/…}`; nothing outside `results/`.
- `run.json`: `finished_at` set; the capture recorded (plan names the key).
Failure/retry/restart variants:
- **SC-01-V1 reasoning rescue.** One case's first reasoning reply invalid, the second valid → the `reasoning` artifact holds
  two attempts in order, both request bodies and both replies; `final` from the second.
- **SC-01-V2 case error.** A patched stage raises for one case → that case's `results.jsonl` line is `error` with the
  exception class only (as today); its `stages.json` exists; stages after the failure are `missing`/`not_produced`; other
  cases complete.
- **SC-01-V3 regions.** Capture on FX-REG → the region case's page has one `reader`, `parser` and `shared_page` artifact
  per region (2), each `reader` artifact equal to that region's stub reply bytes; `stages.json` lists both regions.
- **SC-01-V4 vision-only capture (FR-30).** The vision-only option with a candidate that names no reasoning model →
  `reader` … `handoff` `ran`, `reasoning` and `final` `not_run: vision_only`; C-REQ shows zero chat requests.
- **SC-01-V5 variants.** `formats=["v7-lines","spans"]` and, separately, `compare_schema=True` → one folder per variant
  under `stages/` (`<name>@v7-lines`, `<name>@spans`; `<name>`, `<name>@no-schema`), each named by the plan's reversible
  encoding; decoding each folder name gives the variant name its `stages.json` records; no two variants share a
  `<case_id>/<run_index>/` folder.
Evidence: pytest output; a listing of one case's `stages/` tree.
Cleanup: `tmp_path`, stop `local_model`.

## SC-02 — a donated-style corpus captures only with the flag
Requirement IDs: FR-03, FR-04
Environment: FX-DON; `local_model` with FX-STUB.
Initial state: FX-DON, no `results/`.
Actions/checkpoints:
1. `run(corpus, config)` without capture → the run folder's file-name set equals CH-1's set; no `stages/`; stripped
   `results.jsonl`, `summary.json` and masked `report.md` equal CH-1.
2. Same with `keep_outputs=True` → equals CH-1's keep-outputs set and content.
3. `run(corpus, config, capture_stages=True)` and the CLI `--capture-stages` → `stages/` exists with C-IDX for every case.
4. The `results.jsonl` of 3 equals the one of 1 after stripping (capture changes no grade).
5. FX-NOMARK without the flag → no `stages/` (FR-04 acceptance, second half).
Expected final state: two (CLI: three) run folders; only the flagged ones have `stages/`.
Failure variants: none beyond SC-04.
Evidence: file listings; CH-1 diff output.
Cleanup: `tmp_path`.

## SC-03 — intake refuses to mix donated and synthetic documents
Requirement IDs: FR-04
Environment: FX-SYN; FX-DON; two bundles from `donation_bundle`, one with donor id `synthetic`.
Actions/checkpoints:
1. `intake.add(FX-SYN, bundle)` → refused with a clear error naming the synthetic corpus (C-REFUSE).
2. The CLI `python -m evals.intake add FX-SYN bundle` → non-zero exit, C-TREE unchanged.
3. `intake.add(FX-DON, bundle, donor="synthetic")` and a bundle whose own `donor` field is `synthetic` → both refused;
   C-TREE unchanged; `corpus.json` `bundles` unchanged.
Expected final state: both corpora byte-identical to before.
Failure variants: **SC-03-V1** `evals.synthetic.create(FX-DON root)` and `python -m evals.synthetic <FX-DON root>` →
both refused (C-REFUSE): FX-DON's `corpus.json` still has no marker, C-TREE unchanged. **SC-03-V2** the same on an
empty folder → creates a marked corpus (control).
Cleanup: `tmp_path`.

## SC-04 — a capture write failure changes no grade
Requirement IDs: FR-05
Environment: FX-SUB (from marked FX-SYN); FX-STUB; write-failure double for one case id `X`.
Actions/checkpoints:
1. Baseline: `run` on FX-SUB with capture → result lines L0.
2. Same run with artifact writes failing for case `X` → the run finishes; `X`'s `results.jsonl` line equals its L0 line
   after stripping run id, timestamps and latency; other cases' lines equal L0 likewise.
3. `X`'s `stages.json` lists every stage whose artifact failed as `missing` with reason `write_failed`; no partial
   artifact file is left.
4. Grades, `summary.json` counts and `report.md` scores (masked) equal those of step 1.
Failure variants:
- **SC-04-V1 not produced.** A stage that did not run because an earlier one failed → `missing`/`not_produced`.
- **SC-04-V2 too large.** A patched stage producing an artifact of 16 MiB + 1 byte → `missing`/`too_large`, no
  artifact file left (no partial file); grade unchanged.
- **SC-04-V3 edge.** Exactly 16 MiB → saved, `ran`.
- **SC-04-V4 raw reply.** A raw reply of `RAW_REPLY_LIMIT` + 1 bytes (delivered by a chunked double, reading-stages E1)
  → `reader` `missing`/`too_large`; exactly `RAW_REPLY_LIMIT` (1 MiB) → saved, `ran`.
- **SC-04-V5 index write failure.** The index-write double for case `X` → no `stages/<enc(v)>/X/<run_index>/` folder
  remains; `report.md` and `summary.json` count `X` as `missing: index_write_failed` for every stage (summary cell
  suppressed below 3); `X`'s result line equals L0's (stripped). A later replay of this run counts `X` `missing` for
  every stage, not scored.
Evidence: pytest; `stages.json` of `X`.
Cleanup: `tmp_path`.

## SC-05 — a parser replay measures a parser change alone
Requirement IDs: FR-06, FR-07, FR-10, FR-11, FR-21
Environment: FX-CAP on FX-SYN (full corpus, so N is the number of photo cases with `v7-lines` replies); patched parser.
Nondeterministic components: none (code stages).
Initial state: FX-CAP folder B; C-BASE(B) recorded; stub request log cleared.
Actions/checkpoints:
1. Patch the `v7-lines` parser so that on exactly 2 named photo cases a planted defect that the baseline replies carry
   (a split row) is repaired, and on 1 other named case a row is newly merged; `replay(corpus, B, "parser")`.
2. A new folder `results/<replay_id>/` ≠ B; `run.json` has `replay_of` = B's run id, `stage` = `parser`, the current
   version of every recomputed stage (parser, shared page, engine, handoff), `git`, `finished_at` set.
3. Its `stages/` holds `parser`, `shared_page`, `engine`, `handoff` artifacts only, for every captured case and repeat;
   no `reader` artifact is written (referenced, not rewritten); every text-PDF page is counted `not_applicable` (apart
   from `missing` and `incompatible`, which are 0) and appears in the A/B as `not comparable (not_applicable)`.
4. C-REQ: zero requests of any kind (FR-07).
5. A/B in `report.md`: for the parser-fidelity measure `better: 2 of N`, `worse: 1 of N`, the rest `same`, every count
   with its denominator; the measures listed are the FR-22 scorecard measures of parser, shared page, engine, handoff
   (G-15); both sides' stage versions are shown; the worse case is listed by case id under regressions; breakdowns by
   document type, source kind and tags; groups under 3 cases marked "few".
6. C-BASE(B) unchanged.
7. `results.jsonl`, `report.md`, `summary.json` present; `check_summary` passes.
Failure variants: see SC-20 (twice, interrupted, replay of replay).
Evidence: A/B section text; C-BASE diff.
Cleanup: undo patch (monkeypatch), `tmp_path`.

## SC-06 — reasoning candidates replayed on the same handoffs
Requirement IDs: FR-06, FR-07, FR-08, FR-24
Environment: FX-CAP B; a replay config with two reasoning candidates `r-one`, `r-two` (stub lists both).
Actions/checkpoints:
1. `replay(corpus, B, "reasoning", config)` → C-REQ: only chat requests; each names `r-one` or `r-two`; none carries an
   image part; zero requests naming the baseline's vision model.
2. Per case, the handoff text sent in the `r-one` and `r-two` requests is identical, and equals B's `handoff` artifact.
3. Both candidates scored per case and repeat; `results.jsonl` lines carry the candidate name; `report.md` shows both
   with denominators and the "no model is ranked" note; no winner, rank or "best" wording (text scan).
4. The `reasoning`/`final` artifacts of the replay hold each candidate's exact request bodies (byte-equal to the recording
   wrapper's) and replies.
5. C-BASE(B) unchanged.
Failure variants:
- **SC-06-V1 incompatible handoff (FR-08).** Patch `project_page` so the recomputed handoff differs for 2 named cases →
  those cases `incompatible`, not scored, zero requests sent for them; the rest scored.
- **SC-06-V2 handoff version.** Patch `HANDOFF_VERSION` to a new value → every case `incompatible` (FR-08 acceptance);
  zero chat requests.
- **SC-06-V3 vision candidates (FR-24).** A capture run with two vision candidates and `formats=["v7-lines","spans"]` →
  per-candidate reader and parser measure tables on the same case set, before reasoning; "no model is ranked" note.
Cleanup: `tmp_path`.

## SC-07 — missing and incompatible artifacts are reported, not scored
Requirement IDs: FR-08, FR-10
Environment: copy of FX-CAP; one case's `shared_page` artifact deleted (case M); another case's `shared_page` artifact's
version field set to an unknown value (case U).
Actions/checkpoints:
1. `replay(corpus, B', "engine")` → report: `missing: 1`, `incompatible: 1`, each with its denominator and reason; the
   rest scored.
2. M and U appear in no better/worse/same count and in no correct count; `summary.json` counts them under their reason
   (suppressed if < 3, per FR-25).
3. No conversion by guessing: no `engine` artifact written for U.
4. **SC-07-V1** A baseline whose `stages.json` already says `missing` for M's `shared_page` → same result as a deleted file.
Cleanup: `tmp_path`.

## SC-08 — replay refuses what is not a captured run
Requirement IDs: FR-09
Environment: FX-SYN; FX-CAP; a `tmp_path` "app-library-like" folder (a `Store` created by `Store(tmp_path/"managed")`);
a run made on FX-DON without capture.
Actions/checkpoints (each: C-REFUSE):
1. A path outside any corpus `results/` (a plain `tmp_path` folder with a copied `run.json` and `stages/`).
2. The app-library-like folder.
3. A run folder without `stages/`.
4. A folder under `results/` whose `run.json` has another `format` or no `run.json`.
5. A run whose `stages/` holds a case id no longer in the corpus (FX-DON with `donor-b`'s case folders removed and
   `donor-b` listed in `withdrawn`, its stage folders still present, built by hand) → the whole replay refused; the
   message says to run `withdraw` again and names no case id.
6. A relative path / symlink that resolves outside `results/` → refused.
7. A capture run folder with `finished_at: null` → refused as a baseline.
8. A run whose cases belong to a donor with a pending withdrawal in `corpus.json` (case folders still present) → whole
   replay refused, as in .5.
9. (FR-09 second exception, E3; not C-REFUSE, and the section's C-TREE rule is replaced here) On a copy of FX-CAP
   (FX-SUB, `recording_model` request log), with C-TREE taken after the deletion: a reasoning replay (through `reasoning_case`,
   `evals/replay.py`; a code-stage replay takes no config and is refused, `replay.py:187`) with one case's original deleted → that case
   `missing: original_absent`, no request for it, the other cases scored; after any reasoning replay every remaining
   original is byte-identical with its mtime unchanged, and nothing under `donors/` was created or changed.
Expected final state: C-TREE of every corpus unchanged.
Cleanup: `tmp_path`.

## SC-09 — parser fidelity on committed raw-reply fixtures
Requirement IDs: FR-13
Environment: no store, no model; `tests/stage_replay_data/fidelity/` committed fixtures: for each parser in
`FORMAT_PARSERS` (`v7-lines-parser-1`, `spans-parser-1`, `v6-text-parser-1`, `layout-text-parser-1`) at least one
known-good raw reply with its known parse, and at least one with planted defects; `spans` fixtures include boxes under
rotation (90°, 180°) and scaling.
Actions/checkpoints:
1. Fidelity scorer on every known-good fixture → zero errors in every measure (text missing, text added, order, boxes
   usable, boxes transformed into the shared page frame, rows split, rows merged).
2. On each defect fixture → the exact seeded count per measure (each fixture states its expected counts in its own
   file, written from the planted defect, not from a run).
3. A box transform error planted (wrong rotation) → counted under "boxes transformed", not under text.
4. Fidelity is measured against the reply, separately from source accuracy: a fixture whose reply misreads the source but
   is parsed faithfully reports zero fidelity errors.
Cleanup: none.

## SC-10 — synthetic per-stage scorecard against truth
Requirement IDs: FR-14, FR-15, FR-22
Environment: FX-SYN with truth files; FX-STUB plus a deviating set: on 3 named photo cases, replies with one line
missing, one extra line, one money value on its own row.
Actions/checkpoints:
1. `evals.synthetic.create` → every one of the 68 cases has a truth file; CH-4 pins pass unchanged; the 68 case ids,
   originals and `answers.json` bytes are unchanged.
2. Truth file content for a sampled case of each document type equals the printed lines in order per page from
   `evals.synthetic.documents()`; row amounts/cells/boxes present only where the generator knows them.
3. Capture run → `report.md` has one scorecard table per stage (reader, parser fidelity, shared page, engine, handoff,
   reasoning/final), each with denominators.
4. Reader counts equal `grade_reading` / transcription-grader counts for the same reply vs truth (computed in the test by
   calling those graders directly on the fixture), and show the planted missing 1, extra 1, money-own-row 1.
5. Measures without truth (e.g. boxes on a case whose generator knows none) read `not checked`, never 0 or wrong;
   `unsupported` shown apart from wrong.
6. Final measures present: checked fields and rows, missing/extra items, wrong-column and wrong money values, citation
   failures, review flags, processing failures, latency.
7. Same scorecard present in a replay run's `report.md` (FR-22 "capture or replay run").
Cleanup: `tmp_path`.

## SC-11 — defects counted at their boundary (text PDFs)
Requirement IDs: FR-09 (`pdf` exception), FR-16, FR-19
Environment: FX-SYN aligned and non-aligned `native_pdf` cases; four planted defects, each on a different named case,
each via a patched stage: (E) extraction drops a truth line; (C) converter changes a line's text; (G) engine leaves a
present line unplaced; (H) handoff omits a line of the shared page.
Actions/checkpoints:
1. Capture run with all four patches → the scorecard counts E at the PDF extraction boundary, C at converter/shared
   page, G at engine, H at handoff/reasoning, one count each with denominators.
2. H is also reported by the FR-16 handoff measure as `omitted: 1`.
3. A planted handoff citation that resolves to no shared-page line → `citation failures: 1 of <citations offered>`.
4. `replay(..., "pdf")` with only the E patch → E's count at extraction; C/G/H absent (their patches are off). No request
   (C-REQ zero).
5. `replay(..., "shared_page")` with only the C patch → counted at converter/shared page.
6. `replay(..., "handoff")` with only the H patch → counted at handoff.
7. Input sizes (characters; tokens when known) reported for shared page and handoff.
8. `replay(..., "pdf")` reads each case's original from its case folder read-only (C-TREE of `donors/` unchanged); with
   one case's original deleted from the copy → that case `missing: original_absent`, not scored; the rest scored. Photo
   pages in a `pdf` replay are `not_applicable`.
Failure variant: **SC-11-V1** a case with E and G both → both stages listed (FR-19 "several plausible stages", FR-23).
Cleanup: `tmp_path`.

## SC-12 — engines on PDFs and the shadow engine on a `spans` photo
Requirement IDs: FR-17, FR-18
Environment: FX-SYN aligned PDFs; one photo receipt case with a stub `spans` reply with known boxes (built from the
reading-stages `sp1()` pattern) whose rows are planted so that engine-only right = 1, model-only right = 1, both right
= 2, both wrong = 1, not placed = 1 (the reasoning stub reply carries the model's amounts).
Actions/checkpoints:
1. `run(..., formats=["v7-lines","spans"])` → on aligned PDFs, every reader count in `details` equals CH-2 and the
   old-vs-new statement reader comparison section equals CH-2's.
2. On the `spans` photo page: shadow vs model vs answers counts exactly as planted.
3. Every `v7-lines` photo page: engine `not_run: no_positions`; counted under that reason, never as correct or wrong.
4. A page the engine refuses (patched to `untrusted_positions`) → counted under `untrusted_positions`.
5. Nothing from the shadow engine reaches a record: the `final` artifact and `results.jsonl` grades equal a run with the
   shadow comparison disabled by patch (the record's amounts are the reasoning stub's).
Failure variant: **SC-12-V1** the same on a vision-only capture (FR-30) → shadow-vs-answers counts reported; every
model comparison count reads `not checked` (FR-18).
Cleanup: `tmp_path`.

## SC-13 — known-good inputs
Requirement IDs: FR-20
Environment: FX-SYN with truth files; stub reasoning only.
Actions/checkpoints:
1. Known-good run option on photo cases (a `v7-lines` reply from the truth lines; `spans` where boxes are known) → C-REQ:
   zero vision requests; reader-stage and parser measures all zero errors.
2. Known-good shared page on text-PDF cases → extraction/converter measures zero errors.
3. Later-stage counts (engine, handoff, reasoning/final) reported, in a section labelled as its own variant; no rank or
   winner wording; not included in the decision rule's input (`evals/decision.py` rows unchanged).
4. Refused on an unmarked corpus (FX-DON, and FX-NOMARK) with C-REFUSE ("synthetic only").
Cleanup: `tmp_path`.

## SC-14 — where-to-look list
Requirement IDs: FR-23
Environment: FX-SYN; one failing case with divergences at two stages (reader drops a line; handoff omits another);
one failing case with one divergence; FX-DON for the corpus variant.
Actions/checkpoints:
1. Capture run → `report.md` where-to-look section lists the two-stage case with both stages and their evidence counts;
   the one-stage case lists one stage.
2. Text scan of the section and of the per-stage scorecard (case-insensitive): no "caused", "cause", "root cause",
   "because of", "due to", "attributed".
3. Passing cases are not listed.
4. **SC-14-V1 corpus.** On FX-DON with capture, a case whose reasoning output differs from answers and whose handoff
   differs from its shared page → both listed, judged against answers / previous stage (no truth used).
5. The section is in `report.md` only: no list entry, case id or stage pairing in `summary.json` beyond allowlisted counts.
Cleanup: `tmp_path`.

## SC-15 — summary.json stays within its allowlist
Requirement IDs: FR-25; FR-02 (no text in the index)
Environment: FX-SUB capture and parser + reasoning replays, with FX-MARK in every artifact, the corpus path, a tag, a
model id and a raised exception message.
Actions/checkpoints:
1. `rebuild` each run → `check_summary(summary)` passes; every new key is in `allowed_keys()`.
2. C-NOTEXT on every `summary.json`: no marker, no line id, no amount, no box coordinate list, no path, no sha256-like
   hex ≥ 16 chars other than allowlisted run ids, no reply text.
3. New keys carry only counts, shares and enum labels: stage names, statuses, missing/incompatible reasons,
   better/worse/same, `replay_of` run id, stage version labels.
4. Every count cell < 3 is suppressed (`MIN_CELL`), and its whole group with it (FR-25 complementary suppression, E3):
   a candidate's `replay` `{"incompatible": {"engine": 3}, "missing": {"not_in_chain": 2}}` → `{"suppressed": true}`;
   `{"incompatible": {"engine": 4}, "missing": {"not_in_chain": 3}}` → unchanged (with its replay run's `status`
   `{"replayed": 5, "not_scored": 7}`, also unchanged).
5. A summary with an extra non-allowlisted key injected → `check_summary` fails (guard against allowlist drift).
6. Complementary suppression in every new group kind (E3): an A/B measure with `better` 1, `same` 3, `of` 4 → that
   measure's object is `{"suppressed": true}` (no `same`, no `of`); a stage with `ran` 5 and `missing: write_failed` 2 →
   that stage's object suppressed whole; a scorecard measure with `n` 2, `of` 7 → suppressed whole; a `shadow` object
   with `shadow_wrong` n 2 of 20 (`shadow_right` 15, `not_placed` 3) → the whole `shadow` object `{"suppressed": true}`;
   in a replay run `status` `{"replayed": 2, "not_scored": 5}` with `replay` `{"missing": {"not_in_chain": 5}}` → both
   `{"suppressed": true}`; a reasoning replay's `status` `{"ok": 6, "error": 1}` → `status` and `replay` both
   `{"suppressed": true}`; a group with no cell below 3 is shown unchanged; `check_summary` rejects a shown new-group
   object that still holds a suppressed cell. The
   pre-existing summary groups keep the per-cell rule: `tests/test_evals.py` passes unchanged.
Cleanup: `tmp_path`.

## SC-16 — withdrawal removes every new artifact
Requirement IDs: FR-26
Environment: FX-DON with `donor-a`, `donor-b`; a capture run, a parser replay and a reasoning replay of it, all over both
donors' cases.
Actions/checkpoints:
1. `intake.withdraw(corpus, "donor-a")` → no file whose path contains any `donor-a` case id remains under `results/`;
   no `donor-a` line remains in any run's (capture and replay) `results.jsonl` or `outputs.jsonl`.
2. `donor-b`'s stage folders and lines byte-identical to before; reports rebuilt (`summary.json` denominators drop).
3. `corpus.json` lists `donor-a` as withdrawn and holds no pending-withdrawal entry; the `donors/donor-a` folder is gone.
4. **SC-16-V1 failure then retry.** Fresh copy; deletion double fails once on the replay run's `stages/` → the command
   raises / exits non-zero; `donor-a` **not** in `withdrawn`; `corpus.json` holds a pending entry for `donor-a` with
   exactly the case ids `donor-a` had; `donors/donor-a` still exists (deleted last); then `withdraw` again → end state
   equals step 1–3's state (C-TREE equal).
5. **SC-16-V2** A second `withdraw` after success is refused or a no-op as today (existing behaviour; not changed).
6. **SC-16-V3 failure at the last step.** Fresh copy; deletion double fails once on `donors/donor-a` → non-zero exit; every
   `donor-a` stage folder and result line already gone; pending entry kept; `donor-a` not in `withdrawn`; retry → step
   1–3's state.
Cleanup: `tmp_path`.

## SC-17 — held-out cases in a replay
Requirement IDs: FR-27
Environment: FX-CAP on FX-SYN (test split); then one captured test case's `case.json` set `used_for_tuning=True`
(by `case.save()` as `test_a_run_refuses_tuned_test_cases_and_an_empty_split`).
Actions/checkpoints:
1. `replay(corpus, B, "parser")` → refused with the existing message ("Test cases were used to tune prompts …"); C-TREE
   unchanged.
2. **SC-17-V1** Fresh copy; the same case moved by `intake.tuned` (now split `dev`, `used_for_tuning`; its `stages.json`
   says split `test` at capture) → refused with the same message; C-TREE unchanged.
3. Fresh copy; a test case moved to `dev` by editing `case.json` without `used_for_tuning` → not refused; the replay
   report counts it under dev (current split governs), the others under test; dev and test shown apart.
Cleanup: `tmp_path`.

## SC-18 — dry runs write nothing
Requirement IDs: FR-28, FR-30
Environment: FX-SYN; FX-CAP.
Actions/checkpoints:
1. Capture `run(..., dry_run=True, repeat=2, capture_stages=True)` (capture explicitly requested) → echo reports cases,
   repeats, stages to capture and model calls; CH-3's lines still present unchanged, capture lines after them; C-TREE
   unchanged; zero requests.
1a. Capture `run(..., dry_run=True)` with no `capture_stages`/`vision_only`, with and without
   `formats=["v7-lines","spans"]`, using CH-3's recording settings (default `repeat` (1), no `compare_schema`,
   `config_for(local_model)`, echo port-masked by `stage_replay_fixtures`' PORT rule) → echo lines equal
   `ch3.json["plain"]` / `ch3.json["formats"]` exactly (same lines, same order, nothing appended); C-TREE unchanged;
   zero requests.
2. Vision-only capture dry run (`vision_only=True`, no `capture_stages`) → capture lines printed; zero chat calls
   reported.
3. For each replay stage (`parser`, `pdf`, `shared_page`, `engine`, `handoff`, `reasoning`) `dry_run=True` → echo reports
   cases, repeats, candidate variants, stages to recompute, artifacts missing, incompatible and not applicable (with an
   FX-CAP copy holding 1 missing, 1 incompatible → `1` and `1`; `not applicable` = the text-PDF pages for `parser`, the
   photo pages for `pdf`), and model calls: `0` vision calls for every stage; `0` calls of any kind for code
   stages; for `reasoning`, (cases − incompatible cases) × repeats × candidates chat calls (one attempt each; rescues
   not predicted).
4. C-TREE unchanged and C-REQ empty after all dry runs.
Cleanup: `tmp_path`.

## SC-19 — the app and existing evals are unchanged
Requirement IDs: Invariants (App unchanged), FR-03, Non-goals
Environment: current HEAD after the feature.
Actions/checkpoints:
1. `tests/test_reading_stages_unchanged.py` passes with no edit to it or its baselines (`git diff --stat` of
   `tests/test_reading_stages_unchanged.py tests/reading_stages_baseline.py tests/reading_stages_data/` empty).
2. `tests/test_evals.py` and `tests/test_eval_tasks.py` pass; any edit to them is additive only (new tests), no changed
   assertion (diff reviewed: no removed or modified `assert` line).
3. `evals/decision.py` unchanged (`git diff` empty); task suite unchanged except shared graders.
4. Any `src/home_manager` diff is limited to the behaviour-neutral hook the plan names; 1 still passes.
5. Full suite `python -m pytest -q` passes.
Cleanup: none.

## SC-20 — replay repeatability, interruption and chaining
Requirement IDs: FR-09, FR-11, Errors section ("interrupted", "twice", "replay of a replay")
Environment: FX-CAP B on FX-SUB; parser patch as SC-05.
Actions/checkpoints:
1. Parser replay of B twice → two distinct replay folders; their `stages/` artifacts byte-equal; `results.jsonl` equal
   after stripping run id/timestamps/latency.
2. Interrupted replay (patched to raise `KeyboardInterrupt` after the first case) → replay folder with
   `finished_at: null`; a later capture/replay does not use it as its previous run (`previous_run` skips it); a new
   replay creates a new folder, never appends.
3. Replay of a replay R1 (parser) at stage `engine` → `replay_of` = R1's id; the shared page artifacts used are R1's
   (shown by a parser patch active only for R1 whose effect reaches the engine replay's counts); C-BASE(B) and
   C-BASE(R1) unchanged.
4. Parser replay R3 of R1 (R1 holds no raw replies) → raw replies are read from B through `replay_of`; results equal
   R1's for every case (same code). Then, on a fresh copy with one case's raw reply deleted from B, the same replay →
   that case `missing: not_in_chain`, not scored; the rest scored.
5. Replay of a replay folder without `stages/` → refused (C-REFUSE).
6. Replay of the interrupted folder from .2 → refused (unfinished baseline, FR-09).
Cleanup: `tmp_path`.

## SC-21 — a replay case that raises
Requirement IDs: Errors section, FR-25
Environment: FX-CAP B on FX-SUB.
1. A patched recomputed stage raising `RuntimeError("PRIVATE-…")` on one case → that case's line `error` with
   `{"error": "RuntimeError"}` only; the exception message's marker appears nowhere in `results.jsonl`, `report.md` or `summary.json`; other
   cases scored; the case's later stages are `missing: not_produced` in the replay's `stages.json`.
Cleanup: `tmp_path`.

## SC-22 — replay uses the same guard
Environment: FX-CAP B on FX-SUB; guard on only in .2.
Requirement IDs: FR-07, Invariants ("What leaves the machine")
1. Reasoning replay with `base_url` on a non-loopback host or the relay → refused by `check_server` before any request
   (as `test_the_guard_refuses_remote_servers_the_gpu_relay_and_role_aliases`), C-TREE unchanged.
2. Replay with `network_guard=True` installs `install_network_guard` (a non-loopback socket attempt inside the replay
   raises `GuardError`).
Cleanup: `tmp_path`.

## SC-23 — private-run acknowledgement (was R1-1, R1-2)
Requirement IDs: FR-31
Environment: FX-DON with FX-MARK seeded (replies, tag, corpus path, model id); capture with `--capture-stages` → run D.
Actions/checkpoints:
1. The capture's own stdout/stderr pass C-OUT (counts, stage names, reasons and run ids only).
2. `python -m evals.replay` on D at `parser` without the acknowledgement flag → C-REFUSE; the message names the flag.
3. Same with the flag → runs; replay folder written; stdout/stderr pass C-OUT (no case id either).
4. Control: a replay on FX-SYN needs no flag.
Cleanup: `tmp_path`.

## SC-24 — withdrawal waits for a recent unfinished run (was R2-1, R2-2)
Requirement IDs: FR-32
Environment: FX-DON with a capture run whose `run.json` is edited to `finished_at: null`.
Actions/checkpoints:
1. `started_at` 59 minutes ago → `withdraw(corpus, "donor-a")` refused (C-REFUSE); no pending entry written; donor not
   withdrawn.
2. Clock patched so `started_at` is exactly 60 minutes ago → proceeds; that run's `donor-a` stage folders and lines are
   deleted like any other run's.
3. `started_at` 61 minutes ago on a fresh copy → proceeds.
4. A run with `finished_at` set and `started_at` 1 minute ago → proceeds (only unfinished runs block).
Cleanup: `tmp_path`.

## SC-25 — dry-run disk estimate (was R3-1)
Requirement IDs: FR-33
Environment: FX-SUB with no prior run; then FX-CAP B on FX-SUB.
Actions/checkpoints:
1. Capture `dry_run=True, capture_stages=True`, no prior capture → artifact count = variants × cases × repeats × pages × stages written
   (computed in the test from FX-SUB's page counts and the capture's stage list); size reads "size unknown".
2. After B exists: capture dry run with `capture_stages=True` → size = Σ over stages of (B's mean file size for that stage × that stage's count),
   computed in the test from B's files.
3. Parser replay dry run on B → count covers only recomputed stages (parser, shared page, engine, handoff); size from B's
   means for those stages.
4. C-TREE unchanged after every dry run; no file under any `results/` removed (no pruning).
Cleanup: `tmp_path`.

## SC-26 — test-split notice (was R4-1, R4-2)
Requirement IDs: FR-34
Environment: FX-CAP B on FX-SUB with `split="all"`, holding T test cases and D ≥ 1 dev cases.
Actions/checkpoints:
1. `replay(corpus, B, "parser")` → stdout holds "T test cases included" with T exact.
2. `report.md` holds the sentence "Test cases inspected here count as tuning if you change code from them."
3. Every `case.json` byte-identical before and after (no automatic flag).
4. A replay over dev cases only → no notice line, no sentence.
Cleanup: `tmp_path`.

## SC-27 — only plain labels reach the summary (was R5-1)
Requirement IDs: FR-35, FR-25
Environment: FX-CAP B on FX-SUB; one case's `stages.json` edited to carry a reasoning identity `C:\PRIVATE-PATH\model x`
and transform values `[[0.5, 0, 123.456], …]`; a candidate model id with a space.
Actions/checkpoints:
1. `rebuild(corpus, B)` → `check_summary` passes; neither the path, the spaced id nor any transform number is in
   `summary.json`; `unlabelled` appears where a label was not plain.
2. With `stages.json` holding bogus sampling/preprocessing values → `summary.json` byte-identical to step 1 (`rebuild` does
   not read them).
Cleanup: `tmp_path`.

## SC-28 — nothing written outside the run folder (was CK-PRIV.2)
Requirement IDs: FR-36, Invariant "No artifact in the repo"
Environment: FX-SUB; a symlink to its root created inside a temporary copy of the repo tree (or, where the plan exposes
the repository root as a parameter, a `tmp_path` folder passed as that root); a capture run whose `stages/<enc(v)>/<case>`
folder is replaced by a symlink to `tmp_path/outside`.
Actions/checkpoints:
1. Capture and replay through the in-repo path → refused before writing (C-REFUSE).
2. Replay into a baseline copy whose destination `stages/` subfolder is a symlink to `tmp_path/outside` → `tmp_path/outside`
   stays empty; the artifact is `missing: write_failed`; grades unchanged.
3. On Windows only (skipped elsewhere): the corpus path given in other letter case is treated as the same path.
4. A copy of FX-SYN (marked) at `<repo root>/.runtime/synthetic-corpus` (the repository root passed as a `tmp_path`
   parameter, see Environment) → capture and replay succeed; every new file is under that corpus's `results/<run_id>/`;
   nothing else under the root changes.
5. The same marked copy at a tracked-style in-repo path (`<repo root>/tests/synthetic-corpus`, outside `.runtime/`) →
   capture and replay refused before writing (C-REFUSE); the folder's tree is unchanged.
6. A copy of FX-DON (unmarked) at `<repo root>/tests/donated-corpus` and at `<repo root>/.runtime/donated-corpus` →
   both refused before writing (C-REFUSE); trees unchanged.
7. The marked copy of step 4 with its `results/` replaced by a symlink to `<repo root>/tests/out` → refused before writing;
   `<repo root>/tests/out` stays empty.
8. The real checkout: `git check-ignore -q .runtime/synthetic-corpus` succeeds (the documented location is ignored, so
   step 4's artifacts can never be committed).
Cleanup: `tmp_path`; remove symlinks.

## CK-MARK — the synthetic marker
1. `evals.synthetic.create` writes the marker in `corpus.json`; `intake init` does not.
2. No other code path writes it: static grep of `evals/` for the marker key finds writes only in `evals/synthetic.py`.
3. A corpus created before the feature (no marker, donor `synthetic` cases) does not capture without the flag (= SC-02.5).

## CK-TRUTH — truth files
1. Writing truth files changes no existing case id, original bytes or `answers.json` bytes (CH-4).
2. `receipt_layout` task cases have no truth file in the documents corpus; `python -m evals.tasks` unchanged.

## CK-PRIV — artifacts stay in the run folder
1. After SC-01, SC-05, SC-06: every new file written by capture/replay is under `<corpus>/results/`; `git status --porcelain`
   of the repo shows no new untracked file outside `tests/`-owned fixtures (CK-REPO).
2. The write boundary is SC-28.
3. Terminal output of capture and replay on FX-SUB with FX-MARK holds no marker (text, path); on unmarked corpora the
   stricter C-OUT applies (SC-23).

## CK-DOCS — documentation
Requirement IDs: FR-29
1. `docs/evals.md` has a section covering capture, replay, the scorecard, the where-to-look list, the new summary keys,
   the synthetic marker, the private-run acknowledgement and "one capture, replay or withdrawal at a time per corpus"
   (headings checked by name once the plan fixes them).
2. `evals/README.md` lists the capture flag and the replay command.
3. Every `docs/<doc>.md "Heading"` citation in new `evals/` code resolves to an existing heading (scan).
4. `docs/open-work.md` item 2 removed at the end; this is checked at validation, not by a unit test, because the file
   currently holds the user's uncommitted edits.

## Failure, retry and duplicate variants (summary)
| Variant | Where |
|---|---|
| Artifact write failure, too large, not produced, index write failure | SC-04, SC-04-V1 – V5 |
| Case raises during capture / replay | SC-01-V2, SC-21 |
| Reasoning rescue attempt | SC-01-V1 |
| Missing / incompatible artifact | SC-07, SC-06-V1/V2 |
| Refusals (path, library, no stages, unfinished, withdrawn, tuned, remote server, private ack, synthetic marker, write boundary) | SC-08, SC-17, SC-22, SC-13.4, SC-23, SC-03, SC-28 |
| Duplicate replay (twice), replay of replay | SC-20.1, SC-20.3 |
| Interrupted replay (restart mid-operation) | SC-20.2, SC-20.6 |
| Withdrawal deletion failure and retry | SC-16-V1, SC-16-V3 |
| Duplicate intake into synthetic corpus | SC-03 |
| Concurrent access | Withdrawal vs. a recent unfinished run: SC-24. Nothing else is guaranteed (spec G-18), so nothing else is tested. |

## Traceability
| Requirement | Scenarios / checks | Test file (proposed) |
|---|---|---|
| FR-01 | SC-01.2 – .7, SC-01-V1, V3, V5 | test_stage_replay_capture.py |
| FR-02 | SC-01.2, .8 (C-IDX, C-NOTEXT), SC-15, SC-17-V1 | test_stage_replay_capture.py, test_stage_replay_privacy.py |
| FR-03 | SC-01.1, SC-02.1 – .4, CH-1 | test_stage_replay_capture.py |
| FR-04 | SC-02.5, SC-03, SC-03-V1, V2, CK-MARK | test_stage_replay_privacy.py |
| FR-05 | SC-04, SC-04-V1 – V5, SC-28.2 | test_stage_replay_capture.py |
| FR-06 | SC-05, SC-06, SC-11.4 – .6, .8 | test_stage_replay_replay.py |
| FR-07 | SC-05.4, SC-06.1, SC-11.4, SC-22 | test_stage_replay_replay.py |
| FR-08 | SC-06.2, SC-06-V1, V2, SC-07 | test_stage_replay_replay.py |
| FR-09 | SC-08, SC-11.8, SC-20.5, .6 | test_stage_replay_replay.py |
| FR-10 | SC-07, SC-05.3, SC-11.8 | test_stage_replay_replay.py |
| FR-11 | SC-05.2, .3, .6, SC-06.5, SC-20 | test_stage_replay_replay.py |
| FR-12 | SC-01.2, .9 | test_stage_replay_capture.py |
| FR-13 | SC-09 | test_stage_replay_measures.py |
| FR-14 | SC-10.3 – .5 | test_stage_replay_measures.py |
| FR-15 | SC-10.1, .2, CK-TRUTH, CH-4 | test_stage_replay_measures.py |
| FR-16 | SC-11.2, .3, .7 | test_stage_replay_measures.py |
| FR-17 | SC-12.1, .3, .4, CH-2 | test_stage_replay_measures.py |
| FR-18 | SC-12.2, .5, SC-12-V1 | test_stage_replay_measures.py |
| FR-19 | SC-11.1, .4 – .6, SC-11-V1, SC-14.2 | test_stage_replay_measures.py |
| FR-20 | SC-13 | test_stage_replay_measures.py |
| FR-21 | SC-05.3, .5, SC-17.3 | test_stage_replay_replay.py |
| FR-22 | SC-10.3, .5 – .7 | test_stage_replay_measures.py |
| FR-23 | SC-14, SC-11-V1 | test_stage_replay_measures.py |
| FR-24 | SC-06.3, SC-06-V3 | test_stage_replay_replay.py |
| FR-25 | SC-15, SC-07.2, SC-14.5, SC-21, SC-27 | test_stage_replay_privacy.py |
| FR-26 | SC-16 | test_stage_replay_privacy.py |
| FR-27 | SC-17 | test_stage_replay_replay.py |
| FR-28 | SC-18 | test_stage_replay_capture.py, test_stage_replay_replay.py |
| FR-29 | CK-DOCS | test_stage_replay_docs.py + validation |
| FR-30 | SC-01-V4, SC-12-V1, SC-18.2 | test_stage_replay_capture.py |
| FR-31 | SC-23, CK-PRIV.3 | test_stage_replay_privacy.py |
| FR-32 | SC-24 | test_stage_replay_privacy.py |
| FR-33 | SC-25 | test_stage_replay_replay.py |
| FR-34 | SC-26 | test_stage_replay_replay.py |
| FR-35 | SC-27 | test_stage_replay_privacy.py |
| FR-36 | SC-28, CK-PRIV.1 | test_stage_replay_privacy.py |
| Invariants | SC-19, CK-PRIV, SC-22, SC-28 | full suite |
| Errors section | SC-20, SC-21, SC-24 | test_stage_replay_replay.py, test_stage_replay_privacy.py |

## Gaps
None open. Round 1's G-1 – G-18 are settled in `spec.md` "Gap resolutions"; the "Round-2 changes" table above maps each
to the rows it changed.

### Untestable / flagged acceptance criteria
- FR-29 "`docs/open-work.md` item 2 is removed" can only be checked at validation (the user has uncommitted edits there).
- SC-28.3 (case-insensitive paths) runs on Windows only; on Linux CI it is skipped and checked at validation on the
  developer's Windows machine.
- FR-01 "tokens when the server reports them" is tested only with the stub's `usage`. Real LM Studio behaviour isn't
  asserted.
- The FR-23 "never says a stage caused the result" check is a keyword scan; that catches the obvious wording but not
  every paraphrase.
