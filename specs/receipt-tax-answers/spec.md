# Receipt tax answers in donations (Loop B)
Feature: receipt-tax-answers

Amends: `specs/donate-from-viewer` (FR-03, FR-07–09, FR-11) and `specs/stage-replay-evals` (FR-21–22, FR-25).
Adds FR-37 onward and SC-29 onward. No earlier requirement is superseded. The existing rules for critical fields,
rows and shareable reports continue to apply to their existing measures.

## Goal / users / scope / non-goals

A donor reviewing a receipt once can donate the marks beside the items, the printed tax lines and the assignment
they saved. A collector can tell how often a reader got each right and how much evidence was actually checked.
This is Loop B of `docs/open-work.md` “Tax evidence you can correct and donate”, before the backlog review.

Includes receipt review, donation checks, export, intake, grading and the final scorecard. Leaves extraction, the
split, Paid, review status, the shadow reader, multi-token positions, new solvers and the corpus run out of scope.

## Existing behavior and dependencies

- `src/home_manager/core/answers.py` accepts /1 and /2, upgrades missing /1 receipt kind to unchecked and limits
  rows to 500. Receipt rows contain description and line total. `evals/graders.py` grades complete rows and uses
  them in the existing score and perfect-document result.
- `src/home_manager/documents/donations.py` and `src/home_manager/documents/donation_answers.py` treat accepted
  records as reviewed, including automatic verification and Undo Reject. Standing corrections can qualify on
  their own. See `tests/test_donate_from_review.py` and `tests/test_donation_answers.py`. Acceptance alone says
  nothing about who saw a mark.
- `src/home_manager/documents/extraction.py` supplies normalized item marks and coded lines. A single header
  tax total can exist without any coded line. There is no reader prediction of explicit coverage today.
- **Loop A dependency.** Use the behavior in `specs/receipt-tax-evidence/spec.md` FR-01–04, FR-08–09,
  FR-13–17 and FR-21–22, the correction identities in `plans/receipt-tax-evidence/plan.md` and the synthetic
  examples in `specs/receipt-tax-evidence/test-contract.md`. Assume the current view distinguishes applied,
  held and undone edits, added and removed lines, and explicitly saved coverage including marks assigned to
  no line. Verify that boundary before implementation. Loop A's plan is not evidence of shipped behavior.
- `evals/intake.py` validates before staging and again on admission. `evals/report.py` checks a shareable
  allowlist and `evals/stages/measures.py` reports final measures. See `tests/test_evals.py` and `docs/evals.md`.

## Functional requirements

| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-37 | Add an optional receipt tax section to `home-manager-answers/3`. Declare the actual answer version per case. Keep the bundle format, existing fields, ROWS and proposal semantics. | A mixed bundle opens, stages, admits and replays. /1 and /2 saved checks and files read with no checked tax evidence. No migration rewrites donated files. A legacy version cannot smuggle in tax answers. |
| FR-38 | Make each item mark and each line component independently checkable. A standing applied correction qualifies only its own value. The donor can confirm unchanged visible evidence together using **Confirm tax evidence** with the source beside it. Show every mark, including blanks, and all coded lines before confirmation. | Automatic acceptance, ordinary Confirm, Undo Reject, opening, donating and confirming a row list confer no tax credit. When Loop A hides a column, reveal it for this review. The action identifies what it covers and shows the saved state on reopen. |
| FR-39 | Distinguish checked absence from unchecked. A confirmed value equal to the reading is correct. A replacement, explicit clear or supplied addition is fixed. A correction alone is fixed even if typed equal. Omitted optional inputs on an added line stay unchecked until confirmed. | Changing just a rate certifies no other component. Clearing a mark supplies a checked null. A blank is never zero. Footer tax, taxed flags, discounts and Paid cannot supply evidence. |
| FR-40 | Bind confirmation to the displayed reading, item identities, marks and line values. Reject stale submissions. A changed reading, changed evidence or changed membership invalidates the collective confirmation. Re-evaluate standing edits independently. | Undo to the reading removes correction credit. Held, deleted and superseded values disappear. Undo does not resurrect an invalidated confirmation. Unrelated edits and restart preserve it. |
| FR-41 | Only an applied, explicitly saved Loop A assignment qualifies as coverage. Keep whole marks, every covered line occurrence and explicit “none”. Saving a suggestion qualifies. A preview, substring match, fallback or collective confirmation alone cannot qualify. | A mark can cover two lines. A later unmentioned mark stays unchecked. Held or undone coverage contributes nothing. Relabeling preserves the target. No dangling references or invented empty sets. |
| FR-42 | Show the checked values and omissions in locked checks. Use the same rules for document, bulk, reopen and export. A qualifying tax correction alone can support an otherwise eligible corrections-only check. Preserve all existing eligibility and stale-check refusals. | A waiting receipt with one corrected mark can export it with ordinary rows unchecked. Bulk eligibility is unchanged. Review-only answers rebuild on export even when unopened. |
| FR-43 | On the manual Donate page show the source alongside editable marks, line components and coverage. Support Correct, Fixed and Not checked, adding and removing lines, explicitly clearing values, confirming line-list completeness and assigning each mark to zero or more lines. | A donor can finish from this page alone. Drafts round-trip partial answers. Changing a value resets its prior certification until explicitly fixed or checked. Removing or changing a referenced item, mark or line invalidates affected links visibly. No edit changes the ledger. |
| FR-44 | On Edit answers here, preserve applicable fixed values and reset review-derived correct answers, list completeness and inherited coverage to unchecked. Keep proposed values visible for manual review. | Cancel preserves the locked check. After conversion and manual save, reopening and exporting use the manual answers even if the ledger changes. Existing manual drafts never acquire checks automatically. |
| FR-45 | Validate the tax section at save, export, intake and admission. Reject unknown keys, wrong document kinds, invalid states, duplicate identities, dangling links, contradictory assignments, unsupported versions and invalid values. | A malformed case cannot partially update a check, create a partial zip or stage part of a bundle. Errors identify the case and field without echoing values. |
| FR-46 | Grade checked marks and line components separately against the candidate's normalized result. Also report missing and extra line occurrences for a confirmed complete list. | A wrong rate loses one rate match only. A missing target misses its checked values even for checked blanks. An extra line is counted only for a complete list. No tax result changes the pre-existing row, field, perfect-document, pass or ranking calculations. |
| FR-47 | Grade coverage as an exact set of target occurrences per checked whole mark. Count checked, predicted, missing and right. Accuracy is right divided by predicted, unavailable at zero predictions. | Of three checked assignments, one right, one wrong and one missing give 1/2 accuracy and one missing. A prediction of no lines is distinct from no prediction. |
| FR-48 | Show these measures per candidate in private results, report and final-stage scorecard for live evaluation, capture and replay. Apply existing comparison rules to comparable measures only. | The same normalized result and answers give the same counts across paths. Unchecked, unavailable and failed runs remain distinguishable. Old reports rebuild without tax evidence. No score is attributed to an earlier stage. |
| FR-49 | Limit new shareable output to allowlisted aggregate counts with fixed measure names. Apply stage-replay FR-25 group suppression to every new group, including denominators and related counts. | The summary validator rejects arbitrary keys and identifying values. A suppressed cell hides its entire group. The private report can still show exact denominators. |
| FR-50 | Document the review actions, version compatibility, donation contents, grading denominators and privacy limits in the existing eval, UI and donor guidance. Update open work when built. | A donor can identify what leaves the library and a collector can reproduce SC-35 from the guidance. Deferred reader work remains listed. |

## Answer and comparison rules

- **Identity.** Refer to items by occurrence in the current ordered receipt rows, even if ordinary rows are
  unchecked. For grading, pair the same description and line total by occurrence in source order. Never pick
  a pairing by the expected mark. Distinct items can reorder. A missing item cannot donate its mark to a neighbor.
- **Lines.** Keep separate occurrences with code, rate text, taxable minor units and amount minor units.
  For comparison, pair by normalized label and ordinal within that label. A corrected label missing from the
  result counts as a missing target, with no credit for its other checked fields. Unchecked labels may serve
  as matching context only. A complete list vouches for membership, including an explicitly empty list.
  The header tax total alone never supplies a coded line. Partial lists make no assertions about extras.
- **Values.** Use Loop A's whole-mark and label normalization and limits, and compare percentages as exact
  decimal numbers (3.750% equals 3.75). Compare money as exact integer minor units in the receipt currency
  within the existing answer bounds. Preserve permitted blanks. A checked blank matches only an absent value
  on an existing target. Unchecked values contribute no numerator or denominator. No fuzzy tax matching.
- **Coverage.** One checked answer per distinct mark, with a set of case-local line references. The empty
  set means explicitly assigned to none. A saved assignment can supply matching context without certifying
  item marks or line values. Never use the donor's answers as candidate input. An unsupported reader yields
  missing predictions for checked assignments. A failed run follows existing failure reporting.
- **Format boundary.** Use the existing row bound and refuse unrepresentable references without truncation.
  The Loop B test contract must freeze field names, bounds, accepted and rejected wire examples, legacy
  upgrades, and exact score and suppression fixtures before approval.

## Invariants, privacy, security and data retention

Review for donation never changes ledger acceptance, money, splits or filing. Existing donor consent, withdrawal,
retention, access restrictions and local-only evaluation apply. The donor explicitly exports a private archive.
The only additional case data are the tax values, states, completeness and case-local associations described above.
Exclude ledger IDs, correction keys, reasons, history, locators, private notes and calculated shares. No new network
transfer, raw reply copy or automatic upload. Redactions still burn into originals and exclude raw replies.
Explain before export that blacking out the image does not remove structured answers. No tax text, amount, rate,
identifier, path, hash, example or free-form error belongs in summary.json, including as a key.

## Errors, recovery, duplicates and restart behavior

On stale review, show the current evidence and require a fresh check. On validation failure preserve the last
valid save and allow correction and retry. Repeated saves and Donate retries do not duplicate answers or checks.
Keep existing refusal of stale built checks after re-extraction. A newly built check uses only currently applied
corrections. Never silently downgrade invalid data to a legacy version.

## Nondeterministic outputs and how they are verified

Use synthetic originals, fixed normalized outputs and stubbed local replies. Compare exact counts and states.
Check generated IDs for uniqueness and consistent references, timestamps for validity, and archive contents
by case association. Do not require particular live model output or inspect private libraries or donated data.

## Scenarios

| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-29 | FR-37, FR-38, FR-42 | Legacy reviewed and newly auto-verified receipts | Donate individually and in bulk, export and grade | Existing grades unchanged, zero checked tax values, including after Undo Reject |
| SC-30 | FR-38, FR-39, FR-41 | Loop A example with X, X, R, N and TAX1, TAX2 | Confirm visible evidence, preview suggestion, then save X to TAX1, R to TAX2 and N to none | Four marks and two complete lines checked, zero assignments before Save and three after |
| SC-31 | FR-39, FR-40, FR-42 | Waiting receipt without ordinary corrections | Clear one mark, donate, reopen, undo and export | One checked null before Undo, ordinary rows unchecked. With nothing left to grade export refuses and writes no zip |
| SC-32 | FR-40, FR-41, FR-42 | Confirmed receipt with saved coverage and a corrected rate | Re-read without the referenced line, export old check, then rebuild when eligible | Old export refused, held rate and coverage excluded, unchanged values require fresh confirmation |
| SC-33 | FR-43, FR-44 | Built check with correct marks and a fixed rate | Convert, add a line, edit marks, assign X to both lines, mark N as none, save and reopen | Fixed rate retained, inherited correct states reset, explicit manual choices persist in export, ledger unchanged |
| SC-34 | FR-39, FR-46 | Two identical item rows marked X then R, two TAX lines at different rates | Grade reversed marks and one wrong rate with other values equal | 0/2 marks and 1/2 rates right, two separate lines, ordinary rows still match |
| SC-35 | FR-47, FR-48, FR-50 | SC-30 saved assignments | Replay without coverage, then with X right, R wrong and N absent | First 3 checked, 3 missing, accuracy unavailable. Second 3 checked, 1 missing, 1/2 right |
| SC-36 | FR-37, FR-45 | Mixed /1, /2 and /3 bundle | Intake with one dangling target, repair, retry, admit and replay | First attempt stages nothing. All valid cases then load, /1 kind remains unchecked and only /3 supplies tax evidence |
| SC-37 | FR-48, FR-49 | Synthetic private strings and a small count | Generate capture and replay reports, validate summary, inject an unknown key | Exact private counts, suppressed public group, no strings leaked, injected key refused |
| SC-38 | FR-38, FR-40, FR-43 | All marks blank and no coded lines | Reveal blanks, confirm absence, restart, change evidence in another view and submit stale review | Confirmed absence survives restart, stale submission refused, changed evidence never certified silently |
| SC-39 | FR-43, FR-45, FR-46 | Manual partial line list | Remove a coverage target, repair links, grade with one extra line, then confirm completeness and repeat | Invalid link cannot export. Extra count unavailable first, then one. Repeated save duplicates nothing |

Characterize current /1 and /2 export, intake, manual conversion, report rebuild and ordinary grades wherever
existing tests lack those paths. Use synthetic cases only.

## Decisions and open risks

- **Donor decision.** The manual Donate page supports reviewing and editing tax evidence.
- **Scorecard decision.** Report missing coverage separately. Accuracy is unavailable until predictions exist.
- **Recommended for review.** Use a dedicated Confirm tax evidence action for unchanged marks and lines.
  It works on already accepted receipts and makes the scope visible without certifying a suggested assignment.
  FR-38 and dependent scenarios assume this choice. The /3 format and occurrence matching are proposed defaults.

### Risk candidates awaiting a decision

These are outside the draft requirements pending acceptance.

- **A redaction covers a tax identifier.** Structured text could disclose what the donor hid. Consider a
  per-case “omit tax answers” option so the donor can keep other answers without exposing that text.
- **Repeated identical items change order across readings.** Occurrence matching can penalize an indistinguishable
  swap. Consider a separate ambiguity count so collectors can quantify this before changing the matching rule.
- **Partial coverage predictions skew comparisons.** A reader returning only easy assignments can show higher
  accuracy. Consider flagging comparisons with differing prediction counts in the private report.

Run `design-tests` for this stateful format before spec approval. Review the spec and Loop B test contract together.
