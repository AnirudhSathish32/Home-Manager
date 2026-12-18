# Test contract for receipt tax answers (Loop B)

Spec file SHA-256 `14912b77270cb592a092fc7ab3a10477672aef2b13742511b1452c127a312e80`.
The approval gate computes the combined hash separately.

## Test boundaries and fixtures

Each numbered journey runs from a fresh temporary library, empty Donations/exports and empty synthetic
corpus. Each variant starts independently. Recreate prior checkpoints within the test that needs them.
No private data, network models or real corpus. Follow `tests/donation_fixtures.py` for ingestion and
independent snapshots, `tests/test_donate_browser.py` for the isolated local server and browser, and
`tests/stage_replay_fixtures.py` for capture and replay. Use real SQLite, migrations, application requests,
archive writer, redaction worker, intake, admission, grading and report validation. Stub model replies with
fixed cited fixture values and inject future coverage predictions only at the normalized candidate boundary.
Use failure injection only at the named interruption. No expected result comes from the code under test.

**S** reproduces Loop A's S0 from `specs/receipt-tax-evidence/test-contract.md`. One synthetic receipt photo,
USD, A ITEM 1000 X, B ITEM 500 X, C ITEM 382 R, D ITEM 200 N in that order. Subtotal 2082, tax 130,
total 2212. Tax lines as below. Start accepted with no corrections, tax confirmation, saved assignment or
check unless specified. **W** is S waiting for review with no standing corrections. **Blank** has the same
items without marks, footer tax only and no coded lines. **Saved** is S after explicit confirmation and
saving X to TAX1, R to TAX2 and N to none. Rebuild it via the public actions in SC-30.

**Shared assertions and cleanup for every journey.** Inspect committed state through a second connection,
reload the UI after writes and reopen every successful archive independently. Assert one donation_checks row
per donated record/version, no duplicate cases, manifest version equal to the actual answer format, and
unchanged original bytes by SHA-256. Compare the ledger, review status, splits, Paid and correction history
immediately before and after donation actions. Only explicit receipt edits may change financial data.
Check generated IDs for uniqueness and referential consistency and timestamps within the operation window.
Expect no export before Save donation file and no new archive on refusal. For evaluation-only cases there is
no library write or UI requirement. Preserve failure evidence as synthetic diffs, archive listings and browser
traces in the test sandbox. Close workers, browsers, servers and database handles and discard only that sandbox.

## Versioned answer fixtures

Contract choices for approval. Start from a valid /2 receipt with all eight critical fields and four ordinary
description and line_total_minor rows from S. Change format to `home-manager-answers/3` and add exactly
the following `tax` object for Saved. Compare parsed JSON, ignoring object key order and numerically equivalent
rate spellings. Never add a column to ordinary rows.

```json
{
  "marks": [
    {"row":0,"value":"X","state":"correct"},
    {"row":1,"value":"X","state":"correct"},
    {"row":2,"value":"R","state":"correct"},
    {"row":3,"value":"N","state":"correct"}
  ],
  "lines": [
    {"code":{"value":"TAX1","state":"correct"},"rate_text":{"value":"7.750","state":"correct"},"taxable_minor":{"value":1500,"state":"correct"},"amount_minor":{"value":116,"state":"correct"}},
    {"code":{"value":"TAX2","state":"correct"},"rate_text":{"value":"3.750","state":"correct"},"taxable_minor":{"value":382,"state":"correct"},"amount_minor":{"value":14,"state":"correct"}}
  ],
  "lines_complete":true,
  "coverage":[{"mark":"X","lines":[0]},{"mark":"R","lines":[1]},{"mark":"N","lines":[]}]
}
```

- The section is optional and receipt-only. When present require all four keys. Indices are zero-based
  integers in this case's rows and tax lines respectively. Each row appears at most once in marks.
  Keep both occurrences of repeated labels in source order, including unchecked context needed to locate
  the second. Coverage entries are checked assignments only, one per distinct present whole mark.
  A missing entry is unchecked. Target lists are sets with no repeats. No special “none” token.
- Each value has state correct, fixed or unchecked. Unchecked context never contributes credit.
  Null is allowed for an absent mark, rate or amount. Labels are required to identify coded lines.
  A minimal corrected clear on W has rows_state unchecked, rows_complete null, all fields unchecked
  and `{"marks":[{"row":2,"value":null,"state":"fixed"}],"lines":[],"lines_complete":false,"coverage":[]}`.
  Blank after confirmation has four correct null marks, empty lines and coverage and lines_complete true.
  False means completeness has not been asserted. Omitting the entire section gives zero tax denominators.
- Valid boundaries after Loop A normalization are 1–10 characters per nonblank mark, 1–20 per label,
  decimal percentage text from 0 to 100 inclusive with optional trailing %, and integer amounts 0 through
  10^15 inclusive. Keep exact decimal precision. At most 500 rows, mark entries, lines, assignments and
  targets per assignment. Exercise 500 and 501 independently where possible. Refuse unrepresentable
  evidence without clipping. Check 0, null and unchecked separately.
- Invalid mutations, one at a time, include a legacy file with tax, /4, a /3 bill with tax, unknown nested
  keys, missing keys, state “verified”, duplicate row 0, row -1 or 4, boolean index, coverage for Z,
  X twice with [] and [0], target [0,0] or [2], a string completeness flag, control characters,
  oversized values, empty label, rates -1, 100.01 or NaN, and boolean, fractional, negative or oversized
  minor units. Also mismatch manifest and wire version. Apply each at every applicable boundary in SC-36.

## Journeys

### SC-29 · FR-37, FR-38, FR-42

1. Independently seed an old accepted receipt, an automatically verified S, a W accepted by ordinary Confirm,
   and a rejected S returned by Undo Reject. Capture ordinary /2 grades for the same candidate using explicit
   expectations of four matched rows, no extra or missing rows and all supplied matching checked fields right.
2. Use Donate on the document or More actions, then repeat. In another run use Donate documents → Add documents
   in your ledger twice. W before acceptance stays outside bulk. Open and close a check without changing it.
3. Export. Each eligible receipt has one locked check and one case. No checked tax component, assignment or
   completeness claim survives reload. Compare ordinary fields, rows, perfect, pass, score and ranking with
   the equivalent legacy run. Include a manual check confirming only the ordinary list with the same outcome.

### SC-30 · FR-38, FR-39, FR-41, FR-42

1. On S view the source and all four marks and eight components. Confirm tax evidence twice. Reopen and
   Donate. The locked check shows four correct marks, two complete lines, eight correct components and
   zero assignments. A typed Paid or computed split contributes nothing.
2. Open Tax lines cover…, Suggest, then cancel. Reopening still shows zero assignments. Repeat and Save
   the suggested map including N in none. Export without opening the check again. Expect exactly Saved.
3. Independently save just the assignment without confirming values. Expect three checked assignments,
   zero checked components and no complete list. Relabel TAX2 and verify R still targets its occurrence.
   Add an item marked Z and verify no Z assignment. Undo coverage with no later edits in a separate run
   and expect zero checked assignments. An explicit saved empty set for N always counts.

### SC-31 · FR-39, FR-40, FR-42

1. On W clear C's mark in Correct, Donate and reopen. Export the minimal clear fixture. A candidate retaining
   C with no mark scores 1/1. A missing C scores 0/1. No ordinary row grade is created.
2. Undo the clear, retry export. The existing check cannot produce a second archive. The first remains
   byte-identical. Correct C again, retry and expect one checked mark and one case in the new archive.
3. Independent variants change only a rate, type a correction equal to the reading where permitted, or add
   a line with just label and amount. Expect respectively one fixed rate, one fixed value, or two fixed
   components with the other two unchecked. Remove the added line and verify it disappears. A footer-only
   change or taxed flag never certifies a mark.

### SC-32 · FR-40, FR-41, FR-42

1. Correct TAX2 rate to 3.76 on S, confirm evidence, save coverage, donate. Extract again with Loop A's
   S0-noT2. Export alongside a valid second case. Name the stale check and write nothing for either case.
2. Remove and rebuild the check once eligible. No held rate, orphan R link, partial saved assignment or
   inherited confirmation. Read S again and rebuild anew. The reapplied rate is fixed and applied saved
   coverage counts again, with no collective confirmation.
3. Separately change the membership, undo that edit and reopen. Confirmation remains invalid. A held edit
   undone before its target returns never supplies credit. Rejecting a reviewed record or losing page images
   also blocks its built export, with no partial file.

### SC-33 · FR-43, FR-44, FR-49

1. Begin with a built check on Saved with TAX2 rate corrected to 3.76 before confirmation. Cancel Edit answers
   here and verify it stays locked. Accept conversion. Rate remains fixed, correct answers become Not checked,
   completeness and coverage reset, and proposed values remain visible beside the image.
2. Fix C to X, add COUNTY at 1% with amount 15, assign X to TAX1 and COUNTY and N to none. Save for later,
   restart, reopen and verify those exact edits and unchecked blanks. Finish check and export. X targets
   [0,2], N targets [], no inherited R entry. A subsequent ledger change cannot replace manual values.
3. Independently start from W via Check and donate → Start checking. No draft before Start checking. Complete
   the same edits manually, including one Correct, one explicit fixed null and one Not checked. Confirm only
   line completeness. Save and reopen. Ordinary row completeness is independent. Opening an old draft does
   not certify anything.
4. In a separate built check black out a known synthetic image region. Verify the warning about structured
   answers before export, burned-in pixels, no raw replies and unchanged locked tax answers. The donor's
   copy contains no new ledger keys, reasons, locations or shares in tax. Compare only the tax subtree
   against its allowlist, since the original private bundle already carries other permitted material.

### SC-34 · FR-39, FR-46

1. Use two identical ITEM rows at 500 with X then R, two TAX lines (5%, 500, 25) and (2%, 500, 10),
   all checked. Grade a candidate reversing marks and reporting 3% on the second line. Expect marks 0/2,
   labels 2/2, rates 1/2, taxable amounts 2/2, amounts 2/2, missing and extra 0, ordinary matches 2/2.
2. Reorder distinct S rows with their marks and use 3.75% for 3.750. Expect 4/4 marks and 2/2 rates.
   In a separate result rename TAX2 to OTHER. Each line component scores 1/2, missing 1 and extra 1.
3. Grade a checked null taxable amount against zero, an existing blank and a missing line in turn.
   Expect 0/1, 1/1 and 0/1. Mark the value unchecked and expect no denominator. For duplicate labels
   with only the second amount checked, use the first solely for context and score the second only.

### SC-35 · FR-47, FR-48, FR-50

Run the same Saved case with fixed outputs through the documents suite, capture and replay. Inject assignments
only for the paths that need a future candidate. The normal reader supplies none. Assert exact private counts
in results.jsonl, report.md and the final scorecard where present.

| Candidate assignment by mark | Checked | Predicted | Missing | Right | Accuracy |
|---|---:|---:|---:|---:|---|
| No assignments | 3 | 0 | 3 | 0 | unavailable |
| X to TAX1, R to TAX1, N omitted | 3 | 2 | 1 | 1 | 1/2 |
| X to TAX1, R to TAX2, N explicitly empty | 3 | 3 | 0 | 3 | 3/3 |
| Same output with no checked coverage in answers | 0 | 0 | 0 | 0 | not checked |

For X assigned to both lines, reversed target order scores 1/1, a subset 0/1 and no prediction is missing.
A failed run remains failed. No earlier stage gains these counts. Replay comparisons with unavailable accuracy
cannot claim an improvement. Check that ordinary grade and ranking inputs remain identical across variants.
Rebuild an old report without tax results. No fabricated checks. Verify `docs/evals.md` explains this table
and legacy behavior, `docs/ui.md` both review paths and `docs/donation-consent.md` the new contents and
redaction limit. Check `docs/open-work.md` retains deferred reader work.

### SC-36 · FR-37, FR-45

1. Use a valid mixed zip with distinct /1 (no receipt kind), /2 and Saved /3 cases. Keep a byte snapshot.
   For each invalid mutation above place the bad case last. Run intake into an empty sandbox. No case
   staged or admitted. The error identifies case and field without the seeded invalid value.
2. Repair and retry. Expect three distinct staged cases. Corrupt the staged /3 reference before admit.
   Admission refuses that case without admitting it. Repair, admit all three and replay. Only /3 contributes
   tax evidence, /1 kind remains unchecked, original input unchanged. Open equivalent old saved drafts
   without forcing a rewrite. Exercise a valid nonreceipt alongside these cases.
3. Submit malformed manual updates, then reload. Prior valid draft remains intact. Seed an invalid stored
   check beside a valid check and export. No archive. Repair and retry for one complete two-case zip.
   Interrupt before committing a manual save and restart. Expect the previous committed draft, then one
   updated check after retry. Interrupt archive writing before publication. No downloadable partial file,
   no lost check and a valid complete archive on retry.

### SC-37 · FR-48, FR-49

1. Seed distinct synthetic canaries in labels, marks, paths, history, replies and errors. Capture and replay
   two Saved cases with the second SC-35 candidate. Expect private checked 6, predicted 4, missing 2,
   right 2. The entire public coverage group is exactly `{"suppressed":true}`, including totals.
2. Repeat with three independent cases. At MIN_CELL 3 expect checked 9, predicted 6, missing 3, right 3
   for the public counts. Validate each summary, including any repeated scorecard or comparison groups.
   Only fixed aggregate measure names and counts may be added. No rates, amounts, private strings or
   per-case keys. Inspect parsed paths and values as well as serialized canaries.
3. Inject an unknown measure, private text in a count, and a partially suppressed group retaining the total
   separately. The summary validator must reject each. Keep valid private results intact.

### SC-38 · FR-38, FR-40, FR-43

1. On Blank reveal the four empty mark cells and absence of coded lines beside the photo. Confirm tax evidence,
   restart, Donate and verify the Blank fixture. An unrelated merchant correction leaves confirmation intact.
2. Open the same receipt in two sessions. In the second change C to R before the first confirms its old view.
   Reject the stale request and show the changed view. Reload both. Only C is fixed. Undo it and verify zero
   checked evidence until fresh confirmation. Repeat with a new reading returning identical values.
3. Race two Donate requests for the same confirmed receipt. Expect one stored check and one exported case.
   In a manual draft edit a previously correct value. It stays unchecked after Save for later and reload
   until deliberately marked Fixed. Never transfer the old check to a replacement row.

### SC-39 · FR-43, FR-45, FR-46

1. On a manual S draft assign X to both lines and remove TAX2. Show the invalidated assignment before
   finishing. A stale payload still targeting it is refused. Repair to X targeting TAX1 only. Save twice,
   reopen, finish with line completeness off and export. One check, one remaining line and one valid link.
2. Grade against S with both lines. Extra count unavailable. Confirm completeness and retry. Extra 1,
   missing 0. Against a candidate with no lines expect missing 1 and extra 0. With an explicitly confirmed
   empty list against S expect missing 0 and extra 2.
3. Repeat invalidation after replacing a referenced mark, deleting its sole item and changing a target label.
   No stale link survives silently or shifts onto another occurrence. A rejected request preserves the
   last valid save. Repair and verify exact references after reload.

## Traceability and evidence

Proposed files. Run from the repository root. Within each file use the scenario number in test names.
Unit checks can isolate comparisons, but every stateful journey keeps its checkpoints in one independent test.
A skipped browser run supplies no evidence. Record pytest results and synthetic artifacts per command.

| Scenarios | Requirements | Command |
|---|---|---|
| SC-29, SC-30, SC-31, SC-32, SC-38 | FR-37, FR-38, FR-39, FR-40, FR-41, FR-42 | `.venv/bin/python -m pytest -q tests/test_tax_donation_review.py tests/test_donate_from_review.py tests/test_donate_bulk.py` |
| SC-30, SC-33, SC-38, SC-39 | FR-38, FR-40, FR-41, FR-42, FR-43, FR-44, FR-45, FR-49 | `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_tax_donation_browser.py tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py` |
| SC-31, SC-33, SC-36, SC-39 | FR-37, FR-39, FR-42, FR-43, FR-44, FR-45 | `.venv/bin/python -m pytest -q tests/test_tax_answer_format.py tests/test_donation_api.py tests/test_donate_raw_replies_intake.py` |
| SC-29, SC-34, SC-35, SC-36, SC-39 | FR-37, FR-39, FR-46, FR-47, FR-48 | `.venv/bin/python -m pytest -q tests/test_tax_grading.py tests/test_evals.py tests/test_stage_replay_measures.py` |
| SC-35, SC-37 | FR-47, FR-48, FR-49, FR-50 | `.venv/bin/python -m pytest -q tests/test_tax_scorecard.py tests/test_stage_replay_privacy.py tests/test_stage_replay_docs.py` |

**Limits.** A test can prove the source and values were displayed and explicitly acknowledged. It cannot prove
the person read each one. The reader does not yet predict coverage, so positive assignment comparisons use
the deterministic double above. Exercise the real no-prediction path separately. Loop A's planned controls
and applied/held evidence must exist before the corresponding integration journeys can run.
