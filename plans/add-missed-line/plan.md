# Add a line the model missed — implementation plan
Spec: specs/add-missed-line/spec.md (no test contract; the spec's scenario table is the contract)
Spec sha256: 1ffca7405a75b16befed79e8508c99d9c83dbfb5d64619c3b0bea3bfe48514dc
Review-Risk: HIGH
Review-Risk-Rationale: It adds migration 083 to the two line tables and `receipts`, writes lines that feed category splits, spending and the tax-year projection, gives corrections a second key besides the printed position (re-applied after every reading), and changes what a reading keeps; a wrong rule here silently moves money between categories or drops a person's line.

<!-- Approval lives in approvals/<slug>.json, bound to this file's hash. No Status line.
     Execution progress goes in plans/<slug>/progress.yaml, never in this file. -->

## Verified repository integration points
Read at HEAD e492817 on branch `donate-from-viewer` (2026-11-28), where `specs/donate-from-viewer` is fully built (its plan,
progress.yaml and handoffs SL-01 – SL-10 read). No live library or corpus was read; everything below is code, tests and docs.

| Area | Where (verified) | What this plan does there |
|---|---|---|
| Line tables | Migration-built schema (082): `receipt_items` (receipts and bills; `UNIQUE(receipt_id, position)`, `category_source` CHECK, `line_holder` ≤ 80, `line_kind`, `line_type`, `member_id`, `review_status`, `details_json`, `tax_code`), `income_lines` (`line_group` CHECK = the five groups, `category` and `locator_json` NOT NULL, `UNIQUE(income_record_id, position)`). Column adds with a CHECK: `032`, `067`, `081`; partial unique indexes: `024`, `037`; rules docs/development.md "Adding a migration" (`:309-336`) | Migration 083 adds `added_key` to both and `receipts.total_from_lines` (P1) |
| Corrections | `record_corrections` (`record_type` CHECK incl. `receipt`, `receipt_item`, `income_record`; free-text `field`; index `(record_type, record_id, field, id)`). Item fields `price:<n>`, `ITEM_FIELDS`/`LINE_FIELDS` `<name>:<n>` (`finance/ledger.py:205-209`), written by `_correct_item` `:3397-3415`, `_correct_item_field` `:3328-3341`, `correct_line` `:3343-3372`/`_set_line` `:3374-3383`; pay lines `income_line:<key>:current` or `:ytd` (`_correct_income_line` `:3227-3248`, keys `income_line_keys` `:3215-3225` = group, normalized description, ordinal); `correct()` refuses fields not in `fields_for` (`:2677-2689`) | The added line's own chain, `added_line:<key>`, record-level (P2) |
| Replays after a reading | `publish_receipt` `:756-842` (`stored` `:812-813`, `_replace_items` `:814`, kept note `:815-818`, `apply_corrections` `:820`, `refresh_splits` `:840`); `_replace_items` `:1080-1142` (matching by `item_keys` `:1072-1078`, worked-on lines kept after the new ones `:1100-1111`, lots moved with their lines `:1107-1113`, memory then model category `:1114-1118`); `apply_corrections` `:3152-3212` (`receipt_item` replay by `field.split(":")` + `int(position)` `:3158-3179`; record-level fields not in `fields_for` skipped `:3198-3199`); `guard_line_corrections` `:3091-3133` (`printed` `:3099`); `publish_income` `:1655-1679` (all lines deleted and re-inserted, ids by position `:1671-1676`, then `apply_income_line_corrections` `:1678`); `_upsert` `:736-751` never rewrites a record you confirmed or rejected | Added rows kept and never touched by a position replay (P6, P7) |
| Delete and Undo | `delete_item` `:1144-1167` (`deleted_receipt_items` by description key and ordinal, drops `price/LINE/ITEM:<n>` corrections, detaches lots, refreshes splits; refuses a rejected receipt); migration 068; `undo_corrections` `:2936-3007` (ownership `:2950-2957`, "changed again since" `:2958-2962`, receipt_item branch `:2967-2979`, generic `_apply_correction` `:2988`); `history` `:2872-2934` (`undoable` = latest of its field; receipt_item labels from current rows by position `:2902-2905`; pay line labels from `income_line_keys` `:2893-2896`) | New chain branch in Undo and history (P6, P8) |
| What re-runs after a price correction (U2) | `_correct_item` `:3397-3415`: correction row, `remember_line_amount` (bills, FR-119), the line, `refresh_splits` `:1282-1298`; `_correct_income_line` clears that line's notes. Not re-run: `validation_json` (e.g. "Item line totals (…) do not equal the subtotal (…)" `documents/extraction.py:2983-2988`, "New charges: the lines add up to …" `:3771-3790`, "Earnings … do not add up to gross pay" `:4261`, cross-check reasons `:195-199`), review state, reconciliation, `refresh_paid`. Live on every view (`Ledger.record` `:2165-2372`): `document_traces.checks` (`finance/document_traces.py:73-203`), `bill_summary` `:2761-2803`, `unmatched_minor` `:2138-2150`, tax plan `tax_issues`, `category_column`, `sale_label`, pay stub `breakdown` and `worked_out` (`finance/paystub.py:66-91`, `ledger.py:2353-2368`) | P4 |
| Categories, identification, inventory (U3) | `remembered_categories` `:1182-1185`, `set_item_category` `:1357-1374` (source `user`, writes memory); FR-10 `one_category` `:1242-1246`, `apply_one_category` `:1256-1267`; `recategorise_items` `:1219-1240`; `splits.allocate` (`finance/splits.py:158-198`: a shortfall against the subtotal is spread over the items `:182-183`, an item without a category takes the receipt's `:198`); `tax_parts` (`:92-143`, a line with no code raises no issue); `item_categories.py:30-36` (backfill only for receipts with no categorised item); `item_resolutions`/`tax_tags` by `receipt_item_id`, `inventory_lots` by `(receipt_id, position)` (`household/items.py:105-123`, `:434-436`) | P5 |
| Pay stub lines | `PAY_GROUPS` (`documents/extraction.py:207`), `paystub.GROUPS` with titles (`finance/paystub.py:18-19`), `PAY_CATEGORIES` `:208`; the pay engine's unnamed line is `category="other"` (`extraction.py:1783`); a reading stores earnings as signed and every other group's amounts as magnitudes (`paystub_lines`, `extraction.py:4182-4183`), which `paystub.breakdown`'s gross − taken = net check relies on (`paystub.py:66-91`); `paystub.explain` compares `federal_income_tax`/`state_income_tax` and notes a pre-tax `other` (`paystub.py:209-255`); a line's category also decides the tax-year projection's federal, state and Medicare withholding, FICA-exempt pre-tax and HSA (`finance/tax_year.py:131-145`, `amounts`/`year_to_date` `:95-104`) and the paycheck plan's rows (`finance/plan_tracking.py:86-93`) | P3, P5, OD-6 |
| Line fields written outside any correction | Family routing sets a phone line's `member_id` from its line holder (`finance/family_routing.py:126-134`); undoing a bill kind away from rent clears every `line_type` (`ledger.py:909-910`); `review()` gives every line the record's review status (`ledger.py:2118-2119`); a sale-or-return change flips line signs (`ledger.py:3418-3428`); category paths (`:1207`, `:1239`, `:1265`, `:1369`, `:2750`, `item_categories.py:80`) | P2's invariant covers only what the chain writes; Undo writes back only what the undone change changed (P6) |
| Traces | `document_traces.provenance` `:38-53` (only `override` or `extracted`); item inputs of a bill's Charge lines `:83-96`, quantity × rate `:113-127`, grocery count × unit price `:172-187`; `trace.js` `provenanceBadge` shows `manual` as "Entered by …" (`:207-222`) | Added lines are `manual` inputs (P9) |
| Donation (FR-04) | `Donations.current_record` rows = every `receipt_items`/`income_lines` row, `ORDER BY position,id` (`documents/donations.py:213-219`); `donation_answers.build` grades rows as a multiset (`:118-151`); export writes `cases/<id>/answers.json` and `proposal.json` (`donations.py:751-755`); `evals/graders.py` `match_rows` `:101-117`, `grade` `:406-433` | Test only (P10) |
| API | `app/api.py`: `ItemInput` `:229-238`, `LineInput` `:189-193`, `CorrectionInput` `:488-492`; routes `:1059-1086` (item category, item PATCH and DELETE, pay line PATCH, bill line PATCH), undo `:1443-1446`, history `:1438-1441`; `ValueError`→400, `RuntimeError`→409, validation→422 without values (`:684-697`); `store()` `:717-720` | Two POST routes and one DELETE (API table) |
| Transactions | `Store.connection` (deferred, `library/storage.py:278-304`); `Store.transaction()` takes the write lock first and joins one already open on the thread (`:306-327`, used at `documents/extraction.py:4962`); `BEGIN IMMEDIATE` inside `connection()` as `ledger.py:598-599` is the older form. The library runs in WAL (`storage.py:234`) | The add path runs in one `Store.transaction()` (P3) |
| Document page | `document_v2.js`: decision hidden on an earlier version or in Trash `:331`; `doc2Ledger` `:528-575` (`hideEdits` for every receipt and an approved statement `:544-545`, `ledgerRows` `:559`, `doc2RowCorrect` `:561`, Items section `:564`, pay stub breakdown `:570`); `doc2ShowRowEdits` `:814-824`; `doc2RowCorrect` (Correct, Delete asking first) `:842-884`; `doc2History` `:1004-1010`. `receipt.js`: `billLines` `:213-306`, `RECEIPT_COLUMNS`/`receiptCell` `:308-326`, `ledgerRows` `:342-440`, `paystubBreakdown` `:526-590` (no table at all when the stub has no lines `:528`). `trace.js`: `confirmCorrect` and its Undo toast `:557-705` (`undoToast` is a function inside `confirmCorrect`, `:581-588`, built on `toast()` `ui.js:351`), `historyList` `:755-775` (no Undo button today; the only Undo is the toast after a save `:683`). `style.css:1245` `.doc2-hide-edits .doc2-row-edit {display:none}`; docs/ui.md "The document page" `:372-373` (a receipt's row Correct buttons show only while Correct… is open; a pay stub's line Correct buttons always show, `receipt.js:554`) | Add a line, the mark, History Undo (P11) |
| Docs | docs/money.md "Corrections" `:391-454`, "Reading a statement or receipt again" `:547-620`, "Item categories and splits" `:668`; docs/ui.md "Screen rules" `:8-56`, "The document page" `:322-404`; docs/development.md schema map (082 row `:479-483`); docs/open-work.md "Money" `:105` | P12 |
| Test fixtures | `tests/test_correction_preview.py` `app_client` `:19-26` (TestClient on a real library) and `itemised_receipt` `:29-35` (publish directly; publishing again = reading again); `tests/test_planned_bugfixes.py:30-75` (item row corrections, read again, Undo); `tests/test_bills_ledger.py:31-57` (`open_books`, `bill`, `line`), `:158-201` (bill line re-read and delete); `tests/test_bill_kinds.py:56-70` `read_bill` with `tests/bill_kinds_fixtures.py` `rent_replies`/`rent_row`/`water_row`; `tests/donation_fixtures.py` `record_receipt` `:42-71`, `record_paystub` `:112-129`, `confirm`, `snapshot`; `tests/seed_documents.py` `document_server(…, seed=)` `:196-233`; `tests/test_migrations.py` `test_082_…` `:861-` (build to N−1 in memory, then `apply_migrations`); `tests/test_bill_engine_record.py:869-875` pins exactly 82 migration files | Reused; two new test files |
| Baselines (Linux, this checkout, e492817) | Server: `test_migrations`, the sc121 test, `test_bills_ledger`, `test_bill_corrections`, `test_record_history`, `test_correction_preview`, `test_planned_bugfixes`, `test_receipt_item_table`, `test_items`, `test_donate_from_review`, `test_donation_api`, `test_donations`, `test_paystub_forms`, `test_dining_receipts`: 432 passed, 1 skipped. Browser (`--browser`, Edge `/usr/bin/microsoft-edge`): `test_document_v2_browser`, `test_receipt_items_browser`, `test_donate_from_viewer_browser`, `test_bill_kinds_browser`: 26 passed, 1 failed: `test_bill_kinds_browser.py::test_sc48_a_rent_bills_page_its_lines_and_its_kind` fails alone too, at its step 8 (the Documents list's "For Oct 1 – Oct 31, 2026"), after every document-page step passed; pre-existing, like the two opt-in failures the user named. ruff: 2 known (`tests/test_document_v2_browser.py:421` I001, `tests/test_receipt_kinds.py:978` F402). mypy: 13 errors in `core/paths.py`, `finance/pdf_import.py`, `finance/statement_rows.py` | Final verification compares against these |

## Architecture, contracts, data flow and decisions
Data flow: document page → **Add a line** → `POST /api/receipts/{id}/items` or `POST /api/paystubs/{id}/lines` with a key →
`Ledger.add_item` / `Ledger.add_pay_line` (one write transaction: checks, line row, chain row, splits) → the page redraws. A
later reading keeps the row; its Correct, Delete or Remove and the History tab's Undo write new chain rows.

### P1 Storage: migration `083_added_lines.sql` (SL-01)
```sql
-- Lines a person adds to a recorded receipt, bill or pay stub (docs/money.md "Corrections"; specs/add-missed-line).
-- Three columns and two indexes; no row is touched, so every line already stored keeps added_key NULL and every record total_from_lines 0.
ALTER TABLE receipt_items ADD COLUMN added_key TEXT CHECK (added_key IS NULL OR (length(added_key) = 32 AND added_key NOT GLOB '*[^0-9a-f]*'));
ALTER TABLE income_lines ADD COLUMN added_key TEXT CHECK (added_key IS NULL OR (length(added_key) = 32 AND added_key NOT GLOB '*[^0-9a-f]*'));
-- total_from_lines: 1 when the bill's latest reading counted its lines' sum because it read no new charges (docs/money.md "Bills and their lines").
ALTER TABLE receipts ADD COLUMN total_from_lines INTEGER NOT NULL DEFAULT 0 CHECK (total_from_lines IN (0, 1));
CREATE UNIQUE INDEX receipt_items_added ON receipt_items(receipt_id, added_key) WHERE added_key IS NOT NULL;
CREATE UNIQUE INDEX income_lines_added ON income_lines(income_record_id, added_key) WHERE added_key IS NOT NULL;
PRAGMA user_version=83;
```
- `added_key`: NULL for a line a reading wrote; for a line you added, the 32-hex key the page sent with the Add (P3). It is the
  line's identity for its corrections (P2) and the guard against a second identical Add.
- `ADD COLUMN` with a CHECK on a STRICT table is the 067/081 pattern; nothing is rebuilt, no foreign key or trigger changes,
  and the runner's single `BEGIN IMMEDIATE` and `foreign_key_check` apply. A failed step rolls back whole and is retried at the
  next start. Forward-only, like every migration.
- `total_from_lines` (P4a): the reading's own evidence that a bill's total is its lines' sum, written by every publication
  (`publish_receipt`'s `_upsert` columns: 1 only when the extraction record says so, so a receipt, an invoice, a bill that
  prints its new charges and a family copy, published with no reading, get 0). 0 for every record already recorded, so a bill
  recorded before 083 keeps its total until it is read again (the safe direction). Same `ADD COLUMN … NOT NULL DEFAULT 0
  CHECK` as 081's `one_category`.
- No new table: the line lives where every reader already looks (FR-03), and its history lives in `record_corrections` (P2).

### P2 U1 resolved: an added line is a line row plus a chain of corrections under its own key
- **The row.** A `receipt_items` row (receipt, bill) or `income_lines` row (pay stub) with `added_key` set, after every other
  line (D-8). Splits, checks, the item table, the pay stub breakdown, the household, the eval rows and every SQL that reads the
  lines count it with no change to them (FR-03).
- **The chain.** `record_corrections` rows on the record itself (`record_type` `receipt` for receipts and bills,
  `income_record` for pay stubs), `field = 'added_line:<key>'`: the add (`previous` NULL, `value` = the line as JSON), each
  change (`previous`/`value` = the line before and after), a removal (`value` NULL), and each Undo (the inverse, reason
  `UNDO_REASON`, `ledger.py:220`). Each row's `previous` is read from the line row as it stands at that moment (as
  `_correct_item` reads its `previous`), never copied from the chain. Invariant: right after each chain write, its `value`
  equals the row's chain fields, money compared as magnitudes (`abs(line_total_minor)`, `abs(unit_price_minor)`; the sign
  comes from the receipt's direction, a bill line is positive), and NULL means there is no row (T-1; SL-03/SL-04's "the chain's
  latest value equals the row" checks compare the same way). Paths that change a line without a correction (family
  routing's `member_id`, a kind Undo's `line_type`, a sale-or-return sign flip, the review status, categories; integration
  table) don't write the chain, so between chain writes those fields may differ from its last `value`; Undo therefore writes
  back only the fields the undone change changed (P6). Each row has the actor and the optional reason, like every row edit
  (FR-02).
- **Why not by position.** An added line sits after the read lines, so its position changes whenever a reading finds more or
  fewer lines, and a pay line's `income_line_keys` ordinal changes when a reading reads a line with the same group and
  description. Every existing line correction is re-applied by that key after a reading (`apply_corrections` `:3158-3179`,
  `apply_income_line_corrections` `:3265-3282`), so a `price:4` made on an added line would later land on a read line. Nothing
  about an added line is ever stored under a position, and the position replays skip added rows (P6).
- **Why record-level fields.** Every `receipt_item` reader parses `<name>:<int>` (`apply_corrections`,
  `guard_line_corrections`, `undo_corrections`, `undo_held_line`, `delete_item`). A record-level field outside `fields_for` is
  already skipped by `apply_corrections` (`:3198-3199`) and refused by `correct()` (`:2689`), so the chain can't be forged
  through `PATCH /api/finance/records/…` and needs only one new Undo branch and one history case.
- **The row persists through readings (P7)**, so what hangs on it by id or position (your category, identification
  `item_resolutions`, write-off `tax_tags`, household `inventory_lots`) stays, as for a read line found again. The chain is the
  history, Undo, and what a removed line is put back from.
- **Line JSON** (`json.dumps(sort_keys=True)`; money as exact decimal text, `money(minor, currency)["decimal"]`, the way
  corrections store money):
  - receipt or bill `{"description", "price", "quantity", "unit_price", "product_code", "line_holder", "line_kind",
    "line_type", "member_id"}` (absent facts null): price and unit price as magnitudes; a receipt line's total takes the
    receipt's direction as a price correction's does (`_correct_item` `:3404-3409`); a bill line is always a charge
    (positive), whether added, changed or put back by Undo, as a reading stores a line that isn't a credit
    (`extraction.py:3676`, `:3710`), whatever the sign of the bill's total (review pass 4, R-3);
  - pay stub `{"description", "group", "current", "ytd"}`, as stored: an earnings amount keeps its sign; a pre-tax, tax,
    post-tax or employer-paid amount is a magnitude, as a reading stores it (`extraction.py:4182-4183`), so a tax line typed
    as "-12,000.00" or copied from a stub that prints taxes as negatives still counts as 12,000.00 taken from gross pay.

### P3 Adding a line (FR-01, D-8, double submit)
`Ledger.add_item(receipt_id, key, values, reason=None)` (receipts and bills) and `Ledger.add_pay_line(income_id, key, values,
reason=None)`, each one `Store.transaction()` (the write lock first, `library/storage.py:306-327`), in this order; the answer
(step 7) is read after it commits:
1. **Rules (FR-01).** The record exists ("Financial record not found."); it isn't rejected ("A rejected record can't take a new
   line."); its document isn't in Trash ("Restore this document from Trash to add a line."); the record is the document's
   latest version, `blob_hash = occurrences.current_hash` ("Open the latest version of this document to add a line."). The
   page offers Add a line only where these hold (P11); the server repeats them. The confirmed-record rule (only while
   Correct… is open) is a page rule, as it is for every row edit.
2. **Repeated key.** When the record already has an `added_line:<key>` row, nothing is written and the answer is the record with
   `correction_ids: []`, whatever the request carries. The page sends one key per opened form, so a double click, a retry
   after a lost answer and a second identical submit add one line; two separate Add actions have two keys, so two identical bag
   fees can be added on purpose (spec "Double submit"). The write lock, taken before step 1, means two concurrent requests with
   one key can't both pass this check; the partial unique index is the second line.
3. **Validation** (a `ValueError`, 400, nothing written):
   - receipt: description required, at most 200 characters (`item_value("description")`'s rule and message); line total
     required, exact and positive (`_correction_value(…, "receipt_money")`: "Enter a positive amount; sale or return sets its
     direction."); quantity optional (`item_value("quantity")`); unit price optional, positive; a line holder is refused ("A
     receipt's line has no line holder.");
   - bill (`document_kind='bill'`, invoices too): description and amount as above; line holder optional, trimmed, at most 80
     ("Keep the line holder to 80 characters or fewer."); quantity or unit price refused ("A bill's line takes a description,
     an amount and a line holder.");
   - pay stub: description as above; group one of `paystub.GROUPS` ("Choose the line's group: earnings, pre-tax deductions,
     taxes, post-tax deductions or paid by your employer."); this period and year to date are exact `money`
     (`_correction_value(…, "money")`, as `_correct_income_line`); at least one of them ("Enter this period's amount, the
     year-to-date amount, or both."). Stored by the reading's sign rule (P2): earnings as entered (a negative earnings line,
     such as a reversal, stays negative), every other group as its magnitude.
4. **The row** at `max(position) + 1` (after the read lines, any kept lines and earlier added lines: D-8, in the order added):
   receipts and bills a `receipt_items` row (a receipt's line total signed by `effective_receipt_direction` `:3386-3395`, as
   `_correct_item` signs a line with no amount; a bill's positive, as a reading stores every bill line whose kind isn't
   `credit`, `extraction.py:3709`, so a credit can't be added yet, OD-5; unit price
   positive, category per P5, `taxed`/`tax_code`/`discount_minor`/`details_json` NULL, `review_status` the receipt's own, as
   a reading writes its lines and `review()` sets them (`ledger.py:2118-2119`; never `rejected`, step 1), the key);
   pay stubs an `income_lines` row (`category 'other'` per P5, `locator_json '{}'`, the key).
5. **The chain row** (`added_line:<key>`, the JSON, `previous` NULL, `clean_reason(reason)`, `actor.current()`,
   `resolved_issues_json '[]'`).
6. **Receipts and bills:** a bill that counts its lines' sum follows it (P4a, OD-9); then `refresh_splits(db, receipt_id)`, the
   one stored step a price correction runs (P4). Nothing else.
7. **Answer:** receipts `{"record": Ledger.record(…), "correction_ids": [id]}` (as `correct_item_fields`); pay stubs
   `{**record, "correction_ids": [id]}` (as `correct_income_line`).

No printed amount of `receipts` or `income_records` is written: subtotal, tax, tip, a printed total, printed total, discount,
amount due, gross, net, taxes, deductions and the year-to-date amounts stay as printed (FR-03, spec invariant). The one stored
amount that can move is a bill's `total_minor` when it is its lines' sum, which the bill doesn't print (P4a, OD-9).

### P4 U2 resolved: what re-runs after a price correction, and so after a line is added
- **Stored:** `refresh_splits` for the receipt and each charge linked to it (receipts and bills). For a bill a price
  correction also remembers the line's amount for FR-119 (`remember_line_amount`); an added line has no position to guard (P2).
  A pay line correction clears that line's own notes; a new line has none.
- **Not re-run:** the reading's stored issues (`validation_json`), the review state (no automatic verification, no review
  event), reconciliation, `refresh_paid`.
- **Live, from the rows, on every view:** a bill's Charge lines check against new charges or the amount due, its quantity ×
  rate checks and a grocery receipt's count × unit price checks (`document_traces.checks`); a bill's Earlier balance or Not
  accounted for row (`bill_summary`); a dining receipt's Not matched to an item row (`unmatched_minor`; on other receipts a
  shortfall against the printed subtotal is spread over the items, `splits.py:182-183`, so no row shows it); the tax plan's notes; the
  Category column; Sale or Return; a pay stub's group subtotals, its gross − deductions − taxes = net check, its worked-out
  taxes and deductions, and "How your taxes were figured".

So an added line (and its change, removal or Undo) runs `refresh_splits` on receipts and bills, plus P4a on a bill that counts
its lines' sum, and nothing else stored; every live check follows from the rows. The warnings FR-03 says clear are these live
ones (a bill's failing Charge lines check and Not accounted for row, a pay stub's net-pay mismatch line, a dining receipt's Not
matched to an item row). A receipt like SC-03's has no live warning for its items against its subtotal: what changes on the
page is each item's Paid share, and the reading's stored "Item line totals … do not equal the subtotal …" stays, as it does
after a price correction today (OD-4).

### P4a A bill that counts its lines' sum (FR-03, OD-9)
A bill that prints no new charges counts its lines' sum (`documents/extraction.py:3782-3783`; docs/money.md "Bills and their
lines"), so its `total_minor` isn't a printed amount. Without this step an added line would leave it short and `splits.allocate`
would spread the shortfall over every line (`splits.py:191-195`): on the rent bill missing its 38.42 water line, adding the line
would count rent 1,412.57 and water 37.43 against an unchanged 1,450.00 while the Charge lines check passed. The rule, in one
helper used by the add, a change, a removal and an Undo of an added line, and after a reading (P7):
- **Evidence, from the reading itself:** `bill_lines` sets `record["total_from_lines"] = True` in the one branch that counts the
  lines' sum (`extraction.py:3782-3783`: no new charges read, lines read), and only when `not invoice` (an invoice with no read
total reaches that branch too, T-2); `publish_bill` passes it on and
  `publish_receipt` stores it in `receipts.total_from_lines` (P1). Nothing is inferred from a saved header: during a reading the
  new run's `result_json` isn't saved until after publication (`extraction.py:4962-4983`), a family copy has no reading
  (`family_routing.py:330`, `:380`), and a receipt recorded as a bill has a receipt header with no `new_charges`
  (`extraction.py:77`); each would read as "not printed".
- **When it applies:** the record is a bill (`document_kind='bill'`), not an invoice (`invoice_json` NULL), with
  `total_from_lines = 1`; no correction of `total` by you stands (`donation_answers.standing`, imported inside the helper as
  `record()` imports `checks`); and `total_minor` equals the sum of the bill's lines just before the change.
- **What it does:** `total_minor` moves by the change's amount (the line's amount after less before), so it stays the lines'
  sum. Nothing else of the bill is written: the amount due, the details and the reading's notes stay; `refresh_splits` follows.
  It writes no correction row (the total was never printed or corrected); the History shows the line's entry.
- **When it doesn't:** a bill that prints its new charges (also when they equal its lines), worked-out new charges (FR-118 sets
  them, so the lines' branch isn't taken), a corrected total, an invoice, a receipt (also one recorded as a bill), a family
  copy, a bill recorded before 083 and not read since, a pay stub, or a bill whose total already differs from its lines (a price
  correction or removal of a read line made it differ, T-3; that path is unchanged, docs/open-work.md). Then `total_minor` stays, as FR-03 says
  for every printed amount.

### P5 U3 resolved: categories, identification and inventory (D-7)
- **An added receipt or bill line's category**, by the read-line rules that need no model (`_replace_items` `:1114-1118`, FR-10
  `:1256-1267`): your earlier choice for that item from that seller (`remembered_categories(merchant)` by
  `normalize_name(description)`, source `memory`; not read on a dining receipt, as `_replace_items` doesn't, `:1114`); else, on
  a receipt that counts under one category (`Ledger.one_category`),
  the receipt's category (source `receipt`), as FR-10 gives every item; else none: the split counts it under the receipt's (or
  bill's) category (`splits.py:198`) and the row shows "Choose…". A read line's last fallback, the model's suggestion from the
  reading, has no counterpart, since the spec allows no model call (OD-7). The category select corrects it like any line's
  (`set_item_category`, source `user`, remembered). It isn't part of the chain: the row persists, and `category_source 'user'`
  already outlives readings.
- **Identification, write-off tags and household items** hang on the row's id or `(receipt_id, position)`. The row keeps its id
  across readings and its lots move with it (P7), so an added line can be identified, tagged and kept in the household like a
  read line. The background item categoriser only picks receipts with no categorised item (`item_categories.py:30-36`) and,
  when it runs on one, treats an added line like the others: unchanged.
- **Tax:** `taxed` and `tax_code` stay NULL, an unmarked line. With per-code tax lines it gets no tax line's share and no note
  (`splits.py:120-131`); otherwise tax is spread as for any unmarked line (`tax_basis`).
- **A pay stub line's category** is `other`, the pay table engine's word for an unnamed line (`extraction.py:1783`); the codebase
  has no rule that names a pay line's category from its words without the model. What that means (OD-6): the line counts in
  its group everywhere groups are summed (the breakdown, its gross − taken = net check, worked-out taxes and deductions, the
  tax-year projection's pre-tax total, which lowers income-tax wages, `tax_year.py:134`); it does **not** count where a category
  is named: an added tax line isn't federal, state or Medicare withholding in "How your taxes were figured" or in the tax-year
  projection's withheld-so-far and per-check figures (`tax_year.py:136-147`), an added pre-tax line doesn't lower FICA wages or
  count toward the HSA limit (`FICA_EXEMPT`, `hsa`), the paycheck plan shows it as its own `(group, other)` row
  (`plan_tracking.py:86-93`), and an added pre-tax line brings the existing "doesn't name clearly" note (`paystub.py:251`).

### P6 Changing, removing and undoing an added line (FR-02)
The existing row routes stay. Each ledger method looks up the row at the position first and, for an added row, writes one new
chain version instead of a position-keyed correction:
- `correct_item_fields` (a receipt or bill row's Correct: description, code, quantity, unit price, price, with the read line's
  validation) → one chain row for the save (`correction_ids` has one id), the row updated, `refresh_splits`.
- `correct_line` (a bill line's Type, rent type or Person, including `FamilyRouting.set_line_member`) → a chain version with
  `line_kind`, `line_type` (and its mapped kind, as `_set_line`) or `member_id`; the row updated; splits.
- `delete_item` (a row's Delete) → a chain row with `value` NULL; no `deleted_receipt_items` row (that table suppresses a *read*
  line by description and ordinal); no `price:<n>`/`LINE_FIELDS`/`ITEM_FIELDS` correction at its position is deleted (any there
  belongs to a read line an earlier reading had at that position, and is that line's history); lots detached
  (`position=NULL`) and the row deleted, as `delete_item` does; splits. It still refuses a rejected receipt.
- `correct_income_line` (a pay line's Correct: this period, year to date) → a chain version; the row updated, by the add's sign
  rule (P2: a non-earnings amount as its magnitude). A read pay line's correction keeps today's rule (as entered).
- **New** `remove_pay_line(income_id, position)` (`DELETE /api/paystubs/{id}/lines/{position}`, OD-2): an added line only ("Only a
  line you added can be removed; correct a read line's amounts instead."), never on a rejected pay stub.
- `set_item_category`: unchanged (P5).
- **Undo** (`undo_corrections`): after the existing ownership and "changed again since" checks, a branch for fields starting
  `added_line:` makes the row undo what the chosen row did, then writes one Undo chain row (reason `UNDO_REASON`) by P2's rule:
  its `previous` is the line row as it stands before the Undo and its `value` the row after it, so the invariant holds:
  - an add undone (the chosen row's `previous` NULL) → the row removed as Delete removes it; the Undo row's `value` NULL;
  - a removal undone (`value` NULL) → first P3 step 1's rules (not rejected, latest version, not in Trash; same messages), then
    the line put back from the chosen row's `previous` at `max(position)+1`, signed by P2's rule (a receipt line by the
    receipt's direction, a bill line positive) (a new id; category looked up again, P5; review
    status the record's, P3; lots stay detached); the Undo row's `previous` NULL;
  - a change undone → only the fields that change changed (the keys whose `previous` and `value` differ in the chosen row) are
    set back to its `previous`; a field another path set since (integration table) is left alone (a receipt price keeps the
    row's current sign, as `_correct_item(…, signed=True)`; a Person goes back with `member_source` as `_set_line` sets it).
  Then P4a and `refresh_splits` for receipts and bills. The existing tail (an automatically verified record back to review; `refresh_paid` for `PAID_FIELDS`) is
  untouched, and `Manager.undo_corrections` still runs reconciliation after it (`app/manager.py:2229-2234`).
- **Read-line paths never touch an added row:** `_correct_item`, `_correct_item_field`, `_set_line` and the replays in
  `apply_corrections` gain `AND added_key IS NULL`. A stale position correction (made on a line a later reading dropped, whose
  position an added line now holds) then can't land on the added line, and undoing one answers "Receipt item not found.".
  `delete_item`'s ordinal count for a read line ignores added rows.

### P7 Reading again (FR-02 "exactly once", D-8)
A record you confirmed or rejected is never rewritten (`_upsert` `:736-751`), so its added lines are untouched. Otherwise:
- **Receipts and bills** (`_replace_items`): added rows leave `earlier` before matching, so a reading's line never takes an
  added row's id and an added row is never "no longer found". After the read and kept lines they move to
  `len(record["items"]) + kept + 1 …` in their current order (the order added; a line put back by Undo goes last), their lots
  with them (`moves`). Nothing re-creates a line from the chain, so a removed added line stays removed and a kept one is there
  once, with its values, category, identification and lots.
- `publish_receipt`'s `stored` and `guard_line_corrections`' `printed` read the read lines only, so FR-119's held-correction rule
  never compares a correction with an added line's amount. The history's position labels come from read lines only.
- **A bill that counts its lines' sum (P4a):** the reading sets `total_minor` to its own lines' sum and `total_from_lines` to 1;
  after `apply_corrections` (which re-applies a `total` correction of yours, which then wins), it calls the P4a helper with all of P4a's
  conditions, checked after `apply_corrections` (a bill, not an invoice, after any standing `document_kind` correction; the
  column this reading just wrote is 1; no `total` correction stands; the total equals the sum of the rows with `added_key IS NULL`,
  read and kept lines, so a line kept by `_replace_items` means no move, S-4), and only then are the added lines' amounts added to it,
  before `refresh_paid` and `refresh_splits` (R-5). A bill whose `total` you corrected keeps your total after a reading
  (tested in SL-03, R-4). A reading that prints new charges writes 0, so the bill keeps them whatever its lines add up to.
- **Pay stubs** (`publish_income`): only read lines are deleted and re-inserted (ids by position among read lines); added rows
  move out of the way first and then follow the read lines in their order. `income_line_keys` skips added rows, so
  `apply_income_line_corrections`, the history's pay line labels and `correct_income_line` see read lines only.
- `recategorise_items` (a kind change) gives an added line memory's category only, never a reading row's; `apply_one_category`
  (FR-10) covers it like any line.
- **A reading that now reads your line (OD-3).** A typed description rarely equals the printed one, so the match is on the
  amount: when a line this reading finds that the reading before didn't (a receipt or bill line `_replace_items` matched to no
  earlier line; a pay line whose `income_line_keys` key is new) has the same amount as an added line (pay stubs: the same group
  and this period), both stay and the record goes to To check with one note per added line: "This reading now finds STORE BAG
  FEE (0.50 USD), the same amount as Bag fee, a line you added. If it's the same line, remove yours.", appended like the
  kept-lines note (`:815-818`; pay stubs to `income_records`). On a record you confirmed nothing is read again (`_upsert`).
- Removed read lines stay removed (`deleted_receipt_items`, unchanged).

### P8 History (FR-02)
`Ledger.history()` shows each `added_line:<key>` row as one entry with `added: true`, `value_kind: "line"` and server-made text:
- `label`: "Added line: Bag fee" (an add, or a removal undone), "Removed line: Bag fee" (a removal, or an add undone), "Line you
  added: Bag fee" (a change; the description after it);
- `from` / `to`: one-line summaries of the line before and after, money through `format_minor`: a receipt "Bag fee · 0.50 USD"
  (with "· 2 × 0.25 USD" when quantity and unit price are given), a bill "… · for <line holder>", a pay stub "Bonus · Earnings ·
  100.00 USD this period · 1,200.00 USD year to date";
- `undoable` by today's rule (the latest row of its field); `who` and `reason` as for every correction.

### P9 Evidence and traces
No evidence link is made for an added line: nothing was read. Where an added line's amount is a check's input (a bill's
Charge lines and quantity × rate, a grocery count × unit price), `document_traces` gives it `{"kind": "manual", "record": …,
"actor": {"person", "at"}}` from its chain's latest row, which `trace.js` already shows as "Entered by <person> · <date>",
instead of "Read by model" with no lines.

### P10 Donation (FR-04)
No change: a donation reads every row (`donations.py:213-219`), so an added line is a current row. On a record you confirmed the
rows are graded complete and `fixed` (they differ from the proposal's), and the eval grader counts the proposal's missing line
(`graders.py:101-117`, `:406-433`). SC-07 is a test only (SL-01).

### P11 UI (SL-05)
SL-05 starts with the `ui-ux-pro-max` skill (`--domain ux` searches such as "inline add row form table", "undo in history list",
"prevent double submit"), `design-system/home-manager/MASTER.md` and `pages/document.md`, and obeys docs/ui.md "Screen rules"
(strict CSP: no inline script or style, no CDN; no framework or build step; tokens only; `statusBadge` for status; one primary
per region; destructive actions ask first; money as the server's text; no horizontal page scroll at 390). Selector contract:
- **Add a line** `#doc2-add-line` (a secondary button) at the end of a receipt's or bill's Items section and under a pay stub's
  breakdown, also when the stub has no lines (under "The stub's individual lines weren't read…"). Not drawn on a rejected
  record, an earlier version or a document in Trash (`state.digest === doc.current_hash && !doc.deleted_at`, re-checked when
  `doc2Steps` runs after Trash or Restore). On a receipt or bill it has `doc2-row-edit`, so it shows only while Correct… is
  open, like every receipt row edit (SC-02). On a pay stub it shows directly, as its line Correct buttons do, except on a pay
  stub you confirmed (`verified` + `user`), where it shows only while Correct… is open (FR-01). That stub doesn't use
  `hideEdits`/`state.editsSection`: closing Correct… there runs `doc2ShowRowEdits`, which removes every `.doc2-row-form` and
  resets only `.doc2-row-correct` buttons (`document_v2.js:814-824`), and a pay line's own Correct form is a `.doc2-row-form`
  (`receipt.js:562`). Instead the decision's `onOpen`/`onClose` show or hide `#doc2-add-line` and remove `#doc2-add-line-form` by its id (it isn't a `.doc2-row-form`, so `doc2ShowRowEdits` wouldn't remove it, T-4)
  only, so a read pay line's open Correct form and its button stay as they are.
- **The form** `#doc2-add-line-form`, under the table (never in the pinned decision bar). Receipt: Item, Line total, Qty, Unit
  price, Why (optional). Bill: Line, Amount, Line holder, Why. Pay stub: Description, Group (Earnings, Pre-tax deductions,
  Taxes, Post-tax deductions, Paid by your employer, from `paystub.GROUPS`' titles), This period, Year to date, Why. Money fields
  are text with `inputmode="decimal"`; the page never parses them. One key per opened form (`crypto.getRandomValues`, 16 bytes as
  hex), kept across a failed save. Save (the form's primary) is disabled while saving; a 400 shows the server's message in the
  form's `role="alert"` and keeps the values; success closes the form, shows "Line added." with **Undo** (the returned
  `correction_ids`, posted to `/corrections/undo`) and redraws through `doc2Changed`. `undoToast` lives inside
  `confirmCorrect` (`trace.js:581-588`); SL-05 lifts it to one top-level helper taking the redraw as an argument, which both
  use, so Correct's toast is unchanged. Esc and Cancel close it and return focus to Add a line. Closing Correct… on a receipt or
  bill closes an open form too (`doc2ShowRowEdits(state, false)` removes it with the row forms).
- **The mark:** an added row has `data-added` and "Added by you" (`.doc2-added`, small muted text under its description) in the
  receipt table, the bill lines and the pay stub breakdown.
- **Row actions:** an added receipt or bill line keeps Correct and Delete (Delete asks first, as today). An added pay line has
  Correct and **Remove** (`.doc2-row-remove`, asks first; OD-2); read pay lines are unchanged.
- **History:** `historyList` gains an optional `onUndo`. An entry with `added` shows its label and its summary (`from → to` for a
  change only) and, when `onUndo` is given and the entry is `undoable`, an **Undo** button (`.history-undo`, an `asyncButton`).
  `doc2History` passes `onUndo` only on the latest version, not in Trash and not on a rejected record; Undo posts the entry's id
  and redraws the record and the history (OD-1). On a record you confirmed it asks first (`confirmAction`: "This record is
  confirmed. Undo this change to its lines?"), since the History tab has no Correct… to open. Other entries are unchanged.
- Layout: the control and the form sit in the Items section under the sticky header, so Confirm and the Correct form's Save stay
  in view at 1366×768; the form's fields stack, so there is no horizontal page scroll at 390, 768 or 1440;
  `design-system/home-manager/pages/document.md` gains the component and its states.

### P12 Docs (FR-05)
- docs/money.md "Corrections": a "Lines you add" bullet: the two POST routes and their fields per type, the rules (latest
  version, not rejected, not in Trash, and the page's Correct… rule), the key, money entered positive and signed by the
  receipt's direction (pay lines by the reading's sign rule, P2), the category rules (P5, pay lines `other`), changes, Delete or Remove and Undo
  through the existing routes as `added_line:<key>` corrections, what re-runs (P4) and that the reading's own warnings stay
  (SL-01, SL-02, SL-04). "Reading a statement or receipt again": an "A line you added" bullet (P7; SL-03). "Item categories and
  splits": one sentence on an added line's category (SL-01). "Bills and their lines": a bill that counts its lines' sum keeps
  counting it when you add a line (P4a; SL-01).
- docs/ui.md "The document page": Add a line in the Record tab, "Added by you", Remove on an added pay line, Undo in the History
  tab for an added line (SL-05). `design-system/home-manager/pages/document.md` (SL-05).
- docs/development.md schema map: an 083 row (SL-01).
- docs/open-work.md "Money": re-checking the reading's item-sum warning when lines change (OD-4); money-off lines (OD-5); a pay
  line's category (OD-6); Undo for every correction in the History tab (OD-1); a price correction or removal of a read line on a bill that
  counts its lines' sum doesn't move that sum (OD-9, T-3); likewise, undoing a `total` correction on such a bill after a line was
  added leaves the total at the corrected-from value rather than the lines' sum until the next reading (review pass 4, R-4;
  no printed amount changes) (SL-04).
- No heading is renamed or removed. New code comments cite `docs/money.md "Corrections"` and `docs/money.md "Reading a
  statement or receipt again"`.

### API contract
| Method and path | Body | Answer | Errors |
|---|---|---|---|
| `POST /api/receipts/{receipt_id}/items` | `{key, description, price, quantity?, unit_price?, line_holder?, reason?}` (strict; `key` `^[0-9a-f]{32}$`; text fields `str` with max lengths, checked in the ledger) | `{record, correction_ids}`; `correction_ids: []` for a key already used | 400 not found, rejected, earlier version, in Trash, invalid or misplaced field; 409 no library (`store()`); 422 malformed body or key |
| `POST /api/paystubs/{income_id}/lines` | `{key, description, group, current?, ytd?, reason?}` (`group` a plain string, checked in the ledger so it gets a message) | `{…record, correction_ids}` | as above |
| `DELETE /api/paystubs/{income_id}/lines/{position}` | — | the record (`Ledger.record`) | 400 a read line, not found, rejected |
| `PATCH /api/receipts/{id}/items/{position}`, `DELETE /api/receipts/{id}/items/{position}`, `PATCH /api/receipts/{id}/lines/{position}`, `PATCH /api/paystubs/{id}/lines/{position}` | as today | as today; on an added line one `added_line:<key>` correction | as today |
| `POST /api/finance/records/{type}/{id}/corrections/undo` | as today | as today; also undoes an added line's add, change or removal | as today ("It was changed again since…") |
| `GET /api/finance/records/{type}/{id}` | — | each item or pay line gains `added` (bool); `added_key` isn't sent | — |
| `GET /api/finance/records/{type}/{id}/history` | — | an added line's entries carry `added`, label and summaries (P8) | — |

## Error handling, idempotency and recovery
- **Invalid input:** each refusal is a `ValueError` with a message, raised before anything is written; the transaction rolls
  back whole (FR-01). The page keeps the form and its values.
- **Double submit / retry / two tabs with one form:** one line per key (P3 step 2), under the write lock; the button is disabled
  while saving.
- **Read again:** P7, exactly once; removed stays removed; a reading that also reads the line asks you to check (OD-3).
- **Undo:** today's ownership and "changed again since" rules; an add undone after a change is refused like any field changed
  since ("It was changed again since; correct it instead."); a removal undone puts a line back only where P3 would add one.
- **Concurrent reading and adding:** a reading's publication and an add are separate write transactions; whichever commits
  second sees the other, and `_replace_items` reads the rows inside its own transaction, so an add is never lost to a reading.
- **Restart:** rows and corrections in the library database; nothing held in memory.
- **Trash:** moving to Trash changes nothing (Restore brings everything back); Empty trash deletes the record, its lines
  (cascade) and its typed corrections (`library/trash.py` typed-reference cleanup), as today.
- **Upgrade:** 083 is one transaction; a failure rolls back whole and the next start retries.

## Privacy/security and migration impact
- Nothing leaves the machine; no new network call or model call (the spec allows no nondeterminism).
- The key is checked by the API (`^[0-9a-f]{32}$`) and the column CHECK; it only names the line inside one record.
- The chain can't be written through the generic correction route (`correct()` refuses unknown fields); the new routes run the
  same `store()` guard as today's row routes (409 without a library, the family view's read-only message).
- Migration 083 adds nullable columns and partial indexes only; every existing row keeps `added_key` NULL and every existing
  query reads the same rows. Existing corrections, splits and donations are untouched.
- Printed amounts are never written by any path here (P3, P4); tests compare them before and after each step. The one stored
  amount that moves, a bill's unprinted lines' sum (P4a), is guarded by four conditions and tested with a printed and a corrected
  total that must not move.
- No new dependency: the page uses `crypto.getRandomValues` (built into the browser), the server only the standard library and
  what the ledger already imports.

## Vertical slices
Sequential, one worker per slice, in this checkout on branch `donate-from-viewer`. Commands run from the repo root; each slice
runs only its own checks. Server tests go in a new `tests/test_add_missed_line.py`, the page's in a new
`tests/test_add_missed_line_browser.py` (opt-in, `--browser`).

| ID | FR/SC covered | Dependencies | Files/changes | Verification command / evidence |
|---|---|---|---|---|
| SL-01 | FR-01 (server: receipts and bills), FR-03, FR-04; SC-03, SC-06 (server, receipt), SC-07, SC-08 (server, receipt) | none | New `src/home_manager/library/migrations/083_added_lines.sql` (P1). `documents/extraction.py` `bill_lines`: `record["total_from_lines"]` in the lines'-sum branch only (P4a). `finance/ledger.py`: `publish_bill` passes it and `publish_receipt` stores it in `receipts.total_from_lines`, as 1 only when
`source["run_id"]` is not None (a family delivery or any publication without a reading always stores 0, R-5); `ADDED_LINE = "added_line:"`, line JSON and summary helpers, `add_item` (P3, P5), the P4a helper (a bill that counts its lines' sum), `record()` items' `added` (P2; `added_key` and `total_from_lines` popped, R-6), `history()` entries for `added_line:` rows (P8: all three labels, so later slices only write rows). `finance/document_traces.py`: `manual` provenance for an added line's amount (P9). `app/api.py`: `AddItemInput`, `POST /api/receipts/{receipt_id}/items`. `tests/test_migrations.py::test_083_…` (build to 082 in memory with a receipt, two items, a pay stub and a line; `apply_migrations` → 83; every row equal column by column with `added_key` NULL and `receipts.total_from_lines` 0, which refuses 2; a 31-character or upper-case key refused by CHECK; two NULL keys fine, a second `(receipt_id, key)` refused by UNIQUE; both indexes present; tables still STRICT; `foreign_key_check` clean). **Rewind helpers (R-1):** the three tests that turn a built library back into an older one drop 083's work too, indexes
before columns, in their "And what … added" comment style: `DROP INDEX receipt_items_added; DROP INDEX income_lines_added;`
then `ALTER TABLE … DROP COLUMN` for `receipt_items.added_key`, `income_lines.added_key` and `receipts.total_from_lines`, in
`tests/test_statement_accounts.py:318-335`, `tests/test_paystub_split.py:88-96` and `tests/test_document_split.py:326-332`.
**081 test (R-2):** `tests/test_migrations.py:840-842` checks 081's three columns by name after 080's column list instead of
as the table's last columns, keeping its meaning. **Two comparisons of a rewound and an upgraded library (S-1):**
`tests/test_paystub_split.py::test_sc75_the_segment_migration_keeps_every_record_id_value_and_line` builds its lines snapshot
(`snapshot()`, `:109`) without `added_key`; `tests/test_document_split.py::test_sc13_the_repair_runs_once_and_changes_nothing_in_a_library_that_never_merged`'s
`without_081_columns` (`:753-754`) also drops the CREATE text of `receipt_items` and `income_lines` and the two `… _added`
index lines, and strips the trailing `,NULL` from `receipt_items`/`income_lines` INSERT rows **on the upgraded dump only**
(the rewound dump's rows can already end in `NULL`, so stripping both sides is wrong). Both verified to pass in review pass 5's
scratch run. `tests/test_bill_engine_record.py:869-875`: 83 files, `names[81] == "082_donation_from_review.sql"`, last `083_added_lines.sql`, `range(1, 84)`, docstring names this spec. New `tests/test_add_missed_line.py`: **SC-03** (a receipt published with items 40.00 + 10.00, subtotal and total 50.50 and the stored "Item line totals (50.00 USD) do not equal the subtotal (50.50 USD)." issue, needs review: add "Bag fee" 0.50 through the API → the lines sum to the subtotal; a `category_splits` row carries the added item's id and the receipt's own split sums to the total; subtotal, tax, tip, total, printed total and discount unchanged; **parity with a price correction** (U2): a twin receipt whose EGGS price is corrected to 40.50 ends with the same `validation_json`, review status and source, and no new `review_events` on either); a rent bill read through `test_bill_kinds.read_bill` with `rent_replies(rows=[rent_row()])` (its water line missed): its Charge lines check fails and `bill_summary.gap` is set; add "Water Usage" 38.42 with a line holder → the check passes, `gap` is None, `amount_due_minor` unchanged, **P4a**: `total_minor` follows from 1,450.00 to 1,488.42 and the bill's own split sums to 1,488.42 with the rent line's share 1,450.00 and the added line's 38.42, and its trace input for the line is `manual`; the same bill with its new charges printed (RENT plus a "New charges 1,488.42" line, read with `rent_replies(lines, rows=[rent_row(lines=lines)], new_charges=value("1,488.42", …))`; `rent_replies` passes summary changes to `bill_header`, `tests/bill_kinds_fixtures.py:80-100`) → the Charge lines check fails before the add and passes after, `total_minor` unchanged at the printed 1,488.42; a bill whose New charges you corrected (`correct()` on `total`) → `total_minor` unchanged by the add; positive evidence only (P4a): the rent bill without new charges stores `total_from_lines` 1 and the printed-new-charges one 0; a bill printing New charges 1,488.42 with both lines read (its lines equal its total) → add "Late fee 25.00" → `total_minor` stays 1,488.42; a receipt recorded as a bill (`correct()` on `document_kind`) whose total equals its items → an add leaves `total_minor`; a bill published directly with no reading and no flag (as a family copy is, `run_id` None) → an add leaves `total_minor`; a bill published with `run_id` None whose record carries `total_from_lines: True` → the column stores 0 and an add leaves `total_minor` (the R-5 guard, S-3); FR-01 refusals, each with a snapshot of `receipt_items`, `record_corrections`, `category_splits` and `receipts` unchanged: no description, "abc" and "1.234" as money, a negative line total, a line holder on a receipt, a quantity on a bill; **SC-06 (server)**: a rejected receipt, a receipt whose document has a newer version (set by SQL, as `tests/test_donate_from_review.py`'s earlier-version state test does) and a document in Trash (`Store.library_action(…, "trash")`) are refused with their messages; a return receipt's added line is negative and its split sums to the negative total; categories (D-7): an item you categorised before at that seller takes memory's category, a line on a dining receipt counting under one category takes the receipt's (source `receipt`), any other has none and its share counts under the receipt's category; **SC-08 (server)**: the same key posted twice → one row, one `added_line:<key>` row, the second answer's `correction_ids` empty; two threads (a `threading.Barrier`) calling `add_item` with one key → one row; two keys with identical lines → two rows; the history lists "Added line: Bag fee" with `undoable` true; after `Store(root)` is opened again the line is there with `added` true; the added row's `review_status` equals the receipt's (needs_review on the SC-03 receipt, verified on a confirmed one); Empty trash leaves no `receipt_items` row with the key and no `added_line:` correction, and `assert_ledger_healthy`; **SC-07**: a receipt recorded with `donation_fixtures.record_receipt` without its SANDWICH 4.50 line, the line added, `confirm`, `Donations.donate`, export → the zip's `answers.json` rows contain SANDWICH 4.50, `rows_state` fixed and complete, and `evals.graders.grade(answers, proposal.json)["rows"]["missing"] == 1`. Docs: docs/development.md 083 row; docs/money.md "Corrections" (Lines you add: receipts and bills), "Item categories and splits" and "Bills and their lines" (P4a) (P12). | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_migrations.py tests/test_bill_engine_record.py tests/test_bill_kinds.py tests/test_reread_links.py tests/test_record_history.py tests/test_planned_bugfixes.py tests/test_correction_preview.py tests/test_bills_ledger.py tests/test_trash.py tests/test_donations.py tests/test_statement_accounts.py tests/test_paystub_split.py tests/test_document_split.py` (the last three run 083's rewind helpers, R-1, about 95 s; SL-01 changes `bill_lines` and every publication's columns, so the bill reading files run whole; `test_bill_engine_record`, `test_bill_kinds`, `test_reread_links`: 199 passed in about 4 minutes at e492817, planner's run); then `bash -c 'grep -q "POST /api/receipts/{id}/items" docs/money.md && grep -q "added_lines" docs/development.md'` exits 0 (the schema map's 083 row names `added_lines`) |
| SL-02 | FR-01 (server: pay stubs), FR-03 (pay stubs); SC-04 (adding a pay line), SC-06 and SC-08 (server, pay stub) | SL-01 | `finance/ledger.py`: `add_pay_line` (P3, P5), `record()` pay lines' `added`, pay summaries in the history helper. `app/api.py`: `AddPayLineInput`, `POST /api/paystubs/{income_id}/lines`. `tests/test_add_missed_line.py`: a stub published like `test_correction_preview.py:208-214` with gross 52,000.00, net 40,000.00 and only its Regular pay line: its breakdown check doesn't match; add "Federal tax" (tax, 12,000.00, 12,000.00) → the check matches for this period and year to date, gross, net, taxes, deductions and the year-to-date columns unchanged, the line's category `other`, `Manager.paystub()` explains the taxes without error, the history lists "Added line: Federal tax"; refusals with an unchanged snapshot of `income_lines`, `record_corrections` and `income_records`: no description, bad money, group "bonus", neither amount; a rejected stub, a newer version and a stub whose document is in Trash refused, each with its message; one key twice → one line; sign rule (P2): a tax line typed "-12,000.00" is stored as 12,000.00 and the net check still matches, an earnings line typed "-50.00" stays negative; `tax_year.jobs` for the stub's year runs and counts the added tax line in no category's withholding (OD-6's default, pinned). Docs: docs/money.md "Corrections" (pay stub lines). | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_correction_preview.py tests/test_record_history.py tests/test_paystub_forms.py tests/test_bills_ledger.py`; then `grep -q "POST /api/paystubs/{id}/lines" docs/money.md` exits 0 |
| SL-03 | FR-02 (kept exactly once when read again), D-8; SC-01 (add and read again, server), SC-04 (read again) | SL-02 | `finance/ledger.py`: `_replace_items`, `publish_receipt` (`stored`, the OD-3 note, P4a after a reading), `guard_line_corrections` (`printed`), `apply_corrections`, `_set_line`, `_correct_item`, `_correct_item_field` (`AND added_key IS NULL`), `delete_item` (ordinals of read lines), `publish_income`, `income_line_keys`, `history()` position and pay line labels from read lines only, `recategorise_items` (P6, P7). `tests/test_add_missed_line.py`: **SC-01 (server)**: the SC-03 receipt with Bag fee added, published again from the same reading → Bag fee there once, after the read lines, `added` true, values unchanged, the chain's latest value equal to the row; a reading that finds one more line → the added line moves after it with its lots (an `inventory_lots` row inserted at its position), its `item_resolutions` row and your category; **SC-04 (read again)**: the SL-01 rent bill with the water line added (line holder kept) and the SL-02 stub with the tax line added, each read again → there once, and the bill's `total_minor` is again 1,488.42 (P4a after a reading) while the printed-new-charges bill's stays printed; a stale correction: price of read line 3 corrected, a reading of two lines, a line added (now position 3), read again → the added line's price unchanged and the stale `price:3` neither applied to it nor labelled with its name; a bill's stale `line_kind:3` likewise, and FR-119 still holds a read line's correction (`tests/test_bill_corrections.py` passes); pay stubs: a read "Bonus" corrected (`income_line:<key>:current`) and an added "Bonus" in the same group, read again → the correction stays on the read Bonus only; a deleted read line stays deleted with an added line present; a record you confirmed, read again → nothing changes; **OD-3**: a reading that now finds "STORE BAG FEE 0.50", a line the reading before didn't find → both lines, the receipt in To check with the note; a reading whose only 0.50 line is one it found before → no note; the same for a pay stub (group and this period); **A kind correction after a reading (S-3)**: a flag-1 bill whose `document_kind` correction to receipt stands, a line added, read again → `total_minor` unchanged by the added line; **A corrected total after a reading (R-4)**: a bill with `total_from_lines` 1 whose New charges you corrected, a line added, read again → `total_minor` stays your corrected value; **P4a after a reading**: the SL-01 bill printing New charges 1,488.42 with both lines read and "Late fee 25.00" added, read again → `total_minor` stays 1,488.42 and `total_from_lines` 0 (the reading's own flag, not a saved header, which isn't there yet during publication). Docs: docs/money.md "Reading a statement or receipt again" (A line you added). | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_planned_bugfixes.py tests/test_correction_preview.py tests/test_record_history.py tests/test_items.py tests/test_paystub_split.py tests/test_dining_receipts.py tests/test_receipt_kinds.py tests/test_paystub_engine_record.py tests/test_reread_links.py`; then `grep -q "A line you added" docs/money.md` exits 0 |
| SL-04 | FR-02 (changes, removal, Undo, history); SC-01 (Undo, server), SC-05 | SL-03 | `finance/ledger.py`: `correct_item_fields`, `correct_line`, `delete_item`, `correct_income_line` redirect added rows (P6); `remove_pay_line`; the `undo_corrections` branch. `app/api.py`: `DELETE /api/paystubs/{income_id}/lines/{position}`. `tests/test_add_missed_line.py`: **SC-05**: the added Bag fee's price corrected to 0.75 through `PATCH …/items/{position}` → one `added_line:` row, the row 0.75, no `price:<n>` correction for the receipt; read again → 0.75 kept; Delete → the row gone, no `deleted_receipt_items` row, its lot detached, history "Removed line: Bag fee"; read again → not back; **SC-01 (Undo)**: added, read again, Undo of the add (its id from the history) → the row gone, an undo row with reason "Undid a change", history "Removed line: Bag fee"; Undo of a removal → the line back last with memory's category; Undo of a change → the earlier values; Undo of the add after a change → refused ("changed again since"); after every Undo the Undo row's `previous` equals the row before it and its `value` the row after it (P6); Undo of a removal on a rejected receipt, on an earlier version and in Trash → 400 with P3's messages and nothing written; on the SL-01 rent bill (P4a): the added water line's price corrected to 40.00 → `total_minor` 1,490.00, Undo of that change → 1,488.42, then Delete of the line → 1,450.00 (Undo of the add is refused once a change follows it, P6), and on a second added line never changed, Undo of the add → the total back by its amount, each with the split summing to the total (S-2); a bill whose total is negative (a credit bill) with a line added at 5.00, removed, and the removal undone → the line comes back as +5.00, not -5.00 (R-3); a bill's added line: Type through `PATCH …/lines/{position}` and Person through `correct_line(…, "member", …)` → chain versions, no `line_kind:<n>`/`member:<n>` rows; a pay line: Correct this period → a chain version; Remove → gone; Remove of a read line → 400; a pay line's Correct typed "-100.00" on an added tax line stores 100.00; Undo writes back only what the change changed: a bill line's Type changed, then its `member_id` set by SQL as family routing does, then the Type change undone → the Type back and `member_id` untouched; a stale `price:3` correction (a read line's, from before a reading dropped that line) survives Delete of the added line now at position 3; after every step the chain's latest value equals the row and the record's printed columns are unchanged; another receipt's rows and corrections are unchanged (snapshot). Docs: docs/money.md "Corrections" (changes, removal, Undo, what re-runs); docs/open-work.md entries (P12). | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_add_missed_line.py tests/test_planned_bugfixes.py tests/test_bills_ledger.py tests/test_bill_corrections.py tests/test_record_history.py tests/test_correction_preview.py tests/test_paystub_forms.py tests/test_bill_kinds.py`; then `bash -c 'grep -q "Removed line" docs/money.md && grep -q "added_line:" docs/money.md'` exits 0 |
| SL-05 | FR-01 – FR-02 on the page, FR-05; SC-01, SC-02, SC-04, SC-05, SC-06, SC-08 (page) | SL-04 | `ui-ux-pro-max` first (P11). `static/document_v2.js` (Add a line, the form, the toast, `doc2History`'s `onUndo`, re-check in `doc2Steps`), `static/receipt.js` (the mark in `receiptCell`, `billLines`, `paystubBreakdown`; Remove on an added pay line; the control under a stub with no lines), `static/trace.js` (`historyList` `onUndo` and the added-line rendering), `static/style.css` (tokens only), `design-system/home-manager/pages/document.md`, docs/ui.md "The document page". New `tests/test_add_missed_line_browser.py` (`document_server` with a seed using `donation_fixtures.record_receipt` for a receipt missing a 0.50 line, a confirmed receipt, a rejected receipt, an earlier version made as `record_receipt(…, rewritten=True)`, `seed_documents.seed_bill` and `seed_documents.seed_paystub`): **SC-02**: on the confirmed receipt `#doc2-add-line` is hidden, Correct… shows it, adding Bag fee 0.50 shows a `tr[data-added]` row with "Added by you" and the database has one added row; **SC-01**: on the receipt missing a line, Add a line → the row marked; the History tab lists "Added line: Bag fee"; read again server-side through the manager with the same stubbed answers and reload → the line once; History **Undo** → the row gone and an undo entry listed; **SC-04**: a bill line with a line holder and a pay stub line (group Taxes, this period, year to date) added, each marked; **SC-05**: the added line's price corrected from its row's Correct, then Delete (asks; Cancel keeps it) → gone, history shows the removal; an added pay line's Remove asks first; **SC-06**: no `#doc2-add-line` on the rejected receipt (also with nothing to open) and on the earlier version; **FR-01 on a confirmed pay stub**: `#doc2-add-line` hidden until Correct… opens, shown after, and a read pay line's open Correct form stays open (its button still `aria-expanded="true"`) when Correct… closes; History Undo on a confirmed receipt asks first (Cancel changes nothing); **SC-08**: Save double-clicked → one row in the database; a 400 (no description) keeps the form, its values and shows the message; Esc closes the form and focuses Add a line; Confirm still ends above 768 at 1366×768 with Correct… and the form open; no horizontal scroll at 390, 768 and 1440 with the form open; no page errors. | `.venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py tests/test_donate_from_viewer_browser.py tests/test_record_components_browser.py "tests/test_bill_kinds_browser.py::test_sc46_sc46e_phone_the_rows_under_a_bills_lines"` (`test_record_components_browser.py` mounts `confirmCorrect`'s Undo toast and `historyList`, which SL-05 changes; 3 passed at e492817); then `bash -c 'grep -q "Add a line" docs/ui.md && grep -q "Added by you" docs/ui.md && git diff -U0 e492817 -- docs > /tmp/aml-docs.diff && ! grep -qE "^-#{1,4} " /tmp/aml-docs.diff'` exits 0 (no heading removed or renamed) |

## Final verification
Once, after SL-05:
1. **Full suite:** `.venv/bin/python -m pytest -q -p no:cacheprovider -rfE 2>&1 | tee /tmp/aml-full.txt`, then
   `grep -E '^(FAILED|ERROR) ' /tmp/aml-full.txt | awk '{print $2}' | sort -u > /tmp/aml-failing.txt; comm -23 /tmp/aml-failing.txt
   <(sort -u plans/receipt-layout-eval/baseline-failures.txt)` must print nothing: every failing or erroring id is one of the 67
   baseline ids (the suite at 32c33ca matches them; e492817 changed only progress.yaml). None is in an area this feature touches
   (agent tools, tax engines, worksheets, tax traces, the CPA pack's one). About 50 minutes.
2. **Browser tests this feature touches:** `.venv/bin/python -m pytest -q -p no:cacheprovider -rfE --browser
   tests/test_add_missed_line_browser.py tests/test_document_v2_browser.py tests/test_receipt_items_browser.py
   tests/test_donate_from_viewer_browser.py tests/test_bill_kinds_browser.py tests/test_record_components_browser.py
   tests/test_planned_bugfixes_browser.py`: all pass except three that fail at e492817 and must still fail only there:
   `test_bill_kinds_browser.py::test_sc48_a_rent_bills_page_its_lines_and_its_kind` at its step 8 (the Documents list);
   `test_planned_bugfixes_browser.py::test_receipt_money_item_price_undo_and_pay_period` at its first click (`:31`, the field
   Correct buttons a receipt hides until Correct… is open since 38b0893); and
   `test_planned_bugfixes_browser.py::test_idle_badge_read_filter_and_record_selected` at `:109` (the Records table's rows). The opt-in `tests/test_records_v2_browser.py::test_records_v2_filters_strip_read_all_and_trash`
   and `tests/test_browser.py::test_real_browser_configures_scans_and_inspects_versions` fail before this work and are not counted.
3. `.venv/bin/python -m ruff check src tests evals scripts`: only the two known findings. `.venv/bin/python -m mypy`: only the 13
   known errors in `core/paths.py`, `finance/pdf_import.py`, `finance/statement_rows.py`.

## Requirements & scenarios coverage matrix
| FR | Slices | Tests |
|---|---|---|
| FR-01 | SL-01, SL-02, SL-05 | Add for each type; refusals (no description, bad money, unknown group, misplaced field); rejected, earlier version, Trash; SC-02, SC-06 on the page; money exact (minor units compared) |
| FR-02 | SL-01 (chain, history), SL-03 (read again), SL-04 (changes, removal, Undo), SL-05 | SC-01, SC-04, SC-05; chain = row invariant; stale position corrections never land on an added line |
| FR-03 | SL-01, SL-02, SL-03, SL-04 | SC-03 with the price-correction parity; bill Charge lines and Not accounted for; a bill that counts its lines' sum follows the added line through add, change, Undo and a reading, and a printed or corrected total doesn't (P4a, OD-9); pay stub net check and sign rule; printed columns unchanged at every step; trace input `manual` |
| FR-04 | SL-01 | SC-07 (export, grader missing 1) |
| FR-05 | SL-01 – SL-05 | grep checks per slice; no heading removed |
| Invariants | all | printed amounts compared before/after; nothing sent anywhere (no network or model call in any path); history kept (every add, change, removal and Undo is a correction with actor and time); Trash/Empty trash (SL-01) |
| Errors | SL-01 – SL-04 | invalid input writes nothing (snapshots); double submit (SC-08); read again exactly once; restart (store reopened) |

| SC | Test |
|---|---|
| SC-01 | `test_add_missed_line.py` (SL-03 add and read again, SL-04 Undo); `test_add_missed_line_browser.py` |
| SC-02 | `test_add_missed_line_browser.py` |
| SC-03 | `test_add_missed_line.py` (SL-01) |
| SC-04 | `test_add_missed_line.py` (SL-01 bill add, SL-02 pay line add, SL-03 read again); `test_add_missed_line_browser.py` |
| SC-05 | `test_add_missed_line.py` (SL-04); `test_add_missed_line_browser.py` |
| SC-06 | `test_add_missed_line.py` (SL-01, SL-02 server refusals); `test_add_missed_line_browser.py` |
| SC-07 | `test_add_missed_line.py` (SL-01) |
| SC-08 | `test_add_missed_line.py` (SL-01, SL-02: same key, two threads, two keys); `test_add_missed_line_browser.py` (double click) |

## Test environments, data, stubs for nondeterministic components, final-state oracle
- **Environment:** Linux, `.venv/bin/python` (Python 3.13). Browser tests are opt-in (`--browser`), drive Edge headless
  (`/usr/bin/microsoft-edge`) and start the app on a free loopback port.
- **Data:** synthetic only: records published directly from dicts (`itemised_receipt`-style receipts, `test_bills_ledger`
  bills, `publish_income` stubs) where a reading's details don't matter, and documents drawn and read by the fake model server
  (`tests/model_server.py`, `read_bill` with `bill_kinds_fixtures`, `donation_fixtures`, `seed_documents`) where they do. No live
  model, no network, nothing under P:\ or %LOCALAPPDATA%; never P:\EvalCorpus (SC-07 grades a bundle the test exports itself).
- **Nondeterminism:** none. "Read again" is a second stubbed reading or a second direct publication of the same record. Keys are
  fixed strings in server tests; the page makes its own.
- **Unit vs integration vs UI:** migration test on an in-memory database; ledger and API tests on a real library (`app_client`,
  `Store`); page tests through Edge.
- **Final-state oracle (independent of the code under test):** SQL reads of `receipt_items` / `income_lines` (`added_key`,
  position, amounts in minor units), `record_corrections` (field, value JSON parsed with `json.loads`, previous, reason, actor),
  `category_splits` (sum equals the receipt's total; a row carries the added item's id), `receipts` / `income_records` printed
  columns before and after, `review_events` counts, `inventory_lots.position`, `deleted_receipt_items`; the donation zip opened
  with `zipfile`; `assert_ledger_healthy`; for the page, the selectors above and a fresh SQL read.

## Risks, unresolved decisions, alternatives
**Spec gaps found (resolved in this plan, worth the user's eye):**
- **"With Undo" in the history isn't today's page.** Corrections are undoable through the API, but the page offers Undo only as
  the toast right after a save; the History tab has no Undo. SC-01's Undo after a reading again needs one, so the History tab
  gains Undo for an added line's entries (OD-1).
- **A price correction doesn't clear the reading's warnings.** U2's answer is that only the splits are stored again; the
  "Item line totals … do not equal the subtotal" warning stays after a price correction today, so it stays after an added
  line too (spec: "exactly the same ones"). FR-03's cleared warnings are the live ones (P4, OD-4).
- **Read pay lines can't be removed today**, so "removed like a read line" has no pay stub model; an added pay line gets Remove
  (OD-2).
- **A read line's category falls back to the model's suggestion**; an added line has none without a model call (OD-7).
- **Receipts' row edits always wait for Correct…**, not only on a confirmed record (docs/ui.md "The document page"), so Add a
  line does too on every receipt and bill; pay stubs follow the spec's confirmed-only rule (P11, OD-8).
- **A bill's counted total isn't always printed.** The spec lists "total" among the printed amounts an added line never changes,
  but a bill that prints no new charges counts its lines' sum; keeping that sum while a line is added would take the line's
  money from the other lines (P4a, OD-9).

**Decisions (settled with the user, 2026-11-28: "i accept all defaults"):** OD-1 – OD-9 take the defaults below; the slices
are built to them.
- OD-1 **Undo in the History tab.** Default: an added line's own entries (added, changed, removed) show **Undo** while they are
  the latest for that line, on the latest version and not on a rejected record; on a record you confirmed it asks first, since
  the History tab has no Correct… to open; other entries stay as they are, and Undo for every correction there goes to
  docs/open-work.md. Alternative: no History Undo; only the toast right after the add, and Delete or Remove later.
- OD-2 **Removing an added pay stub line.** Default: an added pay line has **Remove** (asks first); read pay lines still can't be
  removed. Alternative: only Undo from the History tab takes it off (impossible once it was changed).
- OD-3 **A later reading that also reads a line you added** (a line it newly finds with the same amount). Default: both stay
  and the record goes back to To check with "This reading now finds STORE BAG FEE (0.50 USD), the same amount as Bag fee, a
  line you added. If it's the same line, remove yours." (P7). Alternative: keep both silently; or match on description too
  (rarely fires, since typed and printed descriptions differ).
- OD-4 **The reading's "Item line totals … do not equal the subtotal" warning after the missing line is added.** Default: it
  stays until you Confirm, exactly as after a price correction today (the spec's U2); re-checking it when lines change goes to
  docs/open-work.md. Alternative: re-check that warning after any added line or price correction (changes price corrections
  too).
- OD-5 **Money-off lines.** Default: amounts are entered positive, as a price correction is; a receipt line takes the
  receipt's direction (negative on a return) and a bill line is a charge, as a reading stores a line that isn't a credit, so a
  missed coupon or credit can't be added as money off yet (docs/open-work.md). Alternative: accept a leading minus on receipt
  and bill lines.
- OD-6 **A pay stub line's category.** Default: `other` (FR-01 asks for description, group and amounts only; the pay table
  doesn't show a category, and nothing names one from the words without the model). The line counts in its group's totals and
  the net-pay check, but an added tax line isn't counted as federal, state or Medicare withholding in "How your taxes were
  figured" or in the tax-year projection, and an added pre-tax line doesn't lower FICA wages or count toward the HSA limit
  (P5). Alternative: a Category select in the pay stub form (the categories a reading uses, `PAY_CATEGORIES`), beyond FR-01's
  listed fields.
- OD-7 **An added receipt line's category when you never categorised that item at that seller.** Default: none; it counts under
  the receipt's category and you choose one in its row (no model call). Alternative: ask the local model in the background, as a
  reading does (nondeterministic, outside the spec).
- OD-8 **Add a line on a receipt or bill you haven't confirmed.** Default: behind Correct…, like every receipt row edit today
  (docs/ui.md "The document page"), so one rule covers the whole Items section. Alternative: shown directly on a receipt or
  bill waiting in To check, and behind Correct… only once you confirm it (the spec's wording read literally).
- OD-9 **A bill that prints no new charges counts its lines' sum. Should an added line change what it counts?** Default: yes
  (P4a). Its total was never printed (docs/money.md "Bills and their lines": "the lines' sum counts"), so it follows an added
  line, its change, removal and Undo, and the reading after; a bill that prints its new charges, a worked-out or corrected
  total, and a bill whose total already differs from its lines keep theirs. It acts only on the reading's own record that it
  counted the lines' sum (`total_from_lines`, P1), so a bill recorded before this release keeps its total until it is read
  again. A price correction of a read line still doesn't move it (today's behavior; docs/open-work.md). Alternative: keep the total as read, as a price correction does, so the
  added line's money is taken from the other lines' shares until you correct New charges.

**Risks:**
- **Two keys for line corrections.** Read lines keep their position keys; added lines use their own. The guards (P6, P7) are
  small but spread over eight functions; SL-03 and SL-04 test each crossing (stale price, line kind, pay line key, Undo) and the
  existing re-read and correction suites run in those slices.
- **Item dicts gain `added`.** A test comparing a whole item or pay line dict would change; the full suite shows any.
- **Category drift.** An added line without memory's category counts under the receipt's category until you choose one;
  documented (P5).
- **Pay line category `other`.** Withholding explanations and the tax-year projection's withheld amounts ignore an added tax
  line (OD-6); documented in docs/money.md and docs/open-work.md, and pinned by an SL-02 test so a later change is deliberate.
- **A bill's lines' sum (P4a).** A new stored write on bills; wrong conditions would move a printed total. It acts only on the
  reading's own evidence (`total_from_lines`, set in the one branch that counts the lines' sum) plus the correction rule the
  donation code already uses, and SL-01, SL-03 and SL-04 test the printed (also equal to the lines), corrected, recorded-as-a-bill,
  no-reading and differing cases as well as the following one. Linked payments aren't re-matched (a bill's payment links don't
  follow its total today, `publish_receipt` `:824-829`).
- **Pay line signs.** An added pay line follows the reading's sign rule (P2) while a read pay line's correction keeps today's
  "as entered"; the two differ only for a negative deduction or tax typed by hand. Documented in docs/money.md "Corrections".
- **A document split or merged later** (migration 080's paths) makes new records; lines added to the old record stay with it,
  like every other correction.
- **Positions after Undo.** A removed line put back by Undo goes last, not to its first place among added lines; documented.
- **Pre-existing browser failures.** `test_bill_kinds_browser.py::test_sc48_…` fails at e492817 at the Documents list, and both
  tests of `test_planned_bugfixes_browser.py` fail before reaching anything this feature changes (planner's run, 2026-11-28);
  SL-05 runs `test_bill_kinds_browser.py`'s other test and not that file, and the final verification names all three.

**Alternatives rejected:**
- An `added_lines` table holding the line beside its row: two sources of truth to keep equal, and every reader would still need
  the row.
- Keeping added lines' corrections under printed positions: they would land on read lines after any reading that changes the
  line count (P2).
- Positions far above the read lines (e.g. from 1000): still positions, unreadable, and `item_keys`, lots and the 200-row page
  limit would meet them.
- `record_type='receipt_item'` for the chain: five parsers expect `<name>:<int>` there.
- Re-creating added rows from the chain after each reading: loses the id, identification, tags and lots each time.
- Deduplicating repeated Adds by content and time: would refuse two real identical lines and miss a slow retry.
- Matching an added line to a reading's line and merging them: a description typed by a person rarely equals the printed one,
  and two equal lines are common (OD-3 asks instead).
