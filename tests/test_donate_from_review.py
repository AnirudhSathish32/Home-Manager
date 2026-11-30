"""Donate from the document page, at service level (specs/donate-from-viewer: SC-02, SC-03, SC-05, SC-06, SC-07, SC-14).

Records are drawn, read by the fake models and recorded like tests/seed_documents.py does; the check rows are read back with SQL and
parsed by Answers, never through the code under test."""

import io
import json
import re
import subprocess
import zipfile

from PIL import Image
import pytest

from donation_fixtures import answers_of, confirm, correct, record_paystub, record_receipt, reject_and_undo, row_of, snapshot, states, trash, wait_for_review
from home_manager.app.manager import Manager
from home_manager.core.answers import Answers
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
        "receipt_kind": ("general", "correct"), "merchant": ("Corner Deli", "correct"), "purchase_date": ("2026-09-22", "correct"), "currency": ("USD", "correct"),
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


# Records waiting for review (not accepted into the ledger) ----------------------------------------------------------------------------------------------------------

def test_sc05_a_receipt_waiting_for_review_with_a_corrected_merchant_donates_only_the_merchant_fixed(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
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
    wait_for_review(manager, "receipt", receipt["record_id"])
    correct(manager, "receipt", receipt["record_id"], tax="0.99")
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert states(answers)["tax_minor"] == (99, "fixed") and states(answers)["total_minor"] == (1249, "unchecked")


def test_an_unconfirmed_receipt_with_no_correction_cant_be_donated_from_its_review(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    with pytest.raises(ValueError, match=NOTHING):
        manager.donations().donate("receipt", receipt["record_id"])
    assert checks(manager) == [] and not (manager.donations().root / "checks").exists()


def test_a_correction_undone_to_the_first_value_leaves_nothing_graded(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    ids = correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")["correction_ids"]
    manager.ledger.undo_corrections("receipt", receipt["record_id"], ids)
    with pytest.raises(ValueError, match=NOTHING):
        manager.donations().donate("receipt", receipt["record_id"])


def test_an_automatically_verified_receipt_is_accepted_so_it_donates_as_reviewed_with_every_field_correct(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    with manager.store.connection() as db:
        assert tuple(db.execute("SELECT review_status,review_source FROM receipts WHERE id=?", (receipt["record_id"],)).fetchone()) == ("verified", "automatic")
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert row_of(manager, 1)["built_from"] == "review" and {state for _, state in states(answers).values()} == {"correct"}
    assert (answers.rows_state, answers.rows_complete) == ("correct", True)


def test_an_automatically_verified_receipt_with_a_corrected_merchant_donates_it_fixed_and_the_rest_correct(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")
    answers = answers_of(manager, manager.donations().donate("receipt", receipt["record_id"])["id"])
    assert row_of(manager, 1)["built_from"] == "review" and states(answers)["merchant"] == ("Corner Deli West", "fixed")
    assert states(answers)["total_minor"] == (1249, "correct")



def test_a_receipts_kind_is_graded_correct_when_the_reading_chose_it_and_fixed_with_no_proposal_when_you_changed_it(library):
    """docs/evals.md "Donating from the document page": the kind is a checked value. Change kind… reads the receipt as your kind, so the model
    proposed nothing: the proposal holds no kind and the answer is fixed, never correct."""
    manager, model = library
    kept = record_receipt(manager, model)
    assert states(answers_of(manager, manager.donations().donate("receipt", kept["record_id"])["id"]))["receipt_kind"] == ("general", "correct")
    changed = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    model["outputs"] = changed["outputs"]
    manager.change_kind(changed["record_id"], "grocery")
    manager.future.result(timeout=60)
    with manager.store.connection() as db:
        assert db.execute("SELECT receipt_kind FROM receipts WHERE id=?", (changed["record_id"],)).fetchone()[0] == "grocery"
    check = manager.donations().donate("receipt", changed["record_id"])
    assert states(answers_of(manager, check["id"]))["receipt_kind"] == ("grocery", "fixed")
    assert json.loads(row_of(manager, check["id"])["proposal_json"])["normalized"]["fields"]["receipt_kind"] is None
    shown = {field["name"]: field for field in manager.donations().get(check["id"])["fields"]}["receipt_kind"]
    assert (shown["kind"], shown["options"], shown["proposed"], shown["label"]) == ("choice", ["fuel", "dining", "grocery", "general"], "", "Receipt kind")

def test_a_rejection_undone_leaves_the_record_accepted_so_it_donates_as_reviewed(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    reject_and_undo(manager, "receipt", rid)
    answers = answers_of(manager, manager.donations().donate("receipt", rid)["id"])
    assert row_of(manager, 1)["built_from"] == "review" and {state for _, state in states(answers).values()} == {"correct"}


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


def check_of(manager, record_type, record_id):
    return next(row for row in checks(manager) if (row["record_type"], row["record_id"]) == (record_type, record_id))


@pytest.mark.parametrize("by", ["donate", "start"])
def test_a_failing_worker_after_its_check_was_trashed_and_another_made_leaves_the_other_untouched(library, monkeypatch, by):
    """R1-1: A's document is trashed while its pages are made and B's check is made meanwhile; A's worker then fails. B's row, answers and folder survive."""
    manager, model = library
    first = record_receipt(manager, model)
    second = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    confirm(manager, "receipt", first["record_id"])
    confirm(manager, "receipt", second["record_id"])
    donations = manager.donations()
    original = Donations.prepare_pages
    made = {}

    def trash_make_other_then_fail(self, *args):
        if made:
            return original(self, *args)  # B's own pages.
        made["a"] = True
        original(self, *args)  # A's folder exists, as a worker that failed late leaves it.
        trash(manager, first["doc_id"])
        made["b"] = donations.donate("receipt", second["record_id"])
        raise subprocess.TimeoutExpired("donation_worker", 120)

    monkeypatch.setattr(Donations, "prepare_pages", trash_make_other_then_fail)
    with pytest.raises((ValueError, subprocess.TimeoutExpired)):
        (donations.donate if by == "donate" else donations.start)("receipt", first["record_id"])
    other = check_of(manager, "receipt", second["record_id"])
    assert other["id"] == made["b"]["id"] and [row["record_id"] for row in checks(manager)] == [second["record_id"]]
    assert list((donations.folder(other["id"]) / "pages").iterdir())
    assert donations.get(other["id"])["id"] == other["id"]


def test_a_failing_worker_never_touches_a_row_that_took_its_id_even_if_one_is_made_to_reuse_it(library, monkeypatch):
    """R1-1 (b): the id is forced onto another record's check, as an older database without AUTOINCREMENT could; the failing worker leaves it alone."""
    manager, model = library
    first = record_receipt(manager, model)
    second = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    confirm(manager, "receipt", first["record_id"])
    confirm(manager, "receipt", second["record_id"])
    donations = manager.donations()
    original = Donations.prepare_pages
    taken = {}

    def trash_and_hand_the_id_to_b_then_fail(self, check_id, *args):
        original(self, check_id, *args)
        trash(manager, first["doc_id"])
        with manager.store.connection() as db:
            doc = db.execute("SELECT id FROM occurrences WHERE id=?", (second["doc_id"],)).fetchone()["id"]
            blob = db.execute("SELECT blob_hash FROM receipts WHERE id=?", (second["record_id"],)).fetchone()["blob_hash"]
            db.execute("INSERT INTO donation_checks(id,document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,"
                       "answers_json,source_kind,status,created_at,updated_at) VALUES(?,?,?,'receipt',?,'receipt','run','v','{}','{\"b\":1}','scan','draft','t','t')",
                       (check_id, doc, blob, second["record_id"]))
        (donations.folder(check_id) / "pages").mkdir(parents=True)  # Trash removed A's folder; this one is B's.
        (donations.folder(check_id) / "pages" / "b.png").write_bytes(b"B")
        taken["id"] = check_id
        raise subprocess.TimeoutExpired("donation_worker", 120)

    monkeypatch.setattr(Donations, "prepare_pages", trash_and_hand_the_id_to_b_then_fail)
    with pytest.raises(ValueError, match="moved to Trash"):
        donations.donate("receipt", first["record_id"])
    assert [(row["id"], row["answers_json"]) for row in checks(manager)] == [(taken["id"], '{"b":1}')]
    assert (donations.folder(taken["id"]) / "pages" / "b.png").read_bytes() == b"B"


def test_a_document_trashed_and_its_id_taken_while_pages_are_made_leaves_the_other_check_when_the_worker_succeeds(library, monkeypatch):
    """The success path also checks it still owns the row before returning or removing a folder."""
    manager, model = library
    first = record_receipt(manager, model)
    second = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    confirm(manager, "receipt", first["record_id"])
    confirm(manager, "receipt", second["record_id"])
    donations = manager.donations()
    original = Donations.prepare_pages
    made = {}

    def trash_and_donate_other(self, *args):
        original(self, *args)
        if not made:
            made["a"] = True
            trash(manager, first["doc_id"])
            made["b"] = donations.donate("receipt", second["record_id"])

    monkeypatch.setattr(Donations, "prepare_pages", trash_and_donate_other)
    with pytest.raises(ValueError, match="moved to Trash"):
        donations.donate("receipt", first["record_id"])
    assert [row["id"] for row in checks(manager)] == [made["b"]["id"]] and (donations.folder(made["b"]["id"]) / "pages").exists()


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
        db.execute("UPDATE occurrences SET relative_path=replace(relative_path,'.jpg','.pdf') WHERE id=?", (receipt["doc_id"],))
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
        wait_for_review(manager, "receipt", rid)
        with pytest.raises(ValueError, match=NOTHING):  # Waiting for review, no correction: nothing graded.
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


# What the document page offers (record_state, FR-02, FR-05, FR-07, SC-04, SC-13) ---------------------------------------------------

def offered(manager, record_type, record_id):
    state = manager.donations().record_state(record_type, record_id)
    return state["action"], state["reason"]


def test_a_confirmed_receipt_and_an_unconfirmed_one_with_a_correction_are_offered_donate_and_reading_the_state_makes_no_check(library):
    manager, model = library
    confirmed = record_receipt(manager, model)
    confirm(manager, "receipt", confirmed["record_id"])
    corrected = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    wait_for_review(manager, "receipt", corrected["record_id"])
    correct(manager, "receipt", corrected["record_id"], merchant="Second Deli West")
    before = snapshot(manager.store)
    state = manager.donations().record_state("receipt", confirmed["record_id"])
    assert (state["action"], state["reason"], state["check"], state["reviewed"]) == ("donate", None, None, True)
    assert (state["document_id"], state["name"], state["record_type"], state["record_id"]) == (confirmed["doc_id"], "Corner Deli - Lunch", "receipt", confirmed["record_id"])
    state = manager.donations().record_state("receipt", corrected["record_id"])
    assert (state["action"], state["check"], state["reviewed"]) == ("donate", None, False)
    assert checks(manager) == [] and snapshot(manager.store) == before and not (manager.donations().root / "checks").exists()


def test_a_receipt_waiting_for_review_with_no_correction_is_offered_check_and_donate_and_accepted_ones_donate(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    automatic = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    undone = record_receipt(manager, model, name="third-deli.png", merchant="THIRD DELI")
    reject_and_undo(manager, "receipt", undone["record_id"])
    state = manager.donations().record_state("receipt", receipt["record_id"])
    assert (state["action"], state["reason"], state["check"], state["reviewed"]) == ("check_and_donate", None, None, False)
    for record in (automatic, undone):  # Accepted into the ledger, whoever verified it.
        state = manager.donations().record_state("receipt", record["record_id"])
        assert (state["action"], state["reason"], state["check"], state["reviewed"]) == ("donate", None, None, True)
    assert checks(manager) == []
    correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")  # A correction grades the merchant: Donate now builds it.
    assert offered(manager, "receipt", receipt["record_id"]) == ("donate", None)
    assert checks(manager) == []


def test_a_check_made_by_hand_is_offered_open_check_and_a_built_one_in_donation(library):
    manager, model = library
    by_hand = record_receipt(manager, model)
    built = record_paystub(manager, model)
    confirm(manager, "income_record", built["record_id"])
    draft = manager.donations().start("receipt", by_hand["record_id"])
    check = manager.donations().donate("income_record", built["record_id"])
    state = manager.donations().record_state("receipt", by_hand["record_id"])
    assert (state["action"], state["check"]) == ("open_check", {"id": draft["id"], "status": "draft", "built_from": None, "source_kind": draft["source_kind"],
                                                                 "exported_in": None, "opened_at": None, "stale": None})
    state = manager.donations().record_state("income_record", built["record_id"])
    assert (state["action"], state["reason"], state["reviewed"]) == ("in_donation", None, True)
    assert state["check"] == {"id": check["id"], "status": "checked", "built_from": "review", "source_kind": check["source_kind"],
                              "exported_in": None, "opened_at": None, "stale": None}
    assert row_of(manager, check["id"])["opened_at"] is None  # Reading the state never marks a check opened.


def test_donated_says_whether_it_made_the_check_and_returns_the_state(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    first = manager.donations().donated("receipt", receipt["record_id"])
    second = manager.donations().donated("receipt", receipt["record_id"])
    assert (first["created"], second["created"]) == (True, False)
    assert first["action"] == second["action"] == "in_donation" and first["check"] == second["check"] and len(checks(manager)) == 1


def test_a_statement_is_offered_nothing_whatever_checks_it_has(library):
    from seed_documents import seed_statement
    manager, model = library
    statement = seed_statement(manager, model)
    state = manager.donations().record_state("statement", statement["record_id"])
    assert (state["action"], state["reason"], state["check"]) == (None, "Statements are donated by checking them on the Donate page.", None)
    check = manager.donations().start("statement", statement["record_id"])
    state = manager.donations().record_state("statement", statement["record_id"])
    assert state["action"] is None and state["check"]["id"] == check["id"] and state["reason"].startswith("Statements are donated")
    with pytest.raises(ValueError, match="Statements are donated"):
        manager.donations().donate("statement", statement["record_id"])
    with pytest.raises(ValueError, match="Financial record not found"):
        manager.donations().record_state("receipt", 999)
    with pytest.raises(ValueError, match="Only receipts, statements and pay stubs"):
        manager.donations().record_state("bill", 1)


def test_sc13_a_rejected_a_trashed_and_a_retyped_record_are_offered_nothing_with_the_reason(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    rid = receipt["record_id"]
    confirm(manager, "receipt", rid)
    manager.ledger.review("receipt", rid, "rejected")
    assert offered(manager, "receipt", rid) == (None, "A rejected record can't be donated.")
    manager.ledger.review("receipt", rid, "needs_review")  # Undo, then Confirm again.
    manager.ledger.review("receipt", rid, "verified")
    assert offered(manager, "receipt", rid)[0] == "donate"
    correct(manager, "receipt", rid, document_kind="bill")  # Recorded as a bill after it was read as a receipt: the Donate page's Check refuses it too.
    assert offered(manager, "receipt", rid) == (None, "Its type was changed after it was read, so it can't be donated.")
    with pytest.raises(ValueError, match="Its type was changed after it was read"):
        manager.donations().start("receipt", rid)
    correct(manager, "receipt", rid, document_kind="receipt")
    trash(manager, receipt["doc_id"])
    assert offered(manager, "receipt", rid) == (None, "Restore the document from Trash before donating it.")


def test_sc13_a_file_with_several_receipts_a_confirmed_image_group_and_a_long_pdf_are_offered_nothing(library, monkeypatch):
    from home_manager.documents import donations as module
    manager, model = library
    first = record_receipt(manager, model)
    second = record_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    third = record_receipt(manager, model, name="third-deli.png", merchant="THIRD DELI")
    for record in (first, second, third):
        confirm(manager, "receipt", record["record_id"])
        assert offered(manager, "receipt", record["record_id"])[0] == "donate"
    with manager.store.connection() as db:
        db.execute("UPDATE extraction_runs SET result_json=json_set(result_json,'$.segments',json('[{\"first_line\":\"line-1\"}]')) WHERE id=(SELECT extraction_run_id FROM receipts WHERE id=?)",
                   (first["record_id"],))
        db.execute("INSERT INTO document_groups(id,status,reason,created_at,updated_at) VALUES(1,'confirmed','test','2026-09-22','2026-09-22')")
        db.execute("INSERT INTO document_group_pages(group_id,occurrence_id,page_no) VALUES(1,?,1)", (second["doc_id"],))
        db.execute("UPDATE occurrences SET relative_path=replace(relative_path,'.jpg','.pdf') WHERE id=?", (third["doc_id"],))
        db.execute("UPDATE parse_runs SET result_json=json_set(result_json,'$.pages',json('[{\"method\":\"embedded_text\"},{\"method\":\"embedded_text\"}]')) "
                   "WHERE id=(SELECT parse_run_id FROM extraction_runs WHERE id=(SELECT extraction_run_id FROM receipts WHERE id=?))", (third["record_id"],))
    monkeypatch.setattr(module, "MAX_PAGES", 1)
    assert offered(manager, "receipt", first["record_id"]) == (None, "A file holding several receipts can't be donated yet.")
    assert offered(manager, "receipt", second["record_id"]) == (None, "Documents combined from several images can't be donated yet.")
    assert offered(manager, "receipt", third["record_id"]) == (None, "Only documents of 1 to 1 pages can be donated.")


def test_sc13_a_record_of_an_earlier_version_is_offered_nothing_and_the_latest_version_is_asked_for(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    assert offered(manager, "receipt", receipt["record_id"])[0] == "donate"
    with manager.store.connection() as db:  # A new version of the document, as a rescanned Inbox file makes (the record belongs to the first).
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,?,?)", ("b" * 64, 1, "2026-09-23T00:00:00Z"))
        db.execute("INSERT INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)", (receipt["doc_id"], "b" * 64, "2026-09-23T00:00:00Z", 1))
        db.execute("UPDATE occurrences SET current_hash=? WHERE id=?", ("b" * 64, receipt["doc_id"]))
    assert len(manager.store.versions(receipt["doc_id"])) == 2
    assert offered(manager, "receipt", receipt["record_id"]) == (None, "Open the latest version of this document to donate it.")


# Trash and Restore (OD-5) ------------------------------------------------------------------------------------------------------------

def restore(manager, doc_id):
    manager.library_action(doc_id, manager.store.document_version(doc_id)[1]["hash"], "restore")


def test_od5_a_donated_receipt_moved_to_trash_and_restored_is_offered_donate_again_with_a_new_check(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    other = record_paystub(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    confirm(manager, "income_record", other["record_id"])
    old = manager.donations().donate("receipt", receipt["record_id"])
    manager.donations().donate("income_record", other["record_id"])
    trash(manager, receipt["doc_id"])
    assert [row["record_type"] for row in checks(manager)] == ["income_record"] and not manager.donations().folder(old["id"]).exists()
    restore(manager, receipt["doc_id"])
    state = manager.donations().record_state("receipt", receipt["record_id"])
    assert (state["action"], state["check"]) == ("donate", None)
    new = manager.donations().donated("receipt", receipt["record_id"])
    assert new["created"] is True and new["check"]["id"] != old["id"] and new["check"]["opened_at"] is None and new["action"] == "in_donation"
    assert len(checks(manager)) == 2


def test_od5_a_receipt_waiting_for_review_with_a_manual_check_is_offered_check_and_donate_after_trash_and_restore(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    manager.donations().start("receipt", receipt["record_id"])
    assert offered(manager, "receipt", receipt["record_id"])[0] == "open_check"
    trash(manager, receipt["doc_id"])
    restore(manager, receipt["doc_id"])
    state = manager.donations().record_state("receipt", receipt["record_id"])
    assert (state["action"], state["check"]) == ("check_and_donate", None) and checks(manager) == []


# Built checks stay current, are saved and exported (FR-08 to FR-11, FR-13; SC-09 to SC-12, SC-14, SC-16; OD-7, OD-8, OD-12) ----------------------

def exported(manager, check_ids):
    """(the export's answer, {member: bytes} of its zip)."""
    result = manager.donations().export(check_ids, donor="d07")
    with zipfile.ZipFile(manager.donations().bundle_file(result["name"])) as bundle:
        return result, {name: bundle.read(name) for name in bundle.namelist()}


def export_files(manager):
    folder = manager.donations().root / "exports"
    return sorted(path.name for path in folder.glob("*")) if folder.exists() else []


def answers_in(files, index=0):
    """The Answers of the index-th case of an export."""
    case = json.loads(files["manifest.json"])["cases"][index]
    return Answers.model_validate_json(files[f"cases/{case['case_id']}/answers.json"])


def donated_receipt(manager, model, name="corner-deli.png", merchant="CORNER DELI", confirmed=True):
    receipt = record_receipt(manager, model, name=name, merchant=merchant)
    if confirmed:
        confirm(manager, "receipt", receipt["record_id"])
    return receipt, manager.donations().donate("receipt", receipt["record_id"])


def test_sc09_a_tax_corrected_after_donating_is_exported_fixed_and_corrected_back_to_the_proposal_it_is_correct(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    assert states(answers_of(manager, check["id"]))["tax_minor"] == (99, "correct")
    correct(manager, "receipt", receipt["record_id"], tax="1.50")
    _, files = exported(manager, [check["id"]])
    assert states(answers_in(files))["tax_minor"] == (150, "fixed")
    assert states(answers_of(manager, check["id"]))["tax_minor"] == (150, "fixed")  # The rebuilt answers were saved after the zip was complete.
    correct(manager, "receipt", receipt["record_id"], tax="0.99")
    _, files = exported(manager, [check["id"]])
    assert states(answers_in(files))["tax_minor"] == (99, "correct")
    assert json.loads(files["manifest.json"])["cases"][0]["answers_from"] == "review"


def test_get_follows_the_record_without_churning_an_unchanged_check_and_record_state_never_saves_a_rebuild(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    first = row_of(manager, check["id"])
    manager.donations().get(check["id"])
    assert row_of(manager, check["id"]) == first  # An unchanged check is not rewritten by opening it.
    correct(manager, "receipt", receipt["record_id"], tax="1.50")
    state = manager.donations().record_state("receipt", receipt["record_id"])
    assert state["check"]["stale"] is None and row_of(manager, check["id"]) == first  # Reading the state is read only.
    opened = manager.donations().get(check["id"])
    assert {field["name"]: (field["value"], field["state"]) for field in opened["fields"]}["tax_minor"] == (150, "fixed")
    after = row_of(manager, check["id"])
    assert states(answers_of(manager, check["id"]))["tax_minor"] == (150, "fixed") and after["opened_at"] is None and after["built_from"] == "review"
    assert (opened["built_from"], opened["answers_from"], opened["stale"]) == ("review", "review", None)


def stale_cases():
    def rejected(manager, receipt):
        manager.ledger.review("receipt", receipt["record_id"], "rejected")
        return "A rejected record can't be donated."

    def no_longer_confirmed(manager, receipt):
        manager.ledger.review("receipt", receipt["record_id"], "needs_review")  # Undo.
        return "It is no longer accepted into your ledger."

    def pages_gone(manager, receipt):
        check_id = checks(manager)[0]["id"]
        for page in (manager.donations().folder(check_id) / "pages").glob("page-*.png"):
            page.unlink()
        return "Its page images are missing."

    return [rejected, no_longer_confirmed, pages_gone]


@pytest.mark.parametrize("make_stale", stale_cases(), ids=lambda function: function.__name__)
def test_sc10_a_check_whose_record_changed_is_stale_shown_without_changing_its_answers_and_refused_at_export_with_nothing_written(library, make_stale):
    manager, model = library
    receipt, stale = donated_receipt(manager, model)
    _, good = donated_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    reason = make_stale(manager, receipt)
    before = [row_of(manager, stale["id"]), row_of(manager, good["id"])]
    shown = manager.donations().get(stale["id"])
    assert reason in shown["stale"] and (shown["built_from"], shown["status"]) == ("review", "checked")
    assert manager.donations().record_state("receipt", receipt["record_id"])["check"]["stale"] == shown["stale"]
    assert manager.donations().get(good["id"])["stale"] is None
    with pytest.raises(ValueError, match=r"These can't be donated now: [^:]*Corner.Deli[^:]*: " + reason[:20]) as refused:
        exported(manager, [stale["id"], good["id"]])
    assert "second-deli" not in str(refused.value) and "Remove them from your donation" in str(refused.value)
    assert export_files(manager) == [] and [row_of(manager, stale["id"]), row_of(manager, good["id"])] == before  # Nothing written: no zip, no row change.
    assert ".." not in str(refused.value) and str(refused.value).count(reason.rstrip(".") + ".") == 1  # One full stop after the reason, whatever it ended with.


def test_the_refusal_for_a_rejected_record_reads_cleanly_with_no_double_full_stop(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    manager.ledger.review("receipt", receipt["record_id"], "rejected")
    with pytest.raises(ValueError) as refused:
        exported(manager, [check["id"]])
    # A rejected record drops out of the library title, so the check is named by its organized file name, as the Documents list names it.
    assert re.fullmatch(r"These can't be donated now: 2026-09-22__Corner_Deli__Receipts__\w+\.jpg: A rejected record can't be donated\. "
                        r"Remove them from your donation, or check them on the Donate page\.", str(refused.value))


def test_a_record_read_again_after_donating_makes_its_check_stale_and_export_refuses_it(tmp_path, local_model):
    from test_dining_receipts import breakfast, breakfast_stub, read_again
    manager, run, _ = breakfast(tmp_path, local_model)
    try:
        rid = run["publication"]["id"]
        wait_for_review(manager, "receipt", rid)
        correct(manager, "receipt", rid, tip="9.00")  # Waiting for review, but a hand correction: Donate builds it from the correction.
        check = manager.donations().donate("receipt", rid)
        assert row_of(manager, check["id"])["built_from"] == "corrections" and manager.donations().get(check["id"])["stale"] is None
        read_again(manager, local_model, breakfast_stub("B0")[2])
        stale = manager.donations().get(check["id"])["stale"]
        assert "read again after you donated it" in stale
        with pytest.raises(ValueError, match="read again after you donated it"):
            exported(manager, [check["id"]])
        assert export_files(manager) == []
    finally:
        manager.close()


def test_two_stale_checks_in_one_export_are_both_named_in_one_refusal(library):
    manager, model = library
    first, check_a = donated_receipt(manager, model)
    second, check_b = donated_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    for receipt in (first, second):
        manager.ledger.review("receipt", receipt["record_id"], "rejected")
    with pytest.raises(ValueError) as refused:
        exported(manager, [check_a["id"], check_b["id"]])
    assert re.search(r"Corner_Deli\w+\.jpg: A rejected record", str(refused.value)) and re.search(r"Second_Deli\w+\.jpg: A rejected record", str(refused.value))
    assert str(refused.value).count("These can't be donated now") == 1 and export_files(manager) == []
    assert ".." not in str(refused.value) and re.search(r"donated; \S+Second_Deli", str(refused.value))


@pytest.mark.parametrize("opened_between", [False, True])
def test_a_check_built_from_corrections_follows_a_later_confirm_and_after_undo_exports_only_its_corrections(library, opened_between):
    manager, model = library
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    correct(manager, "receipt", receipt["record_id"], merchant="Corner Deli West")
    check = manager.donations().donate("receipt", receipt["record_id"])
    assert row_of(manager, check["id"])["built_from"] == "corrections"
    assert states(answers_of(manager, check["id"]))["merchant"] == ("Corner Deli West", "fixed")
    assert states(answers_of(manager, check["id"]))["total_minor"] == (1249, "unchecked")
    confirm(manager, "receipt", receipt["record_id"])
    rebuilt, stale, _ = manager.donations().rebuild(row_of(manager, check["id"]))  # Confirmed by you now: the rest is graded too (read only).
    assert stale is None and states(rebuilt)["total_minor"] == (1249, "correct") and states(answers_of(manager, check["id"]))["total_minor"] == (1249, "unchecked")
    if opened_between:  # Opening saves the rebuild; the outcome below must not depend on it.
        shown = manager.donations().get(check["id"])
        assert shown["stale"] is None and shown["built_from"] == "corrections" and states(answers_of(manager, check["id"]))["total_minor"] == (1249, "correct")
    manager.ledger.review("receipt", receipt["record_id"], "needs_review")  # Undo.
    _, files = exported(manager, [check["id"]])
    assert states(answers_in(files))["merchant"] == ("Corner Deli West", "fixed") and states(answers_in(files))["total_minor"] == (1249, "unchecked")
    assert manager.donations().get(check["id"])["stale"] is None and row_of(manager, check["id"])["built_from"] == "corrections"


def test_a_successful_export_marks_exactly_its_rows_with_its_file_and_leaves_the_rest_and_opened_alone(library):
    manager, model = library
    _, first = donated_receipt(manager, model)
    _, second = donated_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    stub = record_paystub(manager, model)
    confirm(manager, "income_record", stub["record_id"])
    third = manager.donations().donate("income_record", stub["record_id"])
    result, files = exported(manager, [first["id"], third["id"]])
    marked = {row["id"]: (row["exported_in"], row["exported_at"], row["opened_at"]) for row in checks(manager)}
    assert marked[first["id"]][0] == marked[third["id"]][0] == result["name"] and marked[first["id"]][1] and marked[third["id"]][1]
    assert marked[first["id"]][2] is None and marked[second["id"]] == (None, None, None)
    assert [case["answers_from"] for case in json.loads(files["manifest.json"])["cases"]] == ["review", "review"]


def box(manager, check_id):
    return manager.donations().save(check_id, {}, redactions=[{"page": 1, "x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}])


def test_sc11_a_built_check_takes_a_redaction_box_keeps_following_its_record_and_burns_the_box_into_the_export(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    saved = box(manager, check["id"])
    row = row_of(manager, check["id"])
    assert (row["built_from"], row["status"]) == ("review", "checked") and saved["redactions"] and saved["stale"] is None
    correct(manager, "receipt", receipt["record_id"], total="12.99")
    _, files = exported(manager, [check["id"]])
    case = json.loads(files["manifest.json"])["cases"][0]
    assert case["redacted"] is True and case["original"].endswith(".png") and states(answers_in(files))["total_minor"] == (1299, "fixed")
    image = Image.open(io.BytesIO(files[case["original"]])).convert("RGB")
    assert image.getpixel((image.width // 2, image.height // 2)) == (0, 0, 0)


def test_saving_answers_on_a_built_check_is_refused_and_changes_nothing(library):
    manager, model = library
    _, check = donated_receipt(manager, model)
    before = row_of(manager, check["id"])
    for bad in ({"fields": {"total_minor": {"text": "1.00", "state": "fixed"}}}, {"fields": {}, "rows": []}, {"fields": {}, "rows_state": "correct"}):
        with pytest.raises(ValueError, match="Edit answers here"):
            manager.donations().save(check["id"], **bad)
    with pytest.raises(ValueError, match="phone photo"):
        manager.donations().save(check["id"], {}, source_kind="fax")
    assert row_of(manager, check["id"]) == before
    manager.donations().save(check["id"], {}, finish=True)  # Nothing to answer: allowed, and it stays what it was.
    assert row_of(manager, check["id"])["answers_json"] == before["answers_json"]


def test_reopening_a_built_check_makes_a_manual_draft_with_confirmations_reset_and_no_longer_rebuilt(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    correct(manager, "receipt", receipt["record_id"], total="12.99")
    reopened = manager.donations().reopen(check["id"])
    row = row_of(manager, check["id"])
    assert (row["built_from"], row["status"], reopened["status"], reopened["answers_from"]) == (None, "draft", "draft", "check")
    answers = answers_of(manager, check["id"])
    assert states(answers)["total_minor"] == (1299, "fixed")  # What you changed stays.
    assert states(answers)["merchant"] == ("Corner Deli", "unchecked") and states(answers)["tax_minor"] == (99, "unchecked")  # Confirmed: values kept, not checked.
    assert answers.rows_state == "unchecked" and answers.rows_complete is None and [item["description"] for item in answers.rows] == ["LATTE", "LATTE", "SANDWICH"]
    correct(manager, "receipt", receipt["record_id"], tax="1.50")
    assert manager.donations().get(check["id"])["stale"] is None and states(answers_of(manager, check["id"]))["tax_minor"] == (99, "unchecked")
    with pytest.raises(ValueError, match="Finish checking"):
        exported(manager, [check["id"]])
    manager.ledger.review("receipt", receipt["record_id"], "rejected")  # A manual check never follows the record: it is never stale.
    assert manager.donations().get(check["id"])["stale"] is None


def test_sc16_the_source_kind_of_a_built_check_can_be_changed_and_is_exported(library):
    manager, model = library
    _, check = donated_receipt(manager, model)
    assert check["source_kind"] == "scan"  # No EXIF orientation: detected as a scan.
    saved = manager.donations().save(check["id"], {}, source_kind="phone_photo")
    assert saved["source_kind"] == "phone_photo" and row_of(manager, check["id"])["built_from"] == "review"
    _, files = exported(manager, [check["id"]])
    assert json.loads(files["manifest.json"])["cases"][0]["source_kind"] == "phone_photo"


def test_sc14_removing_and_exporting_a_built_check_leave_the_ledger_untouched(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    before, record = snapshot(manager.store), ledger_state(manager, "receipt", receipt["record_id"])
    exported(manager, [check["id"]])
    manager.donations().delete(check["id"])
    again = manager.donations().donate("receipt", receipt["record_id"])
    exported(manager, [again["id"]])
    manager.donations().delete(again["id"])
    assert snapshot(manager.store) == before and ledger_state(manager, "receipt", receipt["record_id"]) == record
    assert checks(manager) == [] and not manager.donations().folder(check["id"]).exists()


def test_the_list_holds_both_kinds_with_their_file_names_and_the_marks(library):
    manager, model = library
    by_hand = record_receipt(manager, model, name="by-hand.png", merchant="HAND CAFE")
    draft = manager.donations().start("receipt", by_hand["record_id"])
    _, built = donated_receipt(manager, model)
    first, second = sorted(manager.donations().checks(), key=lambda row: row["id"])
    assert (first["id"], first["name"], first["built_from"], first["status"], first["opened_at"]) == (draft["id"], "Hand Cafe - Lunch", None, "draft", None)
    assert (second["id"], second["name"], second["built_from"], second["status"], second["opened_at"]) == (built["id"], "Corner Deli - Lunch", "review", "checked", None)
    assert (second["exported_in"], second["exported_at"], second["record_type"], second["document_type"]) == (None, None, "receipt", "receipt")


def test_od7_only_the_check_views_own_read_marks_a_check_opened(library):
    manager, model = library
    donations = manager.donations()
    receipt, built = donated_receipt(manager, model)
    other, _ = donated_receipt(manager, model, name="second-deli.png", merchant="SECOND DELI")
    donations.get(built["id"])
    donations.record_state("receipt", receipt["record_id"])
    donations.save(built["id"], {}, source_kind="phone_photo")
    exported(manager, [built["id"]])
    assert row_of(manager, built["id"])["opened_at"] is None
    second = checks(manager)[1]
    assert second["opened_at"] is None
    donations.reopen(second["id"])  # Reopening never marks it either.
    assert row_of(manager, second["id"])["opened_at"] is None
    first = donations.get(built["id"], opened=True)["opened_at"]
    assert first and row_of(manager, built["id"])["opened_at"] == first
    assert donations.get(built["id"], opened=True)["opened_at"] == first  # Once.


def test_od8_a_built_check_and_a_manual_one_both_report_the_worked_out_tip_and_the_built_answer_stays_unchecked(tmp_path, local_model):
    from test_dining_receipts import breakfast
    manager, run, _ = breakfast(tmp_path, local_model)
    try:
        rid = run["publication"]["id"]
        confirm(manager, "receipt", rid)
        check = manager.donations().donate("receipt", rid)
        shown = manager.donations().get(check["id"])
        assert shown["worked_out"] == ["tip_minor"] and states(answers_of(manager, check["id"]))["tip_minor"][1] == "unchecked"
        manager.donations().delete(check["id"])
        manual = manager.donations().start("receipt", rid)
        assert manager.donations().get(manual["id"])["worked_out"] == ["tip_minor"]
    finally:
        manager.close()


def test_od12_a_check_by_hand_whose_document_is_in_trash_is_refused_at_export_naming_it(library):
    manager, model = library
    receipt = record_receipt(manager, model)
    check = manager.donations().start("receipt", receipt["record_id"])
    manager.donations().save(check["id"], {"total_minor": {"text": "12.49", "state": "correct"}}, finish=True)
    with manager.store.connection() as db:  # As an upgraded library holds it: moving to Trash used to delete nothing.
        db.execute("UPDATE occurrences SET deleted_at='2026-11-01T00:00:00+00:00' WHERE id=?", (receipt["doc_id"],))
    before = row_of(manager, check["id"])
    with pytest.raises(ValueError, match=r"Corner Deli - Lunch: Its document is in Trash\."):
        exported(manager, [check["id"]])
    assert export_files(manager) == [] and row_of(manager, check["id"]) == before


def test_record_state_reports_a_stale_built_check_without_saving_anything_or_marking_it_opened(library):
    manager, model = library
    receipt, check = donated_receipt(manager, model)
    manager.ledger.review("receipt", receipt["record_id"], "needs_review")
    before = row_of(manager, check["id"])
    state = manager.donations().record_state("receipt", receipt["record_id"])
    assert (state["action"], state["check"]["stale"]) == ("in_donation", "It is no longer accepted into your ledger.")
    assert row_of(manager, check["id"]) == before
