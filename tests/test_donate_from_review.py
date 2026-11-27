"""Donate from the document page, at service level (specs/donate-from-viewer: SC-02, SC-03, SC-05, SC-06, SC-07, SC-14).

Records are drawn, read by the fake models and recorded like tests/seed_documents.py does; the check rows are read back with SQL and
parsed by Answers, never through the code under test."""

import json
import subprocess

import pytest

from donation_fixtures import answers_of, confirm, correct, record_paystub, record_receipt, reject_and_undo, row_of, snapshot, states, trash
from home_manager.app.manager import Manager
from home_manager.documents.donations import Donations
from home_manager.library.scanner import ScanLimits
from seed_documents import seed_bill

NOTHING = "Nothing on this record is reviewed or corrected by you yet"


@pytest.fixture
def library(tmp_path, local_model):
    manager = Manager(tmp_path / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(tmp_path / "managed"))
        yield manager, local_model
    finally:
        manager.close()


def checks(manager):
    with manager.store.connection() as db:
        return [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]


def positions(manager, receipt_id):
    with manager.store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT position,description,line_total_minor FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,))]


def ledger_state(manager, record_type, record_id):
    """What a donation must not change about one record (FR-06): the record as the app shows it, its corrections and its review events."""
    with manager.store.connection() as db:
        corrections = [tuple(row) for row in db.execute("SELECT * FROM record_corrections WHERE record_type=? AND record_id=?", (record_type, record_id))]
        events = [tuple(row) for row in db.execute("SELECT * FROM review_events WHERE record_type=? AND record_id=?", (record_type, record_id))]
    return manager.ledger.record(record_type, record_id), corrections, events


# Records you confirmed ---------------------------------------------------------------------------------------------------------------

def test_sc02_a_confirmed_receipt_with_a_corrected_total_donates_that_total_fixed_and_everything_else_correct(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    correct(manager, "receipt", receipt["record_id"], total="12.99")
    confirm(manager, "receipt", receipt["record_id"])
    before = ledger_state(manager, "receipt", receipt["record_id"])
    check = manager.donations().donate("receipt", receipt["record_id"])
    [row] = checks(manager)
    assert row["id"] == check["id"] and (row["status"], row["built_from"], row["document_type"]) == ("checked", "review", "receipt")
    assert (row["exported_in"], row["exported_at"], row["opened_at"]) == (None, None, None)
    assert states(answers_of(manager, check["id"])) == {
        "merchant": ("Corner Deli", "correct"), "purchase_date": ("2026-09-22", "correct"), "currency": ("USD", "correct"),
        "subtotal_minor": (1150, "correct"), "tax_minor": (99, "correct"), "tip_minor": (None, "correct"), "total_minor": (1299, "fixed")}
    assert check["pages"] == 1 and manager.donations().folder(check["id"]).is_dir()
    assert ledger_state(manager, "receipt", receipt["record_id"]) == before  # The record, its corrections and its review events are untouched (FR-06).


def test_sc03_a_confirmed_receipts_rows_are_its_current_list_after_an_edited_price_and_a_deleted_line(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    first, _, sandwich = positions(manager, rid)
    manager.ledger.correct_item(rid, sandwich[0], "6.00")
    manager.ledger.delete_item(rid, first[0])
    confirm(manager, "receipt", rid)
    check = manager.donations().donate("receipt", rid)
    answers = answers_of(manager, check["id"])
    assert answers.rows == [{"description": "LATTE", "line_total_minor": 350}, {"description": "SANDWICH", "line_total_minor": 600}]
    assert (answers.rows_state, answers.rows_complete) == ("fixed", True)


def test_sc03_an_untouched_confirmed_receipt_donates_the_proposals_rows_as_correct_and_complete(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert [row["line_total_minor"] for row in answers.rows] == [350, 350, 450] and (answers.rows_state, answers.rows_complete) == ("correct", True)
    assert {state for _, state in states(answers).values()} == {"correct"}


def test_a_gift_card_sale_donates_the_printed_total_not_what_was_paid(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    with manager.store.connection() as db:  # As refresh_paid leaves a sale paid partly by gift card: the printed total as a magnitude, the amount paid in total_minor.
        db.execute("UPDATE receipts SET printed_total_minor=1249,total_minor=1000 WHERE id=?", (receipt["record_id"],))
    confirm(manager, "receipt", receipt["record_id"])
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert states(answers)["total_minor"] == (1249, "correct")


def test_sc06_a_confirmed_pay_stub_donates_net_pay_and_a_corrected_line_fixed_and_the_rest_correct(library):
    manager, model = library
    stub = record_paystub(manager, model)
    sid = stub["record_id"]
    correct(manager, "income_record", sid, net_pay="39000.00")
    manager.ledger.correct_income_line(sid, 1, {"current": "51000.00"})
    confirm(manager, "income_record", sid)
    check = manager.donations().donate("income_record", sid)
    answers = answers_of(manager, check["id"])
    assert states(answers) == {
        "payer_or_employer": ("Acme", "correct"), "pay_date": ("2026-09-15", "correct"), "period_start": (None, "correct"), "period_end": (None, "correct"),
        "currency": ("USD", "correct"), "gross_pay_minor": (5200000, "correct"), "net_pay_minor": (3900000, "fixed"), "taxes_minor": (None, "correct"),
        "deductions_minor": (None, "correct"), "gross_pay_ytd_minor": (5200000, "correct"), "net_pay_ytd_minor": (4000000, "correct")}
    assert answers.rows == [{"description": "Regular pay", "line_group": "earnings", "current_minor": 5100000, "ytd_minor": 5200000}]
    assert (answers.rows_state, answers.rows_complete, row_of(manager, check["id"])["document_type"]) == ("fixed", True, "paystub")


def test_a_confirmed_bill_donates_its_provider_and_line_holders_and_a_corrected_new_charges_fixed(library):
    manager, model = library
    bill = seed_bill(manager, model)
    bid = bill["record_id"]
    correct(manager, "receipt", bid, total="70.00")
    confirm(manager, "receipt", bid)
    check = manager.donations().donate("receipt", bid)
    answers = answers_of(manager, check["id"])
    assert answers.document_type == "bill" and row_of(manager, check["id"])["document_type"] == "bill"
    assert states(answers)["provider"] == ("ACME WIRELESS", "correct") and states(answers)["total_minor"] == (7000, "fixed")
    assert states(answers)["amount_due_minor"] == (7999, "correct") and states(answers)["currency"] == ("USD", "correct")
    assert [row["line_holder"] for row in answers.rows] == ["Alex 555-201-1111", None, None] and (answers.rows_state, answers.rows_complete) == ("correct", True)


# Records you didn't confirm ----------------------------------------------------------------------------------------------------------

def test_sc05_an_automatically_verified_receipt_with_a_corrected_merchant_donates_only_the_merchant_fixed(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")
    check = manager.donations().donate("receipt", receipt["record_id"])
    answers = answers_of(manager, check["id"])
    assert row_of(manager, check["id"])["built_from"] == "corrections" and row_of(manager, check["id"])["status"] == "checked"
    assert states(answers)["merchant"] == ("Corner Deli West", "fixed")
    assert {state for name, (_, state) in states(answers).items() if name != "merchant"} == {"unchecked"}
    assert (answers.rows_state, answers.rows_complete) == ("unchecked", None) and len(answers.rows) == 3  # Only a prefill; no field or row is correct.


def test_a_corrected_amount_on_an_unconfirmed_receipt_is_fixed_even_when_typed_equal_to_the_reading(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    correct(manager, "receipt", receipt["record_id"], tax="0.99")
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert states(answers)["tax_minor"] == (99, "fixed") and states(answers)["total_minor"] == (1249, "unchecked")


def test_an_unconfirmed_receipt_with_no_correction_cant_be_donated_from_its_review(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    with pytest.raises(ValueError, match=NOTHING):
        manager.donations().donate("receipt", receipt["record_id"])
    assert checks(manager) == [] and not (manager.donations().root / "checks").exists()


def test_a_correction_undone_to_the_first_value_leaves_nothing_graded(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    ids = correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")["correction_ids"]
    manager.ledger.undo_corrections("receipt", receipt["record_id"], ids)
    with pytest.raises(ValueError, match=NOTHING):
        manager.donations().donate("receipt", receipt["record_id"])


def test_a_rejection_undone_is_not_a_confirm_so_only_a_correction_grades_and_a_real_confirm_after_it_counts(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    reject_and_undo(manager, "receipt", rid)
    with manager.store.connection() as db:
        assert tuple(db.execute("SELECT review_status,review_source FROM receipts WHERE id=?", (rid,)).fetchone()) == ("verified", "user")  # Looks reviewed.
    with pytest.raises(ValueError, match=NOTHING):  # Verified by you, but your last action wasn't a Confirm: nothing to grade.
        manager.donations().donate("receipt", rid)
    correct(manager, "receipt", rid, merchant="Corner Deli West")
    answers = answers_of(manager, manager.donations().donate("receipt", rid)["id"])
    assert row_of(manager, 1)["built_from"] == "corrections" and states(answers)["total_minor"] == (1249, "unchecked")
    assert states(answers)["merchant"] == ("Corner Deli West", "fixed")


def test_after_undoing_a_rejection_to_needs_review_and_confirming_it_is_confirmed_by_you(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    manager.ledger.review("receipt", rid, "rejected")
    manager.ledger.review("receipt", rid, "needs_review")  # Undo of a rejection the person made from needs review.
    manager.ledger.review("receipt", rid, "verified")  # Confirm.
    answers = answers_of(manager, manager.donations().donate("receipt", rid)["id"])
    assert row_of(manager, 1)["built_from"] == "review" and {state for _, state in states(answers).values()} == {"correct"}


# Donating twice, by hand, and failing -----------------------------------------------------------------------------------------------

def test_sc07_a_draft_started_by_hand_is_returned_unchanged_and_donating_twice_leaves_one_check(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    donations = manager.donations()
    draft = donations.start("receipt", rid)
    confirm(manager, "receipt", rid)
    before = row_of(manager, draft["id"])
    again = donations.donate("receipt", rid)
    assert again["id"] == draft["id"] and again["status"] == "draft" and row_of(manager, draft["id"]) == before
    assert row_of(manager, draft["id"])["built_from"] is None and len(checks(manager)) == 1


def test_donating_twice_leaves_one_check_and_never_rebuilds_it_on_the_second_call(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    first = manager.donations().donate("receipt", receipt["record_id"])
    second = manager.donations().donate("receipt", receipt["record_id"])
    assert first["id"] == second["id"] and len(checks(manager)) == 1


def test_an_insert_race_returns_the_check_the_other_request_made(library, monkeypatch):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    donations = manager.donations()
    winner = {}
    original = Donations.answers_for

    def answers_then_lose(self, *args):
        found = original(self, *args)
        if not winner:  # Another request inserts the check between this one's build and its insert.
            winner["id"] = self.start("receipt", receipt["record_id"])["id"]
        return found

    monkeypatch.setattr(Donations, "answers_for", answers_then_lose)
    assert donations.donate("receipt", receipt["record_id"])["id"] == winner["id"] and len(checks(manager)) == 1


@pytest.mark.parametrize("failure", [subprocess.TimeoutExpired("donation_worker", 120), ValueError("A page is too large.")])
def test_a_failing_page_worker_leaves_no_check_and_no_folder_and_the_page_gets_a_message(library, monkeypatch, failure):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])

    def broken(source, folder, mode):
        raise failure

    monkeypatch.setattr(Donations, "child", staticmethod(broken))
    with pytest.raises(ValueError) as raised:
        manager.donations().donate("receipt", receipt["record_id"])
    assert str(raised.value) == ("A page is too large." if isinstance(failure, ValueError) else "Its pages couldn't be prepared for donation. Try again.")
    assert checks(manager) == [] and not (manager.donations().root / "checks" / "1").exists()
    monkeypatch.undo()
    assert manager.donations().donate("receipt", receipt["record_id"])["status"] == "checked"  # Nothing is stuck.


def test_a_document_moved_to_trash_while_its_pages_are_made_leaves_no_row_and_no_folder(library, monkeypatch):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    original = Donations.prepare_pages

    def trash_first(self, *args):
        trash(manager, receipt["doc_id"])
        original(self, *args)

    monkeypatch.setattr(Donations, "prepare_pages", trash_first)
    with pytest.raises(ValueError, match="moved to Trash"):
        manager.donations().donate("receipt", receipt["record_id"])
    assert checks(manager) == []


# Read only (FR-06) -------------------------------------------------------------------------------------------------------------------

def test_sc14_donate_changes_nothing_but_its_check(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    stub = record_paystub(manager, model)
    for record_type, record in (("receipt", receipt), ("income_record", stub)):
        correct(manager, record_type, record["record_id"], **{"merchant": "Corner Deli West"} if record_type == "receipt" else {"net_pay": "39000.00"})
    confirm(manager, "receipt", receipt["record_id"])
    before = snapshot(manager.store)
    states_before = [ledger_state(manager, "receipt", receipt["record_id"]), ledger_state(manager, "income_record", stub["record_id"])]
    for record_type, record in (("receipt", receipt), ("income_record", stub)):
        manager.donations().donate(record_type, record["record_id"])
    assert len(checks(manager)) == 2
    assert snapshot(manager.store) == before
    assert [ledger_state(manager, "receipt", receipt["record_id"]), ledger_state(manager, "income_record", stub["record_id"])] == states_before


# What can be donated ---------------------------------------------------------------------------------------------------------------

def test_buildable_refuses_a_statement_a_rejected_record_a_trashed_document_and_a_changed_type(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    donations = manager.donations()
    with pytest.raises(ValueError, match="Statements are donated by checking them on the Donate page"):
        donations.buildable("statement", 1)
    with pytest.raises(ValueError, match="Only receipts, statements and pay stubs"):
        donations.buildable("bill", 1)
    assert donations.buildable("receipt", rid)[0]["id"] == rid
    correct(manager, "receipt", rid, document_kind="bill")  # The person recorded it as a bill after it was read as a receipt.
    for refuse in (donations.buildable, donations.start, donations.donate):
        with pytest.raises(ValueError, match="Its type was changed after it was read"):
            refuse("receipt", rid)
    correct(manager, "receipt", rid, document_kind="receipt")
    manager.ledger.review("receipt", rid, "rejected")
    with pytest.raises(ValueError, match="A rejected record can't be donated"):
        donations.buildable("receipt", rid)
    manager.ledger.review("receipt", rid, "verified")
    trash(manager, receipt["doc_id"])
    with pytest.raises(ValueError, match="Restore the document from Trash"):
        donations.buildable("receipt", rid)


def test_buildable_refuses_a_pdf_of_more_than_the_workers_page_limit(library, monkeypatch, tmp_path):
    manager, model = library
    from home_manager.documents import donations as module
    receipt = record_receipt(manager, model)
    assert manager.donations().buildable("receipt", receipt["record_id"])  # An image, whatever the limit.
    with manager.store.connection() as db:
        db.execute("UPDATE occurrences SET relative_path=replace(relative_path,'.png','.pdf') WHERE id=?", (receipt["doc_id"],))
        db.execute("UPDATE parse_runs SET result_json=json_set(result_json,'$.pages',json('[{\"method\":\"embedded_text\"},{\"method\":\"embedded_text\"}]'))")
    monkeypatch.setattr(module, "MAX_PAGES", 1)
    with pytest.raises(ValueError, match="Only documents of 1 to 1 pages can be donated"):
        manager.donations().buildable("receipt", receipt["record_id"])
    monkeypatch.setattr(module, "MAX_PAGES", 2)
    assert manager.donations().buildable("receipt", receipt["record_id"])


# Values the app worked out (OD-8, plan P2): never graded, never wrong ----------------------------------------------------------------
# Each case is recorded from a stubbed reading and confirmed (or not), so the key paths that tell a worked-out value from a printed one are pinned:
# a renamed header key or details flag turns these tests red instead of silently grading an app-made value correct.

def worked_out(manager, record_type, record_id):
    donations = manager.donations()
    _, run, _, normalized = donations.proposal(record_type, record_id)
    return donations.answers_for(record_type, record_id, normalized["document_type"], run, normalized)[2]


def saved_header(manager, record_type, record_id):
    with manager.store.connection() as db:
        run = db.execute(f"SELECT result_json FROM extraction_runs WHERE id=(SELECT extraction_run_id FROM {'receipts' if record_type == 'receipt' else 'income_records'} "
                         "WHERE id=?)", (record_id,)).fetchone()[0]
    return json.loads(run)["header"]


def donate_again(manager, record_type, record_id):
    """Remove the record's check (if any) and donate it afresh: its answers."""
    donations = manager.donations()
    for row in checks(manager):
        donations.delete(row["id"])
    return answers_of(manager, donations.donate(record_type, record_id)["id"])


def test_a_pay_stub_whose_taxes_come_from_its_tax_lines_leaves_taxes_unchecked_and_deductions_none_correct(library):
    manager, model = library
    stub = record_paystub(manager, model, tax_line=True)
    sid = stub["record_id"]
    # Shown from the lines (the column stays empty); total deductions is shown only and is no critical field, so it never reaches a donation.
    assert manager.ledger.record("income_record", sid)["worked_out"] == ["taxes_minor", "total_deductions_minor"]
    confirm(manager, "income_record", sid)
    assert worked_out(manager, "income_record", sid) == ["taxes_minor"]
    answers = answers_of(manager, manager.donations().donate("income_record", sid)["id"])
    assert states(answers)["taxes_minor"] == (None, "unchecked") and states(answers)["deductions_minor"] == (None, "correct")  # Nothing shown: graded.
    assert states(answers)["gross_pay_minor"] == (5200000, "correct")
    correct(manager, "income_record", sid, taxes="12000.00")  # The person's own value ends "worked out".
    assert worked_out(manager, "income_record", sid) == []
    assert states(donate_again(manager, "income_record", sid))["taxes_minor"] == (1200000, "fixed")


def test_a_dining_receipts_tip_worked_out_from_two_printed_lines_is_unchecked_until_you_type_one_and_again_after_undo(tmp_path, local_model):
    from test_dining_receipts import breakfast
    manager, run, _ = breakfast(tmp_path, local_model)
    try:
        rid = run["publication"]["id"]
        assert manager.ledger.record("receipt", rid)["tip_worked_out"] is True
        confirm(manager, "receipt", rid)
        assert worked_out(manager, "receipt", rid) == ["tip_minor"]
        assert states(donate_again(manager, "receipt", rid))["tip_minor"] == (879, "unchecked")  # Shown worked out, as the proposal's prefill.
        ids = correct(manager, "receipt", rid, tip="9.00")["correction_ids"]
        assert worked_out(manager, "receipt", rid) == []
        assert states(donate_again(manager, "receipt", rid))["tip_minor"] == (900, "fixed")
        manager.ledger.undo_corrections("receipt", rid, ids)  # Back to the first value: the app's again.
        assert worked_out(manager, "receipt", rid) == ["tip_minor"]
        assert states(donate_again(manager, "receipt", rid))["tip_minor"] == (879, "unchecked")
    finally:
        manager.close()


def test_a_receipt_printing_no_subtotal_leaves_it_unchecked_while_one_that_prints_it_is_correct(tmp_path, local_model):
    from test_receipt_tax_codes import S_LINES, reading, s_replies
    with reading(tmp_path, local_model, S_LINES, s_replies()) as (manager, _, rid):
        assert saved_header(manager, "receipt", rid)["subtotal"]["status"] == "missing"  # The reading's own header: no subtotal printed.
        confirm(manager, "receipt", rid)
        assert worked_out(manager, "receipt", rid) == ["subtotal_minor"]
        answers = donate_again(manager, "receipt", rid)
        assert states(answers)["subtotal_minor"] == (1377, "unchecked") and states(answers)["total_minor"] == (1429, "correct")
        correct(manager, "receipt", rid, merchant="Synth Mart Two")
    # The default receipt prints its subtotal: graded (test_sc02 shows the values).


def test_an_unconfirmed_record_with_a_worked_out_field_never_gets_it_correct(tmp_path, local_model):
    from test_receipt_tax_codes import S_LINES, reading, s_replies
    with reading(tmp_path, local_model, S_LINES, s_replies()) as (manager, _, rid):
        with pytest.raises(ValueError, match=NOTHING):  # Verified by the app, no correction: nothing graded.
            manager.donations().donate("receipt", rid)
        correct(manager, "receipt", rid, tax="0.52")
        answers = donate_again(manager, "receipt", rid)
        assert states(answers)["tax_minor"] == (52, "fixed") and states(answers)["subtotal_minor"] == (1377, "unchecked")
        assert row_of(manager, 1)["built_from"] == "corrections" and "correct" not in {state for _, state in states(answers).values()}


def test_a_return_receipt_with_a_printed_subtotal_is_correct_by_magnitude(tmp_path, local_model):
    from test_returns import RETURN, item, read, summary_of
    summary = summary_of(RETURN, ("25.00", "Subtotal 25.00"), ("2.00", "Tax 2.00"), ("27.00", "REFUND TOTAL 27.00"), ("REFUND TOTAL", "REFUND TOTAL 27.00"))
    manager, *_, run = read(tmp_path, local_model, RETURN, summary, [item(RETURN, "TOWEL SET 25.00", "TOWEL SET", "25.00", True)])
    try:
        rid = run["publication"]["id"]
        confirm(manager, "receipt", rid)
        assert worked_out(manager, "receipt", rid) == []
        answers = donate_again(manager, "receipt", rid)
        assert states(answers)["subtotal_minor"] == (-2500, "correct") and states(answers)["total_minor"] == (-2700, "correct")
    finally:
        manager.close()


# Bills -------------------------------------------------------------------------------------------------------------------------------

def bill_store(manager):
    """What bill_run's `pdf_store` is: the inbox and the store of the library the bill is read into."""
    return manager.store.library.inbox, manager.store


def donated_bill(manager, run):
    """Confirm a recorded bill and donate it: (its answers, the fields the app worked out)."""
    bid = run.run["publication"]["id"]
    confirm(manager, "receipt", bid)
    return donate_again(manager, "receipt", bid), worked_out(manager, "receipt", bid)


def test_a_bill_printing_no_new_charges_counts_the_lines_sum_and_leaves_total_unchecked(library):
    from test_bill_engine_record import r1_run
    manager, model = library
    run = r1_run(bill_store(manager), model, "b")
    assert saved_header(manager, "receipt", run.run["publication"]["id"])["new_charges"]["status"] == "missing"
    answers, worked = donated_bill(manager, run)
    assert states(answers)["total_minor"] == (9755, "unchecked")  # The lines' sum is the proposal's prefill, not an answer.
    assert "total_minor" in worked and states(answers)["due_date"][1] == "correct"


def test_new_charges_worked_out_from_the_amount_due_previous_balance_and_payments_are_unchecked(library):
    from test_bill_engine_record import r2_run
    manager, model = library
    run = r2_run(bill_store(manager), model, "r2")
    details = run.record["details"]
    assert details["new_charges"]["worked_out"]["amount_due"] == 14755  # FR-118's flag, the key a renamed field would break.
    answers, worked = donated_bill(manager, run)
    assert states(answers)["total_minor"][1] == "unchecked" and "total_minor" in worked


def test_an_amount_due_worked_out_from_carried_amounts_is_unchecked_by_its_flag(library):
    import bill_engine_fixtures as bf
    from test_bill_engine_record import UTIL_FIELDS, bill_run
    manager, model = library
    fields = {**UTIL_FIELDS, "amount_due": ("62.91", "62.91", "62.91"), "new_charges": ("62.91", "62.91", "62.91")}
    run = bill_run(bill_store(manager), model, bf.due_carried_pages(), bf.STUB_UTIL_WRONG, fields)
    assert run.record["amount_due_minor"] == 12755 and run.record["details"]["amount_due_worked_out"]  # FR-142 b's flag.
    answers, worked = donated_bill(manager, run)
    assert states(answers)["amount_due_minor"][1] == "unchecked" and "amount_due_minor" in worked


def test_model_new_charges_citing_a_due_now_line_are_dropped_so_total_is_unchecked_although_the_header_holds_a_value(library):
    import bill_engine_fixtures as bf
    from test_bill_printed_total import WRONG, scanned_total
    manager, model = library
    run = scanned_total(bill_store(manager), model, bf.total_transcription(), WRONG)
    bid = run.run["publication"]["id"]
    header = saved_header(manager, "receipt", bid)
    assert header["new_charges"]["value"] == "62.91" and header["new_charges"]["status"] == "proposed"  # The header keeps the model's value ...
    assert run.record["total_minor"] == 166791  # ... while the lines' sum is what counts.
    answers, worked = donated_bill(manager, run)
    assert states(answers)["total_minor"][1] == "unchecked" and "total_minor" in worked


def test_a_photographed_bill_whose_amount_due_is_set_to_the_held_new_charges_has_it_unchecked(library):
    import bill_engine_fixtures as bf
    from test_bill_printed_total import FIELDS, scanned_total
    manager, model = library
    run = scanned_total(bill_store(manager), model, bf.total_transcription(), FIELDS)
    assert run.record["amount_due_minor"] == run.record["total_minor"] == 166791  # The total is the amount due; no flag is stored.
    assert "amount_due_worked_out" not in (run.record["details"] or {})
    answers, worked = donated_bill(manager, run)
    assert states(answers)["amount_due_minor"][1] == "unchecked" and "amount_due_minor" in worked
    assert states(answers)["total_minor"] == (166791, "correct")  # The total is printed.


def test_the_bill_column_engine_writes_the_new_charges_into_the_headers_amount_due_and_it_is_still_unchecked(library):
    import bill_engine_fixtures as bf
    from test_bill_printed_total import FIELDS, total
    manager, model = library
    fields = {name: found for name, found in FIELDS.items() if name != "amount_due"}  # A due-now line and a new-charges total, but no amount due.
    run = total(bill_store(manager), model, fields=fields, pages=bf.total_pages())
    bid = run.run["publication"]["id"]
    stored = run.record["amount_due_minor"]
    header = saved_header(manager, "receipt", bid)
    assert header["amount_due"]["status"] == "proposed" and header["amount_due"]["value"] == f"{stored // 100}.{stored % 100:02d}"  # Equal to the stored value ...
    assert "amount_due_worked_out" not in (run.record["details"] or {})  # ... with no flag ...
    answers, worked = donated_bill(manager, run)
    assert states(answers)["amount_due_minor"][1] == "unchecked" and "amount_due_minor" in worked  # ... yet it is the engine's, not printed.


def test_a_bill_printing_both_new_charges_and_amount_due_has_both_correct(library):
    manager, model = library
    bill = seed_bill(manager, model)
    confirm(manager, "receipt", bill["record_id"])
    assert worked_out(manager, "receipt", bill["record_id"]) == []
    answers = donate_again(manager, "receipt", bill["record_id"])
    assert states(answers)["total_minor"] == (6799, "correct") and states(answers)["amount_due_minor"] == (7999, "correct")
