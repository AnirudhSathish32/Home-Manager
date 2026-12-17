# Donate raw replies — implementation plan
Spec: specs/donate-raw-replies/spec.md (+ specs/donate-raw-replies/test-contract.md)
Spec sha256: 4aa2b626ef55828c3bac914050e8f7e98b28014a2fb07f6a1f019ed6ab2313ee
Review-Risk: HIGH
Review-Risk-Rationale: it moves private model output off the device in the donation zip, changes the public donation
bundle and corpus `case.json` contracts, adds intake validation of untrusted files, and adds an eval mode that rebuilds
readings without a vision model; a mistake leaks a reply past a redaction or mis-scores a run.

<!-- Approval lives in approvals/donate-raw-replies.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/donate-raw-replies/progress.yaml, never in this file. -->

## Decisions for the human at plan approval
- **HD-1 Editing the approved `specs/reading-stages/spec.md`.** You asked that the plan update that spec to say the
  donation file is the one allowed carrier of raw replies. Any edit changes its hash, so
  `gate.py check --feature reading-stages --stage spec` (and, through it, that feature's plan and implementation approvals)
  turn stale. *Plan default (SL-09):* add one short amendment note at each of the three places the spec cites (`:26-27`,
  `:218`, `:231`). Each note points to `specs/donate-raw-replies/spec.md`, and nothing else in the file changes. You then
  re-approve the reading-stages spec in your own terminal (`gate.py approve --feature reading-stages --stage spec`). The
  alternative is to leave that file as approved and rely on this spec's "Amends:" header plus the docs. If you choose it,
  SL-09 skips step 5.
- **HD-2 Size.** 16 FRs and 10 slices, above the plan-feature guide (~10 FRs / ~5 slices). The spec is approved as one
  bundle, so the plan keeps it whole in two groups, each of which leaves the suite green:
  - **A, the app:** SL-01 – SL-06.
  - **B, the corpus and eval:** SL-07 – SL-08b, with SL-09 docs.

  If you prefer split approvals, those are the boundaries. Splitting would need a re-spec, so this is not recommended.
- **HD-3 One new `summary.json` key (spec conflict).** FR-14 requires the stage state `not_run: no_donated_reading`.
  Every stage reason is an allowlisted key of `summary.json` (`evals/report.py:594`, `:427-429`), so this adds the key
  `no_donated_reading`. That contradicts the spec's non-goal of "any new key in `summary.json`" (`spec.md:60`) and
  FR-14's "no new key".
  - *Plan default:* accept this one label key. It is a fixed word, not data, so the summary allowlist's privacy
    property holds. SL-08b's test pins that it is the only addition.
  - *Alternative:* keep `no_donated_reading` cases out of the summary's `stages` counts. They would still be in
    `results.jsonl` and `report.md`, which needs a special case in `stage_summary` and `allowed_keys`.
  - Either way, confirm it at plan approval. If you want neither, the spec has to be amended.
- Nothing else waits on the human. G-1 – G-11 are settled in the spec and planned as written (see "Contract expectations
  that follow a gap resolution").

## Verified repository integration points
Read on HEAD `790743e` (all paths are relative to the repo).
- **Kept replies.**
  - `src/home_manager/documents/reading_stages.py` has the following:
    - `REPLY_FILE` (:34), `reply_name` (:38), `RAW_REPLY_LIMIT` 1 MiB (:29).
    - `ReplyKeeper.keep` (:64-81) writes `raw-reply-page-N[-region-M]-main|rescue.txt` and records `prompt_version` as
      `READING_FORMATS[active_format()]`.
    - `build_record` (:132-144): a PDF `embedded_text` page gets `path:"pdf"` with no `image_reader`; every other page and
      region gets an `image_reader` stage with `raw_reply {status, reason?, file?, bytes?}`.
    - `record()` (:170-184) returns None for a missing, oversize, unparsable or mismatched record. `raw_replies()` (:187-201)
      skips non-`kept` entries and does not compare sizes (G-11).
- **Static guards that this feature touches.**
  - `tests/test_reading_stages_leaks.py:241-247` asserts that the set of `reading_stages` functions calling
    `read_bytes`/`read_text`/`open` is exactly `{write_record, record, raw_replies}`. **Adding a reply reader changes that
    set (SL-03 edits this one assertion).**
  - `:220-238`: no static page refers to `raw-reply`/`raw_replies`/`reading_stages`, and no module outside `reading_stages`
    uses `raw_replies`/`record`. Both stay true.
  - `tests/test_reading_stages_static.py:285`: `donations.py` reads no `.layout`. It stays true.
- **Run options.**
  - `receipt_service.enqueue` (:47-81) stores `{"clockwise_rotation", "vision", "pages"?}` in `parse_runs.options_json`.
    `pages` exists only for combined image documents (`:63`, `pages = None if is_pdf …`), and those are refused for
    donation (`donations.py:144-145`). So a PDF reading always covers every page. SC-03-V2 cannot be reached through the app
    and is tested at function level (below).
  - The PDF reader ignores the rotation argument (`pdf_reader.py:69-110`; `complete_pdf` takes no rotation), which is why
    G-6 sets 0.
  - Vision images are named `preview.png`, `region-R.png` (`vision.py:458`), `page-N.png` and `page-N-region-R.png`
    (`pdf_reader.py:90`).
- **Export** (`src/home_manager/documents/donations.py`).
  - `export` (:743-814) validates every row before writing, then writes the following inside one
    `zipfile.ZipFile(path,"w")`:
    - per case: `original.*`, `answers.json`, `proposal.json`;
    - then `manifest.json`, last.
  - A failure unlinks the zip (:806-808). The return value is `{bundle_id, name, cases, bytes}`.
  - `original(row)` returns `(bytes, suffix, redacted)` with `redacted = bool(boxes)` (:816-834).
  - The check row holds `extraction_run_id`; `extraction_runs.parse_run_id` names the reading (:194, :316).
  - The API `POST /api/donations/bundles` returns `export(...)` as-is (`app/api.py:1415-1418`).
- **Donate page.**
  - `index.html:833`: the list paragraph.
  - `index.html:861`: the hint under `#donate-clear-boxes`.
  - `donate.js:155`: the notice.
- **Intake and corpus.**
  - `evals/intake.py add` (:48-110) validates every case into `staged` before any write. Unknown members are ignored.
  - `list` prints a fixed-width line with an optional `  tuned` (:320-323).
  - `withdraw` (:235-282) deletes `stages/*/<case_id>`, drops `results.jsonl`/`outputs.jsonl`/`stage-measures.jsonl` lines,
    rebuilds reports and deletes the donor folder. Donated replies inside the case folder go with it, so no code change
    is needed for FR-13.
  - `evals/corpus.py` `CaseInfo` is `extra="forbid"` (:35-53).
- **Eval.**
  - `evals/run.py run()` (:785-958) refuses before any write: known-good checks (:798-802), capture (:804), names (:818),
    placement before `mkdir` (:866-868). Known-good variants are renamed `+ "@known-good"` with `vision ""` (:811-814).
    `capture.mode` (:874).
  - `pipeline()` (:664-704) configures no vision model for a seed, then calls `seed.publish` and the app's extraction.
    Exceptions per case become `status "error"` (:910-911).
  - `evals/stages/seed.py`:
    - `prepare(manager, document, config, rotation)` (:48-60) and `publish` (:63-69, which raises `SeedRefused`);
    - `KnownGood.publish` (:126-141) uses `ReplyKeeper` + `write_record`;
    - the `truth_vision` stand-in (:96-116) refuses regions and always answers `main`.
  - `evals/stages/recompute.py`: `reading_of((attempt, text), fmt)` (:77-80) is the app's parse of one kept reply.
    `replayed_vision` (:165-182) is a region-aware stand-in, but its pattern misses `preview.png`/`region-R.png`.
  - `evals/stages/capture.py find_replies` (:217-236) copies the throwaway run folder's kept replies to
    `reader/page-<p>[-region-<r>]-<attempt>.txt`.
  - `evals/stages/index.py`: `NOT_RUN_REASONS` (:20), `MISSING_REASONS` (:22), `MODES` (:23).
  - `evals/report.py`:
    - `NOT_COMPARED_MODES` (:236), `previous_run` (:252-266);
    - `known_good_name`/`known_good_run` (:744-753), `decision_rows` skip (:775);
    - summary `vision: None` (:514), `STATUSES` incl. `not_scored` (:39-40), `allowed_keys`/`check_summary` (:581-602).
  - `evals/replay.py` prints "N test cases included" (:238) and needs `--private` on a donated corpus (:198-200).
- **Tests to reuse.**
  - `tests/donation_fixtures.py record_receipt` feeds the vision stub `vision_answer(...)`. Marked replies need a fixture
    variant.
  - `tests/reading_stages_fixtures.py`: `main_reply`, `rescue_reply`, `BAD_REPLY`, `shadow`, `write_mx1`,
    `chunked_model`, `stripped`.
  - `tests/test_reading_stages_retention.py`: `database_values` :125, `make_backup` :203, `share_entries` :257,
    `read_sealed` :296, the `leaking` double :239.
  - `tests/stage_replay_fixtures.py recording_model` (:387-425) is the C-REQ request log.
  - `tests/test_evals.py AlwaysTest` (:268).
  - Browser tests are opt-in (`RUN_BROWSER_TESTS=1` / `--browser`).
- **Existing tests whose exact expectations change by design.**
  - `tests/test_donations.py:72` asserts the exact member set of a photo export, which now gains
    `raw-replies/page-1-main.txt`.
  - `tests/test_stage_replay_docs.py:168` asserts that `4. **`donate-raw-replies`.**` is still in `docs/open-work.md`,
    which FR-08 drops.

  These are the only pre-authorised edits to existing tests. They are listed per slice.
- **Amendment E1 (human, 2026-12-16: "amend and reapprove").** The reading-stages guard
  `tests/test_reading_stages_static.py::test_ck_static_5` fails for any test file that exists at `b98b017` and is not in
  its `EDITED_TESTS`. `tests/test_donations.py` (SL-04) and `tests/test_donate_browser.py` (SL-05) exist there;
  `tests/test_stage_replay_docs.py` and `tests/test_reading_stages_leaks.py` do not. So the guard gains two strict
  entries, in the style of the eval-model-servers FR-20 entry: `tests/test_donations.py`, where exactly one line changes
  (the member-set assertion at :72) and it may only gain the `raw-replies/page-1-main.txt` member; and
  `tests/test_donate_browser.py`, additions only (no base line removed). Each entry's reason names donate-raw-replies E1.
  The SL-04 fix worker adds both entries; nothing else in the guard changes.
- **Amendment E2 (human, 2026-12-16: "amend and reapprove for both items").** HD-3's one new allowlisted key breaks
  `tests/test_eval_model_servers_report.py::test_sc23_4`, which pins `sorted(allowed_keys()) == CH6["allowed_keys"]`
  (new since `b98b017`, so the reading-stages guard does not apply). The SL-08b fix worker (1) changes that one
  assertion to "CH6's keys plus exactly `no_donated_reading`", still strict, and nothing else in the file; and (2) makes
  `evals/stages/estimate.py`'s dry-run estimate count 0 vision calls for a `--donated-readings` run (the mode names, loads
  and calls no vision model), with a test in `tests/test_donate_raw_replies_eval.py`.
- **Amendment E3 (human, 2026-12-17: "amend and reapprove … e3").** The final full suite found a second exact pin of the
  allowlist, `tests/test_spotting_stages.py::test_sc18_2` (`set(allowed_keys()) == set(ch6["allowed_keys"])`). A fix worker
  first greps every test for exact pins of `allowed_keys()`, then changes each such assertion, and nothing else in those
  files, to "the pinned keys plus exactly `no_donated_reading`". The human-requested FIX-CITATIONS follow-up
  (`26cfda8`: nine stale `docs/<doc>.md "Heading"` citations retargeted in comments, the stale set in
  `tests/test_donate_raw_replies_docs.py` emptied, and citation-only `EDITED_TESTS` entries in
  `tests/test_reading_stages_static.py`) is part of this feature's change set.

## Architecture, contracts, data flow and decisions
**P1. One reader of the run folder, `reading_stages.donation_replies` (FR-02, FR-03, FR-05, G-1, G-2, G-11).** New code
in `reading_stages.py`:
```python
def read_reply_file(path) -> bytes            # the one read of a donated reply; monkeypatch point for `unreadable`
def donation_replies(store, run_id, result) -> Donated
@dataclass class DonatedReply: page:int; region:int|None; attempt:str; prompt_version:str; data:bytes
    name -> "page-<p>[-region-<r>]-<attempt>.txt"   # the bundle/capture name (FR-04)
@dataclass class Donated: replies:list[DonatedReply] | None; reason:str|None   # exactly one is set
```
- `result` is the parse run's `result_json` dict, passed in by the caller. `donation_replies` never raises. Steps:
  1. **Expected units**, from `read_result(result)`:
     - For a `PDFResult`, each page whose `method != "embedded_text"` gives one unit per region, or `(page, None)`.
     - For a `ReceiptResult`, page 1 gives one unit per region, or `(1, None)`.
     - No units means `text_only`. This is decided from the reading, not the record, so a text PDF with no record is
       `text_only` (G-2).
  2. `record(store, run_id)`. If it returns None, the reason is `no_record`.
  3. For **every** expected unit, with no short-circuit so precedence is exact, the unit is `incomplete` when any of
     these holds:
     - no `image_reader` entry for (page, region);
     - `raw_reply.status != "kept"`;
     - `file` is not `REPLY_FILE`-shaped, or is not equal to `reply_name(page, region, attempt)`;
     - the record's `bytes` > `RAW_REPLY_LIMIT`;
     - the file is absent, or not a regular file;
     - `stat().st_size != bytes`, or > `RAW_REPLY_LIMIT`;
     - the bytes read are not the record's length;
     - the data is not valid UTF-8 (G-1).

     A unit is `unreadable` when `read_reply_file` raises `OSError`.
  4. An `image_reader` entry for a unit that is not expected (a record that disagrees with the reading) is
     `incomplete`.
  5. The result is the first reason found in the order `unreadable` > `incomplete` (G-2), else every reply, sorted by
     `(page, region or 0)`.
  6. Any other exception (for example `read_result` failing) is `unreadable`. The log line is
     `log.warning("raw reply not donated run=%s error=%s", run_id, type(exc).__name__)`: the run id and exception class
     only, never a path past the run id and never any text.
- `raw_replies()` is unchanged (G-11: existing callers keep their behaviour).
- The leak guard's expected set becomes `{write_record, record, raw_replies, read_reply_file}`. Its "one read" assertion
  stays for `raw_replies` and gains the same assertion for `read_reply_file`. This satisfies CK-STATIC.2: the new
  function is the only other reader.

**P2. Export (`donations.py`; FR-01, FR-04, FR-05, FR-06, FR-10).** Inside the existing `with zipfile.ZipFile` loop, per
row:
1. Call `original(row)` as today.
2. Write `original.*`, `answers.json` and `proposal.json` as today.
3. If `redacted`, set `raw = {"status":"left_out","reason":"redacted"}`; `reading_stages` is never called (redaction
   wins, decided on the same `boxes` in the same call).
4. Otherwise, look up `parse_run_id, parser_version, result_json, options_json` with one query joining
   `extraction_runs` and `parse_runs` on the row's `extraction_run_id`. Set `is_pdf = parser_version == PDF_VERSION`
   (`pdf_reader.PDF_VERSION`). Then call `reading_stages.donation_replies(self.store, parse_run_id,
   json.loads(result_json))`. The lookup, the two `json.loads` and the rotation read go inside one
   `try/except Exception`. A failure there (for example an unexpected NULL) makes the case
   `left_out`/`unreadable`, and logs through `log_failure(log, …, exc, check=row id)`, which writes the check id, the error class and the code frames, never the message. It never unlinks the
   zip (FR-03).
5. If it returns replies:
   - write each one with `bundle.writestr(f"cases/{case_id}/raw-replies/{reply.name}", reply.data)`, in the order
     returned;
   - set `raw = {"status":"included","clockwise_rotation": 0 if is_pdf else options["clockwise_rotation"], "replies": [...]}`
     (G-6);
   - each reply entry is `{"file","page","region","attempt","prompt_version","bytes": len(data)}`.
6. Otherwise set `raw = {"status":"left_out","reason": reason}`.
7. Add the case entry's keys as today, then `"raw_replies": raw`. Count `with_reading`.

Further rules for the export:
- **Member order.** Per case: `original`, `answers.json`, `proposal.json`, the replies in `(page, region)` order. Then
  `manifest.json`, last. With one case, the member after the reply is `manifest.json` (SC-06.1).
- **Return value.** `{bundle_id, name, cases, bytes, with_reading}`. The API passes it through unchanged.
- **What `donations.py` must not contain.** No `extracted`, `stage-record`, `raw-reply`, `REPLY_FILE` or `reply_name`
  (CK-STATIC.1). `raw-replies/` is the bundle folder name. No new log line other than step 4's `log_failure(log, …, exc, check=row id)`, which logs the class and traceback only (`core/logs.py:69`; CK-STATIC.3). No new column, table, setting or file
  (CK-NOSTORE).
- **Failures.** Reply-read failures are absorbed by P1. Any other exception keeps today's unlink-and-raise. The reply
  bytes live only in memory and the zip.

**P3. Donate page (FR-06, FR-07).**
- `index.html:833`: the paragraph's second sentence becomes the OD-3 list text, verbatim.
- `index.html:861`: the OD-3 check-view sentence is appended inside the existing `p.muted.small`, after one space.
- `donate.js:155`: append `` ` ${bundle.with_reading} of them include the model's reading of the text.` `` when
  `bundle.with_reading >= 1`.
- No new element, id, control, inline script or style. CLAUDE.md asks for the `ui-ux-pro-max` skill before page edits.
  This is a text-only change with no visual decision, so the worker notes that and changes nothing else.

**P4. Corpus `case.json` (FR-12, G-3).** In `evals/corpus.py`:
```python
class DonatedReplyInfo(BaseModel, extra="forbid"): file: str; page: int; region: int | None; attempt: Literal["main","rescue"]; prompt_version: str; bytes: int
class RawRepliesInfo(BaseModel, extra="forbid"):
    status: Literal["included","none"]
    clockwise_rotation: Literal[0,90,180,270] | None = None      # included only
    replies: list[DonatedReplyInfo] = []                          # included only; `file` is the bare name page-…txt
    reason: Literal["redacted","text_only","no_record","incomplete","unreadable"] | None = None   # none only (G-3)
CaseInfo.raw_replies: RawRepliesInfo | None = None   # optional: a pre-feature case.json still loads (SC-09.4)
Case.donated_replies() -> dict[(page, region), (attempt, text)] | None
```
- A model validator enforces the split:
  - `included` needs a non-empty `replies` list and a rotation, and has no reason;
  - `none` has no rotation and no replies.
- Intake writes `{"status":"none","reason":<the left_out reason>}`. For a bundle without the key (pre-feature, FR-10),
  it writes `{"status":"none","reason":null}`.
- A missing key reads as none. `Case.save` of a pre-feature case writes `"raw_replies": null`, which is harmless and
  still reads as none.
- `DonatedReplyInfo.file` is constrained to the bare-name pattern
  `page-[1-9]\d*(-region-[1-9]\d*)?-(main|rescue)\.txt`. A hand-edited `case.json` therefore can't make
  `donated_replies()` join an arbitrary path.
- `Case.donated_replies()` reads `raw-replies/<file>` only for `included`, decodes it as UTF-8, and returns None otherwise.

**P5. Intake (FR-11, FR-12, G-4, G-5).** In `add`, after today's per-case checks and still inside `staged` (nothing
written yet).

**Check order.** The rules are checked in this fixed order, which the contract's expected rule names depend on (review
passes 1 and 2: F-1, M-1, m-1). The first failure refuses the bundle:
- **(a) Redacted case with replies.** A case with `redacted: true` is refused with "redacted case with replies" when
  either holds (V1, V2):
  - its `raw_replies` is a dict whose `status` is `included`;
  - any member lies under `cases/<its id>/raw-replies/`.

  A non-dict `raw_replies` is left to (b).
- **(b) Shape.** This is step 3 below, for every case: a malformed `raw_replies` is "malformed reply list" (G-4, G-5,
  V15). From here on, every entry is a dict with a `str` `file`.
- **(c) Member name.** A member whose `PurePosixPath(name).parts` contain `raw-replies` must fully match
  `cases/[0-9a-f]{16}/raw-replies/page-[1-9]\d*(-region-[1-9]\d*)?-(main|rescue)\.txt`. Otherwise the refusal is "name"
  (V7: other attempt word, a subfolder, `page-x`).
- **(d) Entries.** This is step 5 below, per entry. Its first check is that `file` starts with
  `cases/<this case's id>/raw-replies/`; otherwise the refusal is "name". That covers V7's `page-1-main.txt` under
  another case's folder, which the test builds by having case A's entry list a member in case B's folder. A `file` in
  the case's own folder that disagrees with the entry's page, region or attempt is "name / entry mismatch" (V8).
- **(e) Unlisted reply.** Last, every reply member must equal a `file` listed by an `included` entry. Otherwise the
  refusal is "unlisted reply" (V3, V4, V13).

The numbered steps below give the details. Step 1 is rules (c) and (e).
1. **Reply members.** They are checked by rules (c) and (e) above.
2. **`raw_replies` absent.** The case gets `{"status":"none","reason":null}`.
3. **`raw_replies` present.** It must be a dict with exactly the keys for its status, otherwise "malformed reply list"
   (G-4):
   - `left_out` has exactly `{status, reason}`, and the reason must be in the five reasons;
   - `included` has exactly `{status, clockwise_rotation, replies}`, the rotation must be in {0,90,180,270}, and
     `replies` must be a non-empty list (G-5);
   - each `replies` item is a dict with exactly the six keys `{file, page, region, attempt, prompt_version, bytes}`, with
     these value types: `file` a `str`, `page` and `bytes` `type(x) is int`, `region` None or an int ≥ 1, `attempt` in
     {main, rescue}, and `prompt_version` matching `[A-Za-z0-9._-]{1,64}`. Anything else is "malformed reply list"
     (V15, including an entry missing `bytes` and a non-dict item). Step 5 keeps only the value-range, name and file
     checks.
4. *(Rule (a), checked first; see above.)*
5. **Each reply entry** must have exactly the six keys, with these checks. Integers are checked with
   `type(x) is int`, so a `bool` is refused (review F-6).
   - `file`'s folder is `cases/<case_id>/raw-replies/`, else "name" (rule (d));
   - `page` is an int in 1..`pages`, else "page out of range". SC-10-V9 changes only the entry's `page` and keeps the
     member and `file`, so this check fires before the `file` comparison;
   - `region` is None or an int ≥ 1;
   - `attempt` is `main` or `rescue`;
   - `prompt_version` is a str matching `[A-Za-z0-9._-]{1,64}`;
   - `bytes` is an int in 0..1 MiB, else "too large";
   - `file` equals `f"cases/{case_id}/raw-replies/page-{page}[-region-{region}]-{attempt}.txt"`, else "name / entry
     mismatch" (V8);
   - (page, region) is unique, else "duplicate page";
   - the member exists, else "listed file absent";
   - `ZipInfo.file_size` ≤ 1 MiB, else "too large", and == `bytes`, else "size mismatch";
   - the bytes read have length `bytes`, and the read uses `read_member`;
   - the bytes decode as UTF-8, else "not UTF-8".
6. **Messages.** Each one is `f"Case {case_id}: {rule}; the donation file was not taken in."` and never holds reply
   text. A rule found outside any case (V13) names the case id from the path.
7. **Writes.** After validation, alongside today's writes: `raw-replies/<name>` byte-identical, and `case.json` with
   `raw_replies` (bare file names).
8. **`list`.** It appends `"  reading"` after today's line, and after `  tuned`, for `included` cases. The rest of the line
   is unchanged (CH-5).

Withdrawal and `drop` are unchanged (FR-13), and the tests prove them.

**P6. `--donated-readings` (FR-14, G-7, G-8, G-9).**
- **`evals/stages/seed.py`:**
  - `DONATED = "donated-reading"` (the vision label).
  - `class NoDonatedReading(ValueError)`.
  - `class DonatedReading(case)` with `format = "v7-lines"` and `publish(manager, document, base_url)`. `publish` works
    as follows:
    1. If `case.info.raw_replies` is `included` but a reply's `prompt_version != READING_FORMATS["v7-lines"]`, raise
       `SeedRefused` (incompatible).
    2. `prepare(manager, document, VisionConfig(base_url, model=DONATED), rotation)`, where the rotation is the recorded
       one for `included` and 0 otherwise.
    3. A `ReplyKeeper` and a new context manager `donated_vision(replies)` replace `vision.transcribe`. The stand-in maps
       the image name to (page, region):
       - `preview.png` → (1, None);
       - `region-R.png` → (1, R);
       - `page-N.png` → (N, None);
       - `page-N-region-R.png` → (N, R).

       It answers with `recompute.reading_of((attempt, text), "v7-lines")`, the recorded attempt, and marks the unit
       used. It **raises `NoDonatedReading`** when the case has no donated replies at all, which happens only when the
       reader asks for a vision page. That is G-9: a text PDF without replies never calls it and runs normally. It
       **raises `SeedRefused`** for a unit with no donated reply, or when `reading_of` raises.
    4. Run `pdf_reader.complete_pdf` (PDF) or `vision.transcribe_preview` (image) with the keeper.
       `DonatedReading` **never calls `stage_truth`**: no `read_truth` and no `substitute_text`, because donated cases
       have no truth file. Its whole path is `prepare`, then the reader under `donated_vision`, then `write_record`,
       then `publish`.
    5. If any donated unit was never asked for, raise `SeedRefused`. That covers region replies on a page the app reads
       whole (G-8: never read as a whole page), and the reverse.
    6. `write_record`, then `publish(manager, run_id)`.
  - The kept replies in the throwaway run folder are the donated bytes, because UTF-8 decode then encode is the
    identity. So capture's `reader/` files equal the donated replies with no capture change.
- **`evals/stages/index.py`:** `NOT_RUN_REASONS += ("no_donated_reading",)` and `MODES += ("donated_reading",)`.
  `MISSING_REASONS` already has `incompatible`.
- **`evals/stages/capture.py`:** `CaseCapture.unscored(state, reason)` works as follows:
  - It first removes whatever `from_library` already wrote for this variant, case and repeat folder. `pipeline`'s
    `finally` runs `from_library` even after `seed.publish` raised (`evals/run.py:755-757`). The removal uses the
    writer's own prefix and `paths.under`, and never touches a path outside it.
  - It then sets every stage to that single unit before `finish`, the way vision-only fills `not_run`.

  The SC-13-V2/V3 tests and the SC-13.5 test assert that such a case folder holds only the stage index.
- **`evals/run.py`:**
  - `run(..., donated_readings=False)`, with these refusals placed with the known-good ones, before the guard and any
    write:
    - a synthetic corpus: "Donated readings come from donations; the synthetic corpus has none.";
    - `known_good`, `vision_only`, `formats` or `compare_schema`: "a run of its own";
    - `not capture_stages`: "add --capture-stages".
  - Candidates are renamed `+ "@donated-reading"`, with `vision ""` and `reading_format` removed, as known-good is.
  - The `partial` check treats `donated_readings` like `known_good`.
  - `manifest["capture"]["mode"] = "donated_reading"`, and `CaseCapture(mode="donated_reading")`.
  - Per case `seed = DonatedReading(case)`. Around `run_case`, catch:
    - `NoDonatedReading` → `status "not_scored"`, `details {"not_scored": "no_donated_reading"}`,
      `stages.unscored("not_run", "no_donated_reading")`;
    - `SeedRefused` → `status "not_scored"`, `details {"not_scored": "incompatible"}`,
      `stages.unscored("missing", "incompatible")`.

    `grades` is None for both.
  - `main()` gains `--donated-readings`. The dry-run line says `vision none (donated reading)`.
- **`evals/report.py`:**
  - `NOT_COMPARED_MODES` gains `"donated_reading"` (G-7).
  - `DONATED_SUFFIX = "@donated-reading"`, and `unranked_name(name)` is true for either suffix. It is used in
    `decision_rows`, the summary's `vision: None` and the "not ranked" label.
  - `known_good_run` becomes "every candidate is unranked", so the report shows "## Results", not a leaderboard.
    `known_good_decision` is shown only when `manifest.get("known_good")`; a donated-reading run prints one fixed line:
    "Donated readings (not ranked): no vision model; each case read from its donor's saved replies."
  - **One new allowlisted summary key, `no_donated_reading`** (HD-3; review pass 1, F-2). `allowed_keys()` adds every
    `NOT_RUN_REASONS` entry (`evals/report.py:594`), and `stage_summary` writes reasons as keys (`:427-429`). FR-14's
    required `not_run: no_donated_reading` therefore becomes a key of `summary.json`. That conflicts with the spec's
    non-goal "any new key in `summary.json`". The SC-13.7 test asserts two things:
    - `allowed_keys() - <HEAD's set>` is exactly `{"no_donated_reading"}`, with HEAD's set captured in CH-7 (SL-01);
    - `summary.json` passes `check_summary`.

    `not_scored` is already a status.
  - **Check in SL-08b:** `not_scored` lines must count in neither `passed`, `mean_score` nor field cells. Replay runs
    already rely on this. If the leaderboard or summary counts them as failures for a capture run, exclude
    `not_scored` there the same way and note it in the handoff.
- **No changes needed** in `evals/replay.py` (the `parser` replay reads `reader/*.txt` and `parser/reading.json` as for
  any capture) or in `evals/intake.py withdraw`.

**P7. Docs (FR-16) and the consent form (FR-08, FR-09).** Headings are unchanged; only text inside the sections
changes:
- `docs/donation-consent.md`:
  - the OD-3 bullet goes under "The file contains";
  - the retention line becomes "until **two years after the date you sign below**, then I delete them unless you agree
    to keep them longer."
- `docs/evals.md`:
  - the header's "fill in its retention date before using it" becomes a statement that the date is set;
  - "Donating documents" describes `raw-replies/`, `raw_replies`, the rule, the reasons and `with_reading`;
  - "Stage capture and replay" describes `--donated-readings` (variant name, refusals, `no_donated_reading`,
    `incompatible`, not ranked, excluded from regression diffs, text PDFs run normally).
- `docs/documents.md` "Reading documents", "Never copied": replies leave only in an unredacted donation file (the
  download), never in backups, `.hmshare`, family copies or the database.
- `docs/open-work.md`:
  - drop the "Donation consent" item (:196);
  - drop item 4, and the intro's "Item 3 is built and item 4 is not" becomes "Items 3 and 4 are built". The phrase
    "Items 3 and 4" stays, because `tests/test_stage_replay_docs.py:174` reads it.
- `evals/README.md`: the usage line lists `--donated-readings`, plus one example line.
- `evals/corpus.py` docstring: the case folder lists `raw-replies/`.

**FR-09 timing.** The consent text, date and doc test land in **SL-02, before any export code (SL-04)**, so no commit
that carries replies has a form without the line or the date.

## Error handling, idempotency and recovery
**Export.**
- A missing, oversized, mismatched or invalid-UTF-8 reply (`incomplete`), an unreadable one (`unreadable`), or a reading
  with no record (`no_record`) leaves the case `left_out`. The file is still saved, and its other members are unchanged
  (C-SAME).
- The zip writer failing anywhere unlinks the zip, as today. `exported_in` and `exported_at` are untouched, because the
  database update follows the `with`. Nothing is written outside the zip.
- A stale or trashed check is refused before any write, as today.
- Exporting the same check twice evaluates each export fresh, because nothing is stored.

**Intake.**
- Every rule is checked before the first write. Refusal leaves the corpus byte-identical, and `bundle_id` is not
  recorded, so a corrected bundle can be taken in.
- A write failure after validation behaves as today. This feature adds no new partial state beyond the extra files in
  the same case folder.

**Eval.**
- Refusals come before the guard and any `results/` write.
- A per-case seed failure is `not_scored` with its reason, and the run continues.
- Restart: no new state.

## Privacy/security and migration impact
- **Trust boundary 1, app → zip.** Redaction is checked first, from the same `boxes` that made the redacted original.
  `donation_replies` is never called for a redacted case.
- **What the zip carries.** Only reply bytes, page, region, attempt, `prompt_version`, `bytes` and the rotation. It never
  carries a model id, run id or path (C-MAN.4).
- **What never carries a reply.** No log line, API JSON, `Donations/checks/` file or database value. The download
  (`GET /api/donations/bundles/{name}`) is the only carrier, as the amendment allows.
- **Trust boundary 2, zip → corpus.** Replies are untrusted. Names, sizes and UTF-8 are checked before any write. They
  are parsed only by the app's format parser inside the throwaway eval library and never rendered or executed.
  Messages never hold text.
- **Migration.** None. There is no schema, column or setting change (CK-NOSTORE, CH-2). Older bundles have no key and
  are read as none. Older `case.json` files have no key, which the default handles. The bundle `format` stays `/1`.
- **Shares, backups and family copies.** No code change. SC-15 proves the existing exclusion (`Donations/` and run-folder
  files) holds with a donation file present.

## Vertical slices
Commands use `.venv/bin/python`. Browser commands set `RUN_BROWSER_TESTS=1`. Each slice's tests are named with the
contract scenario id (`test_sc01_…`, `test_sc05_v3_…`, `test_ck_static_…`) so the `-k` filters select them.

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | CH-1 – CH-6, CH-7 (HEAD allowlist, HD-3); FX-LIB, FX-MARK, FX-PH, FX-PH-ROT, FX-RS, FX-MX, FX-SC2, FX-TXT, FX-HUGE, FX-BUNDLE, FX-CORPUS fixtures | none (HEAD, no `src/`/`evals/` change) | New `tests/donate_raw_replies_fixtures.py`: markers `ZQX-RAW-DON-<case>-<n>` via `rsf.shadow`; `record_marked(manager, model, form, reply=…, rotation=…)`, which records a receipt whose vision stub answers the given marked `main_reply`/`rescue_reply`; C-ZIP, C-NOMARK, C-DB (reusing `database_values`), C-TREE, C-SAME helpers; `capture_ch(dest)`. New `tests/donate_raw_replies_data/` (`pre-feature.zip`, `pre-feature.json`, `ch2-schema.json`, `ch3-donate-panel.json`, `ch4-check-folder.json`, `ch5-case.json`, `ch7-allowed-keys.json` = sorted `evals.report.allowed_keys()` at HEAD, for HD-3), written once by `capture_ch` on HEAD and committed. New `tests/test_donate_raw_replies_export.py` holding only `test_ch_*` (files load; the masked CH-1 member list is the four today's members; FX-MARK is in the run folder's reply and in no DB value). **STOP** if any `src/` or `evals/` file differs from HEAD. | `.venv/bin/python -I -c "import sys; sys.path.insert(0,'tests'); import donate_raw_replies_fixtures as f; f.capture_ch()"` (once); `.venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -k ch -q`; `git diff --quiet HEAD -- src evals` |
| SL-02 | FR-08, FR-09; SC-08.1 – .4; OD-2, OD-3 | SL-01 | `docs/donation-consent.md` (bullet, retention); `docs/evals.md:5-6` (date set); `docs/open-work.md:196` (drop "Donation consent"). New `tests/test_donate_raw_replies_docs.py` with pure `consent_problems(text)` + the real-file test + 3 negatives + the collect-only check (no mark/skip/xfail). | `.venv/bin/python -m pytest tests/test_donate_raw_replies_docs.py -q`; `.venv/bin/python -m pytest --collect-only -q tests/test_donate_raw_replies_docs.py` lists the consent test; `.venv/bin/python -m pytest tests/test_stage_replay_docs.py -q` |
| SL-03 | FR-02, FR-03 (function level), G-1, G-2 (unreadable > incomplete, text_only > no_record), G-11; CK-STATIC.2; SC-03-V2 (function level) | SL-01 | `src/home_manager/documents/reading_stages.py`: `read_reply_file`, `DonatedReply`, `Donated`, `donation_replies` (P1). `tests/test_reading_stages_leaks.py:245-247`: expected set gains `read_reply_file`, plus the same one-read assertion for it (the only edit). Tests in `test_donate_raw_replies_export.py` `-k reader`: each unit rule on fixture runs (photo, mixed PDF, rescue, text PDF, no record, each SC-05 fault V1 – V10 at function level); a hand-made PDF result whose vision pages are 2 and 3 keeps their original numbers (SC-03-V2); a `read_reply_file` monkeypatch raising `PermissionError` for one name gives `unreadable`; caplog holds only `run=<id> error=PermissionError`. | `.venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -k "ch or reader" -q`; `.venv/bin/python -m pytest tests/test_reading_stages.py tests/test_reading_stages_leaks.py tests/test_reading_stages_static.py tests/test_reading_stages_retention.py -q` |
| SL-04 | FR-01, FR-02, FR-03, FR-04, FR-05, FR-06 (API), FR-10 (export half); SC-01.1 – .7, SC-01-V1 – V5, SC-02, SC-02-V1 – V3, SC-03, SC-04, SC-05 (V1 – V11), SC-06 (+V1, V2), SC-09.1 – .2; CK-STATIC.1/.3, CK-NOSTORE, C-MAN | SL-02, SL-03 | `src/home_manager/documents/donations.py` `export` (P2); no API code change (the dict passes through). `tests/test_donations.py:72`: member set gains the reply member (the only edit). E1: `tests/test_reading_stages_static.py` `EDITED_TESTS` gains the two strict entries above (fix worker). Scenario tests in `test_donate_raw_replies_export.py`, through `manager.donations()` and the API `app` fixture. The SC-06 fault patches `zipfile.ZipFile.writestr` for `manifest.json` (V1: the reply member). | `.venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -q`; `.venv/bin/python -m pytest tests/test_donations.py tests/test_donation_api.py tests/test_donate_from_review.py tests/test_donate_bulk.py tests/test_donation_answers.py tests/test_reading_stages_leaks.py tests/test_reading_stages_static.py -q` |
| SL-05 | FR-06 (UI), FR-07; SC-07.1 – .7, SC-01.8, SC-02.2 (notice); R1, R2 | SL-04 | `src/home_manager/app/static/index.html` (:833, :861 text only); `src/home_manager/app/static/donate.js` (:155 notice). Browser tests appended to `tests/test_donate_browser.py` (two checks → "2 of them"; 0 → nothing appended; inventory equals CH-3; each sentence found once by grep of `index.html`). | `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_donate_browser.py -q`; `.venv/bin/python -m pytest tests/test_ui_parity.py tests/test_reading_stages_leaks.py -k "sc16_4 or parity" -q` |
| SL-06 | FR-15; SC-15.1 – .5 | SL-04 | `tests/test_reading_stages_retention.py`: new `test_sc15_*` at the end (backup, `.hmshare`, family push, C-DB, negative control with `leaking`), with FX-PH + FX-MX checks and a saved zip that carries both (asserted first). No `src/` change; a failure is a finding, not a fix. | `.venv/bin/python -m pytest tests/test_reading_stages_retention.py -q` |
| SL-07 | FR-10 (intake half), FR-11, FR-12, FR-13 (`drop`); SC-09.3 – .4, SC-10 (V1 – V15 + boundaries), SC-11, SC-12.1; G-3, G-4, G-5 | SL-04 | `evals/corpus.py` (P4, docstring); `evals/intake.py` `add`, `list` (P5). New `tests/test_donate_raw_replies_intake.py`: FX-BUNDLE variants built from a real SC-01 export; C-REFUSE through `intake.add` and `intake.main(["add", …])` with `capsys`; corrected-bundle retry; CH-1 and CH-5 checks. V10 lists both duplicate replies; V13 uses a well-formed 16-hex unknown case id; V7's cross-case variant lists case B's member from case A's entry. | `.venv/bin/python -m pytest tests/test_donate_raw_replies_intake.py -q`; `.venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_privacy.py -q` |
| SL-08a | FR-14 (seeding), G-8, G-9 (function level) | SL-07 | `evals/stages/seed.py`: `DONATED`, `NoDonatedReading`, `donated_vision`, `DonatedReading` (P6). New `tests/test_donate_raw_replies_eval.py` `-k seed`, with throwaway `Manager` libraries and real exported/intaken cases: a photo case publishes a reading whose run folder reply equals the donated bytes and whose lines equal the source reading; rescue attempt kept; rotation 90 used; the stand-in answers `page-N-region-R.png`/`region-R.png` from region replies and refuses an unknown unit; a region-reply photo → `SeedRefused` (never read whole); altered `prompt_version` and an unparsable reply → `SeedRefused`; a photo with no replies → `NoDonatedReading`; a text PDF with no replies publishes; `stage_truth` is never called: a monkeypatch makes `read_truth`, `truth_replies` and `substitute_text` raise. The module import in `evals/stages/seed.py:29` stays. No `run.py` change yet. | `.venv/bin/python -m pytest tests/test_donate_raw_replies_eval.py -k seed -q`; `.venv/bin/python -m pytest tests/test_stage_replay_measures.py -k "known_good or sc13" tests/test_stage_replay_replay.py -q` |
| SL-08b | FR-14 (run, report), FR-13 (withdraw); SC-13 (1 – 8, V1 – V3), SC-14, SC-09.5, SC-12.2 – .3, SC-12-V1; G-7, HD-3 | SL-08a | `evals/stages/index.py`, `evals/stages/capture.py` (`unscored`), `evals/run.py`, `evals/report.py` (P6). `tests/test_donate_raw_replies_eval.py` gains the run-level tests: FX-CORPUS from real exports (FX-PH, FX-RS, FX-MX, FX-TXT, FX-PH-ROT, pre-feature CH-1, altered `prompt_version`, hand-built region bundle, unparsable reply) under `recording_model`; replay `--stage parser --private`; SC-12 withdraw (and SC-12-V1 with the failing-delete monkeypatch of `tests/test_stage_replay_privacy.py:1092-1106`) after a donated-readings run plus a replay; the HD-3 key assertion against CH-7. | `.venv/bin/python -m pytest tests/test_donate_raw_replies_eval.py tests/test_donate_raw_replies_intake.py -q`; `.venv/bin/python -m pytest tests/test_stage_replay_measures.py tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_evals.py tests/test_eval_model_servers_config.py -q` |
| SL-09 | FR-16, FR-08 (open-work item 4), SC-08.5, CK-DOCS; the reading-stages amendment (HD-1) | SL-08b | `docs/evals.md` ("Donating documents", "Stage capture and replay"); `docs/documents.md` ("Never copied"); `docs/open-work.md` (item 4 and intro sentence); `evals/README.md`; HD-1: three amendment notes in `specs/reading-stages/spec.md` (skipped if the human declines). `tests/test_stage_replay_docs.py:168`: the item-4 presence assertion becomes absence (the only edit). `tests/test_donate_raw_replies_docs.py` gains CK-DOCS (the four sections name `raw-replies/`, `raw_replies`, `--donated-readings`, left out when redacted; the README flag; every `docs/<doc>.md "Heading"` citation in `src/`, `evals/`, `tests/` resolves; the heading list of each touched doc ⊇ HEAD's via `git show 790743e:docs/<doc>.md`) and SC-08.5. | `.venv/bin/python -m pytest tests/test_donate_raw_replies_docs.py tests/test_stage_replay_docs.py -q`; `python3 ~/.agent-harness/gate.py check --feature donate-raw-replies --stage spec` reports APPROVED, so the spec bundle is unchanged |

**Contract expectations that follow a gap resolution** (the spec's G-n binds over the contract):
- **SC-05-V8 (G-1):** asserts exactly `incomplete`.
- **SC-02-V1 (G-2):** asserts `redacted` for a redacted text PDF and a redacted no-record check. The SL-03 function tests
  also assert:
  - a text PDF without a record is `text_only`;
  - a reading with one unreadable unit and one deleted unit is `unreadable`.
- **SC-09.3, SC-11.5 (G-3):** assert the shapes below. The pre-feature CH-1 case has `reason` null, because the bundle
  had no reason to carry (P4).
  - none: `{"status":"none","reason":…}`;
  - text-only case: `reason` `text_only`.
- **SC-10-V15 (G-4) and the empty `included` list (G-5):** both are asserted refused. The contract left G-5 unasserted.
- **C-MAN.2 for PDFs (G-6):** asserts `clockwise_rotation` 0.
- **SC-13.6 (G-7):** asserts the donated run is never the previous run and never takes one.
- **SC-13-V2 (G-8):** a hand-built bundle with region replies for a single-receipt photo is asserted
  `missing: incompatible`. The app reads that photo whole, so the stand-in is asked for `preview.png`, which has no
  reply. A function-level test of the stand-in proves that `page-N-region-R.png` and `region-R.png` are answered from
  their region replies.
- **SC-13 FX-TXT case and SC-13.5 (G-9):** the text-PDF case without replies runs normally (`ok`, scored). Only photo or
  scanned cases without replies are `not_scored` / `not_run: no_donated_reading`. This replaces the contract's literal
  reading.
- **G-10:** no test. **G-11:** P1 adds a new function and `raw_replies()` is unchanged.
- **SC-03-V2:** cannot be reached through the app. PDF runs never take `pages`, and combined image documents are refused.
  It is covered at function level in SL-03.

## Final verification
Run once, after SL-09:
1. `.venv/bin/python -m pytest tests/test_donate_raw_replies_*.py tests/test_donations.py tests/test_donation_api.py tests/test_evals.py tests/test_reading_stages_retention.py -q`
   and `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_donate_browser.py -q` (the contract's command).
2. `.venv/bin/python -m pytest -q`, the full suite. It includes the FR-09 consent test, which must pass.
   `.venv/bin/python -m pytest -q --browser` runs the browser tests too.
3. `git diff --stat 790743e -- src` lists only these files:
   - `documents/reading_stages.py`
   - `documents/donations.py`
   - `app/static/index.html`
   - `app/static/donate.js`
4. `git diff --name-only 790743e -- tests` lists only:
   - new `tests/donate_raw_replies_*` and `tests/test_donate_raw_replies_*`;
   - `tests/test_donate_browser.py` and `tests/test_reading_stages_retention.py` (additions only);
   - the three pre-authorised one-line edits (`test_reading_stages_leaks.py`, `test_donations.py`,
     `test_stage_replay_docs.py`), the E1 guard entries in `test_reading_stages_static.py`, and the E2 one-assertion
     edit in `test_eval_model_servers_report.py`; E3's allowlist-pin edits (`test_spotting_stages.py` and any other
     pin the fix worker finds); and the FIX-CITATIONS comment-only edits in `test_backend_dependencies.py`,
     `test_paystub_forms.py`, `test_pdf_layout.py`, `test_tax_return.py`, `test_tax_tags.py` and `test_traces.py`.
     `git diff --stat 790743e -- src` may also list the comment-only citation edits in
     `app/static/document_v2.js`, `app/static/trace.js` and `documents/pay_tables.py`.
5. CK-REPO: `git status --porcelain` shows no new file outside `tests/`, `docs/`, `evals/`, `src/`, `specs/`, `plans/`
   and `approvals/`. `python3 ~/.agent-harness/gate.py check --feature donate-raw-replies --stage spec` reports APPROVED, so the spec bundle is unchanged.

## Requirements & scenarios coverage matrix
| FR | Slices | Scenarios / checks |
|---|---|---|
| FR-01 | SL-04 | SC-01, SC-01-V1 – V4, SC-02 |
| FR-02 | SL-03, SL-04 | SC-01.5, SC-03 (+V1, V2), SC-04 |
| FR-03 | SL-03, SL-04 | SC-05 V1 – V11 |
| FR-04 | SL-04 | C-MAN, SC-01.4 – .6, SC-01-V5, SC-02.1 |
| FR-05 | SL-03, SL-04 | SC-06 (+V1, V2), SC-05 logs, SC-01.2/.7, CK-STATIC |
| FR-06 | SL-04, SL-05 | SC-01.2, SC-01.8, SC-02.2 |
| FR-07 | SL-05 | SC-07 |
| FR-08 | SL-02, SL-09 | SC-08.1 – .3, SC-08.5 |
| FR-09 | SL-02 | SC-08.4; final suite |
| FR-10 | SL-04, SL-07 | SC-09.1 – .4 |
| FR-11 | SL-07 | SC-10 |
| FR-12 | SL-07 | SC-11, SC-09.3 – .4 |
| FR-13 | SL-07, SL-08b | SC-12 (+V1) |
| FR-14 | SL-08a, SL-08b | SC-13 (+V1 – V3), SC-14, SC-09.5 |
| FR-15 | SL-06 | SC-15 |
| FR-16 | SL-09 | CK-DOCS |
| Invariants | SL-04, SL-07 | SC-02-V3, CK-NOSTORE, C-MAN.4, SC-10 |

Each SC-01 – SC-15 maps to at least one slice above. CH-1 – CH-7 are in SL-01.

## Test environments, data, stubs for nondeterministic components, final-state oracle
**Environment and doubles.**
- Every library is `Manager(tmp_path/"control", ScanLimits(stability_seconds=0))`. Every corpus is `Corpus.create(tmp_path/…)`,
  plus `intake.add` of bundles exported by the app in the same test, or the committed CH-1 zip.
- No path comes from the environment. The loopback-only socket fixture stays on.
- The vision double is `local_model` with marked `main_reply`/`rescue_reply`/`BAD_REPLY` replies. `chunked_model` covers
  FX-HUGE.
- The reasoning double is `record_receipt`'s `outputs`. The same outputs drive the source library and the eval candidate
  (SC-13.4 compares `final` with the source record via `rsf.stripped`).
- C-REQ is `recording_model`'s request log. A vision request is an `image_url` part or the configured vision model id.

**Oracles.** Each expected value comes from one of these, independent of the code under test:
- the spec and OD-3 text, verbatim;
- the run-folder bytes, read directly by the test;
- the committed CH files from HEAD;
- the masked snapshot for SC-01-V5, written by hand from C-MAN.

**Ids.** `bundle_id`, `case_id` and the zip name are checked by shape only.

## Risks, unresolved decisions, alternatives
**Risks.**
- **R-a, report counting.** If `not_scored` lines count as failures or in denominators on a capture run's leaderboard or
  summary, SC-13.5 fails. SL-08b checks this and applies the smallest exclusion. Replay runs already use this status.
- **R-b, reading UTF-8 twice.** The throwaway `ReplyKeeper` writes `reply.encode("utf-8")` of the decoded donated text,
  so the bytes are identical. SC-13.3 asserts it.
- **R-c, exceptions raised by the stand-in.** `NoDonatedReading` and `SeedRefused` are raised inside the app's reader:
  - `complete_pdf` catches nothing (`pdf_reader.py:84-95`).
  - `transcribe_preview` remaps only pydantic `ValidationError` to `ValueError` (`vision.py:453-463`).

  So the stand-in wraps any failure of `reading_of` in `SeedRefused` itself. Both exceptions are `ValueError`
  subclasses that are not `ValidationError`, so they reach `run()` unchanged. The throwaway library is discarded with
  `pipeline`'s temporary directory.

**Alternatives rejected.**
- *Extend `raw_replies()` with validation.* Rejected because it changes existing callers' behaviour (G-11).
- *Read the replies in `donations.py`.* Rejected by FR-05 and CK-STATIC.
- *Reuse `recompute.replayed_vision`.* Rejected because its pattern misses `preview.png` and `region-R.png` and it raises
  `NotInChain`. The new stand-in reuses `reading_of` instead.
- *Store eligibility on the check.* Forbidden by FR-01.

**Decided (human, 2026-12-16: "approve with rec def").** HD-1: add the three amendment notes to `specs/reading-stages/spec.md` in SL-09; re-approving that spec is a separate human decision. HD-2: one feature, two groups (SL-01 – SL-06, SL-07 – SL-09). HD-3: accept the single new allowlisted `summary.json` key `no_donated_reading`, pinned by a test against CH-7. Nothing else is open.
