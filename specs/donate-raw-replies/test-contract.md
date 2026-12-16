# Test contract: donate-raw-replies
Spec sha256: the bundle hash (spec.md + this file) from `~/.agent-harness/gate.py hash --feature donate-raw-replies --stage spec`.
It isn't copied here, because writing it in would change it.

Round 1. Written against the uncommitted `specs/donate-raw-replies/spec.md` at HEAD `790743e` (FR-01 – FR-16, SC-01 – SC-15). The
human resolved every open decision on 2026-12-16 as recommended. This contract treats them as requirements:

| Decision | Requirement this contract asserts | Checkpoints |
|---|---|---|
| OD-1 | `--donated-readings` is in scope (FR-14) | SC-13, SC-14 |
| OD-2 | Consent form retention reads "until **two years after the date you sign below**", then deleted unless the donor agrees to longer | SC-08.2 |
| OD-3 | The three sentences in the spec are used verbatim (list view, check view, consent bullet) | SC-07.2, SC-07.4, SC-08.1 |
| R1 | No further control: only the FR-07/FR-08 wording | SC-07.6 (no new control) |
| R2 | No opt-out control. Redaction is the only way to leave the reading out | SC-07.6, SC-02 |
| R3 | No model id in the manifest | C-MAN.4 |
| R4 | Existing test-split rules apply. No new mechanism | SC-13.8 |
| R5 | Rotation is carried (FR-04). A reading the reader refuses is `incompatible` (FR-14) | SC-01.5, SC-13-V2, SC-13-V3 |

Every expected value comes from `spec.md`, from those decisions, or, where the spec says "as today" or "unchanged", from today's
behaviour captured **before any `src/` or `evals/` change** (CH below). No expected value comes from running the changed code.
Where the spec leaves an outcome open, the contract does not invent one. The item goes under "Gaps", and any checkpoint that
depends on it is tagged **(G-n)**.

## Conventions for every scenario
- **Environment.** Only `tmp_path` libraries and corpora. Libraries are built with
  `Manager(tmp_path / "control", ScanLimits(stability_seconds=0))`, as `tests/test_donations.py` and
  `tests/donation_fixtures.py` do. Corpora are built with `Corpus.create(tmp_path / "corpus")` plus `evals.intake.add`, and the
  synthetic corpus with `evals.synthetic.create`. Never `P:\Finances`, `%LOCALAPPDATA%\HomeManager`, `P:\EvalCorpus` or any Linux
  equivalent, and no test takes a library or corpus path from the environment. The autouse fixture that blocks non-loopback
  sockets stays on. Synthetic fixtures only.
- **Entry points (real, public).**
  - Reading and recording: `donation_fixtures.record_receipt(manager, model, form=…)` and its siblings, and the reading-stages
    fixtures (`reading_stages_fixtures`: `write_mx1`, `main_reply`, `rescue_reply`, `chunked_model`) through `ReceiptService` or
    the Manager.
  - Donation service: `manager.donations().start / save(…, redactions=…, finish=True) / export(ids, donor) / bundle_file(name) /
    delete`. Checks by hand use the path the existing by-hand tests use (`tests/test_donate_browser.py` `finished_by_hand`).
  - API: `POST /api/donations/bundles`, `GET /api/donations/bundles/{name}`, `GET /api/donations`,
    `GET /api/donations/checks/{id}` (`tests/test_donation_api.py` `app` fixture).
  - Browser: the Donate page `#/donate` (`#donate-panel`), in Playwright, as `tests/test_donate_browser.py` does.
  - Intake: `evals.intake.add / list (main(["list", …])) / admit / drop / withdraw`, and `main(argv)` for the CLI.
  - Eval: `evals.run.run(corpus, config, capture_stages=True, donated_readings=True, …)` (the keyword name may follow the plan)
    and `python -m evals.run … --donated-readings --capture-stages`. Replay: `python -m evals.replay --stage parser`. Reports:
    `evals.report.check_summary`, `allowed_keys`, `decision_rows`.
- **Doubles.**
  | Component | Double | Rule |
  |---|---|---|
  | Vision model (reading in the app) | `local_model` (`tests/model_server.py`) with scripted replies. Photo replies are built like `reading_stages_fixtures.main_reply`, with a **reply-only marker** in a shadowed key (FX-MARK) | Never a live model. Each reply's exact bytes are recorded by the test so they can be compared |
  | Vision reply over 1 MiB | `reading_stages_fixtures.chunked_model` (reading-stages E1) | Only for SC-05-V2 |
  | Reasoning model | `local_model` `outputs` from `donation_fixtures.record_receipt`, or `test_extraction` helpers | The same outputs feed the source library (SC-01) and the eval candidate (SC-13) |
  | Reply read error (FR-03 `unreadable`) | `monkeypatch` of the one read call the plan names inside `reading_stages`, raising `PermissionError`/`OSError` for one reply file name only | Other reads behave normally |
  | Zip write failure (FR-05) | `monkeypatch` of `zipfile.ZipFile.writestr` (or the plan's writer) that raises `OSError` for one chosen member name | All earlier members are written normally |
  | Raw-reply write failure at reading time | `monkeypatch` of `reading_stages.write_atomic` for `raw-reply-*` names (reading-stages SC-05) | The record says `missing`/`write_failed` |
  | Clock, `bundle_id`, `case_id`, run ids | Real | Shape only: `bundle_id` `^[0-9a-f]{32}$`, `case_id` `^[0-9a-f]{16}$`, zip name `^donation-[0-9a-f]{12}\.zip$` |
- **Shared checks** (scenarios refer to them by id).
  - **C-ZIP(path)**: opens the zip and returns `{member: bytes}` plus the parsed `manifest.json`.
  - **C-MAN(case)**, on a case entry of the manifest:
    1. `raw_replies` is present. Its value is either exactly `{"status": "included", "clockwise_rotation": int, "replies": [...]}`,
       with each reply exactly `{"file", "page", "region", "attempt", "prompt_version", "bytes"}`, or exactly
       `{"status": "left_out", "reason": r}` with `r` in {`redacted`, `text_only`, `no_record`, `incomplete`, `unreadable`}. No
       other key appears, at any level.
    2. If `included`: each `file` is `cases/<case_id>/raw-replies/page-<page>[-region-<region>]-<attempt>.txt`, the member
       exists, its length equals `bytes`, it is valid UTF-8 and at most 1,048,576 bytes; `attempt` ∈ {`main`, `rescue`};
       `region` is `null` for a page read whole; `prompt_version` equals the stage record's `image_reader.prompt_version`;
       `clockwise_rotation` equals the run's `options.clockwise_rotation`. **(G-6 for PDFs)**
    3. If `left_out`: the zip has no member under `cases/<case_id>/raw-replies/`.
    4. `manifest.json` as a whole contains none of these: the vision model id (`model_id` of the record, or the stub's model
       name), the parse run id, the extraction run id, the `tmp_path` library path, or any FX-MARK reply marker (R3, FR-04).
    5. The bundle `format` is still `home-manager-donation/1`. The case's other keys and values equal CH-6's key set for that
       case (only `raw_replies` is new).
  - **C-SAME(case, ref)**: members `original.*`, `answers.json` and `proposal.json`, and the manifest case entry without
    `raw_replies` and `case_id`, are byte-equal to those of a reference export `ref` of the same check. This is FR-03's "exactly
    as without this feature".
  - **C-NOMARK(tree | bytes | text)**: none of the FX-MARK reply-only markers occurs. Each marker is searched as UTF-8 bytes and
    in its JSON-escaped form.
  - **C-DB(library)**: every TEXT and BLOB value of every table in the library database passes C-NOMARK. Reuse
    `tests/test_reading_stages_retention.py` `database_values`.
  - **C-TREE(root)**: a sorted list of `(relative path, sha256)` for every file under `root`. "Nothing written" means C-TREE
    before equals C-TREE after.
  - **C-REFUSE**: a `ValueError` (API) or a non-zero exit (CLI). The message names the case id and the rule broken, and passes
    C-NOMARK. C-TREE of the corpus is unchanged, and `manifest["bundles"]` does not hold the refused `bundle_id`.
  - **C-REQ**: the request log of the stub server. A *vision request* is any request with an `image_url` part, or any request
    whose path or body names the configured vision model id.
- **Test files (proposed; the plan may rename them but must not merge away any checkpoint).**
  - `tests/donate_raw_replies_fixtures.py`: fixtures, markers, CH loaders, hand-built zip writer.
  - `tests/donate_raw_replies_data/`: CH files, committed once and never regenerated.
  - `tests/test_donate_raw_replies_export.py`: SC-01 – SC-06, SC-09 (export half), CK-STATIC, CK-NOSTORE.
  - `tests/test_donate_raw_replies_intake.py`: SC-09 (intake half), SC-10 – SC-12.
  - `tests/test_donate_raw_replies_eval.py`: SC-13, SC-14.
  - `tests/test_donate_raw_replies_docs.py`: SC-08, CK-DOCS.
  - Browser additions in `tests/test_donate_browser.py`: SC-07, SC-01.8.
  - SC-15 extends `tests/test_reading_stages_retention.py`.
- **Command.** `python -m pytest tests/test_donate_raw_replies_*.py tests/test_donate_browser.py tests/test_donations.py tests/test_donation_api.py tests/test_evals.py tests/test_reading_stages_retention.py -q`.
  The full suite (`python -m pytest -q`) is the final gate (FR-09).
- **Cleanup.** `tmp_path` only; stop `local_model` and `chunked_model`. CK-REPO: after the suite, `git status --porcelain`
  shows no new file outside `tmp_path`.

## Characterization first (CH)
Captured by the first slice **before any `src/` or `evals/` change**, committed under `tests/donate_raw_replies_data/`, and never
regenerated afterwards.
- **CH-1 Pre-feature bundle.** `pre-feature.zip`, exported by today's code from an FX-PH library with donor `d07`, plus
  `pre-feature.json`, which holds its sorted member list and its manifest with `bundle_id`, `created_at` and `case_id` masked.
  All content is synthetic.
- **CH-2 Schema.** The `sqlite_master` `sql` of an FX-LIB library that has one check and one export, sorted.
- **CH-3 Donate panel inventory.** From `index.html`, inside `#donate-panel`: the sorted list of `id` attributes, and the sorted
  list of `(tag, id, type)` for every `button`, `input`, `select`, `textarea` and `a`.
- **CH-4 Check folder.** The sorted relative file list of `Donations/checks/<id>/` after start → finish → export of FX-PH, with
  and without one box.
- **CH-5 Pre-feature case.** The `case.json` written by today's `intake.add` of CH-1 (`added_at` and `split` masked), plus
  today's `intake list` line for that case.
- **CH-6 Manifest case keys.** The key set of a case entry today: `case_id, document_type, source_kind, redacted, pages,
  original, extraction_version, home_currency, answers_format, answers_from`.

## Fixtures
- **FX-LIB**: an empty synthetic library (`Manager` on `tmp_path`) with `local_model`.
- **FX-MARK**: reply-only markers `ZQX-RAW-DON-<case>-<n>`. Each sits in a shadowed key of the stub vision reply, so it is in
  the reply bytes but not in the parsed lines, the record or the database (reading-stages N2). Every reply this feature
  carries has a distinct marker.
- **FX-PH**: a receipt photo (`form="scan"`) read on the first try. The reply is `main_reply` with marker `PH`. It is recorded
  and verified automatically (`record_receipt`). Its run folder holds `raw-reply-page-1-main.txt`.
- **FX-PH-ROT**: FX-PH read with `clockwise_rotation` 90 (the option `receipt_service.py:68` stores).
- **FX-RS**: a photo whose first reply is invalid (`R-BAD`) and whose rescue is valid (`rescue_reply`, marker `RS`). It keeps
  `raw-reply-page-1-rescue.txt` only.
- **FX-MX**: the mixed PDF `write_mx1`. Page 1 has a text layer; page 2 is scanned and read by the stub (marker `MX`).
- **FX-SC2**: a two-page `image_pdf` statement, or another document kind the plan picks that is donatable by hand. Both pages
  are scanned, with markers `S1` and `S2`.
- **FX-TXT**: a `native_pdf` receipt (`record_receipt(form="native_pdf")`). No vision call is made.
- **FX-HUGE**: a photo whose vision reply is 1,048,577 bytes of UTF-8, sent by `chunked_model`. Its record says
  `missing`/`too_large`.
- **FX-BUNDLE(spec)**: a writer for hand-built zips. It starts from a valid exported bundle (SC-01's) and changes exactly one
  thing per variant (manifest keys, members, names, sizes, bytes). Used only for intake tests.
- **FX-CORPUS**: a non-synthetic corpus in `tmp_path`. It is made by `intake.add` of SC-01's zip (donor `donor-a`) and one
  FX-TXT bundle or redacted bundle (donor `donor-b`). Cases are admitted, and `rng` is `AlwaysTest` (test split), as in
  `tests/test_evals.py`.

## SC-01: an unredacted photo check carries its reply (journey)
Requirement IDs: FR-01, FR-02, FR-04, FR-05, FR-06
Environment: FX-LIB with FX-PH; API `app` fixture.
Nondeterministic components: models stubbed (exact bytes); ids checked by shape.
Initial state: one recorded receipt, no check, `Donations/` absent or empty, `exports/` empty.
Actions/checkpoints:
1. Start a check from the receipt (built), finish it with all fields `correct` → `status` `checked`. The check folder file list
   equals CH-4 (no box). C-NOMARK passes on `Donations/checks/`.
2. `POST /api/donations/bundles {check_ids:[id], donor:"d07"}` → 200. The body has `bundle_id`, `name`, `cases` 1, `bytes`, and
   `with_reading` 1. The body text passes C-NOMARK.
3. `GET /api/donations/bundles/{name}` → the zip bytes equal `exports/<name>`. This is the only response in the test that holds
   the marker.
4. C-ZIP: the members are exactly {`manifest.json`, `cases/<c>/original.<ext>`, `cases/<c>/answers.json`,
   `cases/<c>/proposal.json`, `cases/<c>/raw-replies/page-1-main.txt`}.
5. `raw-replies/page-1-main.txt` is byte-equal to `extracted/<parse_run_id>/raw-reply-page-1-main.txt`, and it holds marker
   `PH`. The manifest case passes C-MAN with `status` `included`, `clockwise_rotation` 0, and one reply
   `{file, page:1, region:null, attempt:"main", prompt_version:<record's>, bytes:<file length>}`.
6. With FX-PH-ROT in place of FX-PH, `clockwise_rotation` is 90 (R5).
7. `GET /api/donations` and `GET /api/donations/checks/{id}` both pass C-NOMARK. C-DB passes. `donation_checks.exported_in`
   is the zip name, as today.
8. Browser (`test_donate_browser.py`): tick the check on the Donate page and press Save → the notice reads exactly "Saved {name}
   with 1 document. Hand it to the person collecting donations; nothing was sent. 1 of them include the model's reading of the
   text." (the FR-06 sentence is appended with a space). With two carried checks it says "… 2 documents … 2 of them include the
   model's reading of the text."
Expected final state:
- Database: one check row, with `exported_in` set; no column or value holds the marker; the schema equals CH-2.
- Filesystem: one zip in `Donations/exports/`; the run folder is byte-unchanged (C-TREE before = after); no marker under
  `Donations/` outside the zip.
- UI: the notice as in step 8.
Failure/retry variants:
- **SC-01-V1, built check vs check by hand.** FX-PH donated by hand (`finished_by_hand`) → the same members and the same
  `raw_replies` as step 5 (FR-01).
- **SC-01-V2, Read again after a check by hand.** Start a check by hand on FX-PH (marker `PH`), then Read again with a new stub
  reply (marker `PH2`), then finish and export → the zip carries the reply of the run named by the check's `extraction_run_id`
  (marker `PH`). Marker `PH2` occurs in no member (FR-01 b).
- **SC-01-V3, Read again after a built check.** → Export is refused as stale, as today. No zip is written, and `exports/` is
  unchanged.
- **SC-01-V4, the same check exported twice.** Two zips, both carrying the reply, with different `bundle_id`s. Nothing is
  stored between the two exports (the CH-2 schema is unchanged, and the check row differs only in `exported_in` and
  `exported_at`).
- **SC-01-V5, two-case manifest snapshot (FR-04 acceptance).** FX-PH plus a second FX-PH-like check with one box, exported in
  one bundle → case 1 is `included`, case 2 is `left_out`/`redacted`. The manifest is snapshot-compared with ids,
  `created_at` and `bytes` masked.
Evidence: pytest output; the member list; a hash comparison of the reply members against the run folder.
Cleanup: tmp_path.

## SC-02: redaction drops the reply, and removing the boxes brings it back
Requirement IDs: FR-01, FR-04 (Invariant "Redaction wins")
Initial state: SC-01 after step 1 (finished check, no box).
Actions/checkpoints:
1. Save one box on page 1, then export → manifest `redacted` true and `raw_replies` exactly
   `{"status":"left_out","reason":"redacted"}`. No `raw-replies/` member exists. C-NOMARK passes on every member, including the
   redacted original and `manifest.json`. No `prompt_version` and no `bytes` key appears anywhere under that case.
2. `with_reading` is 0. The browser notice is exactly the CH notice text for one document, with nothing appended.
3. Use "Remove blacked-out areas" (`redactions` = `[]`), finish, then export again → `included`, and the reply is byte-equal to
   the run folder's file, as in SC-01.5.
4. The check row's columns after step 3 hold no new value about eligibility (CH-2 schema; FR-01 says eligibility is "never
   stored").
Failure variants:
- **SC-02-V1, redaction beats every other reason.** A redacted FX-TXT check and a redacted check with no stage record both have
  `reason` `redacted`. **(G-2)**
- **SC-02-V2, one bundle mixing redacted and unredacted checks of the same kind.** Each case follows its own boxes.
- **SC-02-V3, consistency.** For every case of every zip made in this file, `redacted == true` implies `left_out`/`redacted`.
  This checks that eligibility is decided from the same boxes as the redacted original, in the same export call.
Expected final state: two zips (step 1 and step 3). The DB schema equals CH-2.

## SC-03: mixed PDF and text-only PDF
Requirement IDs: FR-02, FR-01
Initial state: FX-LIB with FX-MX and FX-TXT, each with a check by hand finished.
Actions/checkpoints:
1. Export both in one bundle.
2. FX-MX case: exactly one reply member, `raw-replies/page-2-main.txt`, byte-equal to its run folder file (marker `MX`). The
   manifest lists one reply with `page` 2. No `page-1-*` member exists.
3. FX-TXT case: `{"status":"left_out","reason":"text_only"}`, and no member under `raw-replies/`.
4. `with_reading` is 1.
Variants:
- **SC-03-V1, both pages scanned (FX-SC2).** Two members, for page 1 and page 2. The manifest lists them in page order (an
  order is asserted only if the plan fixes one; the member set is asserted always).
- **SC-03-V2, a PDF reading of a page subset (`pages` option).** Only the pages read have replies, and each reply's `page` is
  the page number in the original (R5).

## SC-04: the rescue attempt is the one carried
Requirement IDs: FR-02
Initial state: FX-RS, built check, finished.
Checkpoints: Export → exactly one member, `raw-replies/page-1-rescue.txt`, byte-equal to `raw-reply-page-1-rescue.txt`, with
manifest `attempt` `"rescue"`. The invalid first reply (never kept, D4) occurs in no member.

## SC-05: all-or-nothing faults
Requirement IDs: FR-03, FR-05
Environment: FX-LIB. For each variant, a fresh library with the fault applied **after** the check is finished and **before**
export. The reference export `ref` for C-SAME is the same check exported before the fault, or a twin library without the fault.
Expected for every variant:
- `export` succeeds, and the zip is saved.
- The case is `left_out` with the reason given below. No member exists under `raw-replies/`.
- C-SAME(case, ref) passes.
- `with_reading` counts only the healthy cases.
- C-NOMARK passes on every zip member, on log records (`caplog` at DEBUG), on the API response, on `Donations/checks/` and in
  C-DB.

| Variant | Fault | Reason |
|---|---|---|
| V1 | Reading with no stage record: `stage-record.json` removed (a reading made before reading-stages, or a restored library) | `no_record` |
| V1b | `stage-record.json` unreadable (invalid JSON, or wrong `run_id`) → `record` gives None | `no_record` |
| V2 | FX-HUGE: the record says `missing`/`too_large` | `incomplete` |
| V2b | Reply write failed at reading time: the record says `missing`/`write_failed` | `incomplete` |
| V3 | Reply file deleted from the run folder | `incomplete` |
| V4 | Reply file one byte longer (size ≠ record `bytes`) | `incomplete` |
| V4b | Reply file truncated by one byte | `incomplete` |
| V5 | Read error injected for the reply file | `unreadable` |
| V6 | Run-folder file larger than 1 MiB, with the record's `bytes` edited to match | `incomplete` |
| V7 | Record's `raw_reply.file` edited to a name that does not match `raw-reply-page-N[-region-M]-main\|rescue.txt` | `incomplete` |
| V8 | Reply file replaced by bytes of the same length that are not valid UTF-8 | `incomplete` or `unreadable` **(G-1)** |
| V9 | FX-SC2: page 2's reply deleted, page 1's intact | `incomplete`, and page 1's reply is **not** in the zip (all or nothing) |
| V10 | FX-SC2: the record's page-2 `image_reader` entry removed (the reading has a scanned page with no reply entry) | `incomplete` |
| V11 | Two-case bundle: case A has V3, case B is healthy | A is `left_out`/`incomplete`; B is `included`; `with_reading` 1 |

Extra checkpoint for V5: the log line or error type recorded (if any) holds the exception type only. It holds no path inside
the run folder beyond the run id the plan allows, and no reply text.
Cleanup: tmp_path.

## SC-06: zip-write failure leaves nothing behind
Requirement IDs: FR-05
Initial state: SC-01 after step 1. C-TREE of `Donations/` and C-DB taken.
Actions/checkpoints:
1. Fail the writer on the member written right after `cases/<c>/raw-replies/page-1-main.txt` (the plan names the order; if the
   reply is the last case member, fail on `manifest.json`) → `export` raises, as today, and the API returns today's error
   status with a `detail` that passes C-NOMARK.
2. `Donations/exports/` holds no zip and no temporary file. C-TREE of `Donations/` equals its state before the call, apart
   from files that today's code also writes before the zip (CH-4). No file under `Donations/` passes a marker search.
3. `donation_checks.exported_in` and `exported_at` are unchanged. C-DB passes. `caplog` passes C-NOMARK.
4. The scratch area the plan uses (if any) holds no file with the marker. The system temp dir is checked as well, by marker
   search of files created during the call.
5. Retry with the fault removed → one zip, carried as in SC-01.5.
Variants:
- **SC-06-V1.** The writer fails on the reply member itself → same outcome as steps 2–5.
- **SC-06-V2.** A check fails validation (stale, or in Trash) in a bundle with a healthy carried check → refused before any
  write, as today. No zip, and the run folder is unchanged.

## SC-07: Donate page wording (browser)
Requirement IDs: FR-07, R1, R2
Environment: FX-LIB with one finished check; Playwright, as in `test_donate_browser.py`.
Checkpoints:
1. Open `#/donate`.
2. The "Ready to donate" panel (`#donate-ready-title`'s section) shows the OD-3 list text exactly: "The file holds each original
   (with any parts you blacked out), your checked answers, what Home Manager read, and the model's reading of the document's
   text, word for word. If you black out anything on a document, its reading of the text is left out."
3. Open the check.
4. The source pane's hint paragraph (below `#donate-clear-boxes`) contains today's sentence followed by "Blacking out any area
   also leaves the model's reading of this document's text out of the donation."
5. Both texts are in static `index.html`, either inside the existing `p.muted.small` or in one new `p.muted.small` each. A grep
   of `index.html` finds each sentence once.
6. The `#donate-panel` inventory (ids, and interactive `(tag, id, type)` tuples) equals CH-3. No new control, and no opt-out
   (R2).
7. The CSP is unchanged: no inline script or style added (`docs/ui.md` "Screen rules").

## SC-08: consent form test (FR-08, FR-09)
Requirement IDs: FR-08, FR-09, OD-2, OD-3
Environment: the repo file `docs/donation-consent.md`, read from the checkout only.
Design: a pure checker `consent_problems(text) -> list[str]` in `tests/test_donate_raw_replies_docs.py`, plus one test that
applies it to the real file.
Checkpoints:
1. The real file under "The file contains" has a bullet whose text is exactly the OD-3 consent bullet: "**The model's reading of
   the text:** what Home Manager's local model wrote down, word for word, when it read each photo or scanned page. It's left
   out of any document you black anything out on." The checker passes it.
2. The real file contains no `[date`. Its retention bullet reads "until **two years after the date you sign below**, then I
   delete them unless you agree to keep them longer." (OD-2; the bold markup may follow the plan's text, the words may not
   change).
3. Negative cases, on copies held in memory: the bullet removed → one problem; `[date, e.g. two years from today]` restored →
   one problem; the bullet moved outside "The file contains" → one problem.
4. FR-09: `python -m pytest --collect-only -q` with the default `addopts` collects the test. It has no `lmstudio` mark, no
   skip and no `xfail`.
5. `docs/open-work.md` no longer has the "Donation consent" item or item 4 (CK-DOCS).

## SC-09: pre-feature bundles and checks
Requirement IDs: FR-10, FR-12
Checkpoints:
1. Export half: a check created and finished through today's code path (CH-2 schema, no migration; the same `start`/`save`
   calls as before the change), exported after it, carries replies when eligible. This is the same as SC-01.5.
2. Export half: a donation zip saved before the change (a copy of CH-1 placed in `exports/`) is byte-unchanged after a new
   export and after a library reopen (never rewritten).
3. Intake half: `intake.add` of CH-1 → taken in. The case folder has no `raw-replies/`. `case.json` validates and records
   `raw_replies` as none **(G-3 for the exact shape)**. The `list` line has no `reading` mark.
4. A pre-feature `case.json` (CH-5, without a `raw_replies` key), placed in a corpus, still loads through `corpus.case`. It reads
   as none, and `list` prints it as in CH-5 (`CaseInfo` forbids extra keys, so the new key must be optional with a default).
5. `--donated-readings` on that corpus → the case is `not_run: no_donated_reading`.

## SC-10: intake refusals reject the whole bundle before writing
Requirement IDs: FR-11 (Invariant "Untrusted text")
Environment: a non-synthetic corpus in `tmp_path` with one existing admitted case from another donor (so that "unchanged" is
not vacuous). Bundles come from FX-BUNDLE, starting from SC-01's zip plus a second healthy case where noted.
Expected for every variant: C-REFUSE through `intake.add` **and** through `python -m evals.intake add`. Stdout and stderr pass
C-NOMARK and hold no reply text. A corrected bundle with the same `bundle_id` is then taken in (the refusal recorded nothing).

| Variant | Change | Rule named |
|---|---|---|
| V1 | Redacted case (`redacted` true) with `raw_replies.status` `included` and a listed member | redacted case with replies |
| V2 | Redacted case, `left_out`/`redacted`, but holding a `raw-replies/` member | redacted case with replies |
| V3 | `included` case plus one reply member the manifest does not list | unlisted reply |
| V4 | Unredacted `left_out` case (any reason) holding a reply member | unlisted reply |
| V5 | Reply of 1,048,577 bytes, with `bytes` matching | too large |
| V6 | Reply size ≠ `bytes` | size mismatch |
| V7 | Bad names: `raw-replies/page-1-other.txt`, `raw-replies/sub/page-1-main.txt`, `page-1-main.txt` under another case's folder, `raw-replies/page-x-main.txt` | name |
| V8 | Name disagrees with its own entry (file `page-2-main.txt`, entry `page` 1; or the entry's `attempt` `rescue`) | name / entry mismatch |
| V9 | `page` 0, and `page` = `pages` + 1 | page out of range |
| V10 | Two replies for one (page, region): `page-1-main.txt` and `page-1-rescue.txt` | duplicate page |
| V11 | Reply bytes are not valid UTF-8 | not UTF-8 |
| V12 | A listed file missing from the zip | listed file absent |
| V13 | A reply member under `cases/<id>/raw-replies/` for a case id the manifest does not list | unlisted reply |
| V14 | Case 1 healthy and case 2 breaking V6 → nothing from case 1 is written either | size mismatch |
| V15 | Malformed `raw_replies`: unknown `status`, `replies` not a list, or a reply entry missing `bytes` | **(G-4)** |

Positive boundary variants (taken in): a reply of exactly 1,048,576 bytes; a region reply `page-1-region-2-main.txt` with
matching `region` 2. An `included` case with an empty `replies` list is not asserted either way **(G-5)**.

## SC-11: intake keeps replies with the case
Requirement IDs: FR-12
Initial state: an empty non-synthetic corpus; SC-01's zip and SC-03's zip.
Checkpoints:
1. `intake.add(SC-01 zip)` → one case. `donors/d07/cases/<c>/raw-replies/page-1-main.txt` is byte-equal to the zip member.
2. `case.json` validates (`CaseInfo`). Its `raw_replies` holds the status `included`, `clockwise_rotation`, and the list
   `{file name, page, region, attempt, prompt_version, bytes}`. It holds no reply text (C-NOMARK on `case.json`).
3. `python -m evals.intake list <corpus>` → that case's line contains `reading`. The SC-03 text-only case's line does not. The
   rest of each line equals today's format (CH-5).
4. Adding the same zip again → refused by `bundle_id`, as today. C-TREE is unchanged.
5. The SC-03 zip: the mixed case keeps one reply (page 2); the text case records none (G-3).

## SC-12: withdrawal and drop
Requirement IDs: FR-13
Initial state: FX-CORPUS after a `--donated-readings --capture-stages` run (SC-13) and a `replay --stage parser` run, both of
which include `donor-a`'s case. `donor-b` also has a case with replies (a second FX-PH bundle, marker `PHB`).
Checkpoints:
1. `intake.drop(corpus, case_a)` → `raw-replies/` is still present and byte-unchanged; the status is `dropped`.
2. `intake withdraw donor-a` → C-NOMARK(marker `PH`) passes over the **entire** corpus tree: cases, `results/*/stages/*`,
   replay folders, `outputs.jsonl` and report files. `donor-a` is in `withdrawn`.
3. Marker `PHB` (`donor-b`) is still present, byte-unchanged, in `donor-b`'s case and captures.
Variant **SC-12-V1**: the first deletion of a stage folder fails (the stage-replay FR-26 double) → a pending withdrawal is
recorded. Rerunning `withdraw` finishes it, and step 2 then holds.

## SC-13: `--donated-readings` (journey)
Requirement IDs: FR-14 (R4, R5)
Environment: FX-CORPUS (case A: SC-01's photo; plus a FX-MX case) and two more cases: case N, without replies (a pre-feature
bundle), and case V, whose manifest `prompt_version` was altered before intake. The candidate config names a vision model
`stub-vision-DON` and a stub reasoning model whose outputs are SC-01's.
Checkpoints:
1. `run(corpus, config, capture_stages=True, donated_readings=True)` → C-REQ: **zero** vision requests. Only reasoning requests
   are made.
2. Variant name is `<candidate>@donated-reading`. `run.json` names no vision model for it.
3. Case A: `stages/<variant>/<A>/0/reader/page-1-main.txt` is byte-equal to the donated reply. For a rescue case (FX-RS bundle)
   the artifact is `page-1-rescue.txt`, and the reading's attempt is `rescue`.
4. Case A: the `final` record equals the source library's record for the same receipt, with ids, run ids and timestamps
   stripped (`reading_stages_fixtures.stripped`). The FX-MX case's page 1 is read from the PDF text and page 2 from the donated
   reply.
5. Case N is `not_run: no_donated_reading`. Case V is `missing: incompatible`. Neither is scored, and neither is counted in
   accuracy.
6. `decision_rows` contains no row for the variant. The report shows it apart, as known-good is shown. It is not used as the
   previous run for a regression diff **(G-7)**.
7. `summary.json` passes `check_summary`. Its keys are a subset of `allowed_keys()` (no new key).
8. `python -m evals.replay --stage parser` on this run → completes with zero model requests (C-REQ empty). It prints the
   existing "N test cases included" line (R4).
Variants:
- **SC-13-V1, rotation.** An FX-PH-ROT bundle → the rebuilt reading uses rotation 90. The `final` record equals the source's.
- **SC-13-V2, region reply (R5).** A case with region replies (hand-built from a reading-stages region run, or FX-BUNDLE) is
  either read with its region images **or** reported `missing: incompatible`. It is never read as a whole page. Which of the
  two applies depends on the plan's confirmation of the spec's "Unknowns" **(G-8)**.
- **SC-13-V3.** A reply that the app's format parser refuses (valid UTF-8 that is not a v7-lines reply, taken in by intake) →
  `missing: incompatible`. The other cases are unaffected.

## SC-14: forbidden combinations are refused before anything is written
Requirement IDs: FR-14
Checkpoints: for each of `--known-good`, `--vision-only`, `--formats v7-lines`, `--compare-schema` combined with
`--donated-readings --capture-stages`; `--donated-readings` without `--capture-stages`; and `--donated-readings` on
`evals.synthetic.create(...)` → non-zero exit from the CLI (or `ValueError` from `run`), C-TREE of the corpus unchanged, no
`results/` entry, and C-REQ empty.

## SC-15: shares, backups and family copies hold no reply bytes
Requirement IDs: FR-15 (extends reading-stages SC-13)
Initial state: FX-LIB with FX-PH and FX-MX readings (markers `PH`, `MX`), one finished check for each, and one saved donation
zip that carries both (checked with C-ZIP first, so the negative test is not vacuous).
Checkpoints:
1. Backup (`BackupService`) → no entry named `raw-reply-*`. No `Donations/` entry. Marker search over every backup file
   (unpacked) finds nothing. The only file from `extracted/<run>/` is `preview.png`, as in SC-13.2.
2. `.hmshare` (`export_share`, decrypted with `share_entries`) → the same assertions.
3. Family push (`seal_copy`/`seal_blob`; decrypt every sealed payload with `read_sealed`) → no marker. The payload set equals
   the CH5 `family_push` set used by reading-stages.
4. C-DB passes after the export.
5. Negative control: the reading-stages `leaking` double (a backup that copies a reply) makes check 1 fail. This proves the
   search sees replies.

## CK-STATIC: one reader of the run folder (FR-05)
1. `src/home_manager/documents/donations.py` (and any new donation module) contains no `raw-reply`, no `REPLY_FILE`, no
   `extracted` path build and no `stage-record`. Reply bytes come only from a `reading_stages` function.
2. The new `reading_stages` function is the only place, apart from the existing `raw_replies`, that opens a reply file (a grep
   for `REPLY_FILE`/`reply_name` users).
3. No `log.*` call in the export path formats a reply or a reply path.

## CK-NOSTORE: no new store (Invariants)
The `sqlite_master` of FX-LIB after SC-01 equals CH-2. No new settings key. The `Donations/checks/<id>` file list equals CH-4 in
SC-01 and SC-02.

## CK-DOCS (FR-16)
The four doc sections named in FR-16 mention `raw-replies/`, `raw_replies`, `--donated-readings` and "left out when redacted".
`evals/README.md` lists `--donated-readings`. Every `docs/<doc>.md "Heading"` citation in `src/`, `evals/` and `tests/`
resolves to an existing heading (reuse the citation checker in `tests/test_stage_replay_docs.py` if it has one; otherwise grep).
No heading is renamed (the heading list of the touched docs ⊇ the heading list at HEAD).

## Failure, retry and duplicate variants (summary)
| Situation | Where | Expected |
|---|---|---|
| Reply missing, oversized, mismatched, unnamed, or unreadable | SC-05 | `left_out`, file saved, other members unchanged |
| Zip write fails | SC-06 | No zip, no marker under `Donations/`, DB unchanged, retry works |
| Same check exported twice | SC-01-V4, SC-02 | Each file follows the rules at that moment |
| Read again after a check | SC-01-V2/V3 | By hand: original run's reply; built: stale refusal |
| Intake of the same bundle twice | SC-11.4 | Refused by `bundle_id` |
| Intake violation in any case | SC-10 | Whole bundle refused, nothing written |
| Withdrawal interrupted | SC-12-V1 | Pending, then finished |
| Restart | n/a | No new state (spec): CK-NOSTORE |

## Traceability
| FR | Scenarios / checks | Test file |
|---|---|---|
| FR-01 | SC-01, SC-01-V1–V4, SC-02 | test_donate_raw_replies_export.py |
| FR-02 | SC-01.5, SC-03, SC-04 | test_donate_raw_replies_export.py |
| FR-03 | SC-05 | test_donate_raw_replies_export.py |
| FR-04 | C-MAN, SC-01.4–.6, SC-01-V5, SC-02.1 | test_donate_raw_replies_export.py |
| FR-05 | SC-06, SC-05 (logs), SC-01.2/.7, CK-STATIC | test_donate_raw_replies_export.py |
| FR-06 | SC-01.2, SC-01.8, SC-02.2 | export + test_donate_browser.py |
| FR-07 | SC-07 | test_donate_browser.py |
| FR-08 | SC-08.1–.3, .5 | test_donate_raw_replies_docs.py |
| FR-09 | SC-08.4 | test_donate_raw_replies_docs.py |
| FR-10 | SC-09 | export + intake |
| FR-11 | SC-10 | test_donate_raw_replies_intake.py |
| FR-12 | SC-11, SC-09.3–.4 | test_donate_raw_replies_intake.py |
| FR-13 | SC-12 | test_donate_raw_replies_intake.py |
| FR-14 | SC-13, SC-14, SC-09.5 | test_donate_raw_replies_eval.py |
| FR-15 | SC-15 | test_reading_stages_retention.py |
| FR-16 | CK-DOCS (plus diff review) | test_donate_raw_replies_docs.py |
| Invariants | SC-02-V3, CK-NOSTORE, C-MAN.4, SC-10 | as above |

No new SC ids were added. The SC-xx-Vn variants and the CK checks expand existing rows.

## Gaps (spec not changed; reported for the spec author / plan)
- **G-1. Reason for a reply that is not valid UTF-8 at export.** FR-03 requires valid UTF-8 but maps it to no reason.
  *Recommended:* `incomplete` (the file does not match what the record says was kept). SC-05-V8 asserts `left_out` and one of
  the two reasons until this is decided.
- **G-2. Reason precedence.** The spec does not say which reason wins when several apply: redacted and text-only, text-only
  with no record, or `incomplete` with `unreadable`. *Recommended:* `redacted` > `text_only` > `no_record` > `unreadable` >
  `incomplete`. "Redaction wins" supports `redacted` first; the rest is unspecified. Telling `text_only` apart from
  `no_record` for a text PDF needs the run's page methods, not the record.
- **G-3. Shape of "none" in `case.json`.** FR-12 says a case without replies "has `none`". The spec does not say whether that
  is the string `"none"` or `{"status": "none"}`, or whether a `left_out` reason (for example `redacted`) is kept. The
  contract asserts the meaning only; the plan must fix the shape.
- **G-4. Malformed `raw_replies` with no reply members.** Examples: an unknown status, or `included` with an empty or invalid
  list. FR-11 lists no rule for these. *Recommended:* refuse the bundle.
- **G-5. `included` with an empty `replies` list.** This is not possible from a correct export (a text-only case is
  `left_out`), so intake could refuse it. Not specified.
- **G-6. `clockwise_rotation` for PDF readings.** FR-04 requires the key on every `included` case. Whether a PDF run has the
  option, and whether its value is always 0, is not stated. The contract asserts that it equals the run's option.
- **G-7. "Like known-good" for regression diffs.** Known-good runs are excluded from regression diffs
  (`NOT_COMPARED_MODES`). FR-14 says only "never ranked or given to decision.py". SC-13.6 asserts the exclusion by analogy; it
  should be confirmed.
- **G-8. Region replies may be unreachable from the app.** Files with several receipts (`segments`) are refused for donation,
  so it is unclear whether any donatable check ever has region replies. If none can, FR-04 and FR-14 region handling is tested
  only through hand-built bundles and unit-level records. The `--known-good` stand-in refuses region pages today
  (`seed.py:106-107`). The spec leaves this to planning.
- **G-9. Text-only cases under `--donated-readings`.** By the letter of FR-14, a text PDF case has no donated replies, so it is
  `not_run: no_donated_reading`, even though it needs no vision model. The contract follows the letter. Flagged in case
  running them was intended.
- **G-10. Same-size tampering.** FR-03 checks only the size against the record. A reply edited to different bytes of the same
  length is carried. This is acceptable by the spec, and no test asserts otherwise.
- **G-11. `raw_replies()` today** silently skips non-`kept` entries and does not compare sizes. FR-03 therefore needs a new
  or changed `reading_stages` function. CK-STATIC covers this; the plan must keep the existing callers' behaviour
  (reading-stages tests).

## Questions for the human
None block the contract. G-1, G-2, G-3 and G-9 are product-visible (manifest reasons and corpus records). The recommendations
above can be taken as defaults unless the human objects.
