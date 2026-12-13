# Plan reviews: stage-replay-evals

## Pass 1 — 2026-12-06
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (route `via=subagent`, recorded as
`subagent-review-plan-1`). Verdict: REVISE (1 BLOCKER, 7 MAJOR, 7 MINOR, 1 INFO).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-01 | BLOCKER | Reader artifact from `reading_stages.raw_replies`, which returns `[]` for non-`v7-lines` variants (`write_record` re-parses with the v7 parser, `reading_stages.py:117`, and is skipped) | Fixed: P5 reads `REPLY_FILE` files from `folder_of(store, run_id)` directly; missing-unit reasons from recorded transcription attempts; SL-04 tests every format. Verified `reading_stages.py:117,147-161,187-191` |
| F-02 | MAJOR | Captured photo shared page (saved-image converter, restored tables) ≠ replay's `FormatParser.page` → spurious A/B differences | Fixed: P3 `app` page is always the app's converter on the saved reading (region slices via `saved_image_page`); P9.3 parser replay rebuilds the reading as `transcribe_preview` does and loads it with `read_result`; identity checkpoint (byte-equal artifacts, A/B all `same`) is SL-08's first, STOP test |
| F-03 | MAJOR | `report.markdown` ranks via `decide()` unless a format run → reasoning replays and known-good variants get ranked | Fixed: P8 `stage_run`/`stage_decision`; `decision_rows` drops `@known-good`; `decision.py` unchanged |
| F-04 | MAJOR | Measures in `results.jsonl` `details["stages"]` break SC-02.4 / FR-05 equality | Fixed: measures in `stage-measures.jsonl` (P3, P7), filtered by `withdraw` (P12), read by `rebuild` |
| F-05 | MAJOR | Two `-k` in one pytest command; only the last applies | Fixed: one `-k` per command throughout the slice table |
| F-06 | MAJOR | README's synthetic corpus at `.runtime\synthetic-corpus` is inside the checkout; FR-03 + FR-36 refuse it | Fixed at plan level and raised to the human: SL-12 moves the README examples outside the checkout; "Decisions for the human" says an exception would be a spec change (FR-36). Not a spec contradiction: FR-36 is explicit |
| F-07 | MAJOR | `pdf` replay through the subprocess child can't be patched; extraction defect E can't be planted at capture | Fixed: `pdf_reader.worker` in-process for replay/known-good (verified `pdf_reader.py:156`); E at capture is a fixture (FX-PDF-E, rewritten original), slice note P-E |
| F-08 | MAJOR | Allowlist entries scheduled in SL-10 but needed from SL-05 on (`check_summary` in `summary()`, `report.py:422`) | Fixed: each slice allowlists the keys it writes (P8 "Who adds which summary keys"); SL-10 only FR-35 label rules and leak tests |
| F-09 | MINOR | Resolved-path check alone misses SC-28.1's in-repo symlink | Fixed: P10 checks the given absolute path (`Corpus.given`) and the resolved one |
| F-10 | MINOR | SC-28 not in any slice command | Fixed: SL-04 (capture half), SL-08 (replay half) |
| F-11 | MINOR | `docs/open-work.md` edits are committed now (`d20e91e`); FR-29 needs item 2 removed | Fixed: SL-12 edits it with the hunk rule (P13) |
| F-12 | MINOR | Empty reasoning model reaches `check_server`/`check_connection`/`identity`; vision-only runs as previous run | Fixed: P5 filters all three and `load_models`; `previous_run` skips vision-only runs |
| F-13 | MINOR | `extra="forbid"` vs `from`; `not_applicable` listed twice | Fixed: P4 schema lists `from`; enum lists made consistent (`incompatible` as a `missing` reason in replay indexes) |
| F-14 | MINOR | Known-good mechanism under-specified | Fixed: new P9a |
| F-15 | MINOR | `organize_after_scan` must be off for capture-only seeding | Fixed: P9.4 and P9a set `organize_after_scan=False` |
| F-16 | INFO | `stage_versions` keys collide with `LABEL_KEYS`; long replay names; size | Fixed: `check_summary` walk rule for `stage_versions` first (P8); pair names failing `LABEL` refused before writing (P9.5); size already raised to the human |

Spec issues the reviewer listed, and how they are handled (none needs a spec change to proceed):
1. FR-36 vs SC-28.1: satisfiable together by checking both paths (F-09). Not a contradiction.
2. README synthetic workflow vs FR-03 + FR-36: a consequence of the approved spec, raised to the human at plan approval (F-06).
3. FR-27 "with its message" vs FR-31 "no case id": resolved in R-5 (same wording; a count instead of ids on an unmarked corpus).
4. FR-33's formula multiplies per-document stages by pages: kept exactly as specified, labelled "artifact units" (P11).

## Pass 2 — 2026-12-06
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as
`subagent-review-plan-2`). Verdict: REVISE (0 BLOCKER, 4 MAJOR, 5 MINOR, 3 INFO). Pass-1 F-01 – F-06, F-09 – F-15
confirmed fixed; F-07, F-08, F-16 partly (carried into N-01, N-02). No spec defect found.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| N-01 | MAJOR | `pdf_reader.worker` writes `pages.json`, not `result.json`; `complete_pdf` builds the `PDFResult` and transcribes scanned pages | Fixed: P9.3 runs `worker` in-process, drops `vision_model` entries, calls the app's `complete_pdf` (no `transcribe` with text pages only), merges the chain's scanned pages; SC-11.4's E patch wraps `worker`. Verified `pdf_reader.py:69-118,156` |
| N-02 | MAJOR | `stage_versions` written in SL-08 but its `check_summary` rule only in SL-10 | Fixed: rule and `STAGE_VERSION_LABELS` move to SL-08; SL-10 keeps only `unlabelled` and leak tests |
| N-03 | MAJOR | Rebuild defined only for image readings; scanned-PDF pages built by `complete_pdf`, groups by `combine_pages`; frame size without `prepared.json` | Fixed: P9.3 rebuild per reading type (image, scanned PDF page; groups cannot occur in evals → `incompatible`); frame from `preview.png`/`page-N.png`/region recorded in the index; FX-MX (text + scanned page, `write_mx1`) added to the identity checkpoint (FX-CAP-F, all four formats) |
| N-04 | MAJOR | `reading.json` form unspecified; `get()` adds `lines`/`layout_context`, strict `PDFResult` rejects them | Fixed: P5 captures the run folder's `result.json` bytes; loads go through `read_result`; seeding writes the bytes back. Verified `receipt_service.py:95-103,162-163`, `pdf_reader.py:63-66` |
| N-05 | MINOR | Vision-only `reasoning: ""` fails `check_summary` | Fixed: summary writes `null` (SL-05) |
| N-06 | MINOR | `load_fail` cases have no index → wrongly `index_write_failed` | Fixed: P5 writes a `not_produced` index for them (SL-05) |
| N-07 | MINOR | `previous_run` doesn't skip known-good runs | Fixed: P5/P8 skip `known_good` mode too |
| N-08 | MINOR | P9.2 splits on `+`, contradicting R-6 | Fixed: P9.2 uses `baseline_variant` only |
| N-09 | MINOR | Per-page engine call differs from the app's whole-document read | Fixed: engines run once over all eligible pages with the case currency; rows split by page |
| N-10 | INFO | `STATUSES` append slice mismatch | Fixed: SL-08 |
| N-11 | INFO | `too_large` can't be tied to a unit from attempts | Fixed: the app's stage record decides when present; attempts are the fallback |
| N-12 | INFO | Identity checkpoint needs a four-format capture | Fixed: FX-CAP-F named in P9.3 and the test-environment section |

## Pass 3 — 2026-12-06 (last allowed pass)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as
`subagent-review-plan-3`). Verdict: REVISE (0 BLOCKER, 1 MAJOR, 6 MINOR). N-02 – N-12 confirmed fixed; N-01 partly
(M-01). No spec defect found.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M-01 | MAJOR | `pdf` replay drops `vision_model` entries before `complete_pdf`, but `PDFResult.page_order` needs pages 1..n and `min_length=1` → scanned-first and all-scanned PDFs fail; issue merge undefined | Fixed in the plan after the pass (verified `pdf_reader.py:40,43-48,72`): full manifest through the app's `complete_pdf` with `vision.transcribe` swapped, for that call only, for a stand-in that parses the chain's kept reply (no server contact; none kept → `missing: not_in_chain`); FX-SC3 (`write_sc3`, scanned-first) added to the identity checkpoint and SC-11.8. **Not independently re-reviewed** (3-pass budget spent) |
| m-1 | MINOR | R-6 still says split on last `+` | Fixed: R-6 says `baseline_variant` only |
| m-2 | MINOR | Replay `run.json` key list misses keys `rebuild` reads | Fixed: P9.5 lists every key `summary`/`markdown` read |
| m-3 | MINOR | `mx1_reply()` is v7-lines only | Fixed: FX-MX and FX-SC3 captured with `v7-lines` only, stated |
| m-4 | MINOR | `enqueue` default identity queries the server about the vision model | Fixed: `identity=None` (verified `receipt_service.py:66-67`) |
| m-5 | MINOR | `pdf` replay of an image original | Fixed: `not_applicable` without calling `worker` |
| m-6 | MINOR | Known-good has no `reading.json` to rebuild from | Fixed: the app's `transcribe_preview` on the child's prepared folder inside the same `transcribe` swap |

Final status: **NOT READY** under the plan-feature loop rule (a MAJOR remained at the end of pass 3). M-01's fix is in
the plan but needs one more independent review pass before plan approval is requested.

## Plan update before pass 4 — spec re-approved (bundle `6cbbc1b84130…`)
FR-36 / SC-28 changed (contract SC-28.4 – .8): a marked synthetic corpus may live in the checkout under `.runtime/`.
Plan changes: spec sha updated; "Decisions for the human" now says the README's `.runtime\synthetic-corpus` stays (the
pass-1 F-06 move outside the checkout is dropped); P10 rewritten as `check_placement` (given + resolved corpus root,
marker, fixed `.runtime/` check, resolved run folder); P5, P9.1, P13, privacy section, SL-03/04/08/12 rows, a new
"SC-28 tests" slice note (SC-28.4 – .8 in SL-04/SL-08, `test_sc28_8_runtime_ignored`), coverage matrix.

## Pass 4 — 2026-12-06 (one extra pass, authorized by the human)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as
`subagent-review-plan-4`). Scope: M-01 fix, m-1 – m-6, the FR-36 update. Verdict: PASS WITH MINORS (0 BLOCKER, 0 MAJOR,
4 MINOR, 2 INFO). M-01 confirmed fixed (`complete_pdf` and `transcribe_preview` look up `transcribe` at call time,
`pdf_reader.py:72`, `vision.py:395`; stand-in uses `vision._reading`). m-1 – m-6 hold. FR-36 / SC-28 mapping matches the
spec. The reviewer could not run `gate.py check` (no `python` on PATH); the planner ran it: APPROVED `6cbbc1b84130`.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| m4-1 | MINOR | P9.3 `complete_pdf(temp, config, digest)` leaves `digest` unnamed; a wrong value fails `page_order`'s `source_hash` check | Fixed: `digest = storage.digest_file(<case original>)` (verified `pdf_reader.py:69`, `receipt_service.py:237`, `storage.py:207`) |
| m4-2 | MINOR | FX-SC3 stub replies unnamed; `sc3_replies()` makes page 3 R-BAD → no reading | Fixed: three `valid_reply("SC3-P<n>", …)`, `sc3_replies()` excluded (verified `reading_stages_fixtures.py:229,247-249,303`); "scanned-first" → "all-scanned (page 1 scanned)" (i-2) |
| m4-3 | MINOR | SC-28.7 replay half can't keep `tests/out` empty; refusal could come from a missing `run.json` | Fixed: replay baseline moved into `tests/out`, its C-TREE unchanged; .1, .4 – .7 refusals assert the P10 message |
| m4-4 | MINOR | `repo_root` default resolved → A == R; a mapped/`subst` drive symlink escapes SC-28.1 in production | Fixed: default `abspath(Path(evals.__file__).parent.parent)` unresolved, `R = realpath(A)` |
| i-1 | INFO | `-k "replay and sc28"` also matches the module name `test_stage_replay_privacy` → over-selects | Accepted: harmless superset (capture halves already pass by SL-08); the suggested `_replay_` also matches the module name |
| i-2 | INFO | FX-SC3 is all-scanned, not scanned-first | Wording fixed (with m4-2) |

Final status: **READY** for human plan approval (no BLOCKER/MAJOR after pass 4; all MINORs fixed).

## Plan update — route-back E1 from SL-02 (2026-12-06)
SL-02's P6 STOP check failed on synthetic text-PDF case `f2ecd79187d36774` (two-line heading extracted as 7 lines vs 2
printed; 29 other PDFs equal). Human decision: "Keep printed truth". Plan changes: Decisions bullet; P6 (STOP check →
`text_layer_mismatches` report with the pinned set `tests/stage_replay_data/truth/text_pdf_mismatches.json`; dependency
note: FR-19 boundary is amount lines only, heading lines have none, verified with `parse_amounts`); P7 reader and
where-to-look notes; P9a (known-good text-PDF pages differing from truth are read from truth: `pages.json` `text` and
`layout.raw_text` replaced before `complete_pdf`); R-4; SL-02/SL-09 rows; coverage matrix FR-15/19/20. Spec bundle
unchanged (`6cbbc1b84130`, APPROVED). No test-contract checkpoint conflicts found.

## Pass 5 — 2026-12-06 (amendment E1 only, one pass as instructed)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh; recorded as
`subagent-review-plan-5`). Verdict: REVISE (0 BLOCKER, 1 MAJOR, 2 MINOR, 4 INFO). No contract checkpoint becomes
impossible (SC-10.4, SC-11.1, SC-12.1, SC-13.2, SC-14, CK-TRUTH checked); substitution feasible (`PDFLayout` checks only
`raw_text` length, `pdf_layout.py:126-238`; `convert_layout` text = `layout.raw_text`, `page_converters.py:110`).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| E1-1 | MAJOR | Plan said FX-SUB/FX-PDF-E use `f2ecd…`; `Corpus.cases` sorts by id so both use `676b7e8b027d200b`; `sc13` on FX-SUB would never exercise truth substitution | Fixed (verified `evals/corpus.py:132-140`): P6 dependency note corrected; P7 note: FX-SYN adds pinned counts, FX-SUB zero, FX-PDF-E its one dropped line; SL-09 `sc13` runs on FX-SUB plus every pinned case (ids from the pin file). **Not independently re-reviewed** (one pass authorized) |
| E1-2 | MINOR | `grade_reading(expected_rows(...), lines)` signature wrong | Fixed: `grade_reading({"rows": …}, {"format": "v7-lines", "lines": [[line, None] …]})` (verified `layout_grading.py:287`) |
| E1-3 | MINOR | Pin lists only non-zero-count pages; P9a substitutes on any `splitlines()` difference | Fixed: pin lists every page the P9a comparison flags, even all-zero |
| E1-i4 | INFO | `embedded_tables` on truth lines might raise `pdf_table_ambiguous` | Fixed: R-4 makes it an SL-09 STOP |
| E1-i5 | INFO | No contract checkpoint conflict | Noted |
| E1-i6 | INFO | No leftover zero-error assumptions | Noted |
| E1-i7 | INFO | Exact pin is pdfium-build sensitive | R-4 notes a deliberate pin update may be needed on another build |

Final status: **NOT READY** — a MAJOR was found in the single authorized pass; its fix is in the plan but has not been
independently re-reviewed. One more narrow review pass (E1-1 only) is needed before plan re-approval.

## Pass 6 — 2026-12-06 (narrow re-review of E1-1 fix)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh, max_subs 0; recorded as
`subagent-review-plan-6`). Verdict: PASS WITH MINORS (0 BLOCKER, 0 MAJOR, 2 MINOR). Verified by running the WIP fixtures
on a temp synthetic corpus: FX-SUB/FX-PDF-E use `676b7e8b027d200b`; the only text-layer mismatch over all 30 PDFs is
`f2ecd79187d36774` p1 (missing 2, extra 7), equal to the planned pin; `sc13` on FX-SUB + pinned ids exercises P9a's
substitution branch.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| E1-r1 | MINOR | P6 still called `f2ecd…` "the first aligned bank statement" (it is third in case order) | Fixed by orchestrator (plan.md:264) |
| E1-r2 | MINOR | P7 reader measure still used the old `grade_reading(expected_rows(...), …)` signature | Fixed by orchestrator: `grade_reading({"rows": expected_rows(truth page)}, …)` (plan.md:291) |

Final status: **READY** for plan re-approval.

## Plan update — route-back E2 from SL-05 (2026-12-06)
SL-05 stopped (SL05-E1): appending capture dry-run lines (FR-28/FR-33) to every synthetic dry run breaks the exact-output
assertions at `tests/test_evals.py:1338` and `:1345`, which SC-19 forbids changing. Human decision: "Only when flagged" —
the capture dry-run report is printed only when capture is explicitly requested (`--capture-stages`/`capture_stages=True`
or `--vision-only`/`vision_only=True`); an unflagged synthetic dry run prints exactly CH-3's lines; actual synthetic
capture stays implied (FR-03 unchanged); replay dry runs unchanged. Changes: spec FR-28, FR-33 (and its test text),
SC-18 and SC-25 rows; contract SC-18.1 and SC-25.1 – .2 pass `capture_stages=True`, new SC-18.1a (unflagged dry run with
and without `formats` equals CH-3 exactly), SC-18.2 states `vision_only=True` alone prints capture lines; plan
where-to-look dry-run note, Capture interface bullet, P11, SL-05 row, SL-04 slice note. Spec bundle changes, so spec and
plan need re-approval. Not independently re-reviewed.

## Pass 7 — 2026-12-07 (narrow review of E2 amendment)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose` (fresh, max_subs 0; recorded as
`subagent-review-plan-7`). Verdict: PASS WITH MINORS (0 BLOCKER, 0 MAJOR, 3 MINOR, 2 INFO). Spec, contract and plan
agree; SC-18.1a passable against `ch3.json` "plain" and "formats"; existing `test_evals.py` assertions unaffected.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| E2-1 | MINOR | SC-18.1a did not pin CH-3's recording settings | Fixed by orchestrator in test-contract SC-18.1a |
| E2-2 | MINOR | SL-05 `-k` filter might miss SC-18 tests | Fixed: filter adds `sc18`; SC-18 test names contain `sc18` |
| E2-3 | MINOR | Plan/progress record old spec hash | Fixed at re-approval |
| E2-4 | INFO | FR-28 traceability row listed replay file only | Fixed: capture.py, replay.py |
| E2-5 | INFO | Docs could note disk estimate needs `--dry-run --capture-stages` | For SL-12 (passed in its brief) |

Final status: **READY** for spec and plan re-approval.

## Plan update — route-back E3 from code review round 1 (2026-12-13)
Codex review (gpt-6.1-sol) INFO items escalated to the human: complementary disclosure in the new summary counts, and FR-09
naming only `pdf` replay as an original-read exception while P9.4's reasoning replay copies the original. Human: "Amend spec
now" and "Amend FR-09". Spec FR-09/FR-25/SC-15/G-8 and a decisions entry, contract SC-15.4/.6 and SC-08.9, plan decision
bullet, P8 summary rule, P9.4 note, new slice SL-15, traceability and final verification amended.

## Pass 8 — 2026-12-13 (narrow review of E3 amendment; subagent-review-plan-8, claude-opus-5-5)
Verdict REVISE. M1 `shadow` measures share one denominator (group the whole object); M2 replay run's `runs` minus `replay`
reveals `replayed`, and non-replay statuses were raw ints (group `status`+`replay`, every cell a count cell); M3 new cells
derivable from pre-existing exact counts not named (named, sent to open-work, claim narrowed to "its own group"); M4 SL-15
missed summary-shape tests in capture/measures/replay files (added, whole-file regression). m1 final verification "After
SL-15"; m2 one-exception wording in G-8 and docs lines named; m3 SC-08.9 environment; m4 exact JSON in SC-15.4. All applied.

## Pass 9 — 2026-12-13 (narrow re-review of pass-8 fixes; same reviewer)
Verdict REVISE on one item only: the m3 fix had named "a code-stage replay given a reasoning config", which the code refuses
(`evals/replay.py:187`) and FR-07 forbids. Removed from FR-09, SC-08.9 and P9.4 using the reviewer's exact wording; every
other pass-8 fix confirmed correct. Spec hash recomputed on plan line 3.
