# Receipt tax answers in donations — implementation plan
Spec: specs/receipt-tax-answers/spec.md
Spec sha256: 1c824c719a1ba7772612eae80674a97be33e14076952bb9dd19180244f6c1bcb
Review-Risk: HIGH
Review-Risk-Rationale: A persisted review decision changes private donation files, a public answer format and evaluation results.

## Scope and verified integration points

Keep one versioned change across the app and eval suite. The donor can confirm a receipt once or edit a
manual check. Only the collector sees private grades. No new packages, external service, prediction engine,
money changes or corpus run. All paths below are repository relative, with app modules under src/home_manager.

Planning baseline b5d9608 plus workspace edits includes 086_item_paid.sql. Loop A's
plans/receipt-tax-evidence/plan.md describes 087, live lines, added chains and coverage, but those changes
are absent here. SL-01 and grading against fixtures can proceed independently. Before SL-02 verify Loop A's
migration, applied/held resolver, saved none sets, added chains and receipt controls against its contract.
Reconcile names and use the next free migration number. Do not infer held status from equal text or implement
Loop A inside Loop B. Require its SC-01/02 and held/undo fixtures to pass before relying on those interfaces.

## Design and data flow

### 1. One answer boundary for the donation and the collector

In core/answers.py keep Answers, ROWS, CRITICAL and checked_fields semantics. Add strict nested models for
the exact tax object in test-contract.md “Versioned answer fixtures”. Retain /2 as the default for ordinary
constructors and /1 → /2 receipt-kind upgrade. Require explicit /3 for tax and reject even a null tax key on
older input before upgrade. Omit the absent tax member on all dumps including staged and synthetic cases
(use conditional field exclusion, never global exclude_none, since checked nulls matter). Exercise model_dump
→ model_validate too. Avoid a blanket format bump that changes synthetic baselines.

Validate exact keys, required nullable components, strict states, bounds and non-boolean indices before
coercion. Use Loop A whole-code normalization, exact finite decimal rate text with optional percent suffix,
and nonnegative integer minor units. Enforce row and line counts and range-check references against the
same parsed case. Reject duplicate row and normalized mark assignments, missing marks, repeated or invalid
targets. Preserve ordered context for repeated labels. Distinguish absent assignment, [] and unchecked
context. Add a separate has_checked_tax predicate (any checked component, true completeness or explicit
assignment) for donation eligibility only. Never promote a context row. Reject unrepresentable evidence
before existing MAX_ROWS truncation or omission could detach an answer.

In evals/intake.py compare manifest answers_format with the original wire tag before the /1 upgrade, then
validate every case before the existing staging loop. Preserve older supported bundles without a declaration
when legacy input lacks one. Require it on /3. At admit revalidate through evals/corpus.py Case.answers and
check case type against metadata. Wrap malformed JSON and model failures with the case ID and safe schema
field/index only. Never echo unknown keys, submitted values or full validation exceptions. Test valid legacy
reader paths and versions independently of the new writer.

### 2. Review evidence and invalidate stale confirmations

Use a new migration (expected library/migrations/088_receipt_tax_review.sql) adding two columns to receipts,
tax_revision INTEGER NOT NULL DEFAULT 0 CHECK(tax_revision>=0) and tax_confirmed_revision INTEGER nullable
with a check allowing only null or the current revision. No backfill of consent. Receipt lifetime owns both,
so no new orphan records. Keep these internal fields out of generic record projections, sharing and exports.
Use library/storage.py's transactional migration, snapshot and foreign-key checks. Exercise upgrade from 087,
fresh install and forced failed migration followed by retry. Restore the pre-upgrade copy for rollback, never
downgrade the live schema or reinterpret /3 as /2.

Use guarded SQLite triggers on receipt_items and receipt_tax_lines insert/delete and actual changes to
membership, order, identity, description/line total, mark, removed flag, label, rate, taxable amount or amount
as applicable. Advance revision and clear confirmation together for affected receipts. Handle both parents
on reassignment. Also invalidate on every publication or restoration in finance/ledger.py even for identical
values or reused run IDs. Test actual receipt paths including delete/Undo, held release and restart. Ignore
review status, merchant, Paid, taxed flags, coverage-only edits, computed shares and timestamps. Check Loop A
does not rewrite unchanged line membership on coverage save. If it does, use semantic before/after comparison
inside that mutation instead of invalidating on its implementation-only rewrites. Undo is another revision.
A hash of the current values alone would wrongly revalidate an edit followed by Undo.

Add a receipt-only GET and PUT at /api/donations/records/receipt/{id}/tax-review in app/api.py with the same
private-library restrictions as Donate. Reject nonreceipts, shared/family access and mismatched documents.
GET returns one coherent review snapshot including the reading, revision, ordered live evidence and saved
state. Bind the source shown to that document version. PUT accepts the observed version, run and revision,
never client evidence. In Store.transaction recheck identity and update only the matching receipt revision.
Same-version retries succeed once. Conflict returns 409 with reload guidance. Never change acceptance or create
a donation check here. In app/static/document_v2.js and receipt.js open beside the source, reveal even hidden
blank cells, expose complete list scope and exclude assignments from Confirm tax evidence. Discard late
responses on navigation and refresh on conflict. Follow docs/ui.md screen rules and the project UI skill.

### 3. Build current answers, then publish atomically

Extend documents/donations.py current_record using receipt_items ordered by position,id and Loop A live line
order (read positions then additions). Load the active reading and receipt snapshot in one Store.transaction
with the same connection for nested reads. Use the Loop A applied correction resolver, including receipt_item
fields keyed by receipt ID and printed position, tax_line refs, added_line and added_tax_line chains. Extend
the resolver to expose per-component provenance if necessary. For additions count supplied nonblank inputs
and subsequent explicit clears, compare chain transitions through Undo, and leave omitted optional values
unchecked. Exclude removed, held, superseded and fully undone edits. Map read components to the unedited
normalized reading by their original identity, never by a corrected label. Preserve proposal.json as projected.

In documents/donation_answers.py add a pure projection before build's nothing-graded check. With confirmation
compare each value to the reading (equal including blank correct, changed or added fixed). Without it include
only applied corrections as fixed even if equal. Include unchecked context for coverage and duplicate ordinals.
A confirmed list may be empty. Invert applied covers_json from all live lines to case-local line indices,
including explicit none for present marks only. Ignore later unmentioned marks, never synthesize assignments
from taxed, Paid, suggestions or fallback. Reject inconsistent applied maps. Keep ordinary review eligibility
and bulk selection. A tax-only standing correction can qualify W. Preserve stale_reason and rebuild refusal
after Undo, re-reading, rejection or missing images. Use the same projection in record_state, donate, get,
reopen and export. Keep existing unique check and insert-race handling. Guard cached refresh against a
concurrent conversion or manual edit by rechecking built_from and prior contents under the write lock.

Export currently writes the final path directly and labels manual bytes with a constant. In export preflight
all chosen checks including stored manual JSON. Serialize rebuilt answers once, keep valid manual bytes,
derive each manifest tag from those actual bytes. Keep existing original/redaction and donated_reading rules.
Write a unique non-downloadable temporary file beside the target. Close and flush before atomic rename.
Before publication recheck checks, boxes, eligibility and review revisions against the prepared snapshot
inside a short write transaction. Abort on drift, never overwrite edits. Rename only the finished archive,
update rebuilt caches and exported_in together, clean up owned files on exceptions. On process death before
rename ignore abandoned temporary files and remove only owned stale temps on exclusive library startup.
After rename a crash can leave a complete unreferenced file. Never delete a completed user archive on
restart. A new explicit export may write a fresh complete bundle. No pending zip is listed or downloadable.

### 4. Manual and locked checks

In app/api.py extend DonationAnswers and the PUT check handler. Distinguish an omitted tax edit from a
replacement. Reject any attempted tax write to a built check, including explicit null. Keep redaction-only
saves valid. In Donations.start prefill normalized marks and lines unchecked alongside the same ordered rows.
In get return tax states, context and editable display text, including blank and zero. For a sparse built
check expand missing context from the same live snapshot for display and conversion without certifying it.
On reopen rebuild once and atomically detach, reset correct, completeness and coverage, retain fixed fields
and unchecked proposals, without copying ledger keys. Refuse stale conversion. Manual checks never rebuild.

In app/static/index.html and donate.js extend render/save alongside renderDonationRows. Use transient row
and line identities during edits. Recompute indices only after resolving surviving identities. Clear and
visibly flag links affected by mark, item or line edits and require a fresh choice. Keep explicit none distinct
from unchecked. Clear completeness on membership edits. Editing a cell returns it to Not checked until a
new explicit decision. Keep independent controls for ordinary and tax completeness. Send monetary input as
text to the server for exact currency parsing, never browser floats. Only fields shown as reviewed can be
submitted as checked. Show structured-answer warning before export including unopened bulk cases.

Save rows and tax together in one validated update. Reject omitted dependent edits when row changes would
retarget saved references. For simultaneous forms compare a local, opaque saved-check revision derived from
the prior check contents and status under Store.transaction. Reject stale changes and impossible references
before updating.

For SC-39 the edit API carries identity separately from the exported indices. GET issues revision-bound
opaque handles for existing items and lines (revision plus collection and prior ordinal), and a distinct
request-local namespace for additions. PUT supplies the ordered handles and assignments by handle. Bind
each explicit choice to the current whole mark, supporting row handles and specific line handles and
their displayed values. Check unique handles and resolve old ones against the saved revision. Reconstruct
prior edges on the server. An unchanged edge can follow the same identities through a reorder. If an
endpoint is deleted, replaced or edited, reject carrying the edge forward unless the donor explicitly
cleared it or submitted a fresh decision for the new endpoints. That decision carries the current endpoint
values and handles, collected only on reassignment. Reject stale bindings, bare index replacements and
missing dispositions. Derive wire indices only after these checks. Never store handles in answers, proposals
or archives. Test PUT with X → first line after deleting the first of two, replacing it at the same index,
and swapping order. Require rejection of stale positional links, successful explicit repair and preservation
of identity on a pure reorder. Repeat with item replacement. Verify the old draft after refusal.

Apply §1's safe field formatter to HTTP save and export too. In app/api.py scope RequestValidationError
handling for donation routes to known schema names, bounded indices and fixed messages. Catch validation
failures before the generic ValueError string handler. Include only safe check/case context and the nearest
known field for unknown keys. In SC-36 post canaries in unknown nested keys and rejected values and force
a malformed stored export. Inspect response bodies and logs for both canaries.

Preserve the previous draft on failure. Apply the same checked-content predicate on Finish
and export. No silent stripping of invalid state. Both entry paths and Cancel use existing navigation.

### 5. Independent grades and safe reports

In evals/graders.py add a pure receipt-tax grader called from evals/run.py grade_case after ordinary
grading on a successful single receipt. Store only counters in details.receipt_tax. evals/replay.py uses
the same grade_case. Never pass the answers into a candidate, seed, extraction or solver. Keep grades,
score, case_pass, perfect, rankings, guesses and shadow behavior untouched. Failed and unscored runs have
no tax grades. No coverage output from today's reader. Inject an explicit candidate map only in tests.

Pair all items by exact description and integer line total in occurrence order before filtering checked marks.
Use ordered queues also for normalized line labels. Translate candidate target indices through the pairing
to expected occurrences, counting any extra target as a mismatch. A missing target misses every checked
component including null. Use exact normalized whole marks and decimal rates. Count right and checked per
mark and each of four components. For complete lists accumulate expected, predicted, missing and extra even
for zero lines. For coverage iterate checked marks, test key presence before set equality, count checked,
predicted, missing and right. Pool counts before dividing. Zero checked means not checked, zero predicted
with checked assignments means unavailable. Keep both distinct from a processing failure.

Extend evals/report.py aggregate, private markdown and rebuild with optional counters per candidate.
In evals/stages/measures.py final_measures read the same details, register fixed final names, use right/of
for components and accuracy, missing/checked for coverage misses and descriptive counts for list membership
totals. Report missing/extra as errors with the corresponding list sizes, retaining a numeric zero count
even when the list size is zero. Carry coverage counts through evals/stages/report.py cleaning, aggregation
and final rendering. Preserve legacy missing groups. Add success measures to RIGHT_MEASURES, keep totals
descriptive, exclude correct counts from where-to-look errors. Use the existing count pair for coverage
accuracy only when predicted is positive. With checked but no predictions, render unavailable from the
missing/checked companion and zero predicted count. With no checked assignments render not checked.

There is no final tax measure in the code-stage A/B registry (evals/stages/abtest.py STAGE_GROUPS).
Leave it unchanged. Only reasoning replay calls grade_case and reasoning_measures on a new final result.
Preserve evals/report.py rebuild's side-by-side reasoning path with no A/B verdict. In SC-35 run capture,
reasoning replay and report rebuild with the fixed candidates. Assert actual report.md columns show
3 missing and unavailable versus 1 missing and 1/2, with no better/worse verdict. Inspect results.jsonl
and stage-measures.jsonl independently. Run a code-stage replay as a negative control. No final tax grade,
tax comparison or carried-forward baseline credit. Rebuild legacy results without new keys.

Publish one fixed receipt_tax group per candidate in summary.json from the same aggregate. Use nested fixed
component names and count leaves only. For coverage the exact keys are checked, predicted, missing, right.
Apply count_cell and whole_group per related family including denominators. Never repeat unsuppressed
constituents in stage summaries or A/B breakdowns. Exclude duplicated tax measures from generic public
scorecard serialization. No tax A/B groups are emitted. Keep private scorecard intact. Extend
check_summary with path-specific validation of exact allowed keys, integer counts excluding bool, whole
suppression and arithmetic consistency. Reject unknown keys, private strings and partial suppression even
if a key is allowed elsewhere. Rebuild after withdrawal through the same rules. No public accuracy floats,
mark names, amounts, donor answers, refs or IDs added. No changes to retention or access.

## Vertical slices and coverage matrix

Each row names its production changes above, new test targets, regression checks and independent evidence.
SC numbers spanning slices use fixtures until the named integration path is available. Each complete journey
runs within one test in its owning slice. Never depend on another test's persisted output.

| ID | Requirements | Scenarios | Depends on | Deliverable and independent evidence | Targeted verification |
|---|---|---|---|---|---|
| SL-01 | FR-37, FR-45 | SC-36 | none | §1 schema and intake. Mixed archive stages zero on invalid input and three after repair. Recheck admission and unchanged legacy bytes. | `.venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_evals.py tests/test_donate_raw_replies_intake.py` |
| SL-02 | FR-38, FR-40 | SC-30, SC-38 | SL-01, Loop A | §2 migration, review API and source-side confirmation. Inspect revisions across two connections, migration retry and stale tabs. | `.venv/bin/python -m pytest -q tests/test_migrations.py tests/test_tax_donation_review.py tests/test_receipt_tax_evidence.py` and `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py -k confirmation` |
| SL-03 | FR-37, FR-38, FR-39, FR-40, FR-41, FR-42, FR-45 | SC-29, SC-30, SC-31, SC-32, SC-36, SC-38 | SL-02 | §3 built checks, locked display, bulk and archive publication. Inspect saved state, reopen bytes, race and interruption paths. Wire locked display in donate.js here. | `.venv/bin/python -m pytest -q tests/test_tax_donation_review.py tests/test_tax_answer_format.py tests/test_donation_answers.py tests/test_donate_from_review.py tests/test_donate_bulk.py tests/test_donate_raw_replies_export.py` |
| SL-04 | FR-38, FR-39, FR-41, FR-42, FR-43, FR-44, FR-45, FR-49 | SC-30, SC-31, SC-33, SC-36, SC-38, SC-39 | SL-03 | §4 manual editing and conversion. Check commits against ledger snapshot, draft restart, redacted pixels, archive and locked controls. | `.venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_donation_api.py tests/test_donations.py` and `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py` |
| SL-05 | FR-37, FR-39, FR-46, FR-47, FR-48 | SC-29, SC-34, SC-35, SC-36, SC-39 | SL-01 | §5 grader and grade_case integration. Compare exact contract counts, including 0/2 marks and 1/2 rates, and unchanged ordinary grades. | `.venv/bin/python -m pytest -q tests/test_tax_grading.py tests/test_evals.py tests/test_stage_replay_measures.py` |
| SL-06 | FR-39, FR-42, FR-46, FR-47, FR-48, FR-49, FR-50 | SC-29, SC-31, SC-33, SC-35, SC-36, SC-37, SC-39 | SL-04, SL-05 | §5 reports, complete SC-31 in tests/test_tax_scorecard.py (export W, grade present blank 1/1 and missing C 0/1 with ordinary rows unscored, Undo and verify refusal), full synthetic export through replay, privacy mutations. Update docs/evals.md, docs/ui.md, docs/donation-consent.md and docs/open-work.md per SC-35. | `.venv/bin/python -m pytest -q tests/test_tax_scorecard.py tests/test_tax_grading.py tests/test_stage_replay_capture.py tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_docs.py tests/test_donate_raw_replies_docs.py` |

## Test environments and final verification

Use the approved test contract fixtures, isolated SQLite, temporary libraries and synthetic corpus only.
Fixed cited model replies, actual normalization and browser, independent database reads, exact JSON and
counts, original hashes, timestamps bounded by each action and unique generated IDs. Never read live data.
Follow existing opt-in Playwright setup. Treat skipped required journeys as missing evidence. Save synthetic
traces, pytest outcomes and final-state comparisons. After all slices, run the full suite once from root:

```bash
RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q
```

## Residual risks

Explicit acknowledgement cannot establish attention. Duplicate identical items use occurrence order.
Selective coverage can bias accuracy, so always display missing counts. Redaction does not remove answers.
The optional omission switch, ambiguity count and separate comparison warning remain outside this bundle.
Only the missing-prediction path is available from a real reader. Loop A's final data shape and migration
sequence remain implementation prerequisites. Keep the approved contract intact if integration reveals a gap.
