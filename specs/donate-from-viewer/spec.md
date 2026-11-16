# Donate from the document page
Feature: donate-from-viewer

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

## Goal / users / scope / non-goals

**Goal.** A person who already reviewed their receipts, bills and pay stubs in the app can donate them without checking
every field again. The document page gets a **Donate** button that builds the donation's answers from what the library
already knows: which values the person corrected by hand, and whether the person (not the app) reviewed the record.
The Donate documents page also gets a sidebar link. Adding a line the model missed is its own feature,
`specs/add-missed-line/spec.md`, planned after this one.

**Users.** The library owner donating their own documents to the eval corpus (docs/evals.md "Donating documents"), and
friends and family donating theirs.

**In scope.**
- A sidebar link to Donate documents.
- A Donate button on the document page of a recorded receipt, bill or pay stub.
- Answers built automatically from the record's review state, its corrections and its current values.
- Rows (receipt and bill items, pay stub lines) built the same way.
- Records the app verified automatically: no field is called correct; the person is offered the existing per-field check.
- Bulk donation from the Donate page, one action per file type and one for all (FR-12).
- The existing donation page, its export, redaction and donor ID keep working; donations built from a review show
  there like any finished check.

**Non-goals.**
- Statements (bank and card). They keep the existing per-field check only; Donate for statements is recorded in
  docs/open-work.md (decision D-3).
- Any change to what a donation exports beyond one per-case label (FR-11), to `core/answers.py`'s answers format, to
  intake's grading, or to the eval suite.
- Uploading or sending anything: the export stays a zip saved in the library, sent by hand.
- Changing how records are reviewed or corrected, including adding lines (`specs/add-missed-line`).

## Existing behavior (verified paths, assumptions, unknowns)

Verified:
- **No sidebar link.** `index.html` has no `#/donate` link in either nav; docs/ui.md "Navigation" says "Donate has no
  sidebar link; it's Settings › Donate, and `#/donate` still works". Settings › Donate (`#donate-settings-panel`) shows the
  ready count and a link (`app.js` `loadDonateSettings`).
- **Donation checks.** `documents/donations.py` `Donations`:
  - `candidates()` lists up to 200 extracted receipts, statements and pay stubs with a PNG, JPEG or PDF original.
  - `proposal()` refuses imported rows, missing or failed readings, trashed documents, non-PNG/JPEG/PDF files,
    combined images and files with several receipts (segments).
  - `start()` creates a `draft` check: the proposal is the model's normalized reading (`proposal_json`), and the answers
    start **unchecked**, prefilled from the proposal with only merchant/provider/payer and dates overlaid from the record.
  - `save(..., finish=True)` sets status `checked`, refusing a check with no field or rows marked.
  - `export()` takes 1–200 `checked` checks and writes `cases/<id>/original.*`, `answers.json`, `proposal.json` and a
    `manifest.json` (per case: document type, source kind, redacted, pages, extraction version, home currency, answers format).
- **Table.** `donation_checks` (migration 057; 080 also touches it): one row per (record_type, record_id, blob_hash),
  status `draft|checked`, `answers_json`, `proposal_json`, `redactions_json`.
- **Answers format.** `core/answers.py`: per critical field (`CRITICAL[kind]`) a value and a state
  `correct|fixed|unchecked`; rows (`ROWS[kind]` columns), `rows_state`, `rows_complete`. Unchecked fields are never graded.
  Receipts and bills: items (description, line total, plus line holder for bills); pay stubs: lines (description, group,
  current, YTD).
- **Review state.** Receipts (bills are receipts with `document_kind='bill'`) and income records carry `review_status`
  and `review_source`. `Ledger.review()` (`finance/ledger.py`) sets `review_source='user'`; readings and automatic
  verification set `'automatic'`.
- **Corrections.** `record_corrections` keeps every hand edit with `field`, `value`, `previous`, `actor`, `reason`. Receipt
  fields: `CORRECTABLE["receipt"]` (merchant, purchase date, subtotal, tax, tip, total, bill dates, amount due, ...); pay
  stub fields: `CORRECTABLE["income_record"]`. Item edits are kept by printed position (`ITEM_FIELDS`, `correct_item`,
  `correct_item_fields`), bill line edits by `LINE_FIELDS`, pay stub line edits by `income_line:` fields
  (`correct_income_line`). Undo writes another correction.
- **Rows can be removed but not added** today. `Ledger.delete_item` removes a receipt line (remembered in
  `deleted_receipt_items`). Adding a missed line is `specs/add-missed-line`.
- **Rows are graded as a multiset** (`evals/graders.py` header and `match_rows`), so a row's position in the list does not
  affect grading.
- **File type is already a stratum.** Each donated case carries `source_kind` (`phone_photo`, `scan`, `native_pdf`,
  `image_pdf`), intake stores it, and the corpus report and `summary.json` break every candidate down by it
  (`evals/report.py` strata: document type, source kind, pages, tag). Format runs are candidates (`<model>@<format>`),
  so the report already shows each reading format per file type. `start()` decides the source kind: PDF pages all read
  from embedded text are `native_pdf`, other PDFs `image_pdf`, an image with an EXIF orientation `phone_photo`, any other
  image `scan`. The check view lets the person change it (`save(source_kind=...)`).
- **"Count it" no longer exists.** The record's decision is **Confirm / Reject / Correct…** (`document_v2.js`); docs/evals.md
  "Why review data isn't ground truth" still uses the old name.
- **The document page** (`document_v2.js`, docs/ui.md "The document page") has a record header whose decision is
  **Confirm / Reject / Correct…**.

Assumptions:
- A1. "The person reviewed it" means `review_status='verified'` and `review_source='user'`, which **Confirm** sets (on the
  document page or in To check). Confirm accepts the whole record at once, so it can't prove each field was looked at
  (docs/evals.md "Why review data isn't ground truth"). Decision D-6 covers this; FR-11 labels these cases so the
  collector can see it.
- A2. Currency is not hand-correctable on receipts. On a reviewed record, the current currency counts as reviewed.

Unknowns (resolve during planning, from the code):
- U1. Whether every value in `CRITICAL[kind]` has a current-record column to compare against: for example, a pay stub's
  `taxes_minor` and `deductions_minor`, or a bill's `total_minor` versus its new charges. A critical field with no
  current value is left **unchecked**, never guessed.
- U2. How a record's current rows map onto `ROWS[kind]` columns, for example a bill's `line_holder` and a pay stub's
  `line_group`.

## Functional requirements

| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | The sidebar's System group has a **Donate** link to `#/donate`, with an id, `data-route="donate"` and an icon, like every `.nav-link`. It is hidden where the page is unavailable: a shared library and the family view. Settings › Donate stays. | The link is visible in an own library and absent in a shared library and in the family view. Clicking it opens Donate documents with the link marked current. The narrow top-bar menu shows it in the same order. docs/ui.md "Navigation" no longer says Donate has no sidebar link. |
| FR-02 | The document page of a recorded receipt, bill or pay stub shows a **Donate** action when the record can be donated (the `proposal()` rules), the person is viewing its latest version, and the library is their own. Otherwise there is no Donate action. | It is shown on a donatable record. It is absent on: unrecorded or rejected records; an earlier version; a statement; a combined-image document; a file with several receipts; a non-PNG/JPEG/PDF original; a shared library. |
| FR-03 | **A record the person reviewed** (A1). Donate builds a finished donation check with no further steps. Each critical field's answer is the record's **current** value. Its state is **fixed** when that value differs from the model's proposal and **correct** when it equals it. A critical field with no current value to compare (U1) is **unchecked**. | For a reviewed receipt whose total was corrected from 12.49 to 12.99 and whose other fields are untouched: total is `fixed` 12.99; merchant, date, subtotal, tax, tip and currency are `correct` with the proposal's values; the check's status is `checked`. |
| FR-04 | **Rows of a reviewed record.** The rows are the record's current rows, after hand edits and deletions (and lines the person added, once `specs/add-missed-line` exists), mapped to `ROWS[kind]` columns. `rows_state` is **fixed** when they differ from the proposal's rows as a multiset, else **correct**. `rows_complete` is **true**: the person's review covers the line list (D-2). | A reviewed receipt with one item price corrected and one item deleted donates that list with `rows_state=fixed` and `rows_complete=true`. An untouched reviewed receipt donates the proposal's rows with `rows_state=correct` and `rows_complete=true`. |
| FR-05 | **A record the person did not review** (`review_source` not `user`, or not `verified`). Only fields with a standing hand correction are **fixed**, with the corrected value; every other field and the rows are **unchecked**. If no field is fixed, there is nothing to grade: instead of Donate, the page offers **Check and donate**, which opens the existing per-field check for that record (`#/donate`, its check view). | An automatically verified receipt with no corrections shows Check and donate, not Donate. One with a corrected merchant donates merchant `fixed` and everything else `unchecked`. No field of an unreviewed record is ever `correct`. |
| FR-06 | Donate never changes the record, its review state, corrections, filing or ledger. It writes only its donation check (and the check's page images, as `start()` does today). | Before and after Donate, the record's row, its `record_corrections`, its `review_events` and the ledger totals are identical. |
| FR-07 | **After Donate, the page shows the record's donation state:** "In your donation" with **Remove** (deletes the check) and **Open** (the check's view, for redaction or edits). A check the person started or finished by hand on the Donate page is never overwritten: Donate on such a record opens that check instead. | Donate twice leaves one check. Remove deletes it, and the page offers Donate again. A record with a manual draft check shows **Open check**, not Donate. |
| FR-08 | **A check built from a review stays current.** Its answers are rebuilt from the record when the person opens it and again at export. If the record is no longer donatable or no longer reviewed by the person at export, export refuses with a message naming it, and nothing is written. If the person edits a built check's answers on the Donate page, it becomes a manual check (FR-07) and is no longer rebuilt. | A record corrected after Donate exports with the new value. A record rejected after Donate makes export refuse, naming that document, with no zip written. |
| FR-09 | **Redaction stays available.** A built check can be opened to black out areas before export, as today. Adding or removing boxes does not change its answers and does not turn it into a manual check. | Boxes drawn on a built check are burned into its exported original; its answers still rebuild per FR-08. |
| FR-10 | **The Donate page lists built checks** in "Ready to donate" with the existing ones, labelled "From your review" or "Checked here". Export, donor ID and the 200-case limit are unchanged. | A built check and a manual check export together in one zip. |
| FR-11 | **The export labels how each case's answers were made.** `manifest.json` gains, per case, `answers_from`: `review` (built from the person's review, A1) or `check` (checked field by field). `evals/intake.py` accepts bundles with and without it and shows it in `list`. Nothing else in the bundle changes. | A bundle with one of each lists `answers_from` for both cases. An older bundle without it still intakes, shown as `check`. The intake tests pass. |
| FR-12 | **Bulk donation by file type.** The Donate page shows the records the person reviewed that can be donated and have no check yet, counted by file type: phone photos, scans, scanned PDFs and PDFs with text (the `source_kind` `start()` decides). Each file type has its own **Add** action, and **Add all** adds every type. Each builds checks as FR-03 and FR-04 do and reports how many it added. Running it again adds nothing new. Records the app verified automatically are not added in bulk; their count is shown with a pointer to Check and donate. | With 3 reviewed photos, 2 reviewed text PDFs and 1 automatically verified photo: the panel shows photos 3, PDFs with text 2, and "1 not reviewed by you". Add on photos adds 3; Add all then adds 2; a second Add all adds 0. |
| FR-13 | **File type stays visible.** Each check in "Ready to donate" shows its file type, and opening it lets the person change it, as the check view does today. The export carries it as `source_kind` (unchanged), so the corpus report's per-file-type breakdown, which already exists, covers donated cases. | The list shows each check's file type; changing a check's file type changes its manifest `source_kind`. |
| FR-14 | **Docs.** docs/evals.md "Donating documents" describes Donate from the document page, which states come from the review, why an unreviewed record has no correct fields, and `answers_from`. docs/ui.md describes the sidebar link, the document page's Donate action and the bulk panel. docs/evals.md replaces the old "Count it" name with Confirm. docs/open-work.md gains "Donate statements from the document page". | All updated; headings cited by code comments unchanged. |

## Invariants, privacy, security and data retention
- **Nothing leaves the machine.** Donate writes inside the library (`Donations/`), as the existing check does. The app
  makes no network request for donation, and export stays a zip the person sends by hand.
- **An unreviewed value is never "correct".** Only a person's review (A1) or a person's hand correction can make a
  field graded. This keeps the eval from grading the model against its own unreviewed output.
- **Donation is read-only for the ledger** (FR-06).
- **The shared-library rule stays.** Donation is unavailable in a shared library, as today.
- **Retention.** Removing a donation, or the record's document going to Trash, deletes its check and page images as
  today. Exported zips are the person's files.

## Errors, recovery, duplicates, restart behavior
- **Not donatable.** The `proposal()` refusals keep their messages. The page shows no Donate action for those records (FR-02).
- **Donate fails partway** (for example, page image preparation fails): no check remains, as `start()` already deletes
  it. The page shows the error with Try again.
- **Double click or a repeated request:** one check per record and file version (the existing UNIQUE key). A second
  Donate returns the existing check.
- **The record changes after Donate:** FR-08 rebuilds the answers. Trash or reject before export: export refuses (FR-08).
- **Restart:** checks are rows in the library database, so they survive a restart unchanged.

## Nondeterministic outputs and how they are verified
None at donation time: answers are built from stored values. Tests use synthetic records recorded from stubbed readings
(the existing `tests/seed_documents.py` / fixture pattern), never a live model.

## Scenarios
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01 | Own library | Load the app; click Donate in the sidebar | `#/donate` opens; the link is current. In a shared library and in the family view, the link is absent. |
| SC-02 | FR-02, FR-03, FR-06, FR-10 | Synthetic receipt recorded, total corrected 12.49 → 12.99, confirmed by the person | Open its document page; click Donate | One `checked` check: total `fixed` 12.99, other critical fields `correct`. The record, its corrections and review events are unchanged. Donate documents lists it as "From your review". |
| SC-03 | FR-04 | Reviewed receipt with an item's price corrected and one item deleted | Donate | Rows are the current list (corrected price, without the deleted line), `rows_state=fixed`, `rows_complete=true` |
| SC-04 | FR-05 | Automatically verified receipt with no corrections | Open its page | No Donate; **Check and donate** opens the existing check view for that record. No check is created until the person acts there. |
| SC-05 | FR-05 | Unreviewed receipt with a corrected merchant | Donate | Merchant `fixed`; every other field and the rows `unchecked` |
| SC-06 | FR-03, FR-04 | Reviewed pay stub with a corrected net pay and a corrected line's current amount | Donate | Net pay `fixed`, other mapped fields `correct`, any unmappable field `unchecked` (U1), lines `fixed` |
| SC-07 | FR-07 | Record with a manual draft check from the Donate page | Open its page | **Open check**, not Donate; the draft is unchanged |
| SC-08 | FR-07 | Donated record | Click Remove, then Donate again | The check is deleted, then recreated; never two checks |
| SC-09 | FR-08 | Donated reviewed receipt | Correct its tax afterwards; export | The zip's answers.json has the new tax as `fixed` (or `correct` if it now equals the proposal) |
| SC-10 | FR-08 | Donated receipt, then rejected | Export it with another | Refused, naming the rejected document; no zip written |
| SC-11 | FR-09 | Built check | Open it, black out an area, export | The exported original has the box burned in; answers are unchanged and still rebuilt |
| SC-12 | FR-11 | One built and one manual check | Export; `python -m evals.intake add` and `list` on a synthetic corpus | Manifest cases carry `review` and `check`; intake lists both. An older bundle without the key intakes as `check`. |
| SC-13 | FR-02 | Statement; combined-image receipt; file with several receipts; earlier version | Open each page | No Donate action on any of them |
| SC-14 | FR-06 | Any donated record | Compare ledger totals, review counts and the record before and after Donate, Remove and export | Identical |
| SC-15 | FR-12 | 3 reviewed photos, 2 reviewed text PDFs, 1 automatically verified photo | Open the Donate page; Add photos; Add all; Add all again | Counts 3, 2 and "1 not reviewed by you"; adds 3, then 2, then 0 |
| SC-16 | FR-13 | A built check detected as `scan` | Change its file type to phone photo; export | Manifest `source_kind` is `phone_photo` |

## Out of scope / product decisions requiring approval

Decided with the user (2026-11-16):
- **D-0.** The sidebar gets a Donate link.
- **D-1.** Untouched fields on a record the person reviewed count as **correct**; hand-edited fields as **fixed**.
  Records the app verified automatically get no correct fields, and the person is offered **Check and donate**.
- **D-2.** A reviewed record's line list is complete (`rows_complete=true`). Adding a missed line is its own feature,
  `specs/add-missed-line`, planned after this one.
- **D-3.** Statements stay out of this feature; Donate for statements goes into docs/open-work.md.
- **D-4.** Bulk donation is included.
- **D-5.** Bulk donation covers every file type, with an Add per file type and an Add all (FR-12). The donation's file
  type is the stratum the eval report already breaks results down by, so per-file-type results need no new eval work
  (FR-13).
- **D-6.** Confirm counts as the person's review (A1): a confirmed record's untouched fields are **correct**, and its
  cases are labelled `answers_from: review` (FR-11) so the collector can tell them apart from field-by-field checks.
- **Split.** The first draft held 18 requirements, including adding a missed line. That part is now
  `specs/add-missed-line/spec.md` (its decisions D-7 and D-8 moved with it).

Rejected candidates: none.
