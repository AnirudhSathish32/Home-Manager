# Donate raw replies: the model's reading of the text in unredacted donations
Feature: donate-raw-replies

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

Amends: `specs/reading-stages/spec.md` (approved), only where it says raw replies are in no donation:
its D5 note ("Their inclusion in donations is feature 4 … until then they are in no donation", `:26-27`), the
Invariants bullet "never in donations (feature 4 decides that)" (`:231`) and FR-18's "any API response" (`:218`), which
this spec narrows by exactly one carrier: the donation file and its download (`GET /api/donations/bundles/{name}`). Every
other reading-stages rule (never in the database, backups, `.hmshare`, family copies, logs, errors, records, prompts,
pages or any other API response) stays as approved. This is feature 4 of `specs/reading-stages/interview.md` (D13).

## Decisions already made (not to be re-asked)
From `specs/reading-stages/interview.md`; numbers are the interview's.
- **D4.** The app keeps only the raw reply of a successful reading, the reply it was parsed from, in the reading's run
  folder.
- **D5.** Raw replies may leave the run folder only in donations, and only when the donor redacted nothing: any
  redaction drops them from that donation, because the reply was read from the unredacted original. The Donate page says
  plainly that the model's reading of the text is included. `docs/donation-consent.md` gains a line about it before the
  first such donation. Never in `.hmshare` or family copies.
- **D13.** Its own spec, approval, plan and approval; may be built any time after `reading-stages`.
- **D14.** A raw reply that could not be saved leaves the reading unchanged and its stage record says `missing`.
- **Interview "Open questions".** The retention date in `docs/donation-consent.md` is unfilled and must be set before
  the first donation, including one with raw replies.

## Goal / users / scope / non-goals

**Goal.** A donation file carries, for each document the donor blacked nothing out on, the exact text the local vision
model answered when it read that document's photo or scanned pages: the raw reply the app already keeps. The collector's
eval suite takes it in with the case and can run the stages after the image reader on it (format parser, shared page,
engines, handoff, reasoning) without a vision model, so the donated corpus measures the app's own readings, and
parsers can be replayed on them (D9 goal 3; `docs/evals.md` "Stage capture and replay" → "No replay of the reader").

**Users.** Donors (the library owner, friends and family) on the Donate documents page; the collector running
`evals/intake.py` and `evals/run.py` in their own terminal.

**In scope.**
1. Export: which checks carry raw replies, which replies, where in the zip, and what the manifest says.
2. The Donate page wording (list view and check view) and the export notice.
3. `docs/donation-consent.md`: the new line and the retention date, with a test that holds the form ready.
4. Intake: validating and keeping donated replies with the case; withdrawal deleting them.
5. One eval use: a run mode that reads each case from its donated replies instead of calling a vision model
   (OD-1 recommends it in scope).
6. Explicit tests that `.hmshare` files, backups and family copies never hold a raw reply, also after a donation file
   with replies was saved.
7. Docs: `docs/evals.md` "Donating documents" and "Stage capture and replay", `docs/documents.md` "Reading documents"
   ("Never copied" bullet), `docs/open-work.md` (drop item 4), headings unchanged.

**Non-goals.**
- Any other reading artifact in a donation: the stage record, the shared page, `result.json` lines, the engine rows,
  failed attempts (never kept, D4), the reasoning model's replies.
- A per-donation or per-check opt-out control. The only way to leave the reading out is to black something out (D5;
  see candidate R2).
- Replies of readings made before `reading-stages` (none exist, `docs/documents.md` "Reading documents"), and
  re-reading documents to make one.
- Rewriting donation files already saved, or donation checks already in the database.
- Donating statements built from review, image groups, or files with several receipts (still refused,
  `src/home_manager/documents/donations.py:144-149`).
- Ranking the donated-reading variant against vision candidates, or any new key in `summary.json`.
- Showing a raw reply anywhere in the app.

## Existing behavior (verified paths)

**Kept replies** (`src/home_manager/documents/reading_stages.py`, `docs/documents.md` "Reading documents").
- One file per successful attempt the reading was parsed from, `raw-reply-page-N[-region-M]-main|rescue.txt`, directly
  in `extracted/<run id>/` (`reading_stages.py:34,38-39`). Embedded-text PDF pages have none. A reply over
  `RAW_REPLY_LIMIT` = 1 MiB UTF-8 is not written; the record says `missing` / `too_large`, a failed write `missing` /
  `write_failed` (`:29,64-81`).
- `stage-record.json` lists each page/region's `image_reader` stage with `model_id`, `prompt_version`, `attempt` and
  `raw_reply` `{status, reason?, file?, bytes?}` (`:114-129`). Readings without a record are valid (`record` → None,
  `:170-184`).
- `raw_replies(store, run_id)` returns `{page, region, attempt, status, bytes}` for each `kept` entry whose file exists;
  `[]` without a record (`:187-201`). It does not compare the file's size with the record's `bytes`.
- A run that does not publish has none (`discard`, `sweep`, `:206-274`). A reused reading (same bytes and options)
  shares the original run's files.

**Donation checks and export** (`src/home_manager/documents/donations.py`, `docs/evals.md` "Donating documents").
- A check stores `extraction_run_id`; the extraction run names its `parse_run_id`, whose run folder holds the replies
  (`donations.py:135-139,194,316`). A built check whose record was read again is stale and refused at export
  (`:527-534,778-780`); a check by hand keeps the run it started from.
- **Redaction** is the only way a donor removes content: boxes in `donation_checks.redactions_json`, saved by `save`
  (`:640,679`), at most 50, each on a page (`:721-735`). There is no field-level redaction, no page dropping and
  no page selection on the Donate page (a PDF donation is the whole file, 1–20 pages, `donation_worker.py:14,26-27`).
  At export, `original(row)` returns the preserved original byte-for-byte when there are no boxes, else a copy with the
  boxes burned into page images (a PDF becomes an image PDF); `redacted` is `bool(boxes)` at that moment (`:816-834`).
  Boxes can be cleared again ("Remove blacked-out areas", `index.html:860`).
- The zip holds `manifest.json` (`format` `home-manager-donation/1`, `bundle_id`, `donor`, `created_at`, per case
  `case_id`, `document_type`, `source_kind`, `redacted`, `pages`, `original`, `extraction_version`, `home_currency`,
  `answers_format`, `answers_from`) and per case `original.*`, `answers.json`, `proposal.json` (`:761-814`). A failure
  while writing removes the partial zip (`:806-808`). The zip lives in `<library>/Donations/exports/` and is downloaded
  through `GET /api/donations/bundles/{name}` (`app/api.py:1415-1423`, `donations.py:836-842`).
- The image an image reading was read from is the run's preview, derived from the preserved original with the run's
  `clockwise_rotation` option (`receipt_service.py:56,68,213`); a PDF reading may cover a page subset (`pages` option,
  `:68`).

**Where libraries go.** Backups and `.hmshare` copy the database, originals, managed Library files and only
`extracted/<run_id>/preview.png` (`library/backup.py:35,142-163`); `Donations/` is not copied. Family copies carry the
database and the originals records cite (`tests/test_reading_stages_retention.py:1-10`, SC-13). `donation_checks`
rows are in the database.

**The Donate page** (`src/home_manager/app/static/index.html:805-880`, `app/static/donate.js`). "Ready to donate" says
"The file holds each original (with any parts you blacked out), your checked answers, and what Home Manager read."
(`index.html:833`). The check view's hint under the black-out buttons: "Black out account numbers, … Only the donated
copy is changed." (`:861`). The export notice: "Saved {name} with N document(s). Hand it to the person collecting
donations; nothing was sent." (`donate.js:155`).

**Consent form** (`docs/donation-consent.md`): "The file contains" lists the document, the values checked, "What Home
Manager read", and labels; retention reads "until **[date, e.g. two years from today]**" (`:27`). `docs/open-work.md:196`
and `docs/evals.md:5-6` say to fill it before the first donation. No test reads the consent form today.

**Intake and evals.**
- `evals/intake.py add` validates the manifest and listed members (`MAX_MEMBER_BYTES` 64 MiB, safe paths, signatures,
  answers) before writing anything, then writes `original.*`, `answers.json`, `proposal.json`, `case.json` into
  `donors/<donor>/cases/<case_id>/` (`intake.py:48-110`). Unknown zip members are ignored; unknown case keys are ignored
  (`case.get`). `CaseInfo` forbids extra keys (`evals/corpus.py:35-53`).
- `withdraw` deletes the donor's folder and every run's `stages/*/<case_id>` (`intake.py:235-282`).
- A capture saves a photo unit's reply as `reader/page-<p>[-region-<r>]-<main|rescue>.txt` (`evals/stages/capture.py:9,302`);
  an artifact over 16 MiB, or a reply over the app's 1 MiB limit, is `missing: too_large` (`docs/evals.md` "Capture").
- `--known-good` builds a reading with no vision model through the app's own reader code and a stand-in for
  `vision.transcribe` that answers each page image with a fixed reply (`evals/stages/seed.py:96-140`; `evals/run.py:786-830`);
  its variant `<candidate>@known-good` is reported and never ranked (`evals/report.py:236,744-775`). The stand-in refuses a
  page read in regions (`seed.py:106-107`).

**Unknowns.** None that block the spec. Planning confirms how the eval stand-in addresses region images (FR-14).

## Functional requirements

| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | **Which checks carry replies.** At export, a case carries raw replies only when all hold: (a) its `redacted` flag in this file is false (no box saved on the check when the file is made; boxes added and then all removed count as none); (b) the reading is the one the check's answers and proposal came from: the parse run named by the check's `extraction_run_id`; (c) the eligibility of FR-03 holds. Nothing else the donor does (answers, fixed values, Source, donor ID, Edit answers here) affects it. Eligibility is decided when the file is made, never stored on the check. | Tests on synthetic libraries with stub vision replies: an unredacted photo check carries replies; the same check with one box carries none; with the box removed again carries them; a check by hand and a built check behave the same. |
| FR-02 | **Which replies.** A carried case holds exactly the kept replies of that parse run, one per photo page, scanned PDF page or region the reading was parsed from, with the attempt it was (`main` or `rescue`), byte-identical to the run folder's files. Embedded-text PDF pages contribute none. A document all of whose pages are text has no replies and is reported as `text_only` (FR-04), not as missing. | Photo → one reply; mixed PDF (text page 1, scanned page 2) → one reply for page 2; rescue-attempt reading → one reply marked `rescue`; text PDF → none, `text_only`; zip bytes equal the run folder's bytes. |
| FR-03 | **All or nothing per case.** Replies are carried only when every non-text page (and region) of the reading has a kept reply in its stage record whose file exists, matches the reply-file name pattern, is at most 1 MiB, is valid UTF-8, and whose size equals the record's `bytes`. Otherwise the case carries no reply, with the reason `no_record` (no stage record: a reading made before `reading-stages`, a restored or shared library, a record that couldn't be written), `incomplete` (any reply `missing`, absent, oversized, or not matching its record), or `unreadable` (a file that cannot be read). The donation file is still saved; the case is otherwise unchanged. | Fault tests: no record → `no_record`; one reply `too_large` in the record → `incomplete`; reply file deleted → `incomplete`; reply file altered in size → `incomplete`; a read error injected → `unreadable`; in each the zip holds the case's other files exactly as without this feature. |
| FR-04 | **Bundle layout and manifest.** Carried replies go in `cases/<case_id>/raw-replies/page-<p>[-region-<r>]-<main|rescue>.txt` (the names the eval capture uses for a reader reply). Each case in the manifest gains `raw_replies`: `{"status": "included", "clockwise_rotation": n, "replies": [{"file", "page", "region", "attempt", "prompt_version", "bytes"}]}` or `{"status": "left_out", "reason": "redacted" \| "text_only" \| "no_record" \| "incomplete" \| "unreadable"}`. No model id, run id, library path or reply text is in the manifest. The bundle `format` stays `home-manager-donation/1` (new keys and members are optional; older intakes ignore them). | Manifest snapshot test of a two-case bundle (one included, one redacted); schema test that the only new keys are these; a zip member list test. |
| FR-05 | **Export is atomic and bounded.** Replies are read from the run folder only while the zip is written; they are never copied into `Donations/checks/`, the database, a temporary file outside the zip, a log line, an error message or an API response other than the zip download. A failure reading a reply never fails the export (FR-03); any other failure leaves no partial zip, as today. Raw replies are opened only through `reading_stages` (no second reader of the run folder). | Fault test: zip write fails after a reply was added → no zip left, no file under `Donations/` holds the reply's marker; a reply-only marker (as in reading-stages N2) appears in no log line, `donation_checks` column, check folder file, or `GET /api/donations*` JSON response, and appears only inside the zip. |
| FR-06 | **Export result.** The export response gains `with_reading`: the number of cases carrying replies. The Donate page's notice adds, when it is at least 1, "N of them include the model's reading of the text." | API test of the count; browser test of the notice for 0 and 2. |
| FR-07 | **Donate page wording.** "Ready to donate" says plainly that the file also holds the model's reading of each document's text, word for word, unless you blacked something out on it, in which case it is left out. The check view's black-out hint adds that blacking out any area also leaves the model's reading of the text out of the donation. Both are static text in `index.html`, inside the existing paragraphs or one new `muted small` paragraph each, following `docs/ui.md` "Screen rules"; no new control. Exact wording: OD-3. | Browser test finds both sentences on the list view and the check view (selectors from the existing ids); UI selector snapshot otherwise unchanged. |
| FR-08 | **Consent form.** `docs/donation-consent.md` "The file contains" gains one bullet saying the file holds the local model's reading of the text of each photo or scanned page, word for word, and that it is left out of any document you black anything out on. The retention placeholder is replaced by the date the human gives (OD-2). `docs/open-work.md` drops its "Donation consent" item (`:196`) and item 4. | A doc test (in `tests/`, reading only that file in Git) fails if the bullet is missing or if the form still contains `[date`. |
| FR-09 | **Gate before the first such donation.** The feature is not complete (plan, review and merge) until FR-08's test passes, so no build of the app that carries replies ships with a consent form lacking the line or the date. | The FR-08 test is part of the default suite. |
| FR-10 | **Existing donations.** Donation files already saved are never rewritten. Checks made before this feature need no migration: when exported after it, they follow FR-01–FR-04 like any check. A file saved before it has no `raw_replies` key and no `raw-replies/` folder, and intake reads it as "none". | Test: a check row created by today's code path, exported after the change, carries replies when eligible; intake of a pre-feature bundle fixture takes it in unchanged with no replies. |
| FR-11 | **Intake validates before writing.** `evals/intake.py add` accepts a case's replies only when: the case is not `redacted`; `raw_replies.status` is `included`; every listed file is exactly `cases/<case_id>/raw-replies/<name>` with a name matching the pattern and its own page/region/attempt; page is within 1..`pages`; each is at most 1 MiB and its size equals `bytes`; each is valid UTF-8; no reply member is present that the manifest does not list; at most one reply per (page, region). Any violation refuses the whole bundle before anything is written, with a message naming the case id and the rule, holding no reply text. A redacted case that lists or holds any reply is such a violation. | Intake tests with hand-built synthetic zips for each violation: refused, corpus unchanged, message holds no marker text; a valid bundle is taken in. |
| FR-12 | **Intake keeps them with the case.** Accepted replies are written to `donors/<donor>/cases/<case_id>/raw-replies/` byte-identical, and `case.json` records `raw_replies` (status, rotation and the list without text; a case without them has `none`). `python -m evals.intake list` shows a `reading` mark for cases that have them. | Test: files byte-equal to the zip's; `case.json` validates; `list` output. |
| FR-13 | **Withdrawal and drop.** `withdraw` deletes a donor's donated replies with the donor's folder, and every captured stage artifact made from them (`stages/*/<case_id>`, existing rule). `drop` keeps them as it keeps the original. | Withdraw test on a corpus whose case has donated replies and a donated-reading capture: no file holding the reply marker remains anywhere under the corpus. |
| FR-14 | **Eval use (OD-1).** `python -m evals.run --donated-readings` (corpus not synthetic; needs `--capture-stages`; not combined with `--known-good`, `--vision-only`, `--formats` or `--compare-schema`) runs one variant per candidate named `<candidate>@donated-reading`: no vision model is named, loaded or called; each case's reading is built from its donated replies through the app's own reader code with the stand-in mechanism `--known-good` uses (`v7-lines`, the recorded attempt, the recorded rotation, region images included), then the app's extraction with the candidate's reasoning model. The capture's `reader/` files are the donated replies. A case without donated replies is `not_run: no_donated_reading`; one whose reply's `prompt_version` is not the current `v7-lines` prompt version, or that the app's reader refuses, is `missing: incompatible`; neither is scored. The variant is reported and never ranked or given to `decision.py`, like known-good. A later `evals.replay --stage parser` on such a run works as on any capture. | Tests on a temporary non-synthetic corpus made by intake from a bundle exported from a synthetic library with stub replies: no vision request is made (guard); the reader artifacts equal the donated bytes; the final record equals the source library's record made with the same stub reasoning reply; refusals for each forbidden combination; `incompatible` for an altered prompt version; `summary.json` passes its allowlist with no new key. |
| FR-15 | **Never in shares or family copies.** A library holding readings with kept replies, a donation check of them, and a saved donation file that carries them: its `.hmshare`, its backup and a family push contain no raw-reply file and no byte sequence of any reply (marker search over the unpacked share, the backup folder, and every sealed family payload), and no `Donations/` file. | Explicit test extending `tests/test_reading_stages_retention.py` SC-13 with a saved donation file present. |
| FR-16 | **Docs.** `docs/evals.md` "Donating documents" describes the `raw-replies/` members, the manifest key and the rule; "Stage capture and replay" describes `--donated-readings`; `docs/documents.md` "Reading documents" "Never copied" bullet says replies leave only in unredacted donations; `evals/README.md` lists the flag; no heading renamed. | Diff review; existing `docs/<doc>.md "Heading"` citations resolve. |

## Invariants, privacy, security and data retention
- **What leaves the device.** Only inside the donation zip the donor saves and hands over themselves, and only for
  cases with no redaction: the exact text the local vision model answered for each photo or scanned page (the document's
  text as the model transcribed it), its page/region/attempt, its prompt version and size, and the reading's rotation.
  The app makes no network request (unchanged). Text-PDF pages' text already leaves today as the original PDF itself.
- **Redaction wins.** No path puts any part of a reply into a case whose original is redacted: not the reply, not its
  size, not its prompt version. The rule is evaluated on the same boxes that produce the redacted original, in the
  same export call.
- **Untrusted text.** A donated reply is model output from someone else's machine. Intake never executes or renders it;
  it is parsed only by the app's format parser inside the eval, and every size and name is checked first (FR-11).
- **No new store.** The app gains no table, column, file kind or setting. Replies are read from the run folder at export
  and written only into the zip (FR-05). `Donations/exports/*.zip` was already outside backups, `.hmshare` and family
  copies and stays so (FR-15).
- **Retention.** In the app: unchanged (replies live and die with their run folder; deleting a check or saved file is as
  today). In the corpus: as the consent form says (FR-08), deleted on withdrawal (FR-13). AI coding agents never read
  the corpus (CLAUDE.md); all tests use synthetic fixtures in Git.

## Errors, recovery, duplicates, restart behavior
- Reply missing, oversized, unreadable or inconsistent → that case is `left_out` with a reason; the file is still saved
  (FR-03).
- Zip write fails → no partial zip, as today (FR-05).
- A reading read again after a check was built → the check is stale and refused at export, as today, so replies of a
  different reading never go out. A check by hand keeps its original run; if that run's folder is gone (Trash emptied),
  the document is in Trash and export already refuses it.
- The same check exported twice → each file carries replies by the rules at that moment; nothing is remembered.
- Intake of a bundle twice → refused by `bundle_id`, as today.
- Restart: no new state; nothing to recover.

## Nondeterministic outputs and how they are verified
All tests use fixed stub vision and reasoning replies (the existing `local_model` doubles and `tests/donation_fixtures.py`).
Reply bytes are compared exactly; `case_id` and `bundle_id` are random and compared by shape only. No live model.

## Scenarios (expand into test-contract.md with design-tests)

| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01, FR-02, FR-04, FR-06 | Synthetic library; recorded receipt photo read with a stub reply (marker text); accepted | Donate (built check), Save donation file | Zip holds `raw-replies/page-1-main.txt` byte-equal to the run folder's file; manifest `included` with rotation, prompt version, bytes; response `with_reading` 1; notice says 1 includes the reading. |
| SC-02 | FR-01, FR-04 | SC-01, then one box saved on the check | Save donation file | No `raw-replies/`; manifest `left_out: redacted`; reply marker absent from every zip member. Then remove all boxes and save again: carried. |
| SC-03 | FR-02 | Mixed PDF: page 1 text, page 2 scanned (stub reply); and a pure text PDF | Check by hand, finish, save file | Mixed: one reply for page 2. Text PDF: `left_out: text_only`. |
| SC-04 | FR-02 | Photo whose first stub reply is invalid and rescue valid | Donate, save file | One reply, `-rescue`, attempt `rescue`. |
| SC-05 | FR-03 | Variants: reading with no stage record; record says `too_large`; reply file deleted; reply size altered; read error injected | Save file | Case `left_out` with `no_record` / `incomplete` / `incomplete` / `incomplete` / `unreadable`; other members as without the feature; file saved. |
| SC-06 | FR-05 | SC-01 with the zip write forced to fail after the reply member | Save file | Error as today; no zip; reply marker in no file under `Donations/`, no log, no DB column, no JSON API response. |
| SC-07 | FR-07 | Donate page | Open list view and a check | Both sentences shown; no new control. |
| SC-08 | FR-08, FR-09 | `docs/donation-consent.md` | Run the doc test | Passes only with the bullet present and no `[date`. |
| SC-09 | FR-10 | A pre-feature bundle fixture; a check row made before the change | Intake the bundle; export the check | Bundle taken in with `raw_replies` none; the old check carries replies when eligible. |
| SC-10 | FR-11 | Hand-built zips: redacted case with a reply; unlisted reply member; oversized reply; size mismatch; bad name; page out of range; two replies for one page; invalid UTF-8 | `intake add` | Each refused before writing; corpus byte-unchanged; message names case and rule, no reply text. |
| SC-11 | FR-12 | SC-01's zip | `intake add`, `list` | Replies in the case folder byte-equal; `case.json` records them; `list` shows the mark. |
| SC-12 | FR-13 | Corpus from SC-11 with a `--donated-readings` capture | `intake withdraw` | No file under the corpus contains the reply marker; donor withdrawn. |
| SC-13 | FR-14 | Corpus from SC-11 plus a case without replies and one with an altered prompt version | `evals.run --donated-readings --capture-stages` with a stub reasoning candidate; then `evals.replay --stage parser` | No vision request; reader artifacts equal donated bytes; final record equals the source library's; others `not_run: no_donated_reading` / `missing: incompatible`; variant not ranked; replay runs with no model call; `summary.json` allowlisted. |
| SC-14 | FR-14 | Any corpus | `--donated-readings` with each forbidden combination, on the synthetic corpus, and without `--capture-stages` | Refused before anything is written. |
| SC-15 | FR-15 | Library with kept replies, a check and a saved donation file carrying them | Make a `.hmshare`, a backup and a family push | None holds a reply file, reply bytes or a `Donations/` file. |

**design-tests is recommended** before approval: the feature moves private data off the device, has many refusal and
fault branches (SC-05, SC-06, SC-10), and multi-step end states across the app library, the zip and the corpus.

## Out of scope / product decisions requiring approval

**Decisions (human, 2026-12-16: "all recommended"; OD-1 to OD-3 and R1 to R5 resolved as recommended below):**
- **OD-1 Eval use in scope?** Should this feature include `--donated-readings` (FR-14), or only carry and keep the
  replies, with the eval use listed in open work? *Recommended: include it.* Without it the corpus stores donors' model
  text that nothing reads, and D9 goal 3 is what the reply is for; it reuses the known-good seeding path.
- **OD-2 Retention date.** What does the consent form say for how long donations are kept? *Recommended: "until two
  years after the date you sign below", then deleted unless the donor agrees to longer* (the form's own example, tied to
  the signature date so it never needs editing per donor).
- **OD-3 Exact wording.** *Recommended:* list view (`index.html:833`): "The file holds each original (with any parts
  you blacked out), your checked answers, what Home Manager read, and the model's reading of the document's text, word
  for word. If you black out anything on a document, its reading of the text is left out." Check view (`:861`), appended:
  "Blacking out any area also leaves the model's reading of this document's text out of the donation." Consent bullet:
  "**The model's reading of the text:** what Home Manager's local model wrote down, word for word, when it read each
  photo or scanned page. It's left out of any document you black anything out on."

**Domain risks (resolved 2026-12-16 as recommended: R1 accepted as covered by FR-07/FR-08; R2 rejected; R3 model id left out; R4 existing test-split rules; R5 accepted via FR-04/FR-14):**
- **R1 Text outside the boxes is still sensitive.** A donor may black out an account number on page 1 but leave a
  name on page 2; with the rule as decided, the whole reading is dropped, which is safe. The reverse risk: a donor who
  blacks out nothing may not realise the reading repeats every word on the page, including small print they never
  looked at. *Recommended: accept as covered by FR-07/FR-08 wording; no further control.*
- **R2 No way to leave the reading out without redacting.** A donor who is happy to share the image but not a
  transcription has only the workaround of drawing a box. *Recommended: reject (D5 chose the guard; the image already
  shows the same text).*
- **R3 Model identity.** The record holds the vision model's id, which could help compare donated readings by model.
  *Recommended: leave it out (FR-04): it is not needed to parse or replay, and the consent form promises only a few
  labels.*
- **R4 Collector tunes on donated readings.** Running `--donated-readings` on test cases and changing a parser from what
  is seen there leaks the test split. *Recommended: accept the existing rule: replay already prints "N test cases
  included" and the tuned flag applies; no new mechanism.*
- **R5 Rotation or page-subset mismatch.** A reading made with a rotation or of a PDF page subset would be rebuilt
  wrongly if the eval ignored them. *Recommended: accept: FR-04 carries the rotation, and replies carry their page
  numbers in the original; a reading the app's reader refuses is `incompatible` (FR-14).*

## Gap resolutions (human, 2026-12-16: "approve spec with gap defaults")

The test contract's gaps G-1 to G-11 are settled as follows and bind like the FRs above:
- **G-1:** a reply that is not valid UTF-8 makes the case `left_out` with reason `incomplete`.
- **G-2:** when several reasons apply, the recorded reason is the first of: `redacted` > `text_only` > `no_record` >
  `unreadable` > `incomplete`.
- **G-3:** in the corpus `case.json`, a case without replies has `{"status": "none", "reason": <the left_out reason>}`;
  the reason survives intake.
- **G-4 / G-5:** intake refuses the whole bundle for a malformed `raw_replies` entry and for `included` with an empty
  reply list.
- **G-6:** a PDF reading records `clockwise_rotation` 0.
- **G-7:** `--donated-readings` runs are excluded from regression diffs, as `--known-good` runs are.
- **G-8:** accepted: region replies are tested only on hand-built synthetic bundles (multi-receipt files can't be donated).
- **G-9:** under `--donated-readings`, text-PDF cases run normally (they need no vision model); only cases with a photo
  or scanned page and no donated reading are `not_run: no_donated_reading`.
- **G-10:** accepted: a reply edited to different bytes of the same size is still carried; FR-03 checks size only.
- **G-11:** no decision; FR-03 needs a new or stricter reader than today's `raw_replies()`.

Approving this spec also approves the amendment to `specs/reading-stages/spec.md` described above: the donation file and
its download are the one allowed carrier of raw replies.
