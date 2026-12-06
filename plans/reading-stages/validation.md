# Validation: reading-stages

Stage: validate-feature. HEAD under test: `f716f8b` (branch `reorganize-packages`). Validator: `claude-validate-reading-stages` (Claude Sonnet 5.5).
Synthetic data only. No `P:\Finances`, `P:\EvalCorpus` or `%LOCALAPPDATA%\HomeManager` path was read, listed or touched. No `src/`, `tests/`, spec, contract, plan,
`approvals/`, `progress.yaml`, `.gitattributes` or `docs/open-work.md` file was edited (`docs/open-work.md` still holds only the user's uncommitted edits and was not staged).

**Result: items 1 – 3 and 5 – 7 PASS; item 4 (SC-10.6) is observed and recorded; one low finding recorded in `docs/bugs.md` (friction, not a regression of the stage work).
No blocker. Scenarios not drivable from the UI or not in this brief are listed at the end.**

## How it was run (and where it departed from the skill)
- **Preflight.** `~/.agent-harness/environment.py` does not exist on this machine (and `python` is not on PATH), so the harness check could not run. `tests/environment.json`
  exists and names the project's own `scripts/test_instance.py` commands; I used `verify` (server, seed, path guard, network guard: all PASS) in its place, with
  `.venv/bin/python`. This is a gap, not a vouched-for confinement check (the previous feature's validation had the same gap).
- **Instance.** A throwaway synthetic instance made with `scripts/test_instance.py reset --root /tmp/hm-rs/root --port 8775`, not `tests/.tmp` (left alone: it holds other
  agents' evidence). The `#test-instance-marker` ("Test data") was checked before every screenshot (`shot()` asserts it); screenshots were saved in the instance's
  `evidence/` folder and copied from there into `validation-evidence/`. Stopped when I finished.
- **Models.** LM Studio is not running here, so no vision model was available. I served a loopback stub model server built on the repository's own `tests/model_server.py`
  (the same one the tests use) on port 18234, with replies from `tests/reading_stages_fixtures.py` (PH-1's `R-MAIN`/`R-RESCUE`/`R-BAD` and its reasoning stub; the earlier table-finder
  statement stub for the text PDF). Every request was logged. Live inference was not used; no answer is a real model's.
- **Entry points.** Documents were put in the instance's watched `scanner/` folder and read by pressing **Scan now** on Processing in Edge (Playwright Python; `playwright-cli`
  is not installed). The document page (Image/Text/Tables tabs, **Find** controls, History/Details), Settings › Home currency, **More actions › Extract again**,
  Settings › Back up, and `GET`/`POST` on `/api/...` were used. Persisted state was read straight from the library's SQLite (read-only) and run folders.
- **Pre-feature comparison.** `git archive b98b017` (the pre-feature commit) was unpacked in `/tmp/hm-rs/pre` and served on a second throwaway instance (port 8776) with the
  same documents and stub replies, so "as before" is checked against the real earlier code, not against my memory of it. Stopped when I finished.
- **My own harness faults, not defects.** My first Extract of the PDF failed (`lines: extra_forbidden`) because I wrapped the stub file wrongly; fixed and re-run. The
  pre instance ran two successful extractions of the PDF and the HEAD instance one, which changed a note ("existing account's currency was used"); I re-ran Extract again on HEAD so
  both had two before comparing. Scratch tooling is in `/tmp/hm-rs` (not committed).

## Results by item

| # | Item | Result | Evidence (`validation-evidence/`) |
|---|---|---|---|
| 1 | Read a text PDF and a photo on the test instance; `session.json`, marker, screenshots | **PASS** | `sc01-text-pdf-*.png`, `sc02-photo-*.png`; `verify` output above |
| 2 | Raw reply (photo only, exact bytes); `stage-record.json`; `parse_runs`/`result_json`; API and page show nothing new | **PASS** | `sc01-stage-record-text-pdf.json`, `sc02-stage-record-photo-main.json`, `sc03-stage-record-photo-rescue.json`, `sc01-verify-text-pdf.txt`, `sc02-verify-photo.txt`, `sc03-verify-photo-rescue.txt`, `pre-vs-head-compare.txt`, `sc04-failed-run-folder.txt` |
| 3 | Record a document; fields and source-viewer citations as before | **PASS** | `sc01-text-pdf-find-first.png`, `sc02-photo-find-first.png`, `pre-vs-head-compare.txt` |
| 4 | SC-10.6: what the page shows for the FR-06 400 | **OBSERVED** (see below) | `sc10-6-*.png`, `sc10-api-400.txt`, `sc10-log-lines.txt` |
| 5 | Library open: sweep removes leftovers, published readings keep theirs | **PASS** | `sweep-0-before-staging.json`, `sweep-1-staged.json`, `sweep-2-after-reopen.json` |
| 6 | Backup holds no raw reply or stage record | **PASS** | `sc13-backup-contents.txt`, `sc13-backup-done.png` |
| 7 | No log line or UI/status message holds reply text | **PASS** | `sc16-leak-scan.txt`, `sc04-failed-reading-document-page.png` |

### 1 – 2. Reading a text PDF and a photo
**Text PDF** (`S.pdf`, a synthetic bank statement, document 31, run `d8d3bff8…`, `pdf-pages-v4-indent`). Run folder: `page-1.png`, `pages.json`, `result.json`, `stage-record.json`;
**no raw-reply file**, as specified. `stage-record.json` (schema 1): one page, `path: pdf`, stages `pdf_extraction` ran `pdf-pages-v4-indent`, `converter` ran `pdf-converter-1`,
`shared_page` ran `1`, `table_engine` **`eligible`** `table-engines-1`, `handoff` ran `handoff-1`, `reasoning` **`not_run: runs_at_extraction`**, no version.

**Photo** (`receipt.png` of PH-1, document 32, run `d9d0869f…`, `receipt-vision-v7-indent`). Run folder: `prepared.json`, `preview.png`, `raw-reply-page-1-main.txt`,
`result.json`, `stage-record.json`. `raw-reply-page-1-main.txt` is **byte-identical** to the 1,355-byte reply the stub served (`cmp`; the reply carries a shadowed `"lines"` key
holding `ZQX-RAW-PH1`, which is in the file and nowhere else). Record: `path: photo`, `image_reader` ran `receipt-vision-v7-indent` (attempt `main`, model `synthetic-vision`,
raw reply `kept`, 1,355 bytes, file named), `format_parser` ran `v7-lines-parser-1`, `shared_page` ran `1`, **`table_engine` `not_run: no_positions`, no version**, `handoff` ran
`handoff-1`, `reasoning` `not_run: runs_at_extraction`, no version. This is FR-13 / OD-1 / FR-08.
**Rescue variant (SC-03)**, injection-receipt photo, first reply `R-BAD`, second `R-RESCUE` (document 36): only `raw-reply-page-1-rescue.txt` exists (byte-identical to the rescue stub);
the record says `attempt: rescue`; `result_json` carries `vision_table_invalid`. **Both invalid (SC-04)**, refund-receipt photo (document 37): run `failed` with today's message
(`Model output did not contain valid full text after a text-only retry.`); its folder holds only `prepared.json` and `preview.png`: no raw reply, no record.

**`parse_runs`/`result_json`.** For both readings the saved `result_json` holds none of `stage`, `raw_reply`, `raw-reply`, `shared_page`, `format_parser`, `converter`, `handoff`,
`table_engine`; its top-level keys are the pre-feature ones. (For the PDF, `result_json` differs from `result.json` only by the computed `lines` key `publish` adds today.)
**`GET /api/receipt-runs/{id}`** returns 200 with the pre-feature keys (`blob_hash … updated_at`) and none of those words. **The document page** (Image/Text/Tables/Record/History/Details) shows
none of them either.
**Pre-feature comparison.** The same documents and stub replies on `b98b017` and on HEAD, run ids, timestamps and the instance path masked: `parse_runs.result_json`, status, parser
version, options, the last extraction run (status, type, `result_json`, `publication_json`, prompt version), `GET /api/receipt-runs/{id}` (model-request timings removed) and
`GET /api/documents/{id}` are **identical for both documents** (`pre-vs-head-compare.txt`, `ALL IDENTICAL`). The document page's text is identical; its HTML differs only in the
profile id, blob URLs, port, two "read at" timestamps and the model-time telemetry line (checked tag by tag, same tag count). (That page comparison was run before I assembled the
evidence folder; its output was not saved as a file.)

### 3. Recording a document and the source viewer
Both documents were recorded by the app (auto after reading) and again through **More actions › Extract again**: the statement is `bank_statement`, `succeeded`; the photo is `receipt`,
`succeeded`, with the merchant, date, categories and the "Tip $8.79 was worked out…" warning the stub's lines imply. On HEAD each Find control selected its words/polygons in the Image tab
(statement: "Ending balance" words lit; `sc01-text-pdf-find-first.png`) and the lines in the Text tab (photo: merchant, date, subtotal, tax lit; `sc02-photo-find-first.png`). The recorded rows,
their `locator` line ids and the page are equal to the pre-feature instance's (`pre-vs-head-compare.txt`). No page error; the only console error, a 404 on page load, appears on the
pre-feature instance too (not new).

### 4. SC-10.6: what the page shows for the FR-06 400
Broken reading built in the throwaway instance only: a photo (`grocery-receipt.png`, document 33, line 1 `ZQX-SECRET-C`) read and recorded normally, then its saved
`parser_version` set to `receipt-vision-v99-unknown` in `parse_runs.parser_version`, `parse_runs.result_json` and `result.json` (SL-03's corruption), with the server running (a direct edit; the app has no way to
make this state).
- **API.** `GET /api/receipt-runs/c5c322a5…` → **400** `{"detail":"This reading can't be shown: stage converter failed for reading c5c322a5…."}`; no text of the reading, no `format_parser`.
  The log has `reading conversion failed run=… stage=converter converter=saved-image-converter version=saved-image-converter-1` and no `ZQX-SECRET-C`.
  `POST /api/documents/33/extraction-runs` → the run ends `failed` with that same message, and **no model request** was made. History (`GET …/receipt-runs`) still lists the reading as `succeeded`.
  The other readings (doc 32) still open with 200.
- **Page** (`/#/documents/33`, `sc10-6-document-page-unconvertible-reading.png`):
  - The header (title and file name, from the earlier record, not from the failed `GET`) and the preserved image render. "Reading notes & codes" is collapsed.
  - A red toast, dismissable and not repeated: *"This reading can't be shown: stage converter failed for reading c5c322a5…."* No text from the reading is shown.
  - The right card is titled "Recorded information", the **Record** tab is empty.
  - **Text** tab: "Not read yet. The text appears here once the document is read." **Tables** tab: "Not read yet. Tables appear here after text extraction."
  - **History** tab: "Nothing is recorded from this document yet, so nothing has changed.", and under it the Saved readings list says "12/6/2026, 10:23:25 AM · Done · 0° · recorded".
  - **More actions › Extract again** is disabled (`state.extraction` is empty), so the page cannot retry the extraction.
  - The browser logs one `400` for the `GET`; no page error.
- **Assessment.** FR-06's requirement for the page (error state, no partial text) is met. The wording is misleading: three statements are false for a reading that exists
  and was recorded ("Not read yet", "Nothing is recorded"). Recorded as one finding in `docs/bugs.md` (friction, low). The spec leaves the page's wording open (SC-10.6 only observes); it is the
  owner's call whether it needs a message of its own.

### 5. Library open: the sweep
State before reopening, staged in the throwaway instance with the server stopped (a natural failure removes its own files, so a leftover needs a crash or a locked file; I
could not time a real crash, so I made the states): **F** the seeded `failed` run with a copy of a raw reply and a record added; **K** a published run set `cancelled` (reply, record, `result.json`, previews present); **P**
a run set `running` whose `result.json` is intact (crash after the result, before publish); **I** a run set `running` with `result.json` removed (crash before the result). Published
readings: five photos/PDF with replies or records.
After `stop` and `start` (library open): **F**, **K**, **I** lost `raw-reply-page-1-main.txt` and `stage-record.json` (6 files removed, nothing else). **I** became `interrupted` with today's message
(`Parsing was interrupted. Previous completed runs remain available; select Parse receipt to retry.`). **P** became `succeeded` and **kept** its reply and record. **K** kept `prepared.json`,
`preview.png`, `result.json` ("never removes any other file"); **F** kept `error.json`. Every published run's files are byte-identical (hashes in `sweep-*.json`), 35 files = 41 − 6.

### 6. Backup
Settings › Back up (a folder inside the instance root) → `Done`, 80 files, 2.6 MB. The backup holds, under `extracted/`, only `preview.png` for eight runs (the live library, at the same time, held
6 raw replies and 7 stage records). No file named `raw-reply*` or `stage-record*`; a grep of every byte of the backup for the reply markers, `stage-record`, `raw-reply`, `runs_at_extraction`
and `format_parser` finds nothing, and a scan of every text column of the backup's database finds none either. Restore was not run (SC-17).

### 7. Reply text in logs and messages
Reply-only marker `ZQX-RAW-*` appears in exactly the three kept reply files that carried it (the swept ones, and the failed attempt `ZQX-RAW-BAD`, appear nowhere). It is in no line of
`control/logs/home-manager.log` or `server.log`, no column of the library's database (checked every text column of every table), no model request payload (21 requests inspected), no
response of `/api/receipt-runs/{id}` (all 11 runs), `/api/documents`, `/api/search`, `/api/settings`, and no page text on Processing, Documents, Today, Settings or the documents 33, 35, 36, 37
(including the failed reading's message in `sc04-failed-reading-document-page.png`). The line markers (`ZQX-LINE-*`, `ZQX-SECRET-*`) are only where the reading's text goes today:
`parse_runs.result_json`, the extraction result, the search index, locators, the derived title and file name, and the reasoning request; not in logs, `parse_runs.error`, `model_runs` or any status/error message.

## Defects found
| Severity | Finding | Repro | Evidence |
|---|---|---|---|
| low (friction) | A reading the converter can't convert gets false "Not read yet" / "Nothing is recorded" text in its tabs; Extract again is disabled; the only explanation is a toast | Item 4 above | `docs/bugs.md` entry `#/documents/ID: reading that can't be converted says 'Not read yet'…`; `sc10-6-tab-history.png` (cited from `/tmp/hm-rs/root/evidence`, copy in `validation-evidence/`) |

No defect found in the stage record, raw replies, sweep, backup or leak behaviour. Recommended regression test for the finding (if the owner wants the wording changed): a browser test
that opens a document whose reading `GET` returns 400 and asserts the tabs name the failure rather than "Not read yet".

## Not exercised, and why
- **Mixed PDF (SC-06), two-region image (SC-07), combined image document (SC-08), untrusted-layout / vision-table-only variants of SC-01, scanned PDF:** not run through the UI; the stub covers one reply per
  read, and the brief asked for a text PDF and a photo. Covered by `tests/test_reading_stages.py`.
- **SC-05 (reply write fails / too large), SC-15 (record write fails):** need fault injection into the running app. Not run here.
- **SC-12 reuse/Read again, SC-13 (Trash, `.hmshare`, family copy), SC-17 (restore), SC-19 – SC-20 (cap, concurrency), SC-21 (a real crash), SC-22 (mid-session `recover()`), the sweep skipping an active run, SC-11 shadow, SC-14/18:** not in this brief or not drivable from the UI; suites only.
- **Live models:** none (LM Studio is not running); every reply is a stub, so recorded values are the stub's, not a real reader's.
- **`environment.py` preflight:** could not run (file missing).
- **Item 5 states** were staged by editing the throwaway instance, not produced by a real crash or a real locked file.
- **Full test suite:** not rerun (the brief gives the final result: 67 known failures, 0 new).
