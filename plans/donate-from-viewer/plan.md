# Donate from the document page — implementation plan
Spec: specs/donate-from-viewer/spec.md (no test contract; the spec's scenario table is the contract)
Spec sha256: ace9e7f366b2044735ae6d040a730ee722ee1504a0a4568a2ffdd410688a92bb
Review-Risk: HIGH
Review-Risk-Rationale: It rebuilds the `donation_checks` table (migration 082), writes eval labels whose correctness is the corpus's ground truth (an unreviewed value must never be labelled correct), and changes the donation bundle that `evals/intake.py` reads.

<!-- Approval lives in approvals/<slug>.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/<slug>/progress.yaml, never in this file. -->

## Verified repository integration points
Read at HEAD f5b43bb (2026-11-16; re-read 2026-11-27 for the user's decisions on OD-5, OD-7 and OD-8). No live library
or corpus was read; everything below is code, tests and docs.

| Area | Where (verified) | What this plan does there |
|---|---|---|
| Donation service | `documents/donations.py`: `candidates` `:47-62`, `proposal` `:64-91` (refusals: imported, reading gone, Trash, non-PNG/JPEG/PDF, combined images `:83-84`, several receipts `:86-87`, wrong type `:89-90`), `start` `:95-132` (draft, overlay `:107-112`, source kind `:115-118`, pages deleted on failure `:127-131`), `project` `:134-153`, `get` `:184-209`, `save` `:225-268`, `reopen` `:270-274`, `delete` `:317-322`, `checks` `:324-327`, `export` `:331-363` (manifest case `:354-357`) | New `buildable`, `donate`, `record_state`, `rebuild`, bulk; `get`, `save`, `reopen`, `checks`, `export` learn built checks (P5–P10). `proposal()` gains one refusal (a receipt whose type was changed after reading, P5). |
| Answers format | `core/answers.py`: `CRITICAL` `:21-29`, `ROWS` `:31-37`, `check_value` `:57-90` (None = not printed), `Answers` `:99-128` (a row needs a description; `rows_state` unchecked clears `rows_complete`), `empty_answers` `:135-158` ("(no description)") | Unchanged. Built answers go through the same `Answers` validator. |
| Storage | `library/migrations/057_donation_checks.sql`: `document_type CHECK (... 'paystub')` has **no `'bill'`** (an in-memory run of this DDL refuses a `'bill'` row: "CHECK constraint failed"), `UNIQUE (record_type, record_id, blob_hash)`, index `donation_checks_document`; `080` only moves `document_id`. Rebuild pattern `059_form_1098.sql`; rules docs/development.md "Adding a migration"; runner `library/storage.py:133-170` (one `BEGIN IMMEDIATE` per script, `foreign_key_check`) | Migration 082 (P1). Today a bill can't be checked at all: `start()` inserts `document_type='bill'` and fails. |
| Retention | `library/trash.py:54-` `empty()` deletes a trashed document's rows by following foreign keys (so its `donation_checks` rows go) and queues `extracted/<run>` folders `:171-173`; `cleanup()` `:14-50` deletes only queued paths under `Library`, `originals`, `extracted` `:22`, after a liveness check. Moving to Trash is `Store.library_action(..., "trash")` (`library/storage.py:860-880`, reached only through `Manager.library_action` `app/manager.py:1444-1448` under the mutex; the only writer of `occurrences.deleted_at`): it sets `deleted_at` and deletes nothing; Restore clears it. `Donations/checks/<id>/` is never queued, so a deleted check's page images stay on disk | Moving to Trash deletes the document's checks and queues their folders; emptying Trash queues any left (P1, OD-5). |
| Values the app works out (OD-8 audit) | Receipt tip: `extraction.py:2210-2221` `worked_out_tip` → `receipts.tip_worked_out_json`, read through `Ledger.worked_out_tip` `ledger.py:2153-2163` (ends when a tip correction stands); `Ledger.record()` `tip_worked_out`/`tip_note` `:2176-2180`. Receipt subtotal: `extraction.py:2828-2864` `unprinted_amounts` sets `subtotal_minor` = total − tax − tip (+ discount) when none is printed; no flag is stored, but the run's `result_json["header"]` keeps the model's own header (`extraction.py:5188`), whose `subtotal` is then empty. (Its missing tax is taken only from a printed tax line of exactly that amount, so it is printed, not worked out.) Bill new charges (`total_minor`): `extraction.py:3767-3797`: when no new charges are printed, the lines' sum or the amount due; when the bill prints a previous balance, payments and amount due, worked out (FR-118, `details.new_charges.worked_out` `:3733-3741`). Bill amount due: `details.amount_due_worked_out` (FR-142 b, `:3730`), or set to the held new charges with no flag when no previous balance or payments are read (`:3597-3602` on the model path; `:1691-1702` on the bill engine's path, which also writes it into the saved header); a model's new charges citing a due-now line are dropped while the header keeps them (`:3576-3578`). Pay stub taxes/deductions: display only, `Ledger.record()["worked_out"]` `ledger.py:2356-2369`. Shown only, never a critical field: pay stub total deductions, a bill's earlier balance, Paid after gift cards, item qty and unit price | P2's worked-out rule; open-work list (P13). |
| Worked-out markers on the document page (OD-8 b) | Marked: pay stub taxes/deductions/total deductions ("Worked out from the pay lines", `document_v2.js:540-541`), a rent bill's whole-month period (`:542-544`), a kinded bill's earlier balance (`receipt.js:179`), a worked-out tip in the item table's foot (`receipt.js:410-411`). Not marked beside the value: the worked-out tip in the field list (`document_v2.js:525-541`), a worked-out receipt subtotal (anywhere), a bill's new charges and amount due when worked out or substituted (field list and table foot `receipt.js:281-283`; FR-118/FR-142 leave only a reading note) | None changed here: every one is outside `#doc2-donate` (P12); listed in docs/open-work.md (P13). |
| Page worker | `documents/donation_worker.py:14` `MAX_PAGES = 20` (a longer PDF is refused while pages are prepared; no reader caps pages earlier); `documents/receipt_service.py:230-252` `child` raises `ValueError` for a worker error but lets `subprocess.TimeoutExpired` escape after 120 s | P5 rule 5, P6, P10. |
| Migration listing test | `tests/test_bill_engine_record.py:869-874` asserts exactly 81 files ending `081_dining_receipts.sql` | Updated for 082 (SL-01), as dining-receipt-indent did for 081. |
| Review state | `finance/ledger.py:2106-2136` `review()` sets `review_source='user'` (Confirm/Reject/Undo); `:736-751` `_upsert` sets `'automatic'` when verified and never rewrites a record the person decided; `:2677-2704` `correct()` keeps the state but may promote needs_review → verified/automatic; `:2134-2135` every `review()` writes a `review_events` row; `static/trace.js:592-595` Confirm (from needs review or proposed), `:597-601` "Not right? Reject" on an automatically verified record, whose Undo posts `verified` | A1 = confirmed by you: `verified` + `user` + a Confirm as the latest review event (P4). |
| Corrections | `ledger.py:166-195` `CORRECTABLE`; `:345-354` `fields_for` (a bill keeps receipt keys: `merchant` shown as Provider, `total` as New charges); `:2706-2759` `_apply_correction` (merchant → `merchant_id` through `merchant()` `:512-518`, keyed by `normalize_name` `:384-388`); `:220` `UNDO_REASON`; "standing" rule already used at `:245-258` and `:2153-2163`; item edits `:3290-3299`, `:3397-3416` (`record_type='receipt_item'`, `price:<n>`); `delete_item` `:1144-1167`; pay lines `:3254-3263` (`income_line:<key>:current|ytd`); undo `:2936-3007` | Read only. U1/U2 (P2, P3). |
| Current values | `ledger.py:937-976` `refresh_paid` (`printed_total_minor` is a magnitude, kept only for a sale paid partly by gift card; `total_minor` is then the amount paid), `:2809-2820` `_field_text` (a correction's "previous" total is the printed one), `:3386-3395` direction; `:1626-1653` `publish_bill` (`total_minor` = new charges); `:1655-1679` `publish_income` (columns 1:1 with the reading); migration 031 `income_lines.line_group` CHECK = `PAY_GROUPS` | U1 (P2). |
| Proposal = what was published | `documents/extraction.py:4864-4866` publishes the same `record` it returns, stored as `result["normalized"]` `:5210`; `scrubbed` `:2532-2543` masks only `locator`/`details`; returns are signed negative `:2621-2646`; a bill always gets `total_minor` `:3767-3795` | Untouched values equal their proposal. |
| Graders | `evals/graders.py:41-46` `same_name`, `:79-97` `compare` (None vs None agree; a `correct` None is graded), `:100-121` multiset rows | Why P4 compares exactly and fills None like `project()`. |
| Guards | `app/manager.py:1851-1859` `donations()` refuses a shared session; a family profile has its own store (`:413-437`) and no guard | Family guard added (P11). |
| API | `app/api.py:255-290` models, `:1287-1334` routes; `ValueError`→400, `RuntimeError`→409 (`:681-687`) | New routes (API table). |
| Shell and nav | `static/index.html:94-98` System nav (Ask, Processing, Settings); `shell.js:18` donate route, `:23-26` icons, `:83-84` `FAMILY_ROUTES` (no donate), `:96-99` `aria-current`; `style.css:188-189` family-mode allow-list hides any other `.nav-link`; `style.css:83` `[hidden]{display:none!important}`; `ui.js` `ICONS` has `gift`; `app.js:128-158` `renderSession`/`loadSettings` | `#nav-donate` (FR-01). |
| Document page | `index.html:707-713` `#doc2-header`; `document_v2.js:331` decision hidden on an earlier version or in Trash, `:398-401` `doc2Decision`, `:460-506` `doc2Ledger` (re-renders after every decision via `state.reload`) | `#doc2-donate` region (FR-02, FR-05, FR-07). |
| Donate page | `index.html:802-851`; `donate.js:4-5` `DONATE_TYPES` (**no `bill`**: `openDonationCheck` would throw on a bill check), `:22-55` list, `:77-95` check view (locks redaction and Source once checked), `:180-203` save/reopen; Settings › Donate `app.js:363-372` | Labels, file type, built-check view, landing, bulk panel. |
| Intake | `evals/intake.py:45-101` `add` (builds `CaseInfo` from the manifest), `:182-187` `list`; `evals/corpus.py:34-51` `CaseInfo` (`extra="forbid"`) | `answers_from` (FR-11). |
| Test fixtures | `tests/test_donations.py` (`extracted`: the stub receipt LOCAL TEST CAFE, auto-verified, items LATTE 5.00 ×2, SANDWICH 10.00); `tests/test_extraction.py:20-162`; `tests/seed_documents.py:26-139` (`_read_and_record`, `seed_read_receipt`, `seed_bill` with `line_holder`, `seed_paystub`), `:196-233` `document_server`; `tests/test_receipt_segments.py:59` (two receipts in one file); `tests/test_share.py:124-145` (a shared session); `tests/test_family_inbox.py:95-117`, `tests/test_family_browser.py:26-80` (family view); `tests/test_receipts.py:16` `make_receipt`; `tests/test_pdf.py:19` `make_pdf`; `receipt_worker.py:55` reads EXIF orientation (274) | Reused; new `tests/donation_fixtures.py`. |
| Tests that pin today's UI | `tests/test_shell_browser.py:48-53` pins the Primary list and asserts `#nav-donate` count 0; `tests/test_donate_browser.py:58`; `tests/test_settings_browser.py:82-88`; `tests/test_document_v2_browser.py:273-` (Confirm in view at 1366×768) | Updated or kept passing. |
| Baselines (Linux, this checkout) | `test_donations.py`, `test_migrations.py`, the sc121 test and the two intake tests: 34 passed. `--browser` on `test_donate_browser.py`, `test_shell_browser.py`, `test_settings_browser.py`, `test_family_browser.py`, `test_document_v2_browser.py`: 15 passed (89 s; Edge at `/usr/bin/microsoft-edge`). ruff: 2 known findings (`tests/test_document_v2_browser.py:421` I001, `tests/test_receipt_kinds.py:978` F402). mypy: 13 errors, all in `core/paths.py`, `finance/pdf_import.py`, `finance/statement_rows.py` | Final verification compares against these. |

## Architecture, contracts, data flow and decisions
Data flow: document page → `GET /api/donations/records/{type}/{id}` (state) → **Donate** → `Donations.donate` →
`buildable` (P5) → load the record now (row, merchant, rows, standing corrections) → **`build`** (P4, pure) → insert a
`checked` row with `built_from` → page images (as `start()`). Opening the check and exporting call **`rebuild`** (P7).

### P1 Storage: migration `082_donation_from_review.sql`
Rebuild `donation_checks` as `donation_checks_new` (059's pattern; docs/development.md "Adding a migration"): every
column as today, `document_type` CHECK adding `'bill'`, and four new nullable columns:
`built_from TEXT CHECK (built_from IS NULL OR built_from IN ('review','corrections'))`; `exported_in TEXT` (the
donation file a check last went into, `donation-<12 hex>.zip`) with `exported_at TEXT` (OD-9); and `opened_at TEXT`
(when the person first opened the check's view, OD-7). Copy every row with an explicit column list: `built_from`,
`exported_in`, `exported_at` stay NULL, and `opened_at` = `created_at`, because every check before 082 was made on the
Donate page, whose Check opens its view at once (`donate.js:48`, then `openDonationCheck` `:78`). Drop, rename,
recreate `donation_checks_document`, keep `UNIQUE (record_type, record_id, blob_hash)`, `STRICT`, `PRAGMA
user_version=82;`. Both foreign keys stay exactly as in 057 (`document_id REFERENCES occurrences(id)`, `blob_hash
REFERENCES blobs(hash)`): `trash.empty()` finds the checks to delete through `PRAGMA foreign_key_list`, and the
runner's reference check sees only declared keys. Nothing references `donation_checks`.
- **Checks of documents already in Trash at the upgrade** are not deleted by 082: a migration stays non-destructive,
  and `tests/test_document_split.py::test_sc07_…` pins that a trashed document's check survives every later migration
  (it reopens at the latest version and asserts the row at `:470`). They go at the next Empty trash (below) or stay with
  the document on Restore. Meanwhile `export()` refuses any chosen check, manual or built, whose document is in Trash,
  naming it ("Its document is in Trash."), and the list shows that reason. See OD-12.
- **Retention (spec "Retention"; OD-5 decided: yes).** Moving a record's document to Trash deletes its donation checks,
  built or made by hand, draft or finished, with their page images, as the spec says. In `Store.library_action`
  (`library/storage.py:860-880`), in the same transaction that sets `deleted_at` for `action == "trash"`, a new
  `trash.forget_donation_checks(db, document_id)` deletes every `donation_checks` row whose `document_id` is that
  document or a page grouped under it (the set `trash.empty()` takes, `coalesce(grouped_under,id)`), and queues
  `Donations/checks/<id>` (a directory) in `trash_cleanup` for each; after the commit `library_action` runs
  `trash.cleanup(store, only=<those paths>)`, a new filter that processes just the paths it names, because model work
  keeps running during a Trash action (`app/manager.py:1444-1448`) and the rest of the queue (`Library/`, `originals/`,
  `extracted/`) is only safe to clear at open or in Empty trash, as today. A failure stays queued and is retried at the
  next open or Empty trash. Its blacked-out
  boxes go with it. `library_action` already runs under the manager's mutex (`app/manager.py:1444-1448`).
- **Restore** clears `deleted_at` only; the check is gone. The document page then offers what the record allows now
  (P5): **Donate** when it is confirmed by you or has a standing correction, **Check and donate** otherwise. A new Donate
  makes a new check (a new id, `opened_at` and `exported_in` NULL); boxes drawn before must be drawn again, and the
  list no longer knows the document already went into a file, so it is pre-ticked again (docs/evals.md says so; OD-13).
- `trash.empty()` also queues `Donations/checks/<id>` for any check row it deletes (none should be left after the rule
  above, but rows reach a document by other paths, e.g. migration 080's moves, and it costs nothing).
- `cleanup()` accepts exactly `Donations/checks/<integer>` besides today's roots, and deletes it only when no
  `donation_checks` row has that id (an id reused by a new check is never touched). `Donations/exports` and every other
  `Donations` path are refused. Exported zips are the person's files.
- **Folders left behind earlier** (before this release, by account deletion `finance/ledger.py:1576-1578`, a stop
  between deleting a row and its folder, or a Donate whose document went to Trash while its pages were made, P6): when a
  store opens (`library/storage.py:270-271`, after migrations and recovery, before any request can run), a new
  `trash.queue_orphaned_checks(store)` queues every `Donations/checks/<integer>` folder that has no row with that id, and
  the `cleanup()` that follows removes it. Only at open, so no check can be half-made at the time.
- `built_from` NULL: a check made by hand on the Donate page ("Checked here", `answers_from: check`).
- `'review'`: built by Donate from a record confirmed by you (A1, P4). `'corrections'`: built from a record you hadn't
  confirmed, from your hand corrections only (FR-05). Both show "From your review" and export `answers_from: review`.
  `built_from` is the basis at Donate time and never changes, except to NULL when the check becomes a manual one (P8).
- Why two built values: FR-08 refuses export of a check built from a review once the record is no longer confirmed by
  you; a check built from corrections never depended on a confirmation, so that rule can't apply to it.
- `opened_at` is set once, by the check view's own request (P7), never by Donate, bulk Add, the document page's state or
  export. Reopen, Save and rebuilds keep it.

### P2 U1 resolved: every critical field has a current value, except values the app worked out
For receipts, bills and pay stubs, every `CRITICAL` field has a column; none is left unchecked for want of one.
Statements are out of scope (D-3). A value **the app worked out itself** is not a value from the document or from the
person, so it never counts as one (OD-8 decided): it has **no current value**, and its state is `unchecked` on any
record, reviewed or not.

| Type | Critical field | Current value | Hand correction (`record_corrections.field`) |
|---|---|---|---|
| receipt | `merchant` | name rule below (`receipts.merchant_id`) | `merchant` |
| receipt | `purchase_date`, `subtotal_minor`, `tax_minor`, `tip_minor` | the column of that name, unless worked out (below) | `purchase_date`, `subtotal`, `tax`, `tip` |
| receipt | `total_minor` | the **printed** total: `printed_total_minor` when set (a gift-card sale; magnitude, always a sale), else `total_minor`, as `_field_text` does | `total` |
| receipt, bill, pay stub | `currency` | `currency` | none: not correctable (A2), so never `fixed` |
| bill | `provider` | name rule (`receipts.merchant_id`) | `merchant` (shown as Provider) |
| bill | `issue_date`, `due_date`, `amount_due_minor` | columns, unless worked out (below) | `issue_date`, `due_date`, `amount_due` |
| bill | `total_minor` (new charges) | `receipts.total_minor` (`printed_total_minor` is always cleared on a bill), unless worked out (below) | `total` (shown as New charges) |
| pay stub | `payer_or_employer` | name rule (`income_records.payer_merchant_id`) | `payer` |
| pay stub | `pay_date`, `period_start`, `period_end`, `gross_pay_minor`, `net_pay_minor`, `taxes_minor`, `deductions_minor`, `gross_pay_ytd_minor`, `net_pay_ytd_minor` | the column of that name, unless worked out (below) | the field without `_minor` |

**Worked out by the app (OD-8).** A field is worked out while the condition holds **and no correction of that field
stands** (P4's standing rule: once the person types a value it comes from the person, and Undo back to the first value
makes it worked out again, as `Ledger.worked_out_tip` already behaves). From the audit (integration table):

| Type | Field | Worked out when | Read from |
|---|---|---|---|
| receipt | `tip_minor` | the tip was worked out from two printed lines (a dining receipt) | `Ledger.worked_out_tip(db, row)` is not None (already standing-aware) |
| receipt | `subtotal_minor` | no subtotal is printed, so the reading took total − tax − tip (`unprinted_amounts`) | **printed-value test** below fails against header `subtotal` |
| bill | `total_minor` | new charges not printed or dropped: the lines' sum, the amount due, worked out from previous balance, payments and amount due (FR-118), or the model's new charges dropped because they cite a due-now line (`extraction.py:3576-3578`) | printed-value test fails against header `new_charges` (for an invoice, `invoice_total`) |
| bill | `amount_due_minor` | worked out (FR-142 b with carried amounts, `details.amount_due_worked_out`), or set to the held new charges when no previous balance or payments are read (`extraction.py:3597-3602`, where no flag is written), or an invoice's remaining balance taken from the amount due | `details.amount_due_worked_out` present, **or** the printed-value test fails against header `amount_due` (for an invoice, `balance_due` or `amount_due`), **or** the header's `amount_due` evidence cites only lines its `new_charges` evidence cites (the bill engine's one-piece FR-142 b, `extraction.py:1691-1702`, writes the new charges into the header's `amount_due` as `proposed`, citing the new-charges cell, with no flag) |
| pay stub | `taxes_minor`, `deductions_minor` | the column is empty and the page shows a subtotal of the lines | `Ledger.record()["worked_out"]` (`finance/ledger.py:2356-2369`) |

**Printed-value test.** The app can substitute a value while the model's header still holds a different one (the
due-now and FR-142 b cases above), so presence of a header value is not enough. A field counts as printed only when the
extraction run's saved header (`result_json["header"]`, `extraction.py:5188`) holds that field with status `proposed`
and a value that converts (`core/money.to_minor` with the record's currency) to exactly the stored value, compared as
magnitudes (a return's receipt amounts are signed, `extraction.py:2621-2646`). No header, a missing field, a failed
conversion or a different amount → worked out. Each row is still subject to the standing-correction rule above.
The header key names (`subtotal`, `new_charges`, `invoice_total`, `amount_due`, `balance_due`; `extraction.py:77-83`)
and the details key are pinned by SL-02 tests that record each case from a stubbed reading, so a renamed key fails a test instead of passing silently.
A worked-out field's answer keeps the proposal's value as an unchecked prefill. The list of worked-out fields
(`worked_out`, always intersected with `CRITICAL[kind]`, so pay stub total deductions never appear) is returned with a check (P7) so the check view can say why each is not checked (P12).
Pay stub total deductions, a bill's earlier balance, Paid after gift cards, item quantity and unit price are worked out
too but are not critical fields, so they never reach a donation; they are listed in docs/open-work.md (P13).

**Name rule.** The ledger keeps a merchant identity shared across documents (`merchants.normalized_name`), not this
document's printed text, so its canonical name may carry another receipt's spelling or store number. A name field's
current text is the standing correction's text when there is one; else, when `normalize_name(record merchant)` equals
`normalize_name(proposal text)` (always so for an uncorrected reading), the proposal's own text; else it has **no
current value** and stays unchecked (U1: never guessed).

### P3 U2 resolved: rows
| Type | `ROWS` | Current rows |
|---|---|---|
| receipt | `items`: description, line_total_minor | `receipt_items` ordered by `position` |
| bill | `items`: description, line_total_minor, line_holder | `receipt_items` (with `line_holder`) ordered by `position` |
| pay stub | `lines`: description, line_group, current_minor, ytd_minor | `income_lines` ordered by `position` (`line_group` uses the same five values) |

Every row of the record counts, whatever made it (read, kept after a re-read, or added later), with no filter on
evidence, locator or position. `specs/add-missed-line` stores added lines in these same tables, so they enter the rows
with no change here. Deleted receipt lines are gone from `receipt_items`. Each row is cleaned exactly as `project()`
cleans the proposal's (`check_value`, invalid → None) and a missing description becomes "(no description)" as in
`empty_answers`; both sides get the same cleaning before they are compared.

### P4 The builder: `documents/donation_answers.py` (new, pure)
Plain-data functions, no database: `CORRECTED_BY` (P2), `standing(rows)`, `worked_out_fields(kind, flags, standing)`
(P2's table from plain flags the loader reads), `current_fields(...)`, `current_rows(...)`,
`build(kind, proposal, fields_now, rows_now, reviewed, corrected, worked_out) -> Answers`.
- **Reviewed (A1), "confirmed by you":** `review_status='verified'`, `review_source='user'`, **and** the record's latest
  `review_events` row (by id) goes from `needs_review` or `proposed` to `verified`, which is what Confirm sends
  (`static/trace.js:592-595`). Undoing a "Not right? Reject" on an automatically verified record posts
  `{status: "verified"}` (`trace.js:597-601`), and `review()` stores `review_source='user'` (`finance/ledger.py:2117`),
  so `verified` + `user` alone would count a record nobody confirmed. Such a record (latest event `rejected →
  verified`), or one with no review event, is treated as not confirmed: FR-05 rules, `not_reviewed` in bulk. One helper
  (`confirmed_by_you(db, record_type, record_id)`) serves build, rebuild, `record_state`, and the same condition in the
  bulk SQL.
- **Standing correction** of a field: its latest `record_corrections` row (by id) exists and is not an undo back to the
  first correction's `previous` (`reason == UNDO_REASON and value == first.previous`), the rule
  `unit_price_correction_applies` and `worked_out_tip` already use.
- **Reviewed record (FR-03, FR-04):** a field with no current value, including one worked out by the app (P2) →
  `unchecked` (value: the proposal's); current
  equals proposal → `correct` with the proposal's value; else → `fixed` with the current value. Equality is exact on
  `check_value`-cleaned values. Rows: the current rows in record order; `rows_state` `correct` when they equal the
  proposal's rows as a multiset (`Counter` of row tuples), else `fixed`; `rows_complete=true` (D-2).
- **More than `MAX_ROWS` current rows** (either case): `rows` is None and `rows_state` unchecked, since `Answers` holds
  at most `MAX_ROWS` rows and a cut list can't be complete.
- **Unreviewed record (FR-05):** a field with a standing correction and a current value → `fixed` with that value
  (a standing correction also ends "worked out", P2)
  (also when it equals the proposal: the person typed it). Every other field and the rows → `unchecked` (values: the
  current ones where known, else the proposal's; rows: the current rows as an unchecked prefill, at most `MAX_ROWS`
  as above). Never `correct`.
- **Nothing graded** (no `correct`/`fixed` field and rows unchecked) → `ValueError` ("Nothing on this record is
  reviewed or corrected by you yet. Check it field by field instead.").
- The result is validated by `Answers.model_validate`, like a manual check's.

### P5 Donatable from the review (FR-02): `Donations.buildable(record_type, record_id)`
In order, each refusal a `ValueError` with the message shown on the page:
1. `record_type` is `receipt` or `income_record`; a statement → "Statements are donated by checking them on the Donate page." (D-3)
2. `proposal()`: imported, reading gone, Trash, non-PNG/JPEG/PDF, combined images, several receipts, wrong type, and
   one new refusal: a receipt whose `document_kind` no longer matches its reading's type (the person changed receipt ↔
   bill after reading): "Its type was changed after it was read, so it can't be donated." A check from the reading
   would carry the wrong document type, and `evals/run.py:569` would mark a right prediction wrong. It lives in
   `proposal()` so the Donate page's own **Check** (`start()`) refuses it too, which also makes FR-02's "the
   `proposal()` rules" literally true. Only PNG, JPEG and PDF files are ever read (`core/formats.py:5-6`), so the
   extension refusal can't arise for a recorded document; it stays as a guard.
3. Not rejected: "A rejected record can't be donated." Unrecorded documents have no record and never get a state.
4. Latest version: the record's `blob_hash` equals the document's `current_hash`, else "Open the latest version of this document to donate it."
5. A PDF whose reading lists more than `donation_worker.MAX_PAGES` pages: "Only documents of 1 to 20 pages can be
   donated." (the worker's own message), read from the parse run with `json_array_length(result_json,'$.pages')`.

`record_state(record_type, record_id)` returns `{record_type, record_id, document_id, name, reviewed, action, reason,
check}`; `check` is `{id, status, built_from, source_kind, stale, exported_in, opened_at}` or null. `action`, in this order:
- a statement → `null` with rule 1's reason (whatever checks it has; the document page never asks for one);
- a check exists: built → `in_donation` (with `stale` when P7 can't rebuild it); by hand → `open_check`;
- else rules 2–5 refuse → `null` with `reason`;
- else not confirmed by you and `build` grades nothing → `check_and_donate`;
- else → `donate`.
`record_state` reports a built check's staleness but never saves a rebuild; only `get()` and `export()` do (P7).

### P6 Donate (FR-02 – FR-07): `Donations.donate(record_type, record_id)`
1. A check already exists for (record_type, record_id, blob_hash): return it untouched (a built one is rebuilt by
   `get()`). A check made by hand is never overwritten (FR-07).
2. `buildable`, then `build` on the record as it is now.
3. Insert with `status='checked'`, `built_from` (`review` if A1, else `corrections`), `proposal_json` and
   `extraction_version` as `start()` writes them, `source_kind` from the shared `source_kind()` helper (P10).
   On `sqlite3.IntegrityError`, look the key up again: a row now there (a second request won the race) is returned;
   none (a CHECK constraint failed) → re-raise.
4. `prepare_pages`; on any failure delete the check, as `start()` does. A `ValueError` (the worker's own message) is
   re-raised; anything else (for example `subprocess.TimeoutExpired` after 120 s) is logged and raised as a
   `ValueError` ("Its pages couldn't be prepared for donation. Try again."), so the page shows a message, not a 500.
5. If the row is gone when the pages are done or when preparing them failed (the document was moved to Trash
   meanwhile, P1; Trash's cleanup may have removed the folder under the worker), the leftover folder is removed (or left
   to the sweep at the next open) and a `ValueError` says "It was moved to Trash while it was being donated." The row is
   checked before choosing between this message and step 4's.
Writes only `donation_checks` and `Donations/checks/<id>/pages` (FR-06). Remove is the existing `DELETE` (`delete()`).

### P7 Built checks stay current (FR-08): `Donations.rebuild(row)` → (answers, stale reason)
- Stale, with a reason, when: `buildable` refuses (its message); the record's `extraction_run_id` is no longer the
  check's ("It was read again after you donated it. Remove it and donate it again."), so the stored proposal always
  belongs to the answers; the check's folder has no `page-*.png` ("Its page images are missing. Remove it and donate
  it again.", e.g. the app stopped while they were made); `build` grades nothing; or `built_from` is `review` and the
  record is no longer A1 ("It is no longer confirmed by you.").
- Which rules a rebuild uses depends only on the record now: FR-03/FR-04 when it is confirmed by you, else FR-05.
  `built_from` stays the basis at Donate time, so the outcome never depends on whether a rebuild happened to be saved
  in between: a check built from corrections that you later confirm exports `correct` fields while you keep it
  confirmed and only its corrections if you undo that; a check built from a review is stale once it isn't confirmed by
  you, as FR-08 requires.
- `get()` rebuilds a built check; when not stale and something changed it writes the new answers and `updated_at`, so
  opening never churns an unchanged check. It returns `built_from`, `answers_from`, `stale`, `opened_at` and
  `worked_out` (P2's fields worked out by the app for this record now; for a manual check too, as advice, P12).
- **Opened (OD-7).** `get(check_id, opened=False)`; only the `GET /api/donations/checks/{id}` route, which is what the
  check view loads (`donate.js:78`), passes `opened=True`, and then `opened_at` is set if it is NULL (one `UPDATE ...
  WHERE id=? AND opened_at IS NULL`). Internal callers (`start`, `donate`, `save`, `reopen`, `record_state`, export,
  bulk) never set it.
- `export()` validates and rebuilds every chosen built check **before** the zip is opened, and checks that no chosen
  check (manual or built) belongs to a document in Trash (only checks from before the upgrade can, P1). Any stale ones
  refuse the whole export, all named in one message ("These can't be donated now: <name>: <reason>; … Remove them from your
  donation, or check them on the Donate page."). Nothing is written (no zip, no row change). After the zip is complete,
  changed answers are saved and every exported row gets `exported_in` (the file's name) and `exported_at` (OD-9).

### P8 Saving and editing a built check (FR-08, FR-09, FR-13)
- `save()` on a built check accepts only `source_kind` and `redactions`; it stays built and `checked`. Any answers in
  the request → `ValueError` ("This check follows your review. Choose Edit answers here to check it field by field.").
- `reopen()` on a built check ("Edit answers here") makes it a manual draft: `built_from` NULL, `status='draft'`,
  answers = its current (rebuilt, or stored when stale) answers with every `correct` field set to `unchecked` (values
  kept), `fixed` fields kept, and rows kept as values with `rows_state` unchecked. Reason: a manual check exports as
  `answers_from: check`, which tells the collector each field was checked one by one, and Confirm's `correct` states
  weren't (D-6). See OD-3.
- Manual checks behave exactly as today.

### P9 Export label and intake (FR-11)
- Each manifest case gains `"answers_from": "review"` (built) or `"check"` (by hand). Nothing else in the bundle changes.
- `CaseInfo.answers_from: Literal["review", "check"] = "check"`; `intake.add` passes `case.get("answers_from", "check")`,
  so an older bundle intakes as `check` (and old `case.json` files still load); `list` prints it after the source kind.
  An unknown value is refused by `CaseInfo` validation (a `ValueError`, caught by `main`).
- `checks()` also returns `built_from`, `exported_in`, `exported_at`, `opened_at` and the document's file `name` (the
  list no longer depends on the 200 candidates).

### P10 Bulk by file type (FR-12)
- `source_kind(is_pdf, methods, exif_orientation)`: the rule now inline in `start()` (`:115-118`), used by `start()`,
  `donate()` and the scan, so the counts and the stored kind can't disagree.
- `reviewed_counts()`: one SQL per table (`receipts`, `income_records`) mirroring `proposal()` and P5: `segment=0`,
  document not in Trash, `blob_hash = current_hash`, extraction run `succeeded` with a result, no `$.segments`
  (`json_array_length`), reading type matching (`$.normalized.document_type` = `document_kind`, or `paystub`), no
  confirmed image group, no check for (type, id, blob_hash), `review_status='verified'`, and a PDF reading of at most
  `donation_worker.MAX_PAGES` pages (P5 rule 5); "confirmed by you" (P4) is the same test in SQL: `review_source='user'`
  and the latest `review_events` row for the record (`ORDER BY id DESC LIMIT 1`) going from `needs_review`/`proposed`
  to `verified`. The parse run's `$.exif_orientation` and its pages' methods (`json_each`) feed `source_kind`; the
  PNG/JPEG/PDF extension is checked in Python. JSON functions are already used this way (`library/storage.py:639`,
  `finance/reconcile.py:122`). Returns `{"kinds": {phone_photo, scan, image_pdf, native_pdf}, "not_reviewed": n}`:
  kinds count records confirmed by you; `not_reviewed` counts the same donatable, verified records that aren't
  (verified automatically, or a Reject undone).
- `add_reviewed(source_kind=None, after=None, limit=25)`: the eligible records confirmed by you of that kind (all kinds
  when None), ordered by (record type, id), after the cursor `after` (`"receipt:123"`), through `donate()`, until
  `limit` records were tried or about 20 seconds have passed (a time budget: each record's worker may run up to 120 s,
  so the page hears back often; the cursor makes stopping early safe). Each record is tried in its own `try`: any
  `Exception` (a refusal, a worker timeout) goes to `skipped` with the document's name and a plain reason, is logged,
  and the batch goes on. Returns `{"added", "skipped": [{"name", "reason"}], "next", "remaining"}`: `next` is the last
  record tried (null when none was), `remaining` the eligible records after it. Running it again finds nothing new
  (each added record now has a check).
- The page calls it in a loop, passing `next` back as `after`, until `next` is null or `remaining` is 0, showing
  progress, then "Added N …" and any skipped names. The cursor moves past failing records, so a run of them can't stop
  the loop early. Batches keep each request short: every check renders its page images in a child process.

### P11 Where donation is unavailable
`Manager.donations()` also refuses in the family view ("The family view holds other people's documents; donate from
your own profile."), as it already refuses a shared session. The page hides the nav link and the document page's
region in both, so these refusals are a second line. Settings › Donate then shows that message as its count line in the
family view (`loadDonateSettings` prints the error), which is accurate; `#/donate` is already unreachable there
(`FAMILY_ROUTES`).

### P12 UI (SL-06, SL-07)
Both UI slices start with the `ui-ux-pro-max` skill (targeted `--domain ux` searches, e.g. "secondary action status
inline", "destructive action confirmation", "progress feedback long operation"), `design-system/home-manager/MASTER.md`
and `pages/document.md`, and obey docs/ui.md "Screen rules" (strict CSP: no inline script or style, no CDN, no
framework or build step; tokens only; `statusBadge`; one primary per region; destructive actions ask first; no horizontal
scroll at 390). Selector contract (new ids):
- **Sidebar (FR-01):** `<a id="nav-donate" class="nav-link" href="#/donate" data-route="donate" data-icon="gift">` in
  the System nav between Processing and Settings (the top-bar menu is the same markup). `loadSettings` hides it while
  `settings.session` is set; the family-mode CSS allow-list already hides it (it must not be added there).
- **Document page (FR-02, FR-05, FR-07):** a static `#doc2-donate` container; `doc2Donation(state)` renders it after
  each `doc2Ledger` for receipts, bills and pay stubs only, and leaves it empty in the family view, in a shared
  session, on an earlier version and in Trash (`document_v2.js:331`'s rule). Placement is decided under
  `ui-ux-pro-max`, with fixed constraints: secondary controls only, outside the pinned decision bar under 900px, and
  Confirm and the Correct form's Save stay in view at 1366×768. States: **Donate** `#doc2-donate-button`; **Check and
  donate** `#doc2-donate-check` (link to `#/donate?record=<type>:<id>`); **In your donation** `#doc2-donate-state` with
  **Open** `#doc2-donate-open` (`#/donate/<id>`), **Remove** `#doc2-donate-remove` (asks first), the stale reason
  when there is one, and "Not opened yet: open it to black out details before you save a donation file" while
  `check.opened_at` is null (OD-7); **Open check** `#doc2-donate-open` for a check made by hand; an error with the button kept as Try again.
- **Check and donate landing (FR-05, SC-04):** `#/donate?record=receipt:12` shows the list with `#donate-start` on top:
  the document's name and a primary **Start checking** `#donate-start-button` that calls the existing
  `POST /api/donations/checks` and opens its check view. Nothing is created before that click. A record that already has
  a check goes straight to it.
- **Donate page list (FR-10, FR-13):** "Ready to donate" gains **File type** (Phone photo, Scan, PDF with text, Scanned
  PDF) and **From** ("From your review" / "Checked here") columns; names come from `checks()`. `DONATE_TYPES` gains
  `bill` (SL-06, so a bill's check view and landing never meet an undefined label).
- **Not opened (OD-7 decided: yes).** A finished check with `opened_at` null shows a **Not opened** mark in its row
  (`statusBadge`, `[data-not-opened]` on the row; checks from bulk Add and from the document page's Donate start this
  way). Opening it from the list clears the mark after reload. `#donate-review-reminder` under **Save donation file**
  stays, now counted: "N checks not opened yet. Open each to black out account numbers and other details before you
  save the donation file." It shows only while a listed check is not opened; the export itself does not refuse them.
- **Choosing what goes in a file (FR-10's 200-case limit with FR-12's bulk):** today every finished check is pre-ticked
  (`donate.js:29`) and the API takes at most 200 (`api.py:289`), so after a large Add all the button would fail, and
  checks already in a file would be ticked again (intake can't tell a repeated case under a new id). The list pre-ticks
  only finished checks that aren't in a file yet (`exported_in` NULL), at most 200 in list order; a check already in a
  file shows "In donation-….zip" and starts unticked; `#donate-selection` (`aria-live`) reads "N ticked · a file holds
  at most 200", and Save donation file refuses more than 200 on the page with that message, before any request.
- **Built check view (FR-08, FR-09, FR-13):** `#donate-built-note` says it follows the record and is rebuilt on open
  and on export (with the stale reason when there is one); answers stay locked; each field in the check's
  `worked_out` shows a `.donate-worked-out` marker beside its Not checked state: "Worked out by the app, not read from
  the document, so it isn't checked." (OD-8 a); **Black out an area**, **Remove
  blacked-out areas** and **Source** stay usable; `#donate-save` saves only boxes and file type; `#donate-edit-answers`
  ("Edit answers here", asks first) calls reopen; `#donate-finish` is hidden.
- **Manual check view:** the same `.donate-worked-out` marker, worded as advice ("Worked out by the app: check whether
  the document prints it"), on fields the app worked out; the person still decides the state (OD-11).
- **Bulk panel (FR-12):** `#donate-bulk` with one row per file type (`#donate-bulk-<kind>`: count and an **Add**
  `#donate-bulk-add-<kind>`), **Add all** `#donate-bulk-all` (the region's primary), `#donate-bulk-unreviewed` ("N not
  reviewed by you", pointing to Check and donate on their document pages) and `#donate-bulk-status` (`role="status"`).

### P13 Docs (FR-14)
docs/evals.md "Donating documents" (Donate from the document page; which states come from a review and that only your
Confirm counts as one; why an unreviewed record has no correct field; built checks rebuilt and refused; bulk by file
type; `answers_from`; bills donatable; the list remembering which file each check went into; the export described as
built: `cases/<id>/…`, manifest keys); "Count it" → Confirm. docs/ui.md "Navigation" (drop "Donate has no sidebar
link…", footer line), "The document page" (the donation region), a short Donate documents subsection (landing, list
columns and pre-ticking, built-check view, bulk panel). docs/open-work.md: "Donate statements from the document page"
beside the existing donation bullet; a new entry stating the user's product goal, "Ideally the app works nothing out
itself: every value comes from the document or from the person.", listing as the work toward it every place found in
the OD-8 audit (receipt tip and subtotal, a bill's new charges and amount due when not printed, pay stub taxes,
deductions and total deductions, a bill's earlier balance, Paid after gift cards, item quantity and unit price) and,
under it, the document-page values shown without a "worked out" marker beside them (the tip in the field list, a
worked-out subtotal, a bill's new charges and amount due when worked out or substituted); docs/evals.md also says why
worked-out values are never `correct` in a donation, that checks never opened are marked, and that a document moved to
Trash loses its check, so after Restore it is offered (and pre-ticked) again even if it was already exported. docs/development.md
schema map: 082, and docs/documents.md "Trash": moving a document to Trash deletes its donation checks and their page
images (Restore doesn't bring them back), and Empty trash removes any left (both SL-01). evals/README.md: one line on `answers_from` in `list` (SL-04). No
heading is renamed.

### API contract
| Method and path | Body | Answer | Errors |
|---|---|---|---|
| `GET /api/donations/records/{record_type}/{record_id}` | — | `record_state` (P5) | 400 unknown record; 409 shared session or family view |
| `POST /api/donations/records/{record_type}/{record_id}` | `{}` | `record_state` + `created` | 400 not donatable, nothing to grade, page images failed; 409 as above |
| `GET /api/donations/from-review` | — | `{kinds, not_reviewed}` | 409 |
| `POST /api/donations/from-review` | `{"source_kind": kind or null, "after": "receipt:123" or null}` (strict) | `{added, skipped, next, remaining}` | 409 |
| `GET /api/donations` | — | `checks[]` gains `built_from`, `exported_in`, `exported_at`, `opened_at`, `name` | as today |
| `GET /api/donations/checks/{id}` | — | gains `built_from`, `answers_from`, `stale`, `opened_at`, `worked_out` (rebuilt first; sets `opened_at` when null) | as today |
| `PUT /api/donations/checks/{id}` | built: only `source_kind`, `redactions` | the check | 400 answers sent for a built check |
| `POST /api/donations/checks/{id}/reopen` | — | built → manual draft (P8) | as today |
| `POST /api/donations/bundles` | as today | as today; exported rows get `exported_in`/`exported_at` | 400 naming every stale built check; manifest gains `answers_from` |

`record_type` in the new routes: `receipt`, `income_record`, `statement` (a statement answers `action: null`; POST
refuses it).

## Error handling, idempotency and recovery
- **Not donatable:** `proposal()`'s messages plus P5's; the page shows no Donate action, only the reason where a check exists.
- **Page images fail during Donate** (a worker error or its 120 s timeout): the check is deleted (as `start()`), the
  error shows on the page as a message and the button is Try again. In bulk the record is reported in `skipped`, the
  cursor moves past it and the batch goes on.
- **The app stops while page images are made:** the row is left without images; it shows as stale (P7) and export
  refuses it until it is removed and donated again.
- **Double click, two tabs, bulk and Donate at once:** the UNIQUE key; `donate()` returns the existing check, including
  after losing an insert race (P6). The page's buttons are `asyncButton`s (disabled while waiting).
- **Record changes after Donate:** P7 rebuilds on open and export. Rejected, a new version, read again or no longer
  confirmed: shown as stale; export refuses, naming it, writing nothing. Moved to Trash: the check is deleted (P1), so
  it leaves the list; Restore offers Donate or Check and donate again.
- **Partial export:** validation precedes the zip; a zip failure is cleaned up as today and no row changes (no answers
  saved, no `exported_in` set).
- **Restart:** checks are rows; `built_from` is stored; nothing is held in memory between requests. A bulk loop
  stopped halfway leaves the added checks; running it again adds the rest.
- **Upgrade:** 082 is one transaction; a failure rolls back whole and the next start retries
  (docs/development.md "Adding a migration").

## Privacy/security and migration impact
- Nothing new leaves the machine: no network call; the export stays a zip saved in the library. A bundle gains only one
  label per case.
- Only the library's owner donates: shared session (existing) and family view (new, P11) refused server-side, hidden
  client-side. The family inbox holds other people's documents.
- An unreviewed value is never `correct` (P4); only A1 or a standing hand correction makes a field graded.
- Donate is read-only for the ledger (FR-06), proven by a snapshot of every table except `donation_checks` (SL-02, SL-04).
- Migration 082 keeps every existing check (all columns copied, `built_from` NULL = by hand, `opened_at`
  = `created_at`) and only widens the type CHECK. Existing exports, intake and corpora keep working (`answers_from` defaults to `check`).
- Retention (spec "Retention", OD-5): Remove deletes the row and its folder (as today); moving a document to Trash now
  deletes its checks and queues their folders, manual checks too, and Empty trash queues any left (P1), so no rendered
  page of a trashed document stays under `Donations/checks`. Restore doesn't bring a check back. The cleanup accepts
  only `Donations/checks/<integer>` and checks the row is gone first. Folders already orphaned (before this release, by
  account deletion, or by a Donate racing Trash) are queued at the next store open (P1).
- Checks of documents already in Trash before the upgrade stay until Empty trash and can't be exported meanwhile (P1, OD-12).
- An unconfirmed value can't pass as confirmed: a Reject undone on an automatically verified record doesn't count as
  your Confirm (P4).

## Vertical slices
Sequential, one worker per slice. Commands run from the repo root; each slice runs only its own checks.

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-02 and FR-03 for bills (storage), storage for FR-07/08/10/11 and OD-7 (`opened_at`), spec "Retention" (OD-5) | none | New `src/home_manager/library/migrations/082_donation_from_review.sql` (P1). `library/trash.py`: new `forget_donation_checks(db, document_id)`; `empty()` queues `Donations/checks/<id>` for each deleted check; `cleanup()` accepts only `Donations/checks/<integer>` when no row has that id; new `queue_orphaned_checks(store)`, called by `library/storage.py` at open just before its `cleanup()` (P1). `library/storage.py` `library_action`: on `trash`, `forget_donation_checks` in the same transaction, then `trash.cleanup(store, only=<the check paths just queued>)` after it (new `only` parameter, P1). `tests/test_migrations.py`: `test_082_…` (build to 081 in memory, add an occurrence, blob and a check by hand, `apply_migrations` → version 82; the row equal column by column, `built_from`, `exported_in`, `exported_at` NULL and `opened_at` equal to its `created_at`; a check of a document already in Trash is kept; a `'bill'` row now inserts; `built_from='x'` refused; a duplicate (type, id, hash) refused; `PRAGMA foreign_key_list(donation_checks)` still names `occurrences(id)` and `blobs(hash)`; table `STRICT`; index present). `tests/test_bill_engine_record.py:869-874`: 82 files, `names[80] == "081_dining_receipts.sql"`, last `082_donation_from_review.sql`, `range(1, 83)`, docstring names this spec. `tests/test_donations.py`: a recorded bill (`seed_bill`) is checked by hand, finished and exported with `document_type` `bill` and its `line_holder` rows. `tests/test_trash.py`: moving a document to Trash (`Store.library_action(..., "trash")`) deletes its finished manual check and a built check (a row inserted by SQL with `built_from='review'`) with their `Donations/checks/<id>` folders, leaves another document's check and folder alone, and leaves `review_events`, `record_corrections` and the record untouched; Restore brings neither back; a document grouped as a later page under the trashed one loses its check too; with the folder held open so `cleanup()` fails (patched `rmdir` raising `OSError`), the row is still gone and the path stays queued, and the next store open removes it; a queued `extracted/<run>` path from an earlier failed Empty trash is left queued by a Trash action (the `only` filter) and removed at the next open; emptying Trash removes a check's row and folder for a check left on a trashed document (made by SQL, as an upgraded library has); a queued `Donations/checks/<id>` whose id now belongs to a live check is left alone; `Donations/exports/…` and other `Donations` paths are refused by `cleanup()`; a `Donations/checks/<n>` folder with no row (made by hand in the test library) is gone after the store is opened again, while a live check's folder stays. `docs/development.md` schema map row for 082; docs/documents.md "Trash": moving a document to Trash deletes its donation checks and their page images (Restore doesn't bring them back); Empty trash removes any left. | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_migrations.py tests/test_donations.py tests/test_trash.py tests/test_library.py tests/test_managed_library.py tests/test_text_index.py tests/test_recurring_bills.py "tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature" "tests/test_document_split.py::test_sc07_a_folder_event_import_and_donation_on_b_follow_b_and_the_trash_state_follows_all" "tests/test_document_split.py::test_coverage_every_table_naming_a_document_is_moved_by_the_step_or_stays" "tests/test_statement_accounts.py::test_journey_j2_every_table_that_names_the_accounts_records_is_cleared_and_the_others_keep_theirs"` |
| SL-02 | FR-03, FR-04, FR-05, FR-06 (Donate), FR-07 (one check, never overwrite); SC-02, SC-03, SC-05, SC-06, SC-07, SC-14 (Donate) at service level | SL-01 | New `src/home_manager/documents/donation_answers.py` (P2–P4). `documents/donations.py`: `source_kind()` (moved out of `start()`), `buildable` (P5), the record loader (row, merchant name and key, rows, standing corrections), `donate` (P6). New `tests/test_donation_answers.py` (pure, synthetic dicts): `worked_out_fields` per P2 row with and without a standing correction; name rule (identity match → proposal text; standing correction → its text; mismatch without one → unchecked), gift-card printed total, None = not printed graded `correct`, standing vs undone-to-first vs undone-to-a-later value, multiset rows (duplicates, order ignored), "(no description)" on both sides, more than `MAX_ROWS`, unreviewed never `correct`, nothing graded → error. New `tests/donation_fixtures.py`: record a receipt from given lines (subtotal 11.50, tax 0.99, total 12.49), reviewed/corrected helpers, `snapshot(store)` of every table but `donation_checks`. New `tests/test_donate_from_review.py`: SC-02 (total 12.49 → 12.99, Confirm: total `fixed` 1299; merchant, date, subtotal, tax, tip (None), currency `correct` with the proposal's values; `status` checked; `built_from` review); FR-04/SC-03 (price of SANDWICH → 11.00, first LATTE deleted: rows LATTE 5.00, SANDWICH 11.00, `fixed`, complete; untouched → proposal rows `correct`); SC-05 (auto-verified, merchant corrected: merchant `fixed`, all else and rows `unchecked`, `built_from` corrections; never `correct`); a Reject undone (P4): an auto-verified receipt rejected and then undone (`review` → rejected, then → verified, so `verified` + `user`) is not confirmed by you: with a merchant correction it builds FR-05 answers only, with none it grades nothing; after Undo rejection → needs review → Confirm it is confirmed by you (FR-03); undone correction → nothing graded; SC-06 on `seed_paystub` (net pay and a line's current corrected, Confirm: net pay `fixed`, every other field `correct`, lines `fixed`); worked out by the app (OD-8, P2), each recorded from a stubbed reading and confirmed, so the flag's key path is pinned: a reviewed pay stub with a tax line and no printed taxes total: `taxes_minor` `unchecked` (shown worked out), `deductions_minor` `correct` None (nothing shown); a dining receipt whose tip is worked out from two printed lines: `tip_minor` `unchecked`, and after a tip correction `fixed`, and after Undo back to the first value `unchecked` again; a receipt printing no subtotal (`unprinted_amounts` fills it): `subtotal_minor` `unchecked`, while a receipt printing one gives `correct`; a bill printing no new charges (lines' sum) and one whose new charges are worked out (FR-118): `total_minor` `unchecked`; a bill whose amount due is worked out (FR-142 b): `amount_due_minor` `unchecked`; a bill whose model new charges cite a due-now line (dropped, so `total_minor` is the lines' sum): `total_minor` `unchecked` although the header holds a new-charges value; FR-142 b with no previous balance or payments read (amount due set to the held new charges, no flag): `amount_due_minor` `unchecked`, both on the model path and through the bill column engine (a native-PDF bill from `tests/bill_engine_fixtures.py` with a due-now line and a new-charges total but no amount due: the saved header's `amount_due` is `proposed` and equals the stored value, yet the field is `unchecked`); a bill printing both (new charges and amount due equal to the header's): both `correct`; a return receipt with a printed subtotal: `correct` (magnitude compare); an unreviewed record with a worked-out field never gets it `correct`; `build`'s `worked_out` list matches each case; a reviewed bill (`seed_bill`, provider and `line_holder` rows `correct`; New charges corrected → `fixed`); SC-07 (a draft by `start()` → `donate()` returns it unchanged); Donate twice → one check; page images failing (`Donations.child` patched to raise `subprocess.TimeoutExpired`, then a `ValueError`) → a `ValueError` with a message and no row or folder left; SC-14 Donate leaves `snapshot`, `ledger.record()` and `review_events` identical. | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donation_answers.py tests/test_donate_from_review.py tests/test_donations.py` |
| SL-03 | FR-02 (server), FR-05 (Check and donate state), FR-07 (state, Remove); SC-04, SC-08, SC-13 (server), shared library and family view refused | SL-02 | `documents/donations.py`: `record_state` (P5). `app/manager.py` `donations()`: family guard (P11). `app/api.py`: `GET`/`POST /api/donations/records/{record_type}/{record_id}` and their models. `tests/test_donate_from_review.py`: actions per state: `donate` (A1; unreviewed with a correction), `check_and_donate` (SC-04: auto-verified, no correction, and **no check row** after reading the state; also the rejected-then-undone record of SL-02), `open_check` (draft by hand), `in_donation` (built), `null` with reasons for SC-13 (a statement; a receipt in a confirmed image group; a file with several receipts, as `tests/test_receipt_segments.py:59`; an earlier version: a document kept in the Inbox (`organize_after_scan=False`, as `tests/test_pdf.py:221`), read and recorded, then its Inbox file rewritten and scanned again, so the document has two versions (asserted) and the record belongs to the first; filed documents get a new document instead, `tests/test_library.py:82-90`), for rejected and trashed records, for a receipt recorded as a bill after reading (rule 2: the state says why, and `start()` from the Donate page refuses it too), and for a PDF longer than `donation_worker.MAX_PAGES` (patched to 1 for a two-page PDF; rule 5). Restore (OD-5): a confirmed receipt donated, its document moved to Trash through `Manager.library_action` (no check row, no folder after cleanup) and restored → state `donate` with `check` null; Donate again → a new check with a new id and `opened_at` null; an auto-verified receipt with a manual check, trashed and restored → `check_and_donate`, no row. A Donate whose document is moved to Trash while its pages are made (`prepare_pages` patched to trash the document first) → `ValueError` "moved to Trash", no row. New `tests/test_donation_api.py` (`TestClient`): POST → `created`, POST again → same check; SC-08 (POST, `DELETE /api/donations/checks/{id}`, state `donate` again, POST → one row); POST on a statement → 400; `POST /api/documents/{id}/trash` on a donated document → `GET` state shows `check` null after `POST …/restore`; 409 in a shared session (as `tests/test_share.py:124-145`) and in the family view (as `tests/test_family_inbox.py:95-117`, a family profile only). | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_from_review.py tests/test_donation_api.py tests/test_donations.py "tests/test_share.py::test_session_uses_a_temporary_copy_and_never_touches_your_library"` |
| SL-04 | FR-08, FR-09, FR-10 (server), FR-11, FR-13 (server), FR-06 (Remove, export); SC-09, SC-10, SC-11, SC-12, SC-14, SC-16 | SL-03 | `documents/donations.py`: `rebuild` and its use in `get` and `export` (P7), `save`/`reopen` on built checks (P8), manifest `answers_from`, the export marks `exported_in`/`exported_at` (P7), `checks()` `built_from`, the marks and `name` (P9). `evals/corpus.py` `CaseInfo.answers_from`; `evals/intake.py` `add` and `list`; `evals/README.md` one line. `tests/test_donate_from_review.py`: SC-09 (tax corrected after Donate → exported answers.json tax `fixed` new value; corrected back to the proposal → `correct`); SC-10 (one built check rejected, exported with a healthy one → `ValueError` naming the rejected file; no new file in `Donations/exports`, rows unchanged); also no longer confirmed (Undo → needs review), rejected, read again after Donate (an unreviewed record's Extract again) and a check whose `page-*.png` files are gone → each stale, and refused at export; stale shown by `get()` without changing answers; a check built from corrections whose record is then confirmed rebuilds with `correct` fields and keeps `built_from` `corrections`, and after Undo exports only its corrections (not stale), the same whether or not it was opened in between; a check built from a review is stale after Undo; two stale checks in one export are both named in one refusal; a successful export sets `exported_in` (the file's name) and `exported_at` on exactly its rows, a refused one on none; SC-11 (built check: `save(redactions=…)` keeps `built_from` and answers; export burns the box, the page centre is black; answers still follow a later correction); `save` with answers on a built check → 400-style `ValueError`; `reopen` → manual draft, `correct` → `unchecked`, `fixed` kept, rows unchecked, no longer rebuilt; SC-16 (built, detected `scan` → `save(source_kind="phone_photo")` → manifest `source_kind` `phone_photo`); SC-14 (snapshot identical after Remove and after export); `checks()` lists both kinds with names and `opened_at`; OD-7: a check made by `donate()` has `opened_at` null, `get()` and `record_state`, `save`, `reopen` and export leave it null, `GET /api/donations/checks/{id}` through `TestClient` sets it once and a second GET keeps the first time; OD-8 a: `get()` of a built check on a dining receipt with a worked-out tip returns `worked_out` `["tip_minor"]` and its answer `unchecked`; a manual check of the same record returns the same `worked_out`; export refuses a manual check whose document is in Trash (made by SQL, as an upgraded library has), naming it. `tests/test_evals.py`: `test_sc12_a_bundle_labels_how_each_case_was_answered_and_intake_lists_it` (one built and one manual check: manifest `answers_from` `review` and `check`; `intake.add` stores both in `case.json`; `intake.main(["list", …])` prints both) and `test_sc12_an_older_bundle_without_answers_from_intakes_as_check`. | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_from_review.py tests/test_donations.py tests/test_donation_api.py "tests/test_evals.py::test_sc12_a_bundle_labels_how_each_case_was_answered_and_intake_lists_it" "tests/test_evals.py::test_sc12_an_older_bundle_without_answers_from_intakes_as_check" "tests/test_evals.py::test_intake_takes_a_bundle_once_admits_tunes_and_withdraws" "tests/test_evals.py::test_intake_refuses_unsafe_or_foreign_bundles" "tests/test_evals.py::test_a_run_reads_each_case_through_the_real_pipeline_grades_it_and_reports_regressions" "tests/test_evals.py::test_a_documents_run_with_formats_runs_each_variant_end_to_end_and_the_summary_carries_the_label"` |
| SL-05 | FR-12, FR-13 (kind decided once); SC-15 (server) | SL-04 | `documents/donations.py`: `reviewed_counts`, `add_reviewed` (P10). `app/api.py`: `GET`/`POST /api/donations/from-review` and a strict model. `tests/donation_fixtures.py`: record a receipt as a scan (PNG), a phone photo (JPEG with EXIF orientation 1, which `receipt_worker.py:55` reads), a PDF with text (`make_pdf` text page) and a scanned PDF (`make_pdf(path, [None])`, read by the fake vision model); if a text-PDF receipt can't be recorded from stubs, use a native-PDF bill or pay stub from `tests/bill_engine_fixtures.py` / `paystub_engine_fixtures.py`. New `tests/test_donate_bulk.py`: each fixture's `donate()` stores its own kind and the counts put it under the same kind; SC-15 (3 reviewed photos, 2 reviewed text PDFs, 1 auto-verified photo → kinds 3/0/0/2, `not_reviewed` 1; a photo rejected and undone also counts under `not_reviewed` and is never added; add photos → 3; add all → 2; again → 0, `remaining` 0); not counted: a trashed one, one in a confirmed image group, one with a check by hand, an earlier version, a PDF longer than `donation_worker.MAX_PAGES` (patched to 1); `limit` respected with `next` and `remaining`; with the time budget patched to 0 a call tries one record and returns `next`; records whose pages fail (patched `Donations.child` raising `subprocess.TimeoutExpired` for some, `ValueError` for others) are in `skipped`, and with `limit=2` and the two failing records first, following `next` still adds the good ones; `snapshot` identical after Add all (FR-06); the API answers through `TestClient`. | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_donate_bulk.py tests/test_donation_api.py tests/test_donations.py` |
| SL-06 | FR-01, FR-02/FR-05/FR-07 on the page; SC-01, SC-02 (UI), SC-04 (UI), SC-07 (UI), SC-08 (UI), SC-13 (UI) | SL-05 | `ui-ux-pro-max` first (P12). `static/index.html` (`#nav-donate`, `#doc2-donate`, `#donate-start`), `app.js` (`sharedSession`, hide `#nav-donate`), `document_v2.js` (`doc2Donation`), `donate.js` (`?record=` landing, `DONATE_TYPES.bill`), `style.css` (tokens only); `design-system/home-manager/pages/document.md` (the region). `tests/test_shell_browser.py:48-53` (which pins the Primary list and asserts no `#nav-donate`): drop that assertion and add the System list's order Ask, Processing, Donate, Settings; `#nav-donate` has an icon and `data-route`; click → `#/donate` with `aria-current`; the narrow menu shows it in that order. `tests/test_family_browser.py`: `#nav-donate` hidden in the family view. New `tests/test_donate_from_viewer_browser.py` (opt-in, `document_server`, synthetic): SC-02 (Donate on a confirmed, corrected receipt → "In your donation"; the row in the database is `checked`, `built_from` review); SC-08 (Remove, confirm → Donate again; one row); SC-04 (an auto-verified receipt: Check and donate → landing; no row before Start checking; after it a draft opens); SC-07 (a draft by hand → Open check); OD-7: after Donate the region says "Not opened yet"; Open → the check view, and back on the document page the note is gone; OD-5: Move to Trash and Restore → the region offers Donate again and the database has no check for it; SC-13 (no `#doc2-donate` content on a statement and on an earlier version, made as in SL-03); FR-02 "unrecorded" (`document_server`'s `unread_doc` shows none); SC-01 (a shared session: `#nav-donate` hidden and no region); Confirm still ends above 768 at 1366×768 with the region shown; no horizontal scroll at 390, 768 and 1440; no page errors. | `.venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_from_viewer_browser.py tests/test_donate_browser.py tests/test_shell_browser.py tests/test_family_browser.py tests/test_document_v2_browser.py tests/test_settings_browser.py` |
| SL-07 | FR-08 – FR-10, FR-12, FR-13 on the Donate page; FR-14; SC-11 (UI), SC-15 (UI), SC-16 (UI), SC-12 (download) | SL-06 | `ui-ux-pro-max` first (P12). `static/index.html` (list columns, `#donate-selection`, `#donate-review-reminder`, `#donate-bulk`, `#donate-built-note`, `#donate-edit-answers`), `donate.js` (columns, the Not opened mark and counted reminder, pre-ticking and the 200 limit, built-check view with the worked-out markers, the manual view's advice marker, bulk loop), `style.css`. Docs (P13): docs/evals.md, docs/ui.md, docs/open-work.md (statements entry; the "works nothing out" goal with the audit list and the unmarked document-page values). `tests/test_donate_browser.py` extended: a built check listed with "From your review" and its file type beside a manual one ("Checked here"); its view keeps answers locked while a box is drawn and Source changed, Save keeps it "From your review"; the downloaded zip carries the box (SC-11), `source_kind` `phone_photo` (SC-16) and `answers_from` per case; Edit answers here (confirm) → a draft with Not checked fields; the bulk panel shows the counts of SC-15 and Add/Add all report 3, 2, then 0 (with `#donate-bulk-status`); OD-7: a check added in bulk shows **Not opened** (`[data-not-opened]`) and `#donate-review-reminder` counts it; opening it and going back removes the mark and the reminder (none left unopened); a manual check never shows the mark; OD-8 a: a built check on a dining receipt with a worked-out tip shows `.donate-worked-out` beside Tip, and a manual check of a receipt printing no subtotal shows the advice wording beside Subtotal; a check whose document is in Trash (made by SQL) shows its reason and Save donation file with it ticked shows the refusal; 210 finished manual checks inserted by SQL (one synthetic document, distinct record ids): 200 ticked and `#donate-selection` says so, ticking one more makes Save donation file refuse on the page with no request, saving the 200 → after reload those show "In donation-….zip" unticked and the other 10 are ticked; 390/768/1440 widths. | `.venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_browser.py tests/test_settings_browser.py tests/test_donate_from_viewer_browser.py`; then `bash -c '! grep -n "Donate has no sidebar link" docs/ui.md && ! grep -n "Count it" docs/evals.md && grep -q "Ideally the app works nothing out itself" docs/open-work.md && ! git diff -U0 f5b43bb -- docs | grep -E "^-#{1,4} "'` exits 0 (old sentence and old name gone; the goal entry present; no heading removed or renamed) |

## Final verification
Once, after SL-07:
1. **Full suite:** `.venv/bin/python -m pytest -q -p no:cacheprovider -rfE 2>&1 | tee /tmp/dfv-full.txt`, then
   `grep -E '^(FAILED|ERROR) ' /tmp/dfv-full.txt | awk '{print $2}' | sort -u > /tmp/dfv-failing.txt; comm -23
   /tmp/dfv-failing.txt <(sort -u plans/receipt-layout-eval/baseline-failures.txt)` must print nothing: every failing or
   erroring id is one of the 67 baseline ids (54 failed + 20 errors at 0d0a349; f5b43bb added only specs). None of
   them is in an area this feature touches. About 50 minutes.
2. **Browser tests this feature touches:** `.venv/bin/python -m pytest -q -p no:cacheprovider -rfE --browser
   tests/test_donate_from_viewer_browser.py tests/test_donate_browser.py tests/test_shell_browser.py
   tests/test_settings_browser.py tests/test_family_browser.py tests/test_document_v2_browser.py`: all pass (the five
   existing files passed 15/15 at f5b43bb).
3. `.venv/bin/python -m ruff check src tests evals scripts`: only the two known findings. `.venv/bin/python -m mypy`:
   only the 13 known errors in `core/paths.py`, `finance/pdf_import.py`, `finance/statement_rows.py`.
4. Not automated, for the user in their own terminal: `python -m evals.intake init <a throwaway folder>`, then `add` and
   `list` there with a bundle exported from their own library, to see `answers_from`. Not the real corpus: `add` records
   the bundle id, so the same bundle would be refused later. No agent touches P:\EvalCorpus.

## Requirements & scenarios coverage matrix
| FR | Slices | Tests |
|---|---|---|
| FR-01 | SL-06 | SC-01: `test_shell_browser.py`, `test_family_browser.py`, `test_donate_from_viewer_browser.py`; docs SL-07 |
| FR-02 | SL-01 (bills), SL-02, SL-03, SL-06 | SC-02, SC-13; `buildable` refusals (statement, group, segments, earlier version, rejected, Trash, type changed, over 20 pages); unrecorded (browser); 409 shared/family. A non-PNG/JPEG/PDF original can't be recorded (P5 rule 2) |
| FR-03 | SL-02, SL-04, SL-07 | SC-02, SC-06, bill test; `test_donation_answers.py`; confirmed by you vs a Reject undone; worked-out fields unchecked (OD-8) and marked in the check view |
| FR-04 | SL-02 | SC-03, SC-06; multiset tests |
| FR-05 | SL-02, SL-03, SL-06 | SC-04, SC-05; never `correct` test; a Reject undone is unreviewed |
| FR-06 | SL-02, SL-04, SL-05 | SC-14 snapshot after Donate, Remove, export, and after Add all |
| FR-07 | SL-02, SL-03, SL-06 | SC-07, SC-08; Donate twice; insert race returns existing; Trash then Restore offers Donate again (OD-5) |
| FR-08 | SL-04, SL-07 | SC-09, SC-10; stale on open (no longer confirmed, rejected, read again, pages missing; Trash only for checks from before the upgrade); `built_from` fixed at Donate; every stale check named at export; reopen → manual |
| FR-09 | SL-04, SL-06, SL-07 | SC-11; `opened_at` set only by the view; Not opened mark and counted reminder (OD-7) |
| FR-10 | SL-04, SL-07 | `checks()` both kinds; list labels; SC-12 export of both; 200-case limit with more than 200 checks; exported checks not pre-ticked |
| FR-11 | SL-04 | SC-12 |
| FR-12 | SL-05, SL-07 | SC-15; cursor, time budget, skipped records |
| FR-13 | SL-04, SL-05, SL-07 | SC-16; kind parity test |
| FR-14 | SL-01 (schema map, Trash), SL-07 | grep checks in SL-07 (incl. the open-work goal entry); headings unchanged |
| Spec "Retention" | SL-01, SL-03, SL-04, SL-06 | Trash deletes checks and folders; Restore; Empty trash; orphan sweep; checks from before the upgrade refused at export |

| SC | Test |
|---|---|
| SC-01 | `test_shell_browser.py`, `test_family_browser.py`, `test_donate_from_viewer_browser.py` |
| SC-02 | `test_donate_from_review.py` (answers, ledger unchanged), `test_donate_from_viewer_browser.py` (page) |
| SC-03 | `test_donate_from_review.py` |
| SC-04 | `test_donate_from_review.py` (state, no row), `test_donate_from_viewer_browser.py` (landing) |
| SC-05 | `test_donate_from_review.py` |
| SC-06 | `test_donate_from_review.py` |
| SC-07 | `test_donate_from_review.py`, `test_donate_from_viewer_browser.py` |
| SC-08 | `test_donation_api.py`, `test_donate_from_viewer_browser.py` |
| SC-09, SC-10, SC-11, SC-14, SC-16 | `test_donate_from_review.py`; SC-11 and SC-16 also `test_donate_browser.py` |
| SC-12 | `test_evals.py` |
| SC-13 | `test_donate_from_review.py`, `test_donate_from_viewer_browser.py` |
| SC-15 | `test_donate_bulk.py`, `test_donate_browser.py` |

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Environment:** Linux, `.venv/bin/python` (Python 3.13, SQLite 3.50 with JSON functions). Browser tests are opt-in
  (`--browser`), drive Edge headless (`/usr/bin/microsoft-edge`), and start the app on a free loopback port.
- **Data:** synthetic only. Documents are drawn (`make_receipt`, a JPEG with EXIF, `make_pdf`) into a temporary
  library and read by the fake model server (`tests/model_server.py`) with scripted answers, as `tests/seed_documents.py`
  does. No live model, no network, nothing under P:\ or %LOCALAPPDATA%.
- **Nondeterminism:** none at donation time; answers come from stored values. Case and bundle ids are random UUIDs, so
  tests read them from the manifest.
- **Unit vs integration vs UI:** `test_donation_answers.py` is pure; `test_donate_from_review.py`, `test_donate_bulk.py`
  run the real `Manager`, ledger and `Donations` on SQLite; `test_donation_api.py` goes through HTTP; the browser tests
  go through the page.
- **Final-state oracle (independent of the code under test):** the `donation_checks` row read with SQL (`status`,
  `built_from`, `source_kind`, `answers_json` parsed by `Answers`); the exported zip opened with `zipfile`
  (`manifest.json`, `answers.json`, the original's pixels); `snapshot(store)` (every table except `donation_checks`,
  rows in `rowid` order) for FR-06; the corpus `case.json` and `intake list` output; for the page, the selectors above
  and a fresh SQL read.

## Risks, unresolved decisions, alternatives
**Spec gaps found (resolved in this plan, worth the user's eye):**
- **Bills couldn't be donated at all.** `donation_checks.document_type` has no `'bill'` (057) and `donate.js` has no
  Bill label, though FR-02 assumes bills work. Migration 082 (SL-01) and SL-06 fix both.
- **Retention "as today" isn't today's behavior.** The spec says going to Trash deletes a check and its page images "as
  today". Today moving to Trash deletes nothing, and emptying Trash deletes the row (foreign key) but leaves
  `Donations/checks/<id>/`. The plan now does what the spec says (OD-5 decided): moving to Trash deletes the checks and
  their folders; Restore doesn't bring them back (P1).
- **Values the app worked out.** Under D-1's letter, an untouched worked-out value (a tip, an unprinted subtotal, a
  bill's new charges or amount due, a pay stub's taxes or deductions) would export `correct` although the document
  doesn't print it. They stay `unchecked` with a marker in the check view (P2, OD-8 decided). This reads FR-03's "no
  current value to compare (U1)" as "no value from the document or the person".
- **A1 is wider than Confirm.** The spec defines "reviewed" as `verified` + `user`, "which Confirm sets". Undoing a
  "Not right? Reject" on an automatically verified record also sets it, with no Confirm. The plan also requires the
  latest review event to be a Confirm (P4), so such a record gets FR-05's rules (OD-10).
- **The type-changed rule needs `proposal()`.** A receipt re-recorded as a bill (or the reverse) would otherwise still be
  checkable on the Donate page under its reading's type; the refusal moves into `proposal()` (P5 rule 2).
- **Bulk meets the 200-case file.** Today every finished check is pre-ticked and nothing marks what was already in a
  file, so a large Add all makes Save donation file fail, and later files repeat cases intake can't spot (P12, OD-9).

**Decided by the user (2026-11-27):**
- OD-5 **Retention: yes.** Moving a record's document to Trash deletes its donation checks, built and manual, draft or
  finished, with their page images and boxes; Restore doesn't bring them back, and the page offers Donate (or Check
  and donate) again. The orphan sweep at store open and the safe cleanup rules stay (P1).
- OD-7 **Not opened mark: yes.** `opened_at` in 082, set by the check view; the list marks checks never opened and the
  reminder counts them (P1, P7, P12).
- OD-8 **Worked-out values: stay unchecked.** Never `correct` in a donation; marked "Worked out by the app" in the
  check view (P2, P12). Document-page markers: none added in this feature, because every unmarked value sits in the
  field list or the item table, outside FR-02/FR-07's `#doc2-donate` region, so adding them would widen the spec's
  scope; they are listed in docs/open-work.md with the product goal "Ideally the app works nothing out itself: every
  value comes from the document or from the person." (P13).

**Open decisions for approval:**
- OD-1 **Size.** 14 FRs and 7 slices exceed the planning skill's ~10/~5 guide. The spec was already split once by the
  user (D-Split); bulk donation (FR-12: SL-05 and the bulk part of SL-07) is the cleanest further split if wanted.
- OD-2 **Check and donate (SC-04).** The check view needs a check row, but no check may exist before the person acts.
  The plan lands on the Donate page with a **Start checking** button for that record (P12).
- OD-3 **Edit answers here** turns a built check into a manual draft with `correct` fields reset to Not checked, so
  `answers_from: check` stays true to its meaning (P8). The alternative keeps the states and risks a confirmed
  record exporting as "checked field by field".
- OD-4 **A check built from corrections (FR-05)** exports `answers_from: review` and shows "From your review": it was
  built on the document page, not checked field by field. FR-11 defines `review` with A1 in mind.
- OD-6 The Donate link sits between Processing and Settings; the spec fixes only the System group.
- OD-9 **Remember which file each check went into?** (Decide before SL-01; they are columns in 082.) Default: yes.
  `exported_in`/`exported_at` record the donation file each check last went into; the list then pre-ticks only checks
  not yet in a file, at most 200, and shows the rest as "In donation-….zip", so you don't send the same document twice.
  Without them the list can still cap the pre-ticks at 200, but repeats across files are only warned about in the docs.
  The zip itself is the same either way.
- OD-10 **What counts as "confirmed by you"?** Default: the record is verified by you **and** your latest review action
  on it was Confirm. A record that only became verified by undoing a "Not right? Reject", or one reviewed before the app
  kept review history, then counts as not confirmed: it can still be donated from your corrections, or checked field by
  field. The alternative (verified by you, whatever the last action) would let those records export untouched fields as
  correct.
- OD-11 **Worked-out values in a check you make by hand.** Default: the check view shows the marker as advice ("Worked
  out by the app: check whether the document prints it") and you still choose the state, since you are comparing with
  the document yourself. The alternative locks those fields to Not checked in manual checks too.
- OD-12 **Checks of documents already in Trash when you upgrade.** Default: kept until Empty trash (or back with the
  document on Restore), and refused at export meanwhile, so the upgrade deletes nothing. The alternative deletes them in
  migration 082; that also changes an existing migration test (`test_document_split.py` sc07) that expects such a check
  to survive.
- OD-13 **A document trashed and restored after it was exported.** Its new check doesn't know the document already went
  into a donation file, so it is pre-ticked again and could be sent twice. Default: say so in docs/evals.md only. The
  alternative keeps a small "already exported" memory per record and file version that survives Trash (one more table).

**Risks:**
- **Name answers.** The answer is the reading's own text, not the ledger's canonical name; where neither a correction
  nor the identity explains a name, it is left unchecked (P2). Covered by unit tests.
- **Bulk cost.** Counting reads JSON from each candidate's reading in SQLite; fine for hundreds to a few thousand
  records. Adding renders page images per record; batches of 25 bound each request, and the cursor guarantees progress.
- **Count drift.** The bulk SQL restates `proposal()` and P5; a mismatch only shows a record as countable that Add then
  reports in `skipped`. The parity tests (SL-05) pin the rules that exist today.
- **Trash deletes checks and folders.** Moving to Trash now deletes donation rows in the same transaction that sets
  `deleted_at`; folders go through the existing queued, retried cleanup, limited to `Donations/checks/<integer>` with
  the row confirmed gone; the orphan sweep runs only at store open, before any request; SL-01 tests the refusals and a
  failed removal. A person who trashes by mistake loses that document's boxes (docs say so).
- **Check id reuse during Trash cleanup.** `donation_checks.id` can be reused (no AUTOINCREMENT) and Donate runs outside
  the mutex, so a new check could take a just-trashed id between cleanup's liveness check and its `rmdir`; its pages
  would go, it would show as stale ("page images are missing") and the person donates again. No data is lost; accepted.
- **Worked-out detection.** The receipt subtotal and a bill's new charges and amount due have no reliable stored flag;
  P2's printed-value test compares the stored value with the run's saved header. It errs toward `unchecked`: a reading
  without a header, a value the reading normalised differently from the header's text, or a bill whose reading cites
  one printed line for both new charges and amount due (P2's evidence-subset rule then fires on a printed amount due)
  is treated as worked out (never graded, never wrong; only an answer is lost). SL-02 pins the key names and the substitution cases. Storing a flag at reading time is
  part of the open-work goal, not this feature.
- **Review events as evidence.** "Confirmed by you" reads `review_events`; every `review()` call writes one
  (`finance/ledger.py:2134-2135`), so only rows older than that table would be missed, and they fall back to FR-05.
- **Text-PDF receipt fixture.** Stub evidence must quote the PDF's own lines; the fallback is an existing native-PDF bill
  or pay stub fixture (SL-05).
- **Header height.** The region must not push Confirm below 768 px; the existing and new browser tests assert it.

**Alternatives rejected:**
- A `built` boolean instead of `built_from`: can't tell which built checks FR-08's "no longer reviewed" applies to.
- Lazy page images for bulk: moves the 20-page limit and decoding failures to export time.
- One unbounded bulk request: minutes with no progress on a large library.
- Comparing the ledger's canonical merchant name: marks untouched merchants `fixed` with another receipt's spelling.
- Deciding `fixed` from corrections alone on reviewed records: misses changes that aren't per-field corrections
  (sale/return direction, row edits) that FR-03's value comparison catches.
- Projecting the proposal again when a donated record is read again: more code for a rare case; the check goes stale
  and is donated again instead (P7).
- Offering Check and donate for a receipt whose type was changed after reading: its check would carry the reading's
  type, and the eval would mark a right type prediction wrong (P5 rule 2).
- `built_from` following each rebuild in both directions: a record un-confirmed after Donate would quietly export its
  corrections only, where FR-08 says export refuses.
- `built_from` only moving up (pass 1's disposition): whether Confirm-then-Undo made a check stale depended on whether
  a rebuild had been saved in between (review pass 2); a fixed basis gives the same answer every time.
- Counting a record as reviewed on `verified` + `user` alone: lets a Reject undone pass as a Confirm.
- Keeping checks while their document is in Trash (the earlier OD-5 default): contradicts the spec's "Retention"; the
  user chose the spec's rule.
- Setting `opened_at` from any `get()`: Donate and bulk call `get()` internally, so every check would look opened.
- Adding worked-out markers to the document page's field list and item table here: outside `#doc2-donate`, so a scope
  change beyond FR-02/FR-07; listed in docs/open-work.md instead.
