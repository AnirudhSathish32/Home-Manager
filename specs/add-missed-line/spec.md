# Add a line the model missed
Feature: add-missed-line

<!-- Approval state lives in approvals/<slug>.json and is bound to this file's content hash.
     Do not add a Status line: changing it would change the hash. Check with gate.py. -->

## Goal / users / scope / non-goals

**Goal.** When the model misses a printed line on a receipt, bill or pay stub, the person can add it on the document
page. The record's lines then match the paper. Its category split counts the added line, and a donated record
(`specs/donate-from-viewer`) carries it as a line the model missed.

**Users.** Anyone reviewing a recorded receipt, bill or pay stub in their own library.

**In scope.**
- **Add a line** on the document page of a recorded receipt, bill or pay stub.
- The added line kept as a correction: shown in the history, undoable, kept when the document is read again.
- Its effect on the record's lines, categories and splits.
- Its place in a donation's rows.

**Non-goals.**
- Statements: adding a transaction to a statement is a different path (**Add missed transactions**, docs/ui.md "The
  document page").
- Inserting a line between read lines (D-8).
- Changing a record's printed amounts (subtotal, tax, tip, total, amount due, gross and net pay) when a line is added.

**Depends on.** `specs/donate-from-viewer` (FR-04 below checks the donation it builds), which is planned and built
first.

## Existing behavior (verified paths, assumptions, unknowns)

Verified:
- **Lines today can be corrected or removed, not added.**
  - Receipt and bill lines live in `receipt_items` (migration 011: position, description, product code, quantity,
    unit price, line total, discount, category; `UNIQUE(receipt_id, position)`).
  - Pay stub lines live in `income_lines` (migration 031: position, description, `line_group` of
    earnings/pre_tax/tax/post_tax/employer_paid, category, current, YTD, `locator_json`).
  - A line's corrections are kept by its printed position: `price:<n>` and `ITEM_FIELDS`/`LINE_FIELDS` for receipt and
    bill lines (`record_type='receipt_item'`), `income_line:<key>:<name>` for pay stub lines (`finance/ledger.py`
    `_correct_item`, `correct_item_fields`, `correct_line`, `correct_income_line`, `apply_income_line_corrections`).
  - `Ledger.delete_item` removes a receipt line and remembers the removal in `deleted_receipt_items` (migration 068) by
    description and ordinal, so a later reading doesn't bring it back. It also drops the line's corrections and evidence
    links, detaches inventory lots and refreshes the receipt's splits.
- **Corrections are kept across readings** and listed in the record's history with Undo, which writes another
  correction (`record_corrections`, `Ledger.corrections`, undo paths in `finance/ledger.py`).
- **A corrected price refreshes the receipt's category splits** (`_correct_item` calls `refresh_splits`).
- **On a confirmed record, row edits wait for Correct….** Row **Correct** buttons show only once the record's own
  **Correct…** is open (docs/ui.md "The document page").
- **Rows are graded as a multiset** (`evals/graders.py` header and `match_rows`), so a line's place in the list doesn't
  affect grading.

Unknowns (resolve during planning, from the code):
- U1. How an added line is stored for each record type without breaking position-keyed corrections, and how a later
  reading re-applies it: for example, a new position after the read lines, and the inverse of `deleted_receipt_items`.
- U2. Which checks re-run after a price correction today (splits, the record's issues such as items not adding up to
  the subtotal, a bill's lines-versus-new-charges check, a pay stub's lines-to-gross/net check). An added line must
  trigger exactly the same ones (FR-03).
- U3. What an added receipt line needs in order to take part in categories (D-7), item identification and inventory.

## Functional requirements

| ID | Observable requirement | Acceptance criterion |
|---|---|---|
| FR-01 | **Add a line.** The document page of a recorded receipt, bill or pay stub offers **Add a line** under its lines. Its fields match the columns the page shows for that type: a receipt line's description and line total (quantity and unit price optional); a bill line's description and amount (line holder optional); a pay stub line's description, group, this period and year to date. The added line appears after the read lines, in the order added (D-8), marked "Added by you". **Add a line** follows the rules for row edits: only on the latest version, never on a rejected record, and on a confirmed record only once its **Correct…** is open. | Adding a line shows it under the read lines, marked, with the values typed. Money is typed as text and stored exactly, as other corrections are. Missing description, unparseable money or an unknown pay group is refused with a message, and nothing is saved. |
| FR-02 | **An added line is a correction.** It is recorded with its actor and optional reason, like other row edits. It appears in the record's correction history ("Added line: <description>") with **Undo**, which removes the line and records the undo. It is kept when the document is read again, exactly once. Its own fields can be corrected like a read line's, and it can be removed like a read line. | The history lists the added line. Undo removes it and records the undo. After Read again, it is there once with its values. Correcting its price and then reading again keeps the corrected price. |
| FR-03 | **What an added line changes.** It counts in the record's lines everywhere lines are used: the item list, item categories (D-7) and category splits, and any check that re-runs after a price correction today (U2). It never changes the record's printed amounts. | A receipt whose items were 0.50 short of its subtotal, after its 0.50 line is added: the lines sum to the subtotal; the split includes the line; subtotal, tax, tip and total are unchanged. Any warning that a price correction making the lines add up would clear is cleared. |
| FR-04 | **Added lines in a donation.** A donation built from the record (`specs/donate-from-viewer` FR-04) includes added lines in its rows. | A reviewed receipt with an added line, once donated, has that line in `answers.json` rows. Grading the model's proposal against those answers counts one missing row. |
| FR-05 | **Docs.** docs/money.md (or wherever row corrections are described) and docs/ui.md "The document page" describe Add a line, its marking, Undo and re-reading. | Updated; headings cited by code comments unchanged. |

## Invariants, privacy, security and data retention
- **Printed amounts are never changed** by adding, correcting or removing an added line (FR-03).
- **Nothing leaves the machine.** Everything is local, as with every correction.
- **History is kept.** Every add and undo is a correction with actor and time. Removing a document (Trash) removes its
  lines as today.

## Errors, recovery, duplicates, restart behavior
- **Invalid input** is refused with a message, and nothing is saved (FR-01).
- **Double submit:** one line per Add action. The page disables the action while saving, and a repeated request does not
  add a second identical line (planning decides the mechanism).
- **Read again** keeps added lines exactly once (FR-02), and removed read lines stay removed (existing behavior).
- **Restart:** added lines are rows in the library database, so they survive unchanged.

## Nondeterministic outputs and how they are verified
None. Tests use synthetic receipts, bills and pay stubs recorded from stubbed readings, never a live model. "Read
again" is a second stubbed reading.

## Scenarios
| ID | FR IDs | Initial state | User/API actions | Expected final DB/files/UI state |
|---|---|---|---|---|
| SC-01 | FR-01, FR-02 | Recorded receipt missing a printed 0.50 line | Add "Bag fee" 0.50; Read again; Undo | Shows "Added by you"; the history lists it; after Read again it is there once; after Undo it is gone and the undo is recorded |
| SC-02 | FR-01 | Confirmed receipt | Look for Add a line before and after opening Correct… | Absent before Correct… is open; present after, and adding works |
| SC-03 | FR-03 | Receipt whose items are 0.50 short of its subtotal | Add the missing 0.50 line | The lines sum to the subtotal; the split covers the line; printed amounts are unchanged |
| SC-04 | FR-01, FR-02 | Recorded pay stub and recorded bill | Add a pay stub line (group, current, YTD) and a bill line (amount, line holder); Read again | Both show, are marked, and are kept once after reading again |
| SC-05 | FR-02 | Receipt with an added line | Correct the added line's price; Read again; remove the added line | The corrected price is kept after reading; removal takes it off and the history shows it |
| SC-06 | FR-01 | Rejected receipt; earlier version of a document | Look for Add a line | Absent on both |
| SC-07 | FR-04 | Reviewed receipt with an added line | Donate it (`specs/donate-from-viewer`); grade the proposal against the answers with the eval grader | The added line is in the rows; the grader counts one missing row |
| SC-08 | FR-01 | Any recorded receipt | Submit Add a line twice quickly | One line added |

## Out of scope / product decisions requiring approval

Decided with the user (2026-11-16):
- **D-7.** An added receipt line gets a category the way a read line does (the same rules and lookup), and its category
  can be corrected like any line's.
- **D-8.** Added lines go after the read lines, in the order added. Inserting between read lines is not offered:
  corrections are keyed by printed position, so inserting would renumber them, and the eval grades rows as a multiset.
- **Origin.** Split from the first draft of `specs/donate-from-viewer` (its D-2: the user asked to be able to add a
  missed row on the document page).

Rejected candidates: none.
