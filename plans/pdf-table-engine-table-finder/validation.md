# Validation: pdf-table-engine-table-finder (FR-44, phase 7)

Stage: validate-feature. HEAD under test: `c972e0a780e5d3a172eb00508a822ab4547b028f` (branch `reorganize-packages`). Validator: `claude-validate-pdf-table-engine-table-finder`
(Claude Sonnet 5.5). Synthetic data only; no `P:\Finances`, `P:\EvalCorpus` or `%LOCALAPPDATA%\HomeManager` path was read, listed or touched.
No application code, spec, contract, plan, `progress.yaml` or `approvals/` file was edited.

**Result: SC-190 – SC-197 PASS through the running app; SC-198 and SC-199 PASS as suites (not drivable from the UI). One finding recorded (low, friction,
not a regression of this feature). No blocker.**

## How it was run (and where it departed from the skill)
- **Preflight.** `~/.agent-harness/environment.py` does not exist on this machine, so the harness check could not run. `tests/environment.json` exists and names the
  project's own `scripts/test_instance.py` commands; I used `verify` (server, seed, path guard, network guard: all PASS) in its place. This is a gap to know about, not a
  vouched-for confinement check. `python` is not on PATH; `.venv/bin/python` was used.
- **Instances.** Two throwaway synthetic instances made with `scripts/test_instance.py reset`, in `/tmp/hm-validate/root` (port 8775, HEAD code) and
  `/tmp/hm-validate/pre` (port 8776). Neither is `tests/.tmp`, which was left alone. Both show the `#test-instance-marker` ("Test data"), which was checked before every
  screenshot (`shot()` asserts it). Test mode reported `paths` and `egress` guards true.
- **Models.** LM Studio is not running here, so a loopback stub model server (`tests/model_server.py`, port 18234) answers by schema with the fixtures' own stubs
  (`tests/table_finder_fixtures.py` and the earlier phases' stubs, captured by running their test helpers up to the extraction call). Every request was logged. Live
  inference was not used. No answer is a real model's.
- **Entry points.** Documents were put into the instance's watched `scanner/` folder and read in by pressing **Scan now** on Processing (the app then reads and records
  by itself). The document page, Tables tab, Find buttons, **More actions › Extract again**, **Confirm** and Settings › Home currency were all driven in Edge
  (Playwright Python; `playwright-cli` is not installed). Persisted state was read straight from the library's SQLite (read-only) and the saved run results; provenance
  through `/api/provenance/…`. Home currency was set to USD in Settings (the instance has none, which blocked the first W run: the stubbed tests pass `home_currency="USD"`).
- **Engine fault (W).** A small wrapper (`/tmp/hm-validate/serve_wrap.py`, outside the repo) makes `finance.statement_tables.engine_pages` and `.read` raise
  `RuntimeError("injected engine fault")` while a flag file exists: the contract's own double, applied to the running server.
- **Records saved before the change.** The START_HEAD tree (`d6f72ed`, `EXTRACTION_VERSION` v60) was exported with `git archive` to `/tmp` and served on the `pre` root; its
  records are therefore genuinely v60 (not the new code under the old label, contract G14). The `pre` root was then served by HEAD code and the old records were opened,
  compared and re-extracted.
- Scratch tooling is in `/tmp/hm-validate` (not committed). Screenshots chosen as evidence are in `plans/pdf-table-engine-table-finder/validation-evidence/`.

## Scenarios
Doc numbers are the instance's own document ids (root unless marked `pre`). Evidence files are under `validation-evidence/`.

| SC | Entry point | Result | Evidence |
|---|---|---|---|
| SC-190 CF-GRID, two trades | Scan now → auto read/record; document page Record tab (Find per trade); Extract again; DB; `/api/provenance/confirmation/1` | **PASS** | `sc190-cf-grid-find-trade-1.png`, `…-trade-2.png`, `sc190…`; end state below |
| SC-191 TX-1099 | Scan now; document page; `/api/provenance/tax_form/2?field=2a` | **PASS** | `sc191-tx1099-document-page.png` |
| SC-192 ST-FAULT / W under the fault | Scan now with the fault on; Extract again ×4; DB; Tables tab | **PASS** | `sc192-W-under-fault-tables-tab.png` |
| SC-193 LN-GRID | Scan now; DB (`assets`); run result; Tables tab | **PASS** | `sc193-ln-grid-tables-tab-no-table-message.png` |
| SC-194 Tables tab: bill, receipt, investment statement, bank statement, pay stub | Document page › Tables, compared with the saved run's `engine_tables` / `pay_tables` | **PASS** (API-shape step 1 checked against the saved result, not the request oracle) | `sc194-*.png` (bill, receipt, investment, S find-cell, W recovered, pay stub with a guess, 390px bill and statement) |
| SC-195 No-table page, Find on a trade | Document page › Tables tab; Record tab Find buttons | **PASS** (step 3, the pre-extraction page, NOT RUN: the app extracts on scan) | `sc195-cf-grid-tables-tab-no-table-message.png`, `sc195-cf-grid-find-390.png` |
| SC-196 Records saved before the change | `pre` root: v60 records for S and RC-ONLINE opened by HEAD code; Find on every control; provenance; DB; then Extract again | **PASS** | `sc196-pre-change-statement-tables-tab-*.png` |
| SC-197 Version and existing records | `pre` root: Extract again on a verified confirmation, an undecided tax form, a blocked CF-GRID; second Extract again | **PASS** | `sc197-prev-version-verified-confirmation-find-trade-1.png` |
| SC-198 Nothing else changes | Suite only: `pytest tests/test_table_finder_unchanged.py` | **PASS** (suite) | log below |
| SC-199 Reading-site allowlist | Suite only: `pytest tests/test_table_finder_sites.py` | **PASS** (suite) | log below |

`pytest tests/test_table_finder_sites.py tests/test_table_finder_unchanged.py -q` → `38 passed in 843.57s`, run by me at HEAD.

### What was observed, by scenario
**SC-190.** CF-GRID read by HEAD: run `succeeded`, publication `investment_confirmation`, `trades: 2`, `review_status: proposed`. Normalized trades equal the contract
exactly: (`buy`, SYNTH TOTAL MARKET ETF, SYMX, etf, `10`, 25000, fees 495, 250495, line `page-1-layout-table-1-row-1`) and (`buy`, SYNTH GROWTH CO, SYGC, stock, `20`, 12010, 0,
240200, row-2); `cross_checks` 2; no issues. Find on trade 1 selects 10 polygons titled `Buy SYNTH TOTAL MARKET ETF SYMX 10 250.00 4.95 2,504.95`; trade 2 selects its 9
words. The three provenance calls: trade-1 and trade-2 name their row lines and quotes; trade-3 returns empty lines. Request log: the three requests (Classification,
summary, TradeLines) carry `lines` only, no `reported_tables` key. Before/after on the same file: the v60 server read it as `blocked`, no trade, with the "unresolved required
amount was left out" notes (`pre` doc 33); HEAD records both trades (`pre` doc 33 after Extract again, publication id 2).
Variant (b) CF-LABEL on HEAD: one trade, 250495, `cross_checks` 1, no issues, locator lines 6 – 10. Variant (c) (amount `2,540.95` on every answer): Extract again failed with
`Extraction failed validation: trades.0: the amount is not printed in its cited evidence. Nothing from this document was published.`, four requests (retry included), and
every ledger table (confirmations, events, holdings, evidence links…) was byte-identical to before; a good Extract again restored it (only run id and timestamps differ).
**SC-191.** Boxes recorded: `1099-DIV 1a` 41250, `1b` 30000, `2a` 8525 (the repeated 1a counted once; 2a recorded although the grid has no amount/total heading). Box 2a
locator `["page-1-layout-table-1-row-3"]`, quote `Box 2a Total capital gain distr. |  |  |  | 85.25`; provenance API returns page 1, that line and quote (box 1a returns its plain
line; `payer` still answers from the header path, empty). Only issue: `Page 1 PDF layout needs review: unresolved_columns.` (allowed by the contract). No grid table in any request.
**SC-192.** Under the fault, with the right home currency: RIGHT → transactions `[-120000, 250000, 15000]`, one "rows couldn't be rebuilt" note, `needs_review`, no `rebuilt`
locator; BAL → `[-20000, 230000, 245000]` plus `Statement arithmetic does not reconcile … 5,550.00 USD`; DIR → w3 `-15000` plus `… 2,150.00 USD`; missed-row pass (w3 omitted
from the rows answer, then answered as `2,450.00` credit) → second `Transactions` request, w3 245000 (the model's, printed in its line), arithmetic issue naming 4,750.00.
Three transactions every time, no direction or "left out" note. Engine fault then recovery (fault removed, Extract again): `engine_tables` `page-1-table-1`, no issues, the
same statement id (no duplicate statement), amounts back to the printed ones. Tables tab on a statement page under the fault: the no-table message.
**SC-193.** LN-GRID: asset `kind loan`, value 28083120, monthly payment 185000, rate 625 bp, period end 2026-11-01, `proposed`; the header's evidence is the stub's row line
(`page-1-layout-table-1-row-2`, quote `280,831.20` / `1,850.00`), not a cell; notes `[]`; no "unambiguous native source cell" text; no grid in any request. (The two
`PaymentTerms` requests went unanswered by my stub: not part of the scenario.)
**SC-194.** Per document, the Tables tab drew exactly the tables saved in the run, caption `Page 1 · Table 1 · Read from the printed columns`, table id equal to the saved one,
`data-role` per header cell equal to the saved roles, guesses equal to the saved guesses, find-cells named `Show <quote> on PDF page 1`, and Find on the first amount cell
selected exactly its word. Seen: bill `page-1-charges-1` (quantity/unit_price/charge), receipt `page-1-items-1`, investment `page-1-holdings-1` (6 roles), S
`page-1-table-1` (date/description/signed/balance), W `page-1-table-1` (date/description/out/in/balance), pay stub `page-1-pay-1`, and the B1 pay stub with its guess
`Page 1: the left column was taken as this period; the printed amounts didn't tell the two columns apart.` rendered under the table. No "From PDF text positions" anywhere. 390px:
no horizontal page overflow; the table scrolls inside its box. Scanned-page vision tables (step 7): NOT RUN (no scanned fixture was read).
**SC-195.** CF-GRID, TX-1099 and LN-GRID Tables tabs show exactly `No table was read from the printed columns on this page. The extracted text is available in Text.` and no
`table.sv-table`. Find on each trade is a new control (SL-06, human decision G6): its `aria-label` is `Find trade N (<name>) in the source`.
**SC-196.** On `pre` (v60 records for S doc 31 and RC-ONLINE doc 32) the HEAD server gave identical results to the v60 server: layout hashes, every
`financial_evidence_links.locator_json` (S rows still `rebuilt: true`, `table_id page-1-layout-table-1`, row/cell ids), every provenance answer, and the words lit by all 9 (S) and
15 (receipt) Find controls (`snap-before.json` = `snap-after.json`, `cmp` identical; the database dump also identical after merely opening pages). After Extract again on both,
locators, Find polygons and layout hashes were still identical (S: inserted 0, duplicates 5), and S's Tables tab now draws its engine table; before Extract again, a v60 record's
page shows the no-table message, as documented in `docs/documents.md` "PDFs".
**SC-197.** `pre`: CF-LABEL verified in the old UI; then at HEAD: Extract again → `kept_reviewed`, confirmation, events, holdings, tax and evidence tables identical in every column
(the run id aside). Undecided TX-1099 (v60: boxes 1a, 1b; notes "left out") → Extract again under `typed-extraction-v61-no-printed-grid` records 1a, 1b, 2a and drops the grid notes;
a second Extract again leaves every table identical (ids included; timestamps and run id excepted). A previous-version confirmation's trade shows a Find that lights its 15 words
from the saved locator. No migration was involved (same database opened by both versions).

## Persisted end-state checks (independent of the UI)
- Every document's `blobs` hash equals the SHA-256 of its synthetic source PDF (originals preserved); each document keeps one `parse_run` across all its extraction runs
  (readings never rewritten, e.g. CF-GRID has 1 parse run and 4 extraction runs, W has 1 and 9).
- CF-GRID: `investment_confirmations` 1 row `proposed`; `investment_events` buy 250495 and buy 240200; `holdings` 7 and 8 with `source='confirmation'`; nothing counts until confirmed.
- TX-1099: `tax_forms` row `proposed`, `tax_form_boxes` 1a/1b/2a with saved `locator_json` (2a on `…-row-3`).
- LN-GRID: `assets` row `loan`, 28083120, `proposed`, tied to the document.
- W: one statement for the file across the fault, the engine reading and the variants (no duplicate); transactions as listed above.
- Request log (137+ requests): every request that carried a `-layout-table-` table id came from the v60 server on `pre`; none from HEAD (0 grid tables sent by HEAD). The
  "Use reported_tables headings…" sentence appears at HEAD only where an engine table was sent (bill, receipt, investment, pay stub summaries).
- Duplicate capture of CF-GRID: second file recorded as a duplicate (10 files, 9 distinct blobs), one confirmation, the same two trade events (the confirmation row now points at
  the later file, document 40; both pages show it).

## Findings recorded (through the finding command → `docs/bugs.md` "Agent findings")
1. **low / friction, `#/documents/ID`: "failed Extract again says 'Nothing is recorded' although the earlier record stays in the ledger".** After a failed Extract again on a
   recorded confirmation, the page header says nothing was published and the Record tab says "Nothing is recorded from this document yet.", while the database still holds the
   proposed confirmation and both trades. The page follows the latest run; I did not verify it against the previous version, so it is probably pre-existing and not a
   regression of this feature. Evidence: `validation-evidence/finding-failed-extract-again-says-nothing-recorded.png` (the entry in `docs/bugs.md` cites the same file under
   `/tmp/hm-validate/root/evidence/`, which will not outlive this machine).

No defect against SC-190 – SC-199 was found.

## Notes that are not findings
- Known and documented, not re-recorded: the 390px "Tables" tab label clipped by the "Original preserved" chip (seen: the tab strip scrolls, "Image" shows as "ge"); two tax forms
  sharing a box number answer from the first saved; no `receipt_item` provenance type (my snapshot's receipt-item API calls were skipped for that reason; the receipt Finds were
  compared in the UI instead); re-import writing a second evidence-link row per duplicate (not exercised).
- `GET /favicon.ico` returns 404 on first load (a console error on every page). Not related to this feature and not recorded.
- Confirmation trades have a Find button, but tax-form boxes have none on the page (provenance for them is API-only); this matches the human decision (G6 covers trades only).
- Contract wording mismatches already accepted by the orchestrator (tax-form publication `record_type` is `tax_form`, variant (c) error names `trades.0`) were seen as written there.

## NOT RUN / limits
- Harness preflight (`environment.py` missing); `playwright-cli` absent (Playwright Python used).
- SC-195 step 3 (a document shown before extraction), SC-194 step 7 (scanned vision table), the "Restart" and "Re-import" variants, and the whole-suite SC-198 comparison for engine kinds
  beyond the pytest run above (the orchestrator's final verification covers the full suite).
- No live model was used: values are the stubs'. A real model's different answers were not tested.

## Needs the human
Nothing blocks. Two optional decisions: (1) whether the low finding above deserves a fix (it is generic to failed re-extracts); (2) the missing `~/.agent-harness/environment.py`
so the preflight can run next time.
