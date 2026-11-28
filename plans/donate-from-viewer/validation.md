# donate-from-viewer: validation report

Branch `donate-from-viewer`, HEAD 8abc39c. Spec `specs/donate-from-viewer/spec.md` (SC-01..SC-16), plan decisions OD-1..OD-13 at
their defaults. Tested through the browser (Edge, headless, Playwright) and the HTTP API of the synthetic test instance
(`http://127.0.0.1:8775`, "Test data" marker checked before every screenshot). Persisted state was read straight from the
instance's SQLite database (read-only), the `Donations/` folders and the exported zips. No source, spec, plan, progress or
approval file was changed.

## Environment and limits (read first)
- **Preflight not run.** `~/.agent-harness/environment.py` does not exist on this machine, so the skill's preflight could not
  run. `tests/environment.json` is present and confines storage to `tests/.tmp`, and the project's own `test_instance.py`
  `verify` passed (server, seed, path guard, network guard, LM Studio). I went on with that. Nothing under P:\Finances,
  P:\EvalCorpus or %LOCALAPPDATA%\HomeManager was touched; the intake check used a throwaway folder in /tmp.
- **No real model.** LM Studio is not available here. I ran a scripted stand-in on 127.0.0.1:1234 (the repo's
  `tests/model_server.py`, answers fed from `/tmp/val`) so the instance could read documents. The readings are scripted,
  not what the pictures say. Records were made from files dropped in the instance Inbox: drawn receipts (PNG, JPEG with EXIF,
  text PDF), a bill and a pay stub, using the repo's own fixtures (`tests/donation_fixtures.py`). That goes beyond
  the `uploads/` files, which have no photos or PDFs with text.
- Setup steps (Confirm, corrections, item edits, Reject) were mostly done through the API; Donate, Check and donate, Remove,
  bulk Add, export, Trash and Restore, check view and the document-page region were done in the browser.
- "Ledger unchanged" comparisons hash every table except `donation_checks` and `figure_snapshots`. `figure_snapshots` is a
  cache that changes on any plain page load, with or without Donate.

## Per-scenario verdicts
| SC | Verdict | Evidence |
|---|---|---|
| SC-01 | **Pass** (own library). Shared library and family view: **not exercised** on the instance | `#nav-donate` visible, `data-route=donate`, icon, order Ask, Processing, Donate, Settings; click opens `#/donate`, `aria-current=page`; at 390 px the menu lists it in the same place; no horizontal scroll. Shell and family browser tests pass (8 passed). `sc01-*.png` |
| SC-02 | **Pass** | Receipt 13, total 12.49 to 12.99, Confirm clicked in the UI, then Donate. Check row: `checked`, `built_from=review`. answers: total `fixed` 1299; merchant, date, currency, subtotal 1150, tax 99, tip null all `correct`. Page shows "In your donation"; Donate page lists it "From your review". Ledger snapshot unchanged. `sc02-*.png` |
| SC-03 | **Pass** | Receipt 14: MUFFIN 2.50 to 2.75, first BAGEL deleted, confirmed. Rows BAGEL 200, COFFEE 300, MUFFIN 275; `rows_state=fixed`, `rows_complete=true`. Ledger unchanged |
| SC-04 | **Pass** | Auto-verified receipt 15: page shows only "Check and donate"; `#/donate?record=receipt:15` landing; 0 check rows before Start checking, then a `draft` with every field `unchecked`. `sc04-*.png` |
| SC-05 | **Pass** | Auto-verified receipt 16, merchant corrected: merchant `fixed`; every other field and rows `unchecked`; `built_from=corrections`. `sc05-*.png` |
| SC-06 | **Pass** | Pay stub: net pay `fixed` 3,950,000; line current corrected, `rows_state=fixed`, complete; other mapped fields `correct`; `taxes_minor` `unchecked` (worked out from the tax line, OD-8); `deductions_minor` `correct` null (nothing shown). `sc06-*.png` |
| SC-07 | **Pass** | Receipt 15's page shows "You started a check for this on the Donate page. Open check", no Donate. Draft unchanged (still `draft`, same answers; only `opened_at` set by the view). `sc07-open-check.png` |
| SC-08 | **Pass** | Remove asks first, row and `Donations/checks/5` folder gone, Donate offered, Donate again gives one row (new id). Second API POST returns `created:false`. `sc08-remove-confirm.png` |
| SC-09 | **Pass** | Tax corrected after Donate: opening the check rebuilt it, the export's `answers.json` has tax 119 `fixed`; correcting it back to 0.99 rebuilds `correct` |
| SC-10 | **Pass** | Receipt rejected after Donate, export with the others: refused, toast names `bakery-one.png` ("A rejected record can't be donated"), no zip written, no row changed. After Reject then Undo then Confirm the export works. See defect D2 (wording) |
| SC-11 | **Pass** | Box drawn on a built check and saved: still `checked`, `built_from=review`, `redactions_json` holds the box; zip original has black pixels at the box and white elsewhere; answers still follow later corrections. `sc11-*.png` |
| SC-12 | **Pass** | Manifest `answers_from`: `review` for 9 built cases, `check` for the manual one. In a throwaway corpus, `evals.intake add` and `list` show `review` and `check`; the same bundle with the key removed intakes and lists as `check` |
| SC-13 | **Partly exercised.** Pass for: statement (API 400 and no region), unrecorded document, an unconfirmed image group without records, rejected record, trashed record, unreadable reading. **Not exercised** on the instance: combined-image receipt with a record, a file with several receipts, an earlier version, shared library | `sc13-*.png`, `fr02-rejected-no-donate.png`. The `proposal()` refusals for these are covered by `test_donate_from_review.py` (passes) |
| SC-14 | **Pass** | Table hashes identical before and after: Donate, Remove, Donate again, bulk Add (3, then 205 checks), export (10 and 200 cases) |
| SC-15 | **Pass, with different counts** | Panel 3 phone photos, 2 PDFs with text, "5 not reviewed by you" (there were 4 other auto-verified records besides the one in the spec). Add photos adds 3, Add all adds 2, again adds 0 (`#donate-bulk-status`). Rejected-then-undone record is counted as not reviewed. `sc15-*.png` |
| SC-16 | **Pass** | Built check detected `scan`, changed to Phone photo in the view: row `source_kind=phone_photo`, manifest `source_kind=phone_photo`, list shows "Phone photo" |

## Decisions exercised
- **OD-5 Trash and Restore: pass.** Moving a document to Trash deleted its check row and its `Donations/checks/<id>` folder
  and the region disappeared; Restore showed Donate again; the new check has a new id with `opened_at` and `exported_in` empty.
  (Folder count equals row count after the later restart.)
- **OD-7 Not opened: pass.** New checks show a **Not opened** mark and the document page says "Not opened yet"; opening the check clears both; the reminder counts them
  ("9 checks not opened yet", later "214"). The mark also shows on the seeded manual check, whose `opened_at` is empty only because the seed made it without opening it.
- **OD-8 Worked out by the app: pass.** A reviewed receipt with no printed subtotal: subtotal `unchecked`, `.donate-worked-out` marker "Worked out by
  the app, not read from the document, so it isn't checked." in the built view; same for a pay stub's taxes. A manual check of a no-subtotal receipt shows the advice wording ("Worked out by the app: check whether the document prints it") and still lets the person decide. Not exercised: a dining receipt's worked-out tip and a bill's worked-out amounts (no such stub on the instance; covered by `test_donate_from_review.py`).
- **OD-9 export marks and 200 limit: pass.** After saving, each exported row shows "In donation-….zip" and starts unticked; `exported_in` set in the database. With 207 unexported finished checks (after Add all of 205 scans, 20 s in 25-record batches), 200 are pre-ticked and the line reads "200 ticked · a file holds at most 200". Ticking a 201st makes Save donation file refuse on the page ("A donation file holds at most 200 documents. You ticked 201; untick 1 and save again.") with no request sent. Saving the 200 leaves 7 ticked.
- **OD-10 Reject undone is not a Confirm: pass.** Reject then Undo gives `verified/user` but the page offers "Check and donate" and bulk counts it as not reviewed.
- **Other behaviour seen:** a check goes stale with the reason "It is no longer confirmed by you." (page and check view; answers kept; export refuses); Edit answers here asks first and makes a draft with every `correct` set to `unchecked`, `built_from` empty; a bill donates (document type `bill`, rows with line holder); the Donate list shows file type and "From your review" / "Checked here"; Confirm stays in view at 1366x768 and 390x844 with the region shown; no horizontal scroll at 390, 768, 1366, 1440; no page errors apart from a favicon 404 (loaded for every page, not the feature); the instance restarted with all 219 checks and folders intact; `PRAGMA integrity_check` ok, `foreign_key_check` empty.
- **Docs (FR-14):** the old "Donate has no sidebar link" sentence and "Count it" are gone, the open-work goal and the statements entry are present, 082 is in the schema map, no heading removed.

## Supplementary automated runs (temporary libraries, not the instance)
- `test_donation_answers, test_donate_from_review, test_donate_bulk, test_donation_api, test_donations, test_trash` plus the two SC-12 evals tests: 135 passed.
- `--browser` on `test_donate_from_viewer_browser, test_donate_browser, test_shell_browser, test_family_browser`: 8 passed.

## Defects found (none blocks the feature)
Each is recorded in `docs/bugs.md` under "Agent findings" with the finding command (the file is modified and not committed).
- **D1 (medium, not from this feature).** Delete or Move from a document page's More actions menu fails when the person has
  not opened the Documents list in that session: toast "Cannot read properties of null (reading 'stores')", no dialog.
  Steps: open `#/documents/35` directly, More actions, Delete. Cause: `library.js` `openLibraryAction` reads `libraryCatalog`, which only
  the Documents list loads. `library.js` is unchanged by this branch. Going through `#/documents` first makes it work. This is also what Trash/Restore in OD-5 needed.
- **D2 (low).** The refused-export message reads "A rejected record can't be donated.. Remove them from your donation": the stale reason ends in a full stop and the joiner adds another. Steps: Donate a confirmed receipt, Reject it, Save donation file.
- **D3 (low, friction).** In the check view at 1366 px wide the values table is 640 px in a 606 px box, so "Not checked" is clipped and the table scrolls sideways inside its wrapper (also at 390 px). Not seen at 768 or 1440.

## Recommended regression tests
- D1: a browser test that opens a document page by URL, chooses Delete and expects the dialog (or have `openLibraryAction` load the catalog).
- D2: an `export()` test asserting the refusal text has no ".." (one assertion in `test_donate_from_review.py` SC-10).
- D3: a browser test at 1366x768 asserting the check view's fields table has no inner horizontal overflow.
- Instance gaps: add instance-level coverage for a dining receipt's worked-out tip and bill amounts, and for the combined-image, several-receipts and earlier-version states if the seed ever gets them.

## Evidence
Screenshots are under `tests/.tmp/evidence/` (gitignored). The test instance and the stand-in model server were stopped when I finished.
