# add-missed-line: validation report

Branch `reorganize-packages`, HEAD 2f5014f. Spec `specs/add-missed-line/spec.md` (FR-01..FR-05, SC-01..SC-08), plan decisions OD-1..OD-9 at their
accepted defaults. Tested through the browser (Edge, headless, Playwright) on the synthetic test instance (`http://127.0.0.1:8775`, "Test data"
marker checked before every screenshot). Persisted state was read straight from the instance's SQLite database (read-only), and the donation zip
was opened with `zipfile`. No source, test, spec, plan, approval, progress or delegation file was changed.

## Environment and limits (read first)
- **Harness preflight not run.** `~/.agent-harness/environment.py` does not exist on this machine (as in the donate-from-viewer validation).
  `tests/environment.json` is present and confines storage to `tests/.tmp`. I read `reset` and `start` in `scripts/test_instance.py` (they touch
  only the instance root, which holds the sentinel), ran `reset`, `start` and the project's own `verify`, and went on: PASS server, seed manifest,
  path guard, network guard; WARN only for LM Studio not answering (before I started the stand-in). Nothing under P:\Finances, P:\EvalCorpus or
  %LOCALAPPDATA%\HomeManager was touched.
- **Instance reset first.** The instance on disk was left over from the previous validation (schema 082, 219 donation checks). I reset it, so this
  run is on a fresh seed at schema 083. `evidence/` is kept by `reset`.
- **No live model.** LM Studio is not available. I ran the repo's `tests/model_server.py` as a scripted stand-in on 127.0.0.1:1234 and fed it
  fixed answers from `/tmp/amlv` (copies of the earlier validation's helpers). Readings are scripted, not what the pictures say. Records were made
  from drawn PNGs dropped in the instance Inbox (the repo's `tests/donation_fixtures.py` drawing code), beyond the `uploads/` files, because the
  scenarios need a receipt 0.50 short of its subtotal and a bill with no new charges.
- **How "Read again" was done.** In the browser: More actions → Extract again (re-publishes the record from its saved text) with fresh scripted
  answers. For readings that change the line count I used More actions → Read again in the browser, then POSTed the extraction for the new
  parse run (`POST /api/documents/{id}/extraction-runs`, the call the page's Extract again makes), because the page's Extract again stayed
  disabled right after the new parse. Extract again with a different number of lines on the old parse text failed validation from my stub
  (stub error, not the app; not pursued).
- **Done by API, not the page:** the money-validation probes and the other refusal checks, the four concurrent same-key requests (SC-08), one
  price change on receipt 14 and the "earlier version" setup. Everything else the scenarios assert (Add, Undo, Remove, Correct, Delete, Confirm,
  Reject, Donate, export, Trash, Restore) was done in the browser.
- **Earlier version setup:** I turned off "Read newly scanned images automatically" in Settings so an Inbox file stays put, rewrote the file and
  scanned again (two versions, record on the first), then turned the setting back on.
- **Test mistakes (not defects):** one of my clicks hit "Undo verification" instead of the toast's Undo and un-confirmed receipt 13; my API probes
  left some extra lines on receipts 1, 2, 13, 14, 15 (synthetic data). Stopping the instance reported "Port 8775 is still in use" for about a
  minute (sockets left from my browser sessions; `start` refuses until they clear). The instance and the stand-in are stopped now.
- **Not run:** the automated suite (the final verification in `plans/add-missed-line/progress.yaml` covers it).

## Per-scenario verdicts
| SC | Verdict | Evidence |
|---|---|---|
| SC-01 | **Pass** | Receipt 13 (LATTE 3.50, SANDWICH 4.50, subtotal 8.50). In the browser: Correct… → Add a line "Bag fee" 0.50, reason typed. Row shows "Added by you", `receipt_items` position 3 with `added_key`, chain row `added_line:<key>` (actor Test, reason kept). History lists "Added line: Bag fee" with Undo. More actions → Extract again: new `extraction_run_id`, still one Bag fee at position 3, no new chain row. Undo from History: row gone, chain row with value NULL and reason "Undid a change". Extract again after the Undo: still gone. `sc01-*` screenshots |
| SC-02 | **Pass, one reading of the spec** | Receipt 4 (needs review), Confirm clicked. "Add a line" is in the DOM but hidden before Correct…; visible after; added "Screws" qty 5, unit 0.50, 2.50, marked. On an unconfirmed receipt it is also hidden until Correct… is open (plan OD-8; the spec reads as if it would show directly there). `aml-sc02-*.png` |
| SC-03 | **Pass** | Receipt 13 with "Bag fee" 0.50: lines sum 850 = subtotal 850; `category_splits` 381 + 489 + 54 = 924 with a row for the added line's item id; subtotal 850, tax 74, tip NULL, total 924 unchanged; Paid shares 3.81 + 4.89 + 0.54. See observation O1 (the "Item line totals (8.00 USD) do not equal the subtotal" warning stays, as OD-4 says). `aml-sc03-added.png` |
| SC-04 | **Pass** | Pay stub: Union dues, Post-tax deductions, 25.00 / 250.00, marked, `category other`, gross 5,200,000, net 4,000,000 unchanged, net-pay check line now says 39,963 vs 40,000. Bill (no printed total change): "Late fee" 5.00 with line holder "Alex 555-201-1111", marked, printed new charges 67.99 unchanged, "Charge lines 72.99 doesn't match the printed 67.99" shows. Extract again on both: each line there once, same values, one chain row each |
| SC-05 | **Pass** | Added line's own Correct form: 0.50 → 0.60 (chain row with previous and value). Extract again: price 0.60 kept, once. Row Delete asks first (dialog text says the printed total stays), removal gives a chain row with value NULL, no `deleted_receipt_items` row, History shows "Removed line" and "Line you added … 0.50 → 0.60". `aml-sc05-*.png` |
| SC-06 | **Pass** | Rejected receipt (Reject in the browser): no Add and no Correct…; API returns 400 "A rejected record can't take a new line." Earlier version (`?version=<first hash>`): banner "earlier preserved version", Add hidden, no Correct…; API 400 "Open the latest version of this document to add a line." `aml-sc06-*.png`. Rejected pay stub not exercised |
| SC-07 | **Pass** | Receipt 13 confirmed in the browser, Donate clicked, Save donation file from the Donate page. `answers.json` rows: LATTE 350, SANDWICH 450, Bag fee 50, `rows_state fixed`, `rows_complete true`; `proposal.json` rows: LATTE, SANDWICH. `evals.graders.grade(answers, proposal)["rows"]` = expected 3, matched 2, **missing 1**, extra 0. `aml-sc07-*.png` |
| SC-08 | **Pass** | Save double-clicked in the browser: one row, one chain row. Four concurrent API requests with one key: one line (`correction_ids` [11] once, the others `[]`). Two Adds with two keys and the same text: two lines (by design) |

## Further checks (beyond the SC rows)
- **Validation (FR-01):** no description, `abc`, `1.234`, `-1`, `0`, empty total, `1e3`, a 201-character description, a line holder on a receipt, a quantity on a bill, a holder over 80 characters, an unknown or missing pay group, no pay amounts, an unparseable year to date, a missing record, and a malformed key (422) are all refused with a message and nothing saved. `$0.50` and `1,000.5` are accepted and stored exactly (0.50, 1,000.50). See D1 for the `abc` wording.
- **A reading that changes the line count:** new read line MUFFIN took position 4; the added lines moved to 5–7, the corrected 0.55 stayed on "Bag fee", no chain rows added. Fewer lines were not exercised.
- **OD-3:** a reading that finds "STORE BAG FEE" 0.55 beside an added "Bag fee" 0.55 keeps both and sends the record back to needs review with "This reading now finds STORE BAG FEE (0.55 USD), the same amount as Bag fee, a line you added. If it's the same line, remove yours."
- **OD-9 (a bill that counts its lines' sum):** a bill with no printed new charges recorded `total_from_lines = 1`; adding 2.00 moved `total_minor` 7399 → 7599 and the splits stayed equal to it (7599); Undo moved it back to 7399. A bill that prints its new charges kept 67.99 when lines were added.
- **OD-1 (History Undo):** only the latest entry of an added line shows Undo; on a confirmed record Undo asks first ("This record is confirmed. Undo this change to its lines?"), Cancel changes nothing. The toast's Undo after an add works.
- **OD-2:** Remove on an added pay line asks first, shows "Line removed." and History offers Undo, which puts it back last. A read pay line has no Remove.
- **Pay signs:** a typed negative tax (-12.00) is stored as 1200 (magnitude); a negative earnings line stays -500.
- **Trash and Restore (the gap the implementation named):** on a bill, Add shows with Correct… open; moving the document to Trash hides it in place and the API says "Restore this document from Trash to add a line."; Restore, then Correct…, shows it again. On a pay stub: shown, hidden in Trash, shown after Restore, all without reloading. No page errors.
- **Category:** the row offers "Choose…"; choosing Household supplies stored `category_source user`.
- **Security and layout:** a description of `<img src=x onerror=alert(1)>` renders as text on the page and in History (no node, no dialog). No horizontal scroll at 390, 768 and 1366 wide with the form open; no CSP or console errors apart from the favicon 404 and the browser's own log of a refused (400) save.
- **Restart:** stop and start; the 18-line snapshot of added lines and the chain rows are identical; `PRAGMA integrity_check` ok, `foreign_key_check` empty; page shows the added lines marked.
- **Docs (FR-05):** `docs/ui.md` "The document page" and `docs/money.md` "Corrections" / "Reading a statement or receipt again" describe Add a line, the mark, Undo and re-reading; no heading removed since e492817 (0 removed `#` lines in `docs/`).

## The points the implementation flagged, from the user's side
1. **Correct… closes after a successful add (friction, low, recorded as D2).** On a receipt or bill the person must choose Correct… again before every further missed line; the page also hides the form. Nothing is lost, but a receipt missing three lines means three round trips.
2. **Remove on an added pay line has no Undo toast (observation).** "Line removed." is a plain notice, while adding gives "Line added." with Undo. Undo is in History, and a receipt's Delete is a plain notice today too, so it is consistent with the existing row Delete, not a defect.
3. **Group label "Paid by your employer" (fine).** The five choices read clearly (Earnings, Pre-tax deductions, Taxes, Post-tax deductions, Paid by your employer) and the stored group is `employer_paid`.
4. **Trash/Restore re-check (checked here, see above).** It works on a bill and a pay stub; the Add control follows the page in both directions.

## Defects (none blocks the feature)
Both are recorded in `docs/bugs.md` under "Agent findings" with the finding command (the file is modified and committed with this report).
- **D1 (low, bug; wording comes from the shared money check).** Add a line with `abc` as the amount: the form says "The printed currency differs from the declared currency." (`1e3` gets a proper "not an unambiguous number" message). Steps: open `#/documents/15`, Correct…, Add a line, Item Washers, Line total abc, Save. The same text appears when a read line's price is corrected to `abc` through the existing PATCH, so it predates this feature, but FR-01 asks for a message for unparseable money. Evidence `aml-f2-unparseable-money.png`.
- **D2 (low, friction).** Correct… closes and Add a line hides after each successful add (point 1 above). Evidence `aml-f1-correct-closed-after-add.png`.

## Observations (not defects: accepted decisions or unspecified)
- **O1 (OD-4).** After the missing 0.50 line is added, the page still shows the reading's warning "Item line totals (8.00 USD) do not equal the subtotal (8.50 USD)" until Confirm, though the items now sum to 8.50. The user accepted this as today's price-correction behavior. It reads oddly right after the fix; worth a second look when OD-4's alternative is reconsidered.
- **O2 (OD-8).** Add a line is behind Correct… on every receipt and bill, not only confirmed ones, which is stricter than FR-01's literal wording.
- **O3.** A donation check built before a later line is added is rebuilt when opened, as with other corrections (not exercised here beyond the first export).
- **O4.** An added line on a receipt that was verified automatically leaves it "Checked automatically" (no review event), as a price correction does.

## Recommended regression tests
- **D1:** a server test that `POST /api/receipts/{id}/items` with `price: "abc"` returns 400 with a message about the amount not being a number, not the currency text (and the same for a read line's PATCH). Fix in the shared money check, then assert both.
- **D2:** a browser test (extending `tests/test_add_missed_line_browser.py`) that, after a successful Add on a receipt, either `#doc2-add-line` is still visible or Correct… is still open (whichever the user picks), and a second add works without choosing Correct… again.
- **Instance coverage the browser suite lacks:** Trash then Restore with the Add control (a bill and a stub) as checked here; a reading that changes the line count (more lines, fewer lines) with an added line and a corrected price; a rejected pay stub; a bill with no printed new charges (total follows lines, Undo restores it).
- Not exercised here and worth a test if missing: a return receipt (negative direction), fewer lines on the later reading, the tax-year projection and "How your taxes were figured" with an added tax line (OD-6), a dining receipt's Not matched row, inventory identification of an added line, Undo of a changed line ("changed again since"), a family-shared bill.

## Evidence
Screenshots are under `tests/.tmp/evidence/` (gitignored), named `aml-*.png`. The test instance and the stand-in model server were stopped when I finished; the instance's data (including the test lines) stays under `tests/.tmp` until the next `reset`.
