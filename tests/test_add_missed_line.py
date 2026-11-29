"""Add a line the model missed, receipts and bills (specs/add-missed-line SL-01: SC-03, SC-06, SC-07, SC-08, FR-01, FR-03, FR-04).

Synthetic records only: receipts and bills published straight from dicts where a reading's details don't matter, a rent bill read through the
fake model server where they do (tests/test_bill_kinds.py read_bill), and a donation exported from a recorded receipt. The oracle is SQL on
receipt_items, record_corrections, category_splits and receipts, read independently of the code under test."""

import json
import threading
import zipfile

from fastapi.testclient import TestClient
import pytest

from bill_kinds_fixtures import RENT, rent_replies, rent_row
from conftest import assert_ledger_healthy, documents_by_name, inbox_scan
from donation_fixtures import confirm, record_receipt
from evals.graders import grade
from home_manager.app.api import create_app
from home_manager.app.manager import Manager
from home_manager.core.answers import Answers
from home_manager.library.scanner import ScanLimits
from home_manager.library.storage import Store
from test_bill_kinds import read_bill
from test_bills_ledger import bill, line
from test_extraction import value
from test_reconcile_tools import source_of

SHORT = "Item line totals (50.00 USD) do not equal the subtotal (50.50 USD)."
PRINTED = ("subtotal_minor", "tax_minor", "tip_minor", "total_minor", "printed_total_minor", "discount_minor", "amount_due_minor")
NAMES = [f"r{number}.png" for number in range(1, 9)] + ["bill.png", "other.png", "export.csv"]


def key(number):
    return f"{number:032x}"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0))
    with TestClient(app, base_url="http://127.0.0.1:8765", headers={"Authorization": "Bearer t"}) as api:
        api.put("/api/settings", json={"managed_directory": str(tmp_path / "managed")})
        manager = app.state.manager
        inbox_scan(manager.store, {name: f"synthetic {name}".encode() for name in NAMES})
        yield api, manager, documents_by_name(manager.store)


def receipt(ledger, doc, items=(("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies")), subtotal=5050, total=5050, status="needs_review",
            issues=(SHORT,), category="groceries", merchant="Fresh Market"):
    """A receipt whose items add up to 50.00 against a printed 50.50: the 0.50 line was missed."""
    rows = [{"description": name, "product_code": None, "quantity": "1", "unit_price_minor": amount, "line_total_minor": amount, "discount_minor": None,
             "taxed": False, "category": kind, "locator": {"line_ids": [f"line-{index}"]}} for index, (name, amount, kind) in enumerate(items, 2)]
    return ledger.publish_receipt({"merchant": merchant, "purchase_date": "2026-09-28", "subtotal_minor": subtotal, "tax_minor": None, "tip_minor": None,
                                   "total_minor": total, "currency": "USD", "issues": list(issues), "items": rows, "category": category,
                                   "locator": {"line_ids": ["line-1"]}}, source_of(doc, "extraction:" + doc["relative_path"]), status)["id"]


def query(store, sql, *args):
    with store.connection() as db:
        return [tuple(row) for row in db.execute(sql, args)]


def items_of(store, receipt_id):
    return query(store, "SELECT position,description,line_total_minor,added_key,category,category_source,review_status FROM receipt_items "
                        "WHERE receipt_id=? ORDER BY position", receipt_id)


def chain(store, receipt_id):
    return query(store, "SELECT field,previous,value,reason,actor FROM record_corrections WHERE record_type='receipt' AND record_id=? "
                        "AND field LIKE 'added_line:%' ORDER BY id", receipt_id)


def printed(store, receipt_id):
    return query(store, f"SELECT {','.join(PRINTED)} FROM receipts WHERE id=?", receipt_id)


def split_sum(store, receipt_id):
    return query(store, "SELECT coalesce(sum(amount_minor),0) FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL", receipt_id)[0][0]


def state_of(store, receipt_id):
    """Everything an Add may write for this receipt, to show a refused one wrote nothing."""
    return {"items": query(store, "SELECT * FROM receipt_items WHERE receipt_id=? ORDER BY position", receipt_id),
            "corrections": query(store, "SELECT * FROM record_corrections ORDER BY id"),
            "splits": query(store, "SELECT * FROM category_splits WHERE receipt_id=? ORDER BY id", receipt_id),
            "receipts": query(store, "SELECT * FROM receipts ORDER BY id")}


def add(api, receipt_id, number, description="Bag fee", price="0.50", **fields):
    return api.post(f"/api/receipts/{receipt_id}/items", json={"key": key(number), "description": description, "price": price, **fields})


# SC-03 ------------------------------------------------------------------------------------------------------------------------------

def test_sc03_a_receipt_short_by_a_line_takes_it_and_the_lines_match_the_subtotal(client):
    api, manager, docs = client
    store = manager.store
    rid, twin = receipt(manager.ledger, docs["r1.png"]), receipt(manager.ledger, docs["r2.png"])
    before = printed(store, rid)
    answer = add(api, rid, 1)
    assert answer.status_code == 200
    body = answer.json()
    assert len(body["correction_ids"]) == 1
    record = body["record"]
    assert [(item["description"], item["added"]) for item in record["items"]] == [("EGGS", False), ("SOAP", False), ("Bag fee", True)]
    assert all("added_key" not in item for item in record["items"]) and "total_from_lines" not in record
    assert sum(item["line_total_minor"] for item in record["items"]) == record["subtotal_minor"] == 5050
    assert items_of(store, rid)[2][:4] == (3, "Bag fee", 50, key(1)) and items_of(store, rid)[2][6] == "needs_review"  # The receipt's own review state.
    # The split covers the line, and the receipt's own split sums to its total.
    added_id = query(store, "SELECT id FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", rid)[0][0]
    assert added_id in [row[0] for row in query(store, "SELECT receipt_item_id FROM category_splits WHERE receipt_id=?", rid)]
    assert split_sum(store, rid) == 5050
    assert printed(store, rid) == before  # Subtotal, tax, tip, total, printed total and discount as printed.
    # The chain's one row: the line as JSON, equal to the row (money as magnitudes).
    [(field, previous, stored, reason, actor)] = chain(store, rid)
    assert (field, previous, reason) == ("added_line:" + key(1), None, None) and actor
    assert json.loads(stored) == {"description": "Bag fee", "price": "0.50", "quantity": None, "unit_price": None, "product_code": None, "line_holder": None,
                                  "line_kind": None, "line_type": None, "member_id": None}
    # What re-runs is what a price correction re-runs: the twin receipt, its EGGS price corrected to 40.50, ends in the same review state.
    assert api.patch(f"/api/receipts/{twin}/items/1", json={"price": "40.50"}).status_code == 200

    def review(receipt_id):
        return query(store, "SELECT validation_json,review_status,review_source FROM receipts WHERE id=?", receipt_id)[0], \
            query(store, "SELECT count(*) FROM review_events WHERE record_type='receipt' AND record_id=?", receipt_id)[0][0]
    assert review(rid) == review(twin) == ((json.dumps([SHORT]), "needs_review", None), 0)
    assert_ledger_healthy(store)


def test_the_added_line_is_a_row_like_any_other_in_the_split_the_item_table_and_after_a_restart(client, tmp_path):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"], status="verified", issues=())
    assert add(api, rid, 1).status_code == 200
    assert items_of(manager.store, rid)[2][6] == "verified"  # The receipt's own review state.
    api.app.state.manager.store.close()
    reopened = Store(tmp_path / "managed")
    try:
        record = reopened_record(reopened, rid)
        assert [(item["description"], item["added"]) for item in record["items"]][-1] == ("Bag fee", True)
    finally:
        reopened.close()


def reopened_record(store, receipt_id):
    from home_manager.finance.ledger import Ledger
    return Ledger(store).record("receipt", receipt_id)


def test_a_return_receipts_added_line_is_negative_and_its_split_sums_to_the_negative_total(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"], items=(("EGGS", -4000, "groceries"), ("SOAP", -1000, "household supplies")), subtotal=-5050, total=-5050)
    assert add(api, rid, 1).status_code == 200
    assert items_of(manager.store, rid)[-1][:3] == (3, "Bag fee", -50)
    assert split_sum(manager.store, rid) == -5050
    assert json.loads(chain(manager.store, rid)[0][2])["price"] == "0.50"  # The chain keeps magnitudes.


# FR-01: what is refused writes nothing -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fields, message", [
    ({"description": ""}, "Enter the item's name"),
    ({"description": None}, "Enter the item's name"),
    ({"description": "x" * 201}, "up to 200 characters"),
    ({"price": "abc"}, ""),
    ({"price": "1.234"}, ""),
    ({"price": "-0.50"}, "Enter a positive amount"),
    ({"price": "0"}, "Enter a positive amount"),
    ({"price": None}, "Enter the line total."),
    ({"line_holder": "Sam"}, "A receipt's line has no line holder."),
    ({"quantity": "lots"}, "Enter the quantity as a number"),
    ({"unit_price": "-1.00"}, "positive amount"),
])
def test_fr01_a_receipt_line_that_is_invalid_is_refused_and_nothing_is_saved(client, fields, message):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    before = state_of(manager.store, rid)
    answer = add(api, rid, 1, **fields) if "description" not in fields and "price" not in fields else api.post(
        f"/api/receipts/{rid}/items", json={"key": key(1), "description": "Bag fee", "price": "0.50", **fields})
    assert answer.status_code == 400 and message in answer.json()["detail"]
    assert state_of(manager.store, rid) == before


def test_fr01_a_bill_line_takes_no_quantity_or_unit_price_and_a_short_line_holder(client):
    api, manager, docs = client
    rid = bill(manager.ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    before = state_of(manager.store, rid)
    for fields, message in (({"quantity": "2"}, "A bill's line takes a description, an amount and a line holder."),
                            ({"unit_price": "1.00"}, "A bill's line takes a description, an amount and a line holder."),
                            ({"line_holder": "x" * 81}, "Keep the line holder to 80 characters or fewer.")):
        answer = add(api, rid, 1, "Parking", "25.00", **fields)
        assert answer.status_code == 400 and message in answer.json()["detail"]
    assert state_of(manager.store, rid) == before
    assert add(api, rid, 1, "Parking", "25.00", line_holder="  Sam   Q ").status_code == 200
    assert query(manager.store, "SELECT description,line_total_minor,line_holder,line_kind FROM receipt_items WHERE added_key IS NOT NULL") == [("Parking", 2500, "Sam Q", None)]


@pytest.mark.parametrize("bad", ["", "abc", "A" * 32, "a" * 31, "a" * 33])
def test_a_key_that_is_not_32_lower_case_hex_characters_is_refused_with_nothing_saved(client, bad):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    before = state_of(manager.store, rid)
    assert api.post(f"/api/receipts/{rid}/items", json={"key": bad, "description": "Bag fee", "price": "0.50"}).status_code == 422
    assert api.post(f"/api/receipts/{rid}/items", json={"key": key(1), "description": "Bag fee", "price": "0.50", "added_key": "x"}).status_code == 422
    assert state_of(manager.store, rid) == before


def test_a_record_that_does_not_exist_is_refused(client):
    api, _manager, _docs = client
    answer = add(api, 99, 1)
    assert answer.status_code == 400 and answer.json()["detail"] == "Financial record not found."


# SC-06 (server): where a line can't be added -------------------------------------------------------------------------------------------------

def test_sc06_a_rejected_receipt_an_earlier_version_and_a_document_in_trash_refuse_the_add(client):
    api, manager, docs = client
    store = manager.store
    rejected, older, trashed = (receipt(manager.ledger, docs[name]) for name in ("r1.png", "r2.png", "r3.png"))
    manager.ledger.review("receipt", rejected, "rejected")
    with store.connection() as db:  # A newer version of the document, as a rescanned Inbox file makes (the record belongs to the first).
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,?,?)", ("b" * 64, 1, "2026-09-23T00:00:00Z"))
        db.execute("INSERT INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)", (docs["r2.png"]["id"], "b" * 64, "2026-09-23T00:00:00Z", 1))
        db.execute("UPDATE occurrences SET current_hash=? WHERE id=?", ("b" * 64, docs["r2.png"]["id"]))
    manager.library_action(docs["r3.png"]["id"], docs["r3.png"]["current_hash"], "trash")
    before = {number: state_of(store, number) for number in (rejected, older, trashed)}
    for number, message in ((rejected, "A rejected record can't take a new line."), (older, "Open the latest version of this document to add a line."),
                            (trashed, "Restore this document from Trash to add a line.")):
        answer = add(api, number, 1)
        assert answer.status_code == 400 and answer.json()["detail"] == message
    assert {number: state_of(store, number) for number in (rejected, older, trashed)} == before


# SC-08 (server): one line per Add -----------------------------------------------------------------------------------------------------------

def test_sc08_the_same_key_twice_adds_one_line_and_the_second_answer_has_no_correction_ids(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    first, second = add(api, rid, 1), add(api, rid, 1, "Something else", "9.99")  # A retry, whatever it carries.
    assert (first.status_code, second.status_code) == (200, 200)
    assert len(first.json()["correction_ids"]) == 1 and second.json()["correction_ids"] == []
    assert [item["description"] for item in second.json()["record"]["items"]] == ["EGGS", "SOAP", "Bag fee"]
    assert len(chain(manager.store, rid)) == 1
    assert query(manager.store, "SELECT count(*) FROM receipt_items WHERE added_key IS NOT NULL")[0][0] == 1


def test_sc08_two_threads_with_one_key_add_one_line(client):
    _api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    barrier, answers, errors = threading.Barrier(2), [], []

    def run():
        try:
            barrier.wait()
            answers.append(manager.ledger.add_item(rid, key(1), {"description": "Bag fee", "price": "0.50"})["correction_ids"])
        except Exception as error:  # noqa: BLE001 (collected to fail the test below)
            errors.append(error)
    threads = [threading.Thread(target=run) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join(30) for thread in threads]
    assert errors == [] and sorted(len(ids) for ids in answers) == [0, 1]
    assert query(manager.store, "SELECT count(*) FROM receipt_items WHERE added_key IS NOT NULL")[0][0] == 1 and len(chain(manager.store, rid)) == 1


def test_sc08_two_keys_with_identical_lines_add_two_lines_in_the_order_added(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    assert add(api, rid, 1).status_code == add(api, rid, 2).status_code == 200
    assert [row[:4] for row in items_of(manager.store, rid)[2:]] == [(3, "Bag fee", 50, key(1)), (4, "Bag fee", 50, key(2))]
    assert split_sum(manager.store, rid) == 5050 and printed(manager.store, rid)[0][3] == 5050  # The total stays as printed; the split still sums to it.


def test_the_history_lists_the_added_line_as_undoable_and_names_it(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    add(api, rid, 1, quantity="2", unit_price="0.25", reason="Missed by the model")
    entry = next(item for item in api.get(f"/api/finance/records/receipt/{rid}/history").json()["entries"] if item.get("added"))
    assert (entry["label"], entry["from"], entry["to"], entry["value_kind"], entry["undoable"], entry["reason"]) == (
        "Added line: Bag fee", None, "Bag fee · 0.50 USD · 2 × 0.25 USD", "line", True, "Missed by the model")
    assert entry["who"] and entry["field"] == "added_line:" + key(1)


def test_a_bill_lines_history_names_its_line_holder(client):
    api, manager, docs = client
    rid = bill(manager.ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    add(api, rid, 1, "Parking", "25.00", line_holder="Sam")
    entry = next(item for item in api.get(f"/api/finance/records/receipt/{rid}/history").json()["entries"] if item.get("added"))
    assert entry["to"] == "Parking · 25.00 USD · for Sam"


def test_sc08_empty_trash_leaves_no_added_line_and_no_chain(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    add(api, rid, 1)
    manager.library_action(docs["r1.png"]["id"], docs["r1.png"]["current_hash"], "trash")
    assert manager.empty_trash(None)["deleted"] == 1
    assert query(manager.store, "SELECT count(*) FROM receipt_items WHERE added_key IS NOT NULL")[0][0] == 0
    assert query(manager.store, "SELECT count(*) FROM record_corrections WHERE field LIKE 'added_line:%'")[0][0] == 0
    assert_ledger_healthy(manager.store)


# Categories (D-7) -------------------------------------------------------------------------------------------------------------------------

def test_d7_an_item_you_categorised_before_at_that_seller_takes_that_category_and_any_other_has_none(client):
    api, manager, docs = client
    first = receipt(manager.ledger, docs["r1.png"])
    assert api.put(f"/api/receipts/{first}/items/2/category", json={"category": "household supplies"}).status_code == 200  # Remembers SOAP at Fresh Market.
    second = receipt(manager.ledger, docs["r2.png"])
    assert add(api, second, 1, "Soap", "1.00").status_code == 200
    assert add(api, second, 2, "Bag fee").status_code == 200
    rows = items_of(manager.store, second)
    assert rows[2][4:6] == ("household supplies", "memory") and rows[3][4:6] == (None, None)
    assert split_sum(manager.store, second) == 5050 and "household supplies" in [row[0] for row in query(
        manager.store, "SELECT category FROM category_splits WHERE receipt_id=?", second)]


def test_d7_a_line_on_a_dining_receipt_counting_under_one_category_takes_the_receipts_category(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"], category="dining")
    with manager.store.connection() as db:
        db.execute("UPDATE receipts SET receipt_kind='dining',one_category=1 WHERE id=?", (rid,))
    assert add(api, rid, 1).status_code == 200
    assert items_of(manager.store, rid)[2][4:6] == ("dining", "receipt")


# A bill that counts its lines' sum (P4a, OD-9) ---------------------------------------------------------------------------------------------------

def stored(manager, receipt_id):
    return query(manager.store, "SELECT total_minor,amount_due_minor,total_from_lines FROM receipts WHERE id=?", receipt_id)[0]


def add_water(manager, receipt_id, number=1, description="Water Usage", price="38.42", **fields):
    return manager.ledger.add_item(receipt_id, key(number), {"description": description, "price": price, "line_holder": "Resident", **fields})


def test_sc03_a_rent_bill_missing_its_water_line_passes_its_check_and_its_total_follows_the_line(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, record, row):
        rid = row["id"]
        assert stored(manager, rid) == (145000, 148842, 1)
        assert [check["passes"] for check in record["checks"] if check["name"] == "lines"] == [False] and record["bill_summary"]["gap"]["minor"] == 3842
        answer = add_water(manager, rid)
        record = answer["record"]
        assert [check["passes"] for check in record["checks"] if check["name"] == "lines"] == [True] and record["bill_summary"]["gap"] is None
        assert stored(manager, rid) == (148842, 148842, 1)  # The amount due stays as printed; the counted total follows the lines.
        assert record["total_minor"] == 148842 and record["amount_due_minor"] == 148842
        assert split_sum(manager.store, rid) == 148842
        shares = dict(query(manager.store, "SELECT i.description,s.amount_minor FROM category_splits s JOIN receipt_items i ON i.id=s.receipt_item_id "
                                          "WHERE s.receipt_id=?", rid))
        assert shares == {"Rent": 145000, "Water Usage": 3842}
        assert [item["added"] for item in record["items"]] == [False, True]
        # The line's amount in the check's trace is entered by the person who added it, not "read by the model".
        from home_manager.finance.document_traces import TRACES
        trace = TRACES["bill.lines"](manager.store, f"bill.lines?receipt_id={rid}", {"receipt_id": str(rid)})
        water = next(step for step in trace["inputs"] if step["label"] == "Water Usage")
        assert water["provenance"]["kind"] == "manual" and set(water["provenance"]["actor"]) == {"person", "at"}
        assert next(step for step in trace["inputs"] if step["label"] == "Rent")["provenance"]["kind"] == "extracted"
        assert_ledger_healthy(manager.store)


def printed_new_charges(lines=None):
    """RENT with a printed New Charges line (1,488.42) after the Amount Due line."""
    return [*RENT, "New Charges $1,488.42"]


def test_a_bill_that_prints_its_new_charges_keeps_them_when_a_line_is_added(tmp_path, local_model):
    lines = printed_new_charges()
    replies = rent_replies(lines, rows=[rent_row(lines=lines)], new_charges=value("1,488.42", 8, lines[7]))
    with read_bill(tmp_path, local_model, lines, replies) as (manager, _run, record, row):
        rid = row["id"]
        assert stored(manager, rid) == (148842, 148842, 0)  # The reading says it read new charges, so the total is printed.
        assert [check["passes"] for check in record["checks"] if check["name"] == "lines"] == [False]
        record = add_water(manager, rid)["record"]
        assert [check["passes"] for check in record["checks"] if check["name"] == "lines"] == [True]
        assert stored(manager, rid) == (148842, 148842, 0)


def test_a_bill_printing_new_charges_that_equal_its_lines_keeps_them_when_a_line_is_added(tmp_path, local_model):
    lines = printed_new_charges()
    replies = rent_replies(lines, rows=[rent_row(lines=lines), rent_row("Water Usage", "38.42", line=5, lines=lines, rent_type="utility", category="utilities",
                                                                       period=("2026-08-15", "2026-09-14"))],
                           new_charges=value("1,488.42", 8, lines[7]))
    with read_bill(tmp_path, local_model, lines, replies) as (manager, _run, _record, row):
        rid = row["id"]
        assert stored(manager, rid) == (148842, 148842, 0)
        add_water(manager, rid, 1, "Late fee", "25.00")
        assert stored(manager, rid) == (148842, 148842, 0)


def test_a_bill_whose_new_charges_you_corrected_keeps_your_total(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid = row["id"]
        manager.ledger.correct("receipt", rid, {"total": "1450.00"})
        assert stored(manager, rid)[0] == 145000
        add_water(manager, rid)
        assert stored(manager, rid) == (145000, 148842, 1)


def test_a_receipt_recorded_as_a_bill_keeps_its_total(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"], subtotal=5000, total=5000, issues=())
    manager.ledger.correct("receipt", rid, {"document_kind": "bill"})
    assert stored(manager, rid)[0] == 5000 and stored(manager, rid)[2] == 0
    assert add(api, rid, 1, "Bag fee", "0.50").status_code == 200
    assert stored(manager, rid)[0] == 5000


def test_a_bill_published_with_no_reading_keeps_its_total_even_when_its_record_says_the_lines_were_counted(client):
    """R-5: a publication with no reading (a family's copy) never stores 1, whatever its record carries."""
    api, manager, docs = client
    for doc, flag in (("bill.png", False), ("other.png", True)):
        record = {"provider": "Oakwood Apartments", "issue_date": None, "due_date": "2026-09-28", "period_start": None, "period_end": None,
                  "amount_due_minor": 150000, "total_minor": 150000, "currency": "USD", "issues": [], "locator": {"line_ids": ["line-1"]},
                  "items": [line("Rent", 150000, "housing")], "category": None, "recurrence": "monthly", "last_four": None, "total_from_lines": flag}
        source = {**source_of(docs[doc], "family:" + doc), "run_id": None}
        rid = manager.ledger.publish_bill(record, source, "verified")["id"]
        assert stored(manager, rid)[2] == 0
        assert add(api, rid, 1, "Parking", "25.00").status_code == 200
        assert stored(manager, rid)[0] == 150000


# SC-07 ------------------------------------------------------------------------------------------------------------------------------------

def test_sc07_a_donation_of_a_receipt_with_an_added_line_carries_it_and_the_grader_counts_one_missing(tmp_path, local_model):
    manager = Manager(tmp_path / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(tmp_path / "managed"))
        found = record_receipt(manager, local_model, items=(("LATTE", "3.50"), ("LATTE", "3.50")), subtotal="11.50", total="12.49")
        rid = found["record_id"]
        manager.ledger.add_item(rid, key(1), {"description": "SANDWICH", "price": "4.50"})
        confirm(manager, "receipt", rid)
        check = manager.donations().donate("receipt", rid)
        export = manager.donations().export([check["id"]], donor="d07")
        with zipfile.ZipFile(manager.donations().bundle_file(export["name"])) as bundle:
            case = json.loads(bundle.read("manifest.json"))["cases"][0]["case_id"]
            answers = Answers.model_validate_json(bundle.read(f"cases/{case}/answers.json"))
            proposal = json.loads(bundle.read(f"cases/{case}/proposal.json"))
        assert {"description": "SANDWICH", "line_total_minor": 450} in [{name: row[name] for name in ("description", "line_total_minor")} for row in answers.rows]
        assert (answers.rows_state, answers.rows_complete) == ("fixed", True)
        # The proposal's rows are the model's items; the grader scores them against the answers' rows as a multiset.
        assert [row["description"] for row in proposal["rows"]] == ["LATTE", "LATTE"]
        assert grade(answers, {"items": proposal["rows"]})["rows"]["missing"] == 1
    finally:
        manager.close()


# Pay stubs (SL-02: FR-01, FR-03, SC-04, SC-06, SC-08) ----------------------------------------------------------------------------------------

def stub(ledger, doc, status="needs_review", lines=None, **fields):
    """A stub of gross 52,000.00 and net 40,000.00 (this period and year to date) with only its Regular pay line read: 12,000.00 of tax was missed."""
    lines = [{"description": "Regular pay", "line_group": "earnings", "category": "regular_pay", "current_minor": 5200000, "ytd_minor": 5200000,
              "locator": {}}] if lines is None else lines
    record = {"payer_or_employer": "Acme", "pay_date": "2026-09-15", "period_start": None, "period_end": None, "gross_pay_minor": 5200000,
              "net_pay_minor": 4000000, "gross_pay_ytd_minor": 5200000, "net_pay_ytd_minor": 4000000, "taxes_minor": None, "deductions_minor": None,
              "currency": "USD", "work_state": None, "pay_frequency": 26, "issues": ["Net pay doesn't match."], "locator": {}, "lines": lines, **fields}
    return ledger.publish_income(record, source_of(doc, "extraction:paystub"), status)["id"]


def add_line(api, income_id, number, description="Federal tax", group="tax", current="12,000.00", ytd="12,000.00", **fields):
    return api.post(f"/api/paystubs/{income_id}/lines", json={"key": key(number), "description": description, "group": group, "current": current,
                                                              "ytd": ytd, **fields})


def pay_lines(store, income_id):
    return query(store, "SELECT position,description,line_group,category,current_minor,ytd_minor,locator_json,added_key FROM income_lines "
                        "WHERE income_record_id=? ORDER BY position", income_id)


def pay_chain(store, income_id):
    return query(store, "SELECT field,previous,value,reason,actor FROM record_corrections WHERE record_type='income_record' AND record_id=? "
                        "AND field LIKE 'added_line:%' ORDER BY id", income_id)


def stub_state(store):
    """Everything an Add may write on a stub, to show a refused one wrote nothing."""
    return {"lines": query(store, "SELECT * FROM income_lines ORDER BY id"), "corrections": query(store, "SELECT * FROM record_corrections ORDER BY id"),
            "records": query(store, "SELECT * FROM income_records ORDER BY id")}


def test_sc04_a_stub_missing_its_tax_line_takes_it_and_gross_less_taken_is_net(client):
    api, manager, docs = client
    store = manager.store
    sid = stub(manager.ledger, docs["r5.png"])
    assert [(check["label"], check["matches"]) for check in manager.ledger.record("income_record", sid)["breakdown"]["checks"]] == [
        ("This period", False), ("Year to date", False)]
    before = query(store, "SELECT * FROM income_records WHERE id=?", sid)
    answer = add_line(api, sid, 1)
    assert answer.status_code == 200
    record = answer.json()
    assert len(record["correction_ids"]) == 1 and "added_key" not in record["lines"][1]
    assert [(line["description"], line["added"]) for line in record["lines"]] == [("Regular pay", False), ("Federal tax", True)]
    assert [(check["label"], check["matches"]) for check in record["breakdown"]["checks"]] == [("This period", True), ("Year to date", True)]
    assert pay_lines(store, sid)[1] == (2, "Federal tax", "tax", "other", 1200000, 1200000, "{}", key(1))
    # Gross, net, taxes, deductions and the year-to-date columns stay as printed; no row of the record is written.
    assert query(store, "SELECT * FROM income_records WHERE id=?", sid) == before
    assert (record["gross_pay_minor"], record["net_pay_minor"], record["gross_pay_ytd_minor"], record["net_pay_ytd_minor"], record["taxes_minor"],
            record["deductions_minor"]) == (5200000, 4000000, 5200000, 4000000, None, None)
    assert record["worked_out"] == ["taxes_minor", "total_deductions_minor"] and record["display"]["taxes_minor"] == "12,000.00 USD"
    [(field, previous, stored, reason, actor)] = pay_chain(store, sid)
    assert (field, previous, reason) == ("added_line:" + key(1), None, None) and actor
    assert json.loads(stored) == {"description": "Federal tax", "group": "tax", "current": "12000.00", "ytd": "12000.00"}
    # The pay stub's taxes are explained without error; the line has no named category, so no jurisdiction counts it.
    explained = manager.paystub(sid)
    assert explained["withholding"] is not None and [line["added"] for line in explained["lines"]] == [False, True]
    history = [entry for entry in manager.ledger.history("income_record", sid) if entry.get("added")]
    assert [(entry["label"], entry["from"], entry["to"], entry["undoable"]) for entry in history] == [
        ("Added line: Federal tax", None, "Federal tax · Taxes · 12,000.00 USD this period · 12,000.00 USD year to date", True)]
    assert_ledger_healthy(store)


def test_a_stubs_added_line_with_one_amount_a_reason_and_each_group_is_stored_and_summarised(client):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    assert add_line(api, sid, 1, "Bonus", "earnings", "100.00", None, reason="  Left off the scan ").status_code == 200
    assert add_line(api, sid, 2, "Match", "employer_paid", None, "1,200.00").status_code == 200
    assert add_line(api, sid, 3, "401k", "pre_tax", "50", "250").status_code == 200
    assert [(line[1], line[2], line[4], line[5]) for line in pay_lines(manager.store, sid)[1:]] == [
        ("Bonus", "earnings", 10000, None), ("Match", "employer_paid", None, 120000), ("401k", "pre_tax", 5000, 25000)]
    assert [line[0] for line in pay_lines(manager.store, sid)] == [1, 2, 3, 4]  # In the order added, after the read line.
    assert pay_chain(manager.store, sid)[0][3] == "Left off the scan"
    history = {entry["label"]: entry for entry in manager.ledger.history("income_record", sid) if entry.get("added")}
    assert history["Added line: Bonus"]["to"] == "Bonus · Earnings · 100.00 USD this period"
    assert history["Added line: Match"]["to"].endswith("1,200.00 USD year to date") and "this period" not in history["Added line: Match"]["to"]


@pytest.mark.parametrize("fields, message", [
    ({"description": ""}, "Enter the item's name"),
    ({"description": None}, "Enter the item's name"),
    ({"description": "x" * 201}, "up to 200 characters"),
    ({"group": "bonus"}, "Choose the line's group"),
    ({"group": None}, "Choose the line's group"),
    ({"current": "abc"}, ""),
    ({"ytd": "1.234"}, ""),
    ({"current": None, "ytd": None}, "Enter this period's amount, the year-to-date amount, or both."),
    ({"current": "  ", "ytd": ""}, "Enter this period's amount, the year-to-date amount, or both."),
])
def test_fr01_a_stub_line_that_is_invalid_is_refused_and_nothing_is_saved(client, fields, message):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    before = stub_state(manager.store)
    answer = api.post(f"/api/paystubs/{sid}/lines", json={"key": key(1), "description": "Federal tax", "group": "tax", "current": "12,000.00",
                                                          "ytd": "12,000.00", **fields})
    assert answer.status_code == 400 and message in answer.json()["detail"]
    assert stub_state(manager.store) == before


def test_a_stub_line_with_a_bad_key_or_an_unknown_field_is_refused_and_a_missing_stub_is_not_found(client):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    before = stub_state(manager.store)
    for bad in ("", "abc", "A" * 32, "a" * 31):
        assert api.post(f"/api/paystubs/{sid}/lines", json={"key": bad, "description": "Federal tax", "group": "tax", "current": "1"}).status_code == 422
    assert api.post(f"/api/paystubs/{sid}/lines", json={"key": key(1), "description": "x", "group": "tax", "current": "1", "added_key": "x"}).status_code == 422
    assert stub_state(manager.store) == before
    answer = add_line(api, 99, 1)
    assert answer.status_code == 400 and answer.json()["detail"] == "Financial record not found."


def test_sc06_a_rejected_stub_an_earlier_version_and_a_document_in_trash_refuse_the_add(client):
    api, manager, docs = client
    store = manager.store
    rejected, older, trashed = (stub(manager.ledger, docs[name], pay_date=date) for name, date in (("r5.png", "2026-09-01"), ("r6.png", "2026-09-08"),
                                                                                                  ("r7.png", "2026-09-22")))
    manager.ledger.review("income_record", rejected, "rejected")
    with store.connection() as db:  # A newer version of the document, as a rescanned Inbox file makes.
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,?,?)", ("b" * 64, 1, "2026-09-23T00:00:00Z"))
        db.execute("INSERT INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)", (docs["r6.png"]["id"], "b" * 64, "2026-09-23T00:00:00Z", 1))
        db.execute("UPDATE occurrences SET current_hash=? WHERE id=?", ("b" * 64, docs["r6.png"]["id"]))
    manager.library_action(docs["r7.png"]["id"], docs["r7.png"]["current_hash"], "trash")
    before = stub_state(store)
    for number, message in ((rejected, "A rejected record can't take a new line."), (older, "Open the latest version of this document to add a line."),
                            (trashed, "Restore this document from Trash to add a line.")):
        answer = add_line(api, number, 1)
        assert answer.status_code == 400 and answer.json()["detail"] == message
    assert stub_state(store) == before


def test_sc08_the_same_key_twice_adds_one_stub_line_two_keys_add_two_and_two_threads_add_one(client):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    first, second = add_line(api, sid, 1), add_line(api, sid, 1, "Something else", "bonus", "9.99")  # A retry, whatever it carries.
    assert (first.status_code, second.status_code) == (200, 200)
    assert len(first.json()["correction_ids"]) == 1 and second.json()["correction_ids"] == []
    assert [line["description"] for line in second.json()["lines"]] == ["Regular pay", "Federal tax"]
    assert len(pay_chain(manager.store, sid)) == 1
    assert add_line(api, sid, 2).status_code == 200  # A second Add of the same line is a second line on purpose.
    assert [line[1] for line in pay_lines(manager.store, sid)] == ["Regular pay", "Federal tax", "Federal tax"] and len(pay_chain(manager.store, sid)) == 2
    other = stub(manager.ledger, docs["r6.png"], pay_date="2026-09-01")
    barrier, answers, errors = threading.Barrier(2), [], []

    def run():
        try:
            barrier.wait()
            answers.append(manager.ledger.add_pay_line(other, key(9), {"description": "Federal tax", "group": "tax", "current": "1.00"})["correction_ids"])
        except Exception as error:  # noqa: BLE001 (collected to fail the test below)
            errors.append(error)
    threads = [threading.Thread(target=run) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join(30) for thread in threads]
    assert errors == [] and sorted(len(ids) for ids in answers) == [0, 1]
    assert len(pay_lines(manager.store, other)) == 2 and len(pay_chain(manager.store, other)) == 1


def test_the_added_stub_line_is_there_after_a_restart(client, tmp_path):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    assert add_line(api, sid, 1).status_code == 200
    api.app.state.manager.store.close()
    reopened = Store(tmp_path / "managed")
    try:
        from home_manager.finance.ledger import Ledger
        assert [(line["description"], line["added"]) for line in Ledger(reopened).record("income_record", sid)["lines"]] == [("Regular pay", False), ("Federal tax", True)]
    finally:
        reopened.close()


def test_sc08_empty_trash_leaves_no_added_stub_line_and_no_chain(client):
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"])
    assert add_line(api, sid, 1).status_code == 200
    manager.library_action(docs["r5.png"]["id"], docs["r5.png"]["current_hash"], "trash")
    assert manager.empty_trash(None)["deleted"] == 1
    assert query(manager.store, "SELECT count(*) FROM income_lines")[0][0] == 0
    assert query(manager.store, "SELECT count(*) FROM record_corrections WHERE field LIKE 'added_line:%'")[0][0] == 0
    assert_ledger_healthy(manager.store)


def test_the_sign_rule_a_tax_typed_negative_counts_as_taken_and_an_earnings_reversal_stays_negative(client):
    api, manager, docs = client
    store = manager.store
    sid = stub(manager.ledger, docs["r5.png"])
    record = add_line(api, sid, 1, "Federal tax", "tax", "-12,000.00", "(12,000.00)").json()
    assert pay_lines(store, sid)[1][4:6] == (1200000, 1200000)  # Magnitudes, as a reading stores them.
    assert [check["matches"] for check in record["breakdown"]["checks"]] == [True, True]
    assert json.loads(pay_chain(store, sid)[0][2]) == {"description": "Federal tax", "group": "tax", "current": "12000.00", "ytd": "12000.00"}
    reversal = add_line(api, sid, 2, "Bonus reversal", "earnings", "-50.00", None).json()
    assert pay_lines(store, sid)[2][4:6] == (-5000, None)
    assert json.loads(pay_chain(store, sid)[1][2])["current"] == "-50.00"
    assert [line["current_minor"] for line in reversal["lines"] if line["line_group"] == "earnings"] == [5200000, -5000]


def test_od6_an_added_tax_line_is_counted_in_no_withholding_category_of_the_tax_year(client):
    """Pinned (docs/money.md "Corrections"): its category is `other`, so no jurisdiction's withholding counts it, until a later change makes that deliberate."""
    from datetime import date

    from home_manager.finance import tax_year
    api, manager, docs = client
    sid = stub(manager.ledger, docs["r5.png"], status="verified")

    def job():
        with manager.store.connection() as db:
            [found] = tax_year.jobs(db, 2026, date(2026, 9, 20))
        return found
    before = job()
    assert add_line(api, sid, 1).status_code == 200
    after = job()
    for found in (before, after):
        assert (found["values"]["federal_withheld"], found["values"]["state_withheld"], found["values"]["medicare_withheld"], found["withheld_so_far"]) == (0, 0, 0, 0)
        assert (found["per_check"]["federal"], found["per_check"]["state"], found["per_check"]["medicare"]) == (0, 0, 0)
    assert after["values"] == before["values"] and after["per_check"] == before["per_check"]
