"""Add a line the model missed, receipts and bills (specs/add-missed-line SL-01: SC-03, SC-06, SC-07, SC-08, FR-01, FR-03, FR-04).

Synthetic records only: receipts and bills published straight from dicts where a reading's details don't matter, a rent bill read through the
fake model server where they do (tests/test_bill_kinds.py read_bill), and a donation exported from a recorded receipt. The oracle is SQL on
receipt_items, record_corrections, category_splits and receipts, read independently of the code under test."""

import json
import threading
import zipfile

from fastapi.testclient import TestClient
import pytest

from bill_kinds_fixtures import RENT, rent_replies, rent_row, water_row
from conftest import assert_ledger_healthy, documents_by_name, inbox_scan
from donation_fixtures import confirm, record_receipt
from evals.graders import grade
from home_manager.app.api import create_app
from home_manager.app.manager import Manager
from home_manager.core.answers import Answers
from home_manager.finance.document_traces import receipt_checks
from home_manager.finance.ledger import Ledger
from home_manager.library.scanner import ScanLimits
from home_manager.library.storage import Store, now
from test_bill_kinds import read_bill
from test_bills_ledger import bill, line
from test_extraction import extract, value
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

def test_a_price_that_is_not_a_number_is_refused_on_a_read_line_with_the_not_a_number_message_and_writes_nothing(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    before = state_of(manager.store, rid)
    for text in ("abc", "xyz"):
        answer = api.patch(f"/api/receipts/{rid}/items/1", json={"price": text})
        assert answer.status_code == 400 and "not an unambiguous number" in answer.json()["detail"]
    assert state_of(manager.store, rid) == before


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
    assert review(rid) == review(twin) == ((json.dumps([]), "needs_review", None), 0)  # The lines add up now, so the item-sum warning is gone from both.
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


def test_an_added_receipt_line_keeps_its_item_code_and_undo_removes_it(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    answer = add(api, rid, 1, description="KS ORG BROCI", price="9.89", product_code=" 1217608 ")
    assert answer.status_code == 200
    added = answer.json()["record"]["items"][-1]
    assert (added["description"], added["product_code"], added["added"]) == ("KS ORG BROCI", "1217608", True)
    [(_, _, stored, _, _)] = chain(manager.store, rid)
    assert json.loads(stored)["product_code"] == "1217608"
    undone = api.post(f"/api/finance/records/receipt/{rid}/corrections/undo", json={"ids": answer.json()["correction_ids"]})
    assert undone.status_code == 200 and [row[1] for row in items_of(manager.store, rid)] == ["EGGS", "SOAP"]
    assert_ledger_healthy(manager.store)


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


# OD-4: the reading's item-sum warning follows the lines ------------------------------------------------------------------------------------

OTHER = "Merchant is ambiguous in the document."
ITEM_SUM = "Item line totals ("


def stored_issues(store, receipt_id):
    return json.loads(query(store, "SELECT validation_json FROM receipts WHERE id=?", receipt_id)[0][0])


def review_state(store, receipt_id):
    return query(store, "SELECT review_status,review_source FROM receipts WHERE id=?", receipt_id)[0]


def test_od4_adding_the_missed_line_removes_the_item_sum_warning_and_undo_brings_it_back_with_its_numbers(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"], issues=(SHORT, OTHER))
    status = review_state(store, rid)
    created = add(api, rid, 1).json()["correction_ids"][0]
    assert stored_issues(store, rid) == [OTHER]  # Every other stored warning stays, the item-sum one is gone.
    assert api.get(f"/api/finance/records/receipt/{rid}").json()["issues"] == [OTHER]
    assert undo(api, "receipt", rid, created).status_code == 200
    assert sorted(stored_issues(store, rid)) == sorted([SHORT, OTHER])
    assert review_state(store, rid) == status  # The review status is not this warning's to move.
    assert_ledger_healthy(store)


def test_od4_a_line_that_leaves_the_lines_short_takes_the_new_sum_into_the_warning_and_a_change_to_it_follows(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"], issues=(OTHER, SHORT))
    add(api, rid, 1, price="0.20")
    assert stored_issues(store, rid) == [OTHER, "Item line totals (50.20 USD) do not equal the subtotal (50.50 USD)."]  # In the old warning's place.
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"price": "0.50"}).status_code == 200
    assert stored_issues(store, rid) == [OTHER]
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"price": "0.45"}).status_code == 200
    assert stored_issues(store, rid) == [OTHER, "Item line totals (50.45 USD) do not equal the subtotal (50.50 USD)."]
    assert api.delete(f"/api/receipts/{rid}/items/3").status_code == 200
    assert stored_issues(store, rid) == [OTHER, SHORT]  # Removed again: the original numbers.


def test_od4_a_read_lines_price_correction_and_its_undo_move_the_warning_and_a_removed_read_line_changes_its_numbers(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"], issues=(OTHER, SHORT))
    status = review_state(store, rid)
    fixed = api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.50"}).json()["correction_ids"][0]
    assert stored_issues(store, rid) == [OTHER]
    assert undo(api, "receipt", rid, fixed).status_code == 200
    assert sorted(stored_issues(store, rid)) == sorted([OTHER, SHORT])
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "39.00"}).status_code == 200
    assert stored_issues(store, rid) == [OTHER, "Item line totals (49.00 USD) do not equal the subtotal (50.50 USD)."]
    assert api.delete(f"/api/receipts/{rid}/items/2").status_code == 200  # A read line removed: the lines now add up to 39.00.
    assert stored_issues(store, rid) == [OTHER, "Item line totals (39.00 USD) do not equal the subtotal (50.50 USD)."]
    assert review_state(store, rid) == status


def test_od4_a_change_that_breaks_a_sum_that_matched_adds_the_warning_and_no_other_warning_is_touched(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"], subtotal=5000, total=5000, issues=(OTHER,))
    add(api, rid, 1)
    assert stored_issues(store, rid) == [OTHER, "Item line totals (50.50 USD) do not equal the subtotal (50.00 USD)."]
    api.delete(f"/api/receipts/{rid}/items/3")
    assert stored_issues(store, rid) == [OTHER]
    # A receipt that never had a subtotal printed has nothing to check the lines against.
    bare = receipt(manager.ledger, docs["r2.png"], subtotal=None, total=5000, issues=())
    add(api, bare, 2)
    assert stored_issues(store, bare) == []


def test_od4_a_return_receipts_warning_follows_its_negative_lines(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"], items=(("EGGS", -4000, "groceries"), ("SOAP", -1000, "household supplies")), subtotal=-5050, total=-5050,
                  issues=("Item line totals (-50.00 USD) do not equal the subtotal (-50.50 USD).",))
    add(api, rid, 1)
    assert stored_issues(store, rid) == []


# FR-01: what is refused writes nothing -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fields, message", [
    ({"description": ""}, "Enter the item's name"),
    ({"description": None}, "Enter the item's name"),
    ({"description": "x" * 201}, "up to 200 characters"),
    ({"price": "abc"}, "not an unambiguous number"),
    ({"price": "xyz"}, "not an unambiguous number"),
    ({"price": "1.234"}, ""),
    ({"price": "-0.50"}, "Enter a positive amount"),
    ({"price": "0"}, "Enter a positive amount"),
    ({"price": None}, "Enter the line total."),
    ({"line_holder": "Sam"}, "A receipt's line has no line holder."),
    ({"quantity": "lots"}, "Enter the quantity as a number"),
    ({"unit_price": "-1.00"}, "positive amount"),
    ({"product_code": "1" * 61}, "Keep the code to 60 characters or fewer."),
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
                            ({"product_code": "1217608"}, "A bill's line takes a description, an amount and a line holder."),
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


# Reading again (SL-03: FR-02 "exactly once", D-8; SC-01 and SC-04 read again) -------------------------------------------------------------------

def reread(ledger, doc, **fields):
    """The same document read again: publishing the same blob again is a new reading of it (tests/test_correction_preview.py itemised_receipt)."""
    return receipt(ledger, doc, **fields)


def chain_matches_row(store, receipt_id, number):
    """P2's invariant: the chain's latest value equals the row's chain fields (money as magnitudes)."""
    [(latest,)] = query(store, "SELECT value FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field=? ORDER BY id DESC LIMIT 1",
                        receipt_id, "added_line:" + key(number))
    [(description, total, quantity, holder)] = query(store, "SELECT description,line_total_minor,quantity,line_holder FROM receipt_items WHERE receipt_id=? AND added_key=?",
                                                     receipt_id, key(number))
    saved = json.loads(latest)
    return (saved["description"], saved["price"], saved["quantity"], saved["line_holder"]) == (description, f"{abs(total) / 100:.2f}", quantity, holder)


def test_sc01_a_receipt_read_again_keeps_the_added_line_once_after_the_read_lines_with_its_values(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    assert add(api, rid, 1, quantity="2", unit_price="0.25").status_code == 200
    [(added_id,)] = query(store, "SELECT id FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", rid)
    before = printed(store, rid)
    assert reread(ledger, docs["r1.png"]) == rid
    assert [row[:4] for row in items_of(store, rid)] == [(1, "EGGS", 4000, None), (2, "SOAP", 1000, None), (3, "Bag fee", 50, key(1))]
    assert query(store, "SELECT id FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", rid) == [(added_id,)]  # The same row, not a copy.
    assert [(item["description"], item["added"]) for item in ledger.record("receipt", rid)["items"]] == [("EGGS", False), ("SOAP", False), ("Bag fee", True)]
    assert printed(store, rid) == before and len(chain(store, rid)) == 1  # A reading writes no chain row.
    assert chain_matches_row(store, rid, 1)
    assert split_sum(store, rid) == 5050
    assert_ledger_healthy(store)


def test_sc01_a_reading_that_finds_one_more_line_moves_the_added_line_after_it_with_its_lot_identification_and_category(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    assert add(api, rid, 1).status_code == 200
    ledger.set_item_category(rid, 3, "household supplies")
    [(added_id,)] = query(store, "SELECT id FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", rid)
    with store.connection() as db:
        db.execute("INSERT INTO item_resolutions(receipt_item_id,name,category,consumable,confidence,method,review_status,created_at) "
                   "VALUES(?,'Bag','household supplies',1,'high','user','verified',?)", (added_id, now()))
        product = db.execute("INSERT INTO products(name,normalized_name,category,consumable,created_at,updated_at) VALUES('Bag','BAG','household supplies',1,?,?)",
                             (now(), now())).lastrowid
        db.execute("INSERT INTO inventory_lots(product_id,receipt_id,position,status,created_at,updated_at) VALUES(?,?,3,'in_stock',?,?)", (product, rid, now(), now()))
    reread(ledger, docs["r1.png"], items=(("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies"), ("TOWEL", 300, "household supplies")))
    assert [row[:4] for row in items_of(store, rid)] == [(1, "EGGS", 4000, None), (2, "SOAP", 1000, None), (3, "TOWEL", 300, None), (4, "Bag fee", 50, key(1))]
    assert query(store, "SELECT id,category,category_source FROM receipt_items WHERE added_key IS NOT NULL") == [(added_id, "household supplies", "user")]
    assert query(store, "SELECT receipt_item_id FROM item_resolutions") == [(added_id,)]
    assert query(store, "SELECT receipt_id,position FROM inventory_lots") == [(rid, 4)]
    assert chain_matches_row(store, rid, 1)
    assert_ledger_healthy(store)


def test_a_stale_position_correction_never_lands_on_an_added_line_or_carries_its_name(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    three = (("EGGS", 1000, "groceries"), ("SOAP", 2000, "household supplies"), ("TOWEL", 3000, "household supplies"))
    rid = receipt(ledger, docs["r1.png"], items=three, subtotal=6000, total=6000, issues=())
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"price": "31.00"}).status_code == 200
    reread(ledger, docs["r1.png"], items=three[:2], subtotal=3000, total=3000, issues=())  # The reading drops line 3.
    assert add(api, rid, 1).status_code == 200  # Bag fee now holds position 3.
    reread(ledger, docs["r1.png"], items=three[:2], subtotal=3000, total=3000, issues=())
    assert items_of(store, rid)[2][:4] == (3, "Bag fee", 50, key(1))  # The stale price:3 was not applied to it.
    stale = next(entry for entry in ledger.history("receipt", rid) if entry["field"] == "price:3")
    assert "Bag fee" not in stale["label"]
    # FR-170: the receipt no longer has a read line 3, so the price correction is held, as a bill's is. Undoing a held correction writes nothing to a line.
    record = ledger.record("receipt", rid)
    assert record["review_status"] == "needs_review" and any(issue.startswith("Your change to line 3 (price: 31.00) wasn't applied:") for issue in record["issues"])
    ledger.undo_corrections("receipt", rid, [stale["id"]])
    assert items_of(store, rid)[2][:4] == (3, "Bag fee", 50, key(1))
    assert not any("Your change to line 3" in issue for issue in ledger.record("receipt", rid)["issues"])


def test_a_bills_stale_line_type_never_lands_on_an_added_line_and_a_read_lines_held_correction_is_still_held(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    lines = [line("Rent", 150000, "housing"), line("Water", 4520, "utilities", "usage"), line("Trash", 1500, "utilities")]
    rid = bill(ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", lines, status="needs_review")
    ledger.correct_line(rid, 3, "line_kind", "tax_fee")
    bill(ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", lines[:2], status="needs_review")
    assert add(api, rid, 1, "Parking", "25.00", line_holder="Sam").status_code == 200
    bill(ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", lines[:2], status="needs_review")
    assert query(store, "SELECT position,description,line_kind,line_holder FROM receipt_items WHERE added_key IS NOT NULL") == [(3, "Parking", None, "Sam")]
    record = ledger.record("receipt", rid)
    assert record["review_status"] == "needs_review" and any("Your change to line 3" in issue for issue in record["issues"])  # Held, as for any shifted line.
    label = next(entry["label"] for entry in ledger.history("receipt", rid) if entry["field"] == "line_kind:3")
    assert "Parking" not in label


def test_a_pay_line_correction_stays_on_the_read_line_when_an_added_line_has_the_same_group_and_description(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    lines = [{"description": "Regular pay", "line_group": "earnings", "category": "regular_pay", "current_minor": 5000000, "ytd_minor": 5000000, "locator": {}},
             {"description": "Bonus", "line_group": "earnings", "category": "bonus", "current_minor": 20000, "ytd_minor": 20000, "locator": {}}]
    sid = stub(ledger, docs["r5.png"], lines=lines)
    assert api.patch(f"/api/paystubs/{sid}/lines/2", json={"changes": {"current": "600.00"}}).status_code == 200
    assert add_line(api, sid, 1, "Bonus", "earnings", "100.00", "100.00").status_code == 200
    [(added_id,)] = query(store, "SELECT id FROM income_lines WHERE added_key IS NOT NULL")
    stub(ledger, docs["r5.png"], lines=lines)
    assert [row[:6] for row in pay_lines(store, sid)] == [(1, "Regular pay", "earnings", "regular_pay", 5000000, 5000000), (2, "Bonus", "earnings", "bonus", 60000, 20000),
                                                       (3, "Bonus", "earnings", "other", 10000, 10000)]
    assert query(store, "SELECT id FROM income_lines WHERE added_key IS NOT NULL") == [(added_id,)]
    # A reading with another line moves the added one after it.
    stub(ledger, docs["r5.png"], lines=[*lines, {"description": "Stipend", "line_group": "earnings", "category": "other", "current_minor": 500, "ytd_minor": 500, "locator": {}}])
    assert [(row[0], row[1], row[7]) for row in pay_lines(store, sid)] == [(1, "Regular pay", None), (2, "Bonus", None), (3, "Stipend", None), (4, "Bonus", key(1))]
    assert [row[4] for row in pay_lines(store, sid)] == [5000000, 60000, 500, 10000]
    assert len(pay_chain(store, sid)) == 1
    assert_ledger_healthy(store)


def test_a_read_line_you_deleted_stays_deleted_with_an_added_line_present(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    three = (("EGGS", 1000, "groceries"), ("SOAP", 2000, "household supplies"), ("TOWEL", 3000, "household supplies"))
    rid = receipt(ledger, docs["r1.png"], items=three, subtotal=6000, total=6000, issues=())
    assert api.delete(f"/api/receipts/{rid}/items/2").status_code == 200
    assert add(api, rid, 1).status_code == 200
    reread(ledger, docs["r1.png"], items=three, subtotal=6000, total=6000, issues=())
    assert [row[1:4] for row in items_of(store, rid)] == [("EGGS", 1000, None), ("TOWEL", 3000, None), ("Bag fee", 50, key(1))]


def test_a_record_you_confirmed_read_again_changes_nothing(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    assert add(api, rid, 1).status_code == 200
    confirm(manager, "receipt", rid)
    before = state_of(store, rid)
    reread(ledger, docs["r1.png"], items=(("EGGS", 4000, "groceries"),), subtotal=4000, total=4000)
    assert state_of(store, rid) == before
    sid = stub(ledger, docs["r5.png"])
    assert add_line(api, sid, 2).status_code == 200
    confirm(manager, "income_record", sid)
    before = stub_state(store)
    stub(ledger, docs["r5.png"], lines=[])
    assert stub_state(store) == before


# OD-3: a reading that now also reads a line you added ---------------------------------------------------------------------------------------

NOTE = "This reading now finds STORE BAG FEE (0.50 USD), the same amount as Bag fee, a line you added. If it's the same line, remove yours."


def test_od3_a_reading_that_newly_finds_a_line_with_the_added_lines_amount_keeps_both_and_asks_you_to_check(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], status="verified")
    assert add(api, rid, 1).status_code == 200
    reread(ledger, docs["r1.png"], items=(("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies"), ("STORE BAG FEE", 50, "groceries")), status="verified")
    assert [row[1:4] for row in items_of(store, rid)] == [("EGGS", 4000, None), ("SOAP", 1000, None), ("STORE BAG FEE", 50, None), ("Bag fee", 50, key(1))]
    [(status, source, issues)] = query(store, "SELECT review_status,review_source,validation_json FROM receipts WHERE id=?", rid)
    assert (status, source) == ("needs_review", None) and NOTE in json.loads(issues)
    # A line the reading before already had does not ask again: the same reading once more.
    reread(ledger, docs["r1.png"], items=(("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies"), ("STORE BAG FEE", 50, "groceries")), status="verified")
    # No second note, and the item-sum warning is the one for the lines as they stand (the read fee line and the added one: 51.00), not the reading's own.
    assert query(store, "SELECT review_status,validation_json FROM receipts WHERE id=?", rid) == [
        ("verified", json.dumps(["Item line totals (51.00 USD) do not equal the subtotal (50.50 USD)."]))]


def test_od3_a_reading_whose_only_matching_line_was_found_before_adds_no_note(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    fee = (("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies"), ("STORE BAG FEE", 50, "groceries"))
    rid = receipt(ledger, docs["r1.png"], items=fee, issues=())
    assert add(api, rid, 1).status_code == 200  # The same amount as a line the reading already found: added on purpose.
    reread(ledger, docs["r1.png"], items=fee, issues=())
    # No note about the added line; the lines as they stand (the read fee line and the added one) add up to 51.00, so that warning is stored.
    assert stored_issues(store, rid) == ["Item line totals (51.00 USD) do not equal the subtotal (50.50 USD)."]
    assert [row[1] for row in items_of(store, rid)] == ["EGGS", "SOAP", "STORE BAG FEE", "Bag fee"]


def test_od3_for_a_stub_the_group_and_this_period_decide(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"], status="verified")
    assert add_line(api, sid, 1).status_code == 200
    regular = {"description": "Regular pay", "line_group": "earnings", "category": "regular_pay", "current_minor": 5200000, "ytd_minor": 5200000, "locator": {}}
    other_group = {"description": "FED INCOME TAX", "line_group": "post_tax", "category": "other", "current_minor": 1200000, "ytd_minor": 1200000, "locator": {}}
    stub(ledger, docs["r5.png"], status="verified", lines=[regular, other_group])
    assert query(store, "SELECT review_status,validation_json FROM income_records WHERE id=?", sid) == [("verified", json.dumps(["Net pay doesn't match."]))]
    same_group = {**other_group, "line_group": "tax"}
    stub(ledger, docs["r5.png"], status="verified", lines=[regular, same_group])
    [(status, source, issues)] = query(store, "SELECT review_status,review_source,validation_json FROM income_records WHERE id=?", sid)
    assert (status, source) == ("needs_review", None)
    assert json.loads(issues)[-1] == ("This reading now finds FED INCOME TAX (12,000.00 USD), the same amount as Federal tax, a line you added. "
                                      "If it's the same line, remove yours.")
    assert [(row[1], row[7]) for row in pay_lines(store, sid)] == [("Regular pay", None), ("FED INCOME TAX", None), ("Federal tax", key(1))]
    stub(ledger, docs["r5.png"], status="verified", lines=[regular, same_group])  # Found before now: no note.
    assert "line you added" not in query(store, "SELECT validation_json FROM income_records WHERE id=?", sid)[0][0]


# Bills that count their lines' sum, read again (P4a, P7; SC-04) ---------------------------------------------------------------------------------

def read_again(manager, local_model, replies):
    doc = manager.store.documents()["items"][0]
    parse_id = manager.receipts.history(doc["id"])[0]["id"]
    local_model["by_schema"] = replies
    run = extract(manager, doc, parse_id, force=True)
    assert run["status"] == "succeeded", run["error"]


def test_sc04_a_rent_bill_with_its_water_line_added_read_again_has_it_once_and_its_total_is_again_the_lines_sum(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid = row["id"]
        add_water(manager, rid)
        assert stored(manager, rid) == (148842, 148842, 1)
        read_again(manager, local_model, rent_replies(rows=[rent_row()]))
        assert [(item[1], item[2], item[3]) for item in items_of(manager.store, rid)] == [("Rent", 145000, None), ("Water Usage", 3842, key(1))]
        assert query(manager.store, "SELECT line_holder FROM receipt_items WHERE added_key IS NOT NULL") == [("Resident",)]
        assert stored(manager, rid) == (148842, 148842, 1)  # The reading's own lines' sum, then the added line counted again (P4a).
        assert split_sum(manager.store, rid) == 148842
        record = manager.ledger.record("receipt", rid)
        assert [check["passes"] for check in record["checks"] if check["name"] == "lines"] == [True]
        assert chain_matches_row(manager.store, rid, 1)
        assert_ledger_healthy(manager.store)


def test_a_bill_that_prints_its_new_charges_keeps_them_when_read_again_with_a_line_added(tmp_path, local_model):
    lines = printed_new_charges()
    both = [rent_row(lines=lines), rent_row("Water Usage", "38.42", line=5, lines=lines, rent_type="utility", category="utilities", period=("2026-08-15", "2026-09-14"))]

    def replies():
        return rent_replies(lines, rows=both, new_charges=value("1,488.42", 8, lines[7]))
    with read_bill(tmp_path, local_model, lines, replies()) as (manager, _run, _record, row):
        rid = row["id"]
        assert stored(manager, rid) == (148842, 148842, 0)
        add_water(manager, rid, 1, "Late fee", "25.00", line_holder=None)
        assert stored(manager, rid) == (148842, 148842, 0)
        read_again(manager, local_model, replies())
        assert stored(manager, rid) == (148842, 148842, 0)  # The reading's own flag says printed, not a saved header (none is saved yet during publication).
        assert [item[1] for item in items_of(manager.store, rid)] == ["Rent", "Water Usage", "Late fee"]


def test_s3_a_counted_bill_recorded_as_a_receipt_by_a_correction_keeps_its_total_when_read_again(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid = row["id"]
        manager.ledger.correct("receipt", rid, {"document_kind": "receipt"})
        add_water(manager, rid, line_holder=None)
        assert stored(manager, rid)[0] == 145000
        read_again(manager, local_model, rent_replies(rows=[rent_row()]))
        assert query(manager.store, "SELECT document_kind FROM receipts WHERE id=?", rid) == [("receipt",)]
        assert stored(manager, rid)[0] == 145000  # The added line's amount isn't counted into a total that is no longer a bill's.
        assert [item[1] for item in items_of(manager.store, rid)] == ["Rent", "Water Usage"]


def test_r4_a_counted_bill_whose_total_you_corrected_keeps_your_total_when_read_again(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid = row["id"]
        manager.ledger.correct("receipt", rid, {"total": "1460.00"})
        add_water(manager, rid)
        assert stored(manager, rid)[0] == 146000
        read_again(manager, local_model, rent_replies(rows=[rent_row()]))
        assert stored(manager, rid) == (146000, 148842, 1)
        assert [item[1] for item in items_of(manager.store, rid)] == ["Rent", "Water Usage"]


def test_s4_a_counted_bill_that_keeps_a_line_it_no_longer_reads_does_not_move_its_total_for_the_added_line(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid = row["id"]
        manager.ledger.set_item_category(rid, 1, "housing")  # Your category: Rent is worked on, so a reading that drops it keeps it.
        add_water(manager, rid, 1, "Late fee", "25.00")
        assert stored(manager, rid)[0] == 147500
        read_again(manager, local_model, rent_replies(rows=[water_row()]))
        assert [item[1] for item in items_of(manager.store, rid)] == ["Water Usage", "Rent", "Late fee"]
        assert stored(manager, rid)[0] == 3842  # The reading's own lines' sum; a kept line means the sum no longer matches, so nothing moves.


# Changing, removing and undoing a line you added (SL-04: FR-02, FR-03, SC-01 Undo, SC-05) ----------------------------------------------------------

UNDO = "Undid a change"


def money_text(minor):
    return None if minor is None else f"{abs(minor) / 100:.2f}"


def assert_chain_is_row(store, receipt_id, number):
    """P2's invariant, read from SQL: the chain's latest value is the row's chain fields (money as magnitudes), and None means there is no row."""
    [(latest,)] = query(store, "SELECT value FROM record_corrections WHERE record_type='receipt' AND record_id=? AND field=? ORDER BY id DESC LIMIT 1",
                        receipt_id, "added_line:" + key(number))
    rows = query(store, "SELECT description,line_total_minor,quantity,unit_price_minor,product_code,line_holder,line_kind,line_type,member_id FROM receipt_items "
                        "WHERE receipt_id=? AND added_key=?", receipt_id, key(number))
    if latest is None:
        assert rows == []
        return
    [row] = rows
    assert json.loads(latest) == {"description": row[0], "price": money_text(row[1]), "quantity": row[2], "unit_price": money_text(row[3]), "product_code": row[4],
                                  "line_holder": row[5], "line_kind": row[6], "line_type": row[7], "member_id": row[8]}


def assert_pay_chain_is_row(store, income_id, number):
    [(latest,)] = query(store, "SELECT value FROM record_corrections WHERE record_type='income_record' AND record_id=? AND field=? ORDER BY id DESC LIMIT 1",
                        income_id, "added_line:" + key(number))
    rows = query(store, "SELECT description,line_group,current_minor,ytd_minor FROM income_lines WHERE income_record_id=? AND added_key=?", income_id, key(number))
    if latest is None:
        assert rows == []
        return
    [row] = rows
    assert json.loads(latest) == {"description": row[0], "group": row[1], "current": money_text(row[2]) if row[2] is None or row[2] >= 0 or row[1] != "earnings" else f"-{abs(row[2]) / 100:.2f}",
                                  "ytd": money_text(row[3]) if row[3] is None or row[3] >= 0 or row[1] != "earnings" else f"-{abs(row[3]) / 100:.2f}"}


def undo(api, record_type, record_id, *ids):
    return api.post(f"/api/finance/records/{record_type}/{record_id}/corrections/undo", json={"ids": list(ids)})


def history_of(api, record_type, record_id):
    return [entry for entry in api.get(f"/api/finance/records/{record_type}/{record_id}/history").json()["entries"] if entry.get("added")]


def own_state(store, receipt_id):
    """One receipt's rows, splits and corrections (state_of's corrections are the whole library's)."""
    return {"items": query(store, "SELECT * FROM receipt_items WHERE receipt_id=? ORDER BY position", receipt_id),
            "corrections": query(store, "SELECT * FROM record_corrections WHERE record_id=? AND record_type IN ('receipt','receipt_item') ORDER BY id", receipt_id),
            "splits": query(store, "SELECT * FROM category_splits WHERE receipt_id=? ORDER BY id", receipt_id),
            "receipt": query(store, "SELECT * FROM receipts WHERE id=?", receipt_id)}


def correction_rows(store, receipt_id, like):
    return query(store, "SELECT record_type,field FROM record_corrections WHERE record_id=? AND field LIKE ? AND record_type IN ('receipt_item','receipt') ORDER BY id",
                 receipt_id, like)


def test_sc05_a_price_you_correct_on_an_added_line_is_a_chain_version_kept_when_read_again_and_delete_removes_it_for_good(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    other = receipt(ledger, docs["r2.png"])
    assert add(api, rid, 1).status_code == 200
    ledger.set_item_category(rid, 3, "household supplies")
    before, other_before = printed(store, rid), own_state(store, other)
    answer = api.patch(f"/api/receipts/{rid}/items/3", json={"price": "0.75", "reason": "Misread"})
    assert answer.status_code == 200 and len(answer.json()["correction_ids"]) == 1
    assert items_of(store, rid)[2][:4] == (3, "Bag fee", 75, key(1))
    assert [row[0] for row in chain(store, rid)] == ["added_line:" + key(1)] * 2
    assert chain(store, rid)[1][1:4] == (chain(store, rid)[0][2], json.dumps({**json.loads(chain(store, rid)[0][2]), "price": "0.75"}, sort_keys=True), "Misread")
    assert correction_rows(store, rid, "price:%") == [] and query(store, "SELECT count(*) FROM record_corrections WHERE record_type='receipt_item'")[0][0] == 0
    assert printed(store, rid) == before
    assert_chain_is_row(store, rid, 1)
    assert split_sum(store, rid) == 5050 and "Bag fee" in dict(query(store, "SELECT i.description,s.amount_minor FROM category_splits s JOIN receipt_items i "
                                                                    "ON i.id=s.receipt_item_id WHERE s.receipt_id=?", rid))
    reread(ledger, docs["r1.png"])
    assert items_of(store, rid)[2][:4] == (3, "Bag fee", 75, key(1))  # The corrected price survives the reading.
    assert_chain_is_row(store, rid, 1)
    # A lot of the household and the row's id: Delete detaches the lot, deletes the row and remembers nothing as a removed read line.
    [(added_id,)] = query(store, "SELECT id FROM receipt_items WHERE receipt_id=? AND added_key IS NOT NULL", rid)
    with store.connection() as db:
        product = db.execute("INSERT INTO products(name,normalized_name,category,consumable,created_at,updated_at) VALUES('Bag','BAG','household supplies',1,?,?)",
                             (now(), now())).lastrowid
        db.execute("INSERT INTO inventory_lots(product_id,receipt_id,position,status,created_at,updated_at) VALUES(?,?,3,'in_stock',?,?)", (product, rid, now(), now()))
    assert api.delete(f"/api/receipts/{rid}/items/3").status_code == 200
    assert [row[1] for row in items_of(store, rid)] == ["EGGS", "SOAP"]
    assert query(store, "SELECT count(*) FROM deleted_receipt_items")[0][0] == 0
    assert query(store, "SELECT receipt_id,position FROM inventory_lots") == [(rid, None)]
    assert chain(store, rid)[-1][2] is None and chain(store, rid)[-1][1] == json.dumps(json.loads(chain(store, rid)[-2][2]), sort_keys=True)
    assert_chain_is_row(store, rid, 1)
    assert printed(store, rid) == before and split_sum(store, rid) == 5050  # The receipt's own split always sums to its total.
    entry = history_of(api, "receipt", rid)[0]
    assert (entry["label"], entry["from"], entry["to"], entry["undoable"]) == ("Removed line: Bag fee", "Bag fee · 0.75 USD", None, True)
    reread(ledger, docs["r1.png"])
    assert [row[1] for row in items_of(store, rid)] == ["EGGS", "SOAP"]  # Not back after another reading.
    assert own_state(store, other) == other_before  # Another receipt's rows and corrections are untouched.
    assert_ledger_healthy(store)
    assert added_id not in [row[0] for row in query(store, "SELECT id FROM receipt_items")]


def test_the_item_fields_of_an_added_line_are_validated_like_a_read_lines_and_a_refused_save_writes_nothing(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    add(api, rid, 1, quantity="2", unit_price="0.25")
    before = state_of(manager.store, rid)
    for body, message in (({"price": ""}, "Enter the line total."), ({"price": "-1.00"}, "Enter a positive amount"), ({"price": "0"}, "Enter a positive amount"),
                          ({"price": "abc"}, "not an unambiguous number"), ({"description": ""}, "Enter the item's name"), ({"quantity": "lots"}, "Enter the quantity as a number"),
                          ({"unit_price": "-1.00"}, "positive amount")):
        answer = api.patch(f"/api/receipts/{rid}/items/3", json=body)
        assert answer.status_code == 400 and message in answer.json()["detail"]
    assert state_of(manager.store, rid) == before
    answer = api.patch(f"/api/receipts/{rid}/items/3", json={"description": "Carrier bag", "quantity": "3", "unit_price": "0.30", "product_code": "BAG1", "price": "0.90"})
    assert answer.status_code == 200 and len(answer.json()["correction_ids"]) == 1  # One chain row for the whole save.
    assert query(manager.store, "SELECT description,quantity,unit_price_minor,product_code,line_total_minor FROM receipt_items WHERE added_key IS NOT NULL") == [
        ("Carrier bag", "3", 30, "BAG1", 90)]
    assert_chain_is_row(manager.store, rid, 1)
    assert len(chain(manager.store, rid)) == 2 and correction_rows(manager.store, rid, "%:3") == []
    # A line you added is never suppressed by a description match: Delete wrote no deleted_receipt_items row, and a return receipt's keeps its sign.
    ret = receipt(manager.ledger, docs["r3.png"], items=(("EGGS", -4000, "groceries"),), subtotal=-4000, total=-4000)
    add(api, ret, 2)
    assert api.patch(f"/api/receipts/{ret}/items/2", json={"price": "0.75"}).status_code == 200
    assert items_of(manager.store, ret)[1][2] == -75
    assert_chain_is_row(manager.store, ret, 2)


def test_sc01_undo_of_the_add_after_a_reading_removes_the_line_and_records_the_undo(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    before = printed(store, rid)
    created = add(api, rid, 1).json()["correction_ids"][0]
    reread(ledger, docs["r1.png"])
    entry = history_of(api, "receipt", rid)[0]
    assert entry["id"] == created and entry["undoable"]
    answer = undo(api, "receipt", rid, entry["id"])
    assert answer.status_code == 200
    assert [item["description"] for item in answer.json()["record"]["items"]] == ["EGGS", "SOAP"]
    rows = chain(store, rid)
    assert len(rows) == 2 and (rows[1][1], rows[1][2], rows[1][3]) == (rows[0][2], None, UNDO)
    assert_chain_is_row(store, rid, 1)
    assert query(store, "SELECT count(*) FROM deleted_receipt_items")[0][0] == 0
    entries = history_of(api, "receipt", rid)
    assert [(item["label"], item["reason"]) for item in entries] == [("Removed line: Bag fee", UNDO), ("Added line: Bag fee", None)]
    assert printed(store, rid) == before and split_sum(store, rid) == 5050
    assert_ledger_healthy(store)


def test_sc01_undo_of_a_removal_puts_the_line_back_last_with_memorys_category_and_undo_of_a_change_sets_back_the_earlier_values(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    add(api, rid, 1, quantity="2", unit_price="0.25")
    ledger.set_item_category(rid, 3, "household supplies")  # Remembered for this item at this seller.
    removal = api.delete(f"/api/receipts/{rid}/items/3")
    assert removal.status_code == 200
    removed = history_of(api, "receipt", rid)[0]
    assert removed["label"] == "Removed line: Bag fee" and removed["undoable"]
    add(api, rid, 2, "Cup", "1.00")  # Another line added meanwhile: the put-back goes after it.
    assert undo(api, "receipt", rid, removed["id"]).status_code == 200
    assert [row[:4] for row in items_of(store, rid)] == [(1, "EGGS", 4000, None), (2, "SOAP", 1000, None), (3, "Cup", 100, key(2)), (4, "Bag fee", 50, key(1))]
    assert items_of(store, rid)[3][4:7] == ("household supplies", "memory", "needs_review")
    assert query(store, "SELECT quantity,unit_price_minor FROM receipt_items WHERE added_key=?", key(1)) == [("2", 25)]
    rows = [row for row in chain(store, rid) if row[0] == "added_line:" + key(1)]
    assert [(row[1] is None, row[2] is None) for row in rows] == [(True, False), (False, True), (True, False)] and rows[2][3] == UNDO
    assert_chain_is_row(store, rid, 1)
    assert split_sum(store, rid) == 5050
    # A change, then Undo of the change: the earlier values are back, and the add can't be undone after a change.
    changed = api.patch(f"/api/receipts/{rid}/items/4", json={"price": "0.75", "description": "Bag"}).json()["correction_ids"][0]
    latest_add = next(entry for entry in history_of(api, "receipt", rid) if entry["field"] == "added_line:" + key(1) and entry["label"] == "Added line: Bag fee")
    refused = undo(api, "receipt", rid, latest_add["id"])
    assert refused.status_code == 400 and "changed again since" in refused.json()["detail"]
    assert undo(api, "receipt", rid, changed).status_code == 200
    assert query(store, "SELECT description,line_total_minor,quantity,unit_price_minor FROM receipt_items WHERE added_key=?", key(1)) == [("Bag fee", 50, "2", 25)]
    after = [row for row in chain(store, rid) if row[0] == "added_line:" + key(1)]
    assert after[-1][1] == after[-2][2] and after[-1][3] == UNDO
    assert_chain_is_row(store, rid, 1)
    assert_ledger_healthy(store)


def test_undo_of_a_removal_refuses_on_a_rejected_receipt_an_earlier_version_and_a_document_in_trash_and_writes_nothing(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    numbers = {name: receipt(ledger, docs[name]) for name in ("r1.png", "r2.png", "r3.png")}
    removed = {}
    for index, (name, number) in enumerate(numbers.items(), 1):
        add(api, number, index)
        assert api.delete(f"/api/receipts/{number}/items/3").status_code == 200
        removed[name] = history_of(api, "receipt", number)[0]["id"]
    ledger.review("receipt", numbers["r1.png"], "rejected")
    with store.connection() as db:
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,?,?)", ("b" * 64, 1, "2026-09-23T00:00:00Z"))
        db.execute("INSERT INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)", (docs["r2.png"]["id"], "b" * 64, "2026-09-23T00:00:00Z", 1))
        db.execute("UPDATE occurrences SET current_hash=? WHERE id=?", ("b" * 64, docs["r2.png"]["id"]))
    manager.library_action(docs["r3.png"]["id"], docs["r3.png"]["current_hash"], "trash")
    before = {number: state_of(store, number) for number in numbers.values()}
    for name, message in (("r1.png", "A rejected record can't take a new line."), ("r2.png", "Open the latest version of this document to add a line."),
                          ("r3.png", "Restore this document from Trash to add a line.")):
        answer = undo(api, "receipt", numbers[name], removed[name])
        assert answer.status_code == 400 and answer.json()["detail"] == message
    assert {number: state_of(store, number) for number in numbers.values()} == before


def test_s2_the_counted_total_of_a_rent_bill_follows_a_change_its_undo_a_removal_and_the_undo_of_an_add(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid, ledger, store = row["id"], manager.ledger, manager.store
        add_water(manager, rid)
        assert stored(manager, rid)[0] == 148842
        changed = ledger.correct_item_fields(rid, 2, {"price": "40.00"})["correction_ids"][0]
        assert stored(manager, rid) == (149000, 148842, 1) and split_sum(store, rid) == 149000
        assert_chain_is_row(store, rid, 1)
        manager.undo_corrections("receipt", rid, [changed])
        assert stored(manager, rid) == (148842, 148842, 1) and split_sum(store, rid) == 148842
        assert query(store, "SELECT line_total_minor FROM receipt_items WHERE added_key=?", key(1)) == [(3842,)]
        assert_chain_is_row(store, rid, 1)
        ledger.delete_item(rid, 2)
        assert stored(manager, rid) == (145000, 148842, 1) and split_sum(store, rid) == 145000
        assert query(store, "SELECT count(*) FROM deleted_receipt_items")[0][0] == 0
        removal = next(entry for entry in ledger.history("receipt", rid) if entry["label"] == "Removed line: Water Usage")
        manager.undo_corrections("receipt", rid, [removal["id"]])
        assert stored(manager, rid)[0] == 148842 and split_sum(store, rid) == 148842
        assert_chain_is_row(store, rid, 1)
        # A second line, never changed: Undo of its add takes its amount back out.
        created = add_water(manager, rid, 2, "Late fee", "25.00")["correction_ids"][0]
        assert stored(manager, rid)[0] == 151342
        manager.undo_corrections("receipt", rid, [created])
        assert stored(manager, rid)[0] == 148842 and split_sum(store, rid) == 148842
        assert [check["passes"] for check in ledger.record("receipt", rid)["checks"] if check["name"] == "lines"] == [True]
        assert_chain_is_row(store, rid, 2)
        assert_ledger_healthy(store)


def test_r3_a_credit_bills_added_line_comes_back_as_a_charge_after_its_removal_is_undone(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = bill(ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Refund", -20000, "housing")])
    assert query(store, "SELECT total_minor FROM receipts WHERE id=?", rid) == [(-20000,)]
    assert add(api, rid, 1, "Parking", "5.00").status_code == 200
    assert query(store, "SELECT line_total_minor FROM receipt_items WHERE added_key=?", key(1)) == [(500,)]
    assert api.delete(f"/api/receipts/{rid}/items/2").status_code == 200
    removal = history_of(api, "receipt", rid)[0]["id"]
    assert undo(api, "receipt", rid, removal).status_code == 200
    assert query(store, "SELECT line_total_minor FROM receipt_items WHERE added_key=?", key(1)) == [(500,)]
    assert_chain_is_row(store, rid, 1)
    assert api.patch(f"/api/receipts/{rid}/items/2", json={"price": "6.00"}).status_code == 200
    assert query(store, "SELECT line_total_minor FROM receipt_items WHERE added_key=?", key(1)) == [(600,)]


def test_a_bill_added_lines_type_and_person_are_chain_versions_and_undo_sets_back_only_what_the_change_changed(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = bill(ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    assert add(api, rid, 1, "Parking", "25.00", line_holder="Sam").status_code == 200
    before = printed(store, rid)
    typed = api.patch(f"/api/receipts/{rid}/lines/2", json={"field": "line_kind", "value": "tax_fee"})
    assert typed.status_code == 200 and len(typed.json()["correction_ids"]) == 1
    ledger.correct_line(rid, 2, "member", "alex", members=["alex"])
    assert query(store, "SELECT line_kind,member_id,member_source FROM receipt_items WHERE added_key IS NOT NULL") == [("tax_fee", "alex", "user")]
    assert query(store, "SELECT count(*) FROM record_corrections WHERE record_type='receipt_item'")[0][0] == 0
    assert len(chain(store, rid)) == 3 and printed(store, rid) == before
    assert_chain_is_row(store, rid, 1)
    # The person another path sets (family routing) is left alone when the Type change is undone.
    with store.connection() as db:
        db.execute("UPDATE receipt_items SET member_id='blair' WHERE added_key IS NOT NULL")
    ledger.correct_line(rid, 2, "line_kind", "usage")
    with store.connection() as db:
        db.execute("UPDATE receipt_items SET member_id='casey' WHERE added_key IS NOT NULL")
    latest = history_of(api, "receipt", rid)[0]["id"]
    assert undo(api, "receipt", rid, latest).status_code == 200
    assert query(store, "SELECT line_kind,member_id FROM receipt_items WHERE added_key IS NOT NULL") == [("tax_fee", "casey")]
    undone = chain(store, rid)[-1]
    assert json.loads(undone[1])["member_id"] == "casey" and json.loads(undone[2])["member_id"] == "casey" and undone[3] == UNDO
    assert_chain_is_row(store, rid, 1)
    # A refused value writes nothing, and a rent type on a general bill is refused as for a read line.
    count = len(chain(store, rid))
    assert api.patch(f"/api/receipts/{rid}/lines/2", json={"field": "line_kind", "value": "nonsense"}).status_code == 400
    assert api.patch(f"/api/receipts/{rid}/lines/2", json={"field": "line_type", "value": "parking"}).status_code == 400
    assert len(chain(store, rid)) == count


def test_a_rent_bills_added_line_type_sets_its_line_kind_too_and_undo_puts_both_back(tmp_path, local_model):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid, ledger, store = row["id"], manager.ledger, manager.store
        add_water(manager, rid)
        ledger.correct_line(rid, 2, "line_type", "utility")
        assert query(store, "SELECT line_type,line_kind FROM receipt_items WHERE added_key IS NOT NULL") == [("utility", "usage")]
        assert_chain_is_row(store, rid, 1)
        manager.undo_corrections("receipt", rid, [history_of_ledger(ledger, rid)[0]["id"]])
        assert query(store, "SELECT line_type,line_kind FROM receipt_items WHERE added_key IS NOT NULL") == [(None, None)]
        assert_chain_is_row(store, rid, 1)


def history_of_ledger(ledger, receipt_id):
    return [entry for entry in ledger.history("receipt", receipt_id) if entry.get("added")]


def test_a_stale_position_correction_survives_delete_of_the_added_line_that_now_holds_its_position(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    three = (("EGGS", 1000, "groceries"), ("SOAP", 2000, "household supplies"), ("TOWEL", 3000, "household supplies"))
    rid = receipt(ledger, docs["r1.png"], items=three, subtotal=6000, total=6000, issues=())
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"price": "31.00"}).status_code == 200
    reread(ledger, docs["r1.png"], items=three[:2], subtotal=3000, total=3000, issues=())
    assert add(api, rid, 1).status_code == 200
    assert api.delete(f"/api/receipts/{rid}/items/3").status_code == 200
    assert query(store, "SELECT field,value FROM record_corrections WHERE record_type='receipt_item'") == [("price:3", "31.00")]
    assert query(store, "SELECT count(*) FROM deleted_receipt_items")[0][0] == 0
    assert [row[1] for row in items_of(store, rid)] == ["EGGS", "SOAP"]


# Pay stub lines you add: change, Remove, Undo ------------------------------------------------------------------------------------------------------

def test_a_pay_lines_correct_is_a_chain_version_in_the_reading_sign_rule_and_remove_takes_it_off(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"])
    assert add_line(api, sid, 1).status_code == 200
    other = stub_state(store)
    before = query(store, "SELECT * FROM income_records WHERE id=?", sid)
    answer = api.patch(f"/api/paystubs/{sid}/lines/2", json={"changes": {"current": "-100.00", "ytd": "200.00"}, "reason": "Typo"})
    assert answer.status_code == 200 and len(answer.json()["correction_ids"]) == 1
    assert pay_lines(store, sid)[1][4:6] == (10000, 20000)  # A tax typed negative is stored as a magnitude.
    assert [row[0] for row in pay_chain(store, sid)] == ["added_line:" + key(1)] * 2
    assert json.loads(pay_chain(store, sid)[1][2]) == {"description": "Federal tax", "group": "tax", "current": "100.00", "ytd": "200.00"}
    assert pay_chain(store, sid)[1][3] == "Typo"
    assert query(store, "SELECT count(*) FROM record_corrections WHERE field LIKE 'income_line:%'")[0][0] == 0
    assert_pay_chain_is_row(store, sid, 1)
    assert query(store, "SELECT * FROM income_records WHERE id=?", sid) == before
    # Neither amount may be left empty.
    refused = api.patch(f"/api/paystubs/{sid}/lines/2", json={"changes": {"current": "", "ytd": ""}})
    assert refused.status_code == 400 and "this period's amount" in refused.json()["detail"]
    assert pay_lines(store, sid)[1][4:6] == (10000, 20000)
    assert api.patch(f"/api/paystubs/{sid}/lines/2", json={"changes": {"ytd": ""}}).status_code == 200
    assert pay_lines(store, sid)[1][4:6] == (10000, None)
    assert_pay_chain_is_row(store, sid, 1)
    removed = api.delete(f"/api/paystubs/{sid}/lines/2")
    assert removed.status_code == 200 and [line["description"] for line in removed.json()["lines"]] == ["Regular pay"]
    assert pay_chain(store, sid)[-1][2] is None
    assert_pay_chain_is_row(store, sid, 1)
    entry = history_of(api, "income_record", sid)[0]
    assert (entry["label"], entry["undoable"]) == ("Removed line: Federal tax", True)
    assert stub_state(store)["records"] == other["records"]


def test_remove_refuses_a_read_line_a_missing_line_a_missing_stub_and_a_rejected_stub(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid, rejected = stub(ledger, docs["r5.png"]), stub(ledger, docs["r6.png"])
    add_line(api, sid, 1)
    add_line(api, rejected, 2)
    ledger.review("income_record", rejected, "rejected")
    before = stub_state(store)
    for path, message in ((f"/api/paystubs/{sid}/lines/1", "Only a line you added can be removed; correct a read line's amounts instead."),
                          (f"/api/paystubs/{sid}/lines/9", "Pay line not found."), ("/api/paystubs/999/lines/1", "Financial record not found."),
                          (f"/api/paystubs/{rejected}/lines/2", "A rejected record's lines can't be removed.")):
        answer = api.delete(path)
        assert answer.status_code == 400 and answer.json()["detail"] == message
    assert stub_state(store) == before


def test_undo_of_a_pay_lines_add_removal_and_change_and_the_stale_read_line_correction(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"])
    created = add_line(api, sid, 1).json()["correction_ids"][0]
    changed = api.patch(f"/api/paystubs/{sid}/lines/2", json={"changes": {"current": "100.00"}}).json()["correction_ids"][0]
    refused = undo(api, "income_record", sid, created)
    assert refused.status_code == 400 and "changed again since" in refused.json()["detail"]
    assert undo(api, "income_record", sid, changed).status_code == 200
    assert pay_lines(store, sid)[1][4:6] == (1200000, 1200000)
    assert_pay_chain_is_row(store, sid, 1)
    assert api.delete(f"/api/paystubs/{sid}/lines/2").status_code == 200
    removal = history_of(api, "income_record", sid)[0]["id"]
    assert undo(api, "income_record", sid, removal).status_code == 200
    assert pay_lines(store, sid)[1][1:6] == ("Federal tax", "tax", "other", 1200000, 1200000) and pay_lines(store, sid)[1][7] == key(1)
    assert_pay_chain_is_row(store, sid, 1)
    rows = pay_chain(store, sid)
    assert [(row[1] is None, row[2] is None, row[3]) for row in rows] == [(True, False, None), (False, False, None), (False, False, UNDO), (False, True, None), (True, False, UNDO)]
    # Undo of the add (the latest row is an Undo now: undo that first, then the add is the line's change again).
    assert [(check["label"], check["matches"]) for check in ledger.record("income_record", sid)["breakdown"]["checks"]] == [("This period", True), ("Year to date", True)]
    assert undo(api, "income_record", sid, history_of(api, "income_record", sid)[0]["id"]).status_code == 200  # Undo of the put-back removes it.
    assert [line["description"] for line in ledger.record("income_record", sid)["lines"]] == ["Regular pay"]
    assert_pay_chain_is_row(store, sid, 1)
    assert_ledger_healthy(store)


def test_undo_of_a_pay_lines_removal_refuses_on_a_rejected_stub_and_writes_nothing(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"])
    add_line(api, sid, 1)
    api.delete(f"/api/paystubs/{sid}/lines/2")
    removal = history_of(api, "income_record", sid)[0]["id"]
    ledger.review("income_record", sid, "rejected")
    before = stub_state(store)
    answer = undo(api, "income_record", sid, removal)
    assert answer.status_code == 400 and answer.json()["detail"] == "A rejected record can't take a new line."
    assert stub_state(store) == before


# SC-04 carry-over from SL-03: a pay stub read again with nothing else changed --------------------------------------------------------------------

def test_sc04_a_stub_with_its_tax_line_added_and_read_again_with_no_other_change_has_the_line_once_with_its_values(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"])
    assert add_line(api, sid, 1).status_code == 200
    [(added_id,)] = query(store, "SELECT id FROM income_lines WHERE added_key IS NOT NULL")
    before = query(store, "SELECT gross_pay_minor,net_pay_minor,gross_pay_ytd_minor,net_pay_ytd_minor FROM income_records WHERE id=?", sid)
    assert stub(ledger, docs["r5.png"]) == sid
    assert query(store, "SELECT id,position,description,line_group,current_minor,ytd_minor FROM income_lines WHERE income_record_id=? AND added_key IS NOT NULL", sid) == [
        (added_id, 2, "Federal tax", "tax", 1200000, 1200000)]
    assert query(store, "SELECT count(*) FROM income_lines WHERE income_record_id=?", sid)[0][0] == 2
    assert len(pay_chain(store, sid)) == 1
    assert_pay_chain_is_row(store, sid, 1)
    assert query(store, "SELECT gross_pay_minor,net_pay_minor,gross_pay_ytd_minor,net_pay_ytd_minor FROM income_records WHERE id=?", sid) == before
    assert [(check["label"], check["matches"]) for check in ledger.record("income_record", sid)["breakdown"]["checks"]] == [("This period", True), ("Year to date", True)]


# Code review round 1 (plans/add-missed-line/code-review.md): CR-1 concurrent changes, CR-2 answers after the commit, CR-4 provenance ----------------

def race(monkeypatch, name, *jobs):
    """Run jobs on threads that each reach the ledger's `name` step together, as the reviewer's race did: both have read the row before either writes.
    With the write lock taken first only one job gets there, so the other waits for it and the rendezvous times out (2 seconds) and lets it go on.
    Returns [(result, error)] in the order of jobs."""
    barrier, original, out = threading.Barrier(2), getattr(Ledger, name), [None] * len(jobs)

    def hooked(self, *args, **kwargs):
        try:
            barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Ledger, name, hooked)

    def run(index, job):
        try:
            out[index] = (job(), None)
        except Exception as error:  # noqa: BLE001 (returned for the test to assert on)
            out[index] = (None, error)
    threads = [threading.Thread(target=run, args=(index, job)) for index, job in enumerate(jobs)]
    [thread.start() for thread in threads]
    [thread.join(60) for thread in threads]
    return out


def assert_unbroken_chain(store, record_type, record_id, number):
    """Each version of a line's chain starts from the one before it (what its row was when it was written), and the last is the row."""
    rows = query(store, "SELECT previous,value FROM record_corrections WHERE record_type=? AND record_id=? AND field=? ORDER BY id",
                 record_type, record_id, "added_line:" + key(number))
    assert rows[0][0] is None
    for before, after in zip(rows, rows[1:]):
        assert after[0] == before[1]
    return rows


def last_chain_id(store, record_type, record_id, number):
    return query(store, "SELECT max(id) FROM record_corrections WHERE record_type=? AND record_id=? AND field=?", record_type, record_id, "added_line:" + key(number))[0][0]


def test_cr1_a_price_change_and_a_name_change_racing_on_an_added_line_both_land_and_each_version_starts_from_the_one_before(client, monkeypatch):
    _api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    ledger.add_item(rid, key(1), {"description": "Bag fee", "price": "0.50"})
    out = race(monkeypatch, "_set_added_item", lambda: ledger.correct_item_fields(rid, 3, {"price": "0.75"}),
               lambda: ledger.correct_item_fields(rid, 3, {"description": "Carrier bag"}))
    assert [error for _, error in out] == [None, None]
    assert items_of(store, rid)[2][:4] == (3, "Carrier bag", 75, key(1))
    assert len(assert_unbroken_chain(store, "receipt", rid, 1)) == 3
    assert_chain_is_row(store, rid, 1)


def test_cr1_an_undo_racing_a_change_never_puts_back_a_value_another_change_committed(client, monkeypatch):
    _api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"])
    ledger.add_item(rid, key(1), {"description": "Bag fee", "price": "0.50"})
    ledger.correct_item_fields(rid, 3, {"price": "0.75"})
    change = last_chain_id(store, "receipt", rid, 1)
    out = race(monkeypatch, "_set_added_item", lambda: ledger.undo_corrections("receipt", rid, [change]),
               lambda: ledger.correct_item_fields(rid, 3, {"price": "0.90"}))
    (_, undo_error), (_, change_error) = out
    assert change_error is None and (undo_error is None or "changed again since" in str(undo_error))
    assert items_of(store, rid)[2][2] == 90  # The 0.90 that committed is never lost to the undo of 0.75.
    assert_unbroken_chain(store, "receipt", rid, 1)
    assert_chain_is_row(store, rid, 1)


def test_cr1_two_changes_racing_on_an_added_pay_line_both_land_and_an_undo_racing_a_change_never_loses_it(client, monkeypatch):
    _api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    sid = stub(ledger, docs["r5.png"])
    ledger.add_pay_line(sid, key(1), {"description": "Federal tax", "group": "tax", "current": "100.00", "ytd": "100.00"})
    out = race(monkeypatch, "_set_added_pay_line", lambda: ledger.correct_income_line(sid, 2, {"current": "150.00"}),
               lambda: ledger.correct_income_line(sid, 2, {"ytd": "400.00"}))
    assert [error for _, error in out] == [None, None]
    assert pay_lines(store, sid)[1][4:6] == (15000, 40000)
    assert len(assert_unbroken_chain(store, "income_record", sid, 1)) == 3
    assert_pay_chain_is_row(store, sid, 1)
    # The same race, an undo of the first change against a new one.
    out = race(monkeypatch, "_set_added_pay_line", lambda: ledger.undo_corrections("income_record", sid, [last_chain_id(store, "income_record", sid, 1)]),
               lambda: ledger.correct_income_line(sid, 2, {"current": "175.00"}))
    (_, undo_error), (_, change_error) = out
    assert change_error is None and (undo_error is None or "changed again since" in str(undo_error))
    assert pay_lines(store, sid)[1][4] == 17500
    assert_unbroken_chain(store, "income_record", sid, 1)
    assert_pay_chain_is_row(store, sid, 1)


def test_cr1_two_price_changes_racing_on_a_counted_bills_added_line_keep_the_total_the_sum_of_its_lines(tmp_path, local_model, monkeypatch):
    with read_bill(tmp_path, local_model, RENT, rent_replies(rows=[rent_row()])) as (manager, _run, _record, row):
        rid, ledger = row["id"], manager.ledger
        add_water(manager, rid)
        out = race(monkeypatch, "_set_added_item", lambda: ledger.correct_item_fields(rid, 2, {"price": "40.00"}),
                   lambda: ledger.correct_item_fields(rid, 2, {"price": "50.00"}))
        assert [error for _, error in out] == [None, None]
        [(line_total,)] = query(manager.store, "SELECT line_total_minor FROM receipt_items WHERE added_key IS NOT NULL")
        assert line_total in (4000, 5000) and stored(manager, rid)[0] == 145000 + line_total
        assert len(assert_unbroken_chain(manager.store, "receipt", rid, 1)) == 3
        assert_ledger_healthy(manager.store)


def test_cr2_deleting_an_added_line_answers_with_the_record_after_the_delete(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"])
    add(api, rid, 1)
    answer = api.delete(f"/api/receipts/{rid}/items/3")
    assert answer.status_code == 200
    assert [item["description"] for item in answer.json()["items"]] == [row[1] for row in items_of(manager.store, rid)] == ["EGGS", "SOAP"]
    assert answer.json() == manager.ledger.record("receipt", rid)


def test_cr2_changing_an_added_bill_lines_type_and_person_answers_with_the_line_as_stored(client):
    api, manager, docs = client
    store = manager.store
    rid = bill(manager.ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    add(api, rid, 1, "Parking", "25.00", line_holder="Sam")
    typed = api.patch(f"/api/receipts/{rid}/lines/2", json={"field": "line_kind", "value": "tax_fee"})
    assert typed.status_code == 200 and query(store, "SELECT line_kind FROM receipt_items WHERE added_key IS NOT NULL") == [("tax_fee",)]
    assert [item["line_kind"] for item in typed.json()["record"]["items"]][1:] == ["tax_fee"]
    assert typed.json()["record"] == manager.ledger.record("receipt", rid)
    person = manager.ledger.correct_line(rid, 2, "member", "alex", members=["alex"])
    assert person["record"] == manager.ledger.record("receipt", rid) and [item["member_id"] for item in person["record"]["items"]][1:] == ["alex"]


def test_cr4_the_count_and_unit_price_of_an_added_lines_check_are_entered_by_you_and_a_read_lines_are_read_by_the_model(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"])
    assert add(api, rid, 1, "Bags", "0.50", quantity="2", unit_price="0.25").status_code == 200
    with store.connection() as db:
        db.execute("UPDATE receipts SET receipt_kind='grocery' WHERE id=?", (rid,))
        row = db.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
        checks = {spec["name"]: spec for spec in receipt_checks(db, row)}
    kinds = lambda spec: {inputs[1]: inputs[-1]["kind"] for inputs in spec["inputs"]}
    assert kinds(checks["unit_line:3"]) == {"count": "manual", "unit_price": "manual", "line_total": "manual"}
    assert kinds(checks["unit_line:1"]) == {"count": "extracted", "unit_price": "extracted", "line_total": "extracted"}


def test_cr4_the_quantity_and_unit_price_of_an_added_bill_lines_check_are_entered_by_you(client):
    api, manager, docs = client
    store = manager.store
    rid = bill(manager.ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    add(api, rid, 1, "Water", "38.42", line_holder="Resident")
    manager.ledger.correct_item_fields(rid, 2, {"quantity": "2", "unit_price": "19.21"})
    with store.connection() as db:
        db.execute("UPDATE receipts SET bill_kind='general' WHERE id=?", (rid,))
        row = db.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
        checks = {spec["name"]: spec for spec in receipt_checks(db, row)}
    assert {inputs[1]: inputs[-1]["kind"] for inputs in checks["product:2"]["inputs"]} == {"quantity": "manual", "unit_price": "manual", "line_total": "manual"}


# SL-10: the item-sum warning after a reading again, a sale-or-return change and its Undo, and what it does to the review status ------------------

def test_r31_reading_the_same_document_again_keeps_the_warning_gone_for_an_added_line(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], issues=(OTHER, SHORT))
    assert add(api, rid, 1).status_code == 200
    assert stored_issues(store, rid) == [OTHER]
    assert reread(ledger, docs["r1.png"], issues=(OTHER, SHORT)) == rid  # The reading prints the short sum again.
    assert [row[:4] for row in items_of(store, rid)][-1] == (3, "Bag fee", 50, key(1))
    assert stored_issues(store, rid) == [OTHER]
    assert api.get(f"/api/finance/records/receipt/{rid}").json()["issues"] == [OTHER]
    assert reread(ledger, docs["r1.png"], issues=(OTHER, SHORT)) == rid  # And once more.
    assert stored_issues(store, rid) == [OTHER]


def test_r31_reading_the_same_document_again_keeps_the_warning_gone_for_a_read_lines_price_correction(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], issues=(OTHER, SHORT))
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.50"}).status_code == 200
    assert stored_issues(store, rid) == [OTHER]
    assert reread(ledger, docs["r1.png"], issues=(OTHER, SHORT)) == rid
    assert [row[2] for row in items_of(store, rid)] == [4050, 1000]
    assert stored_issues(store, rid) == [OTHER]


def test_r31_a_reading_that_finds_a_line_again_and_keeps_one_you_added_takes_the_sum_of_the_lines_as_they_stand(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], issues=(SHORT,))
    assert add(api, rid, 1, price="0.20").status_code == 200
    assert reread(ledger, docs["r1.png"], issues=(SHORT,)) == rid
    assert stored_issues(store, rid) == ["Item line totals (50.20 USD) do not equal the subtotal (50.50 USD)."]
    # A reading that no longer finds a line you worked on keeps it and its own note, in the order a reading stores them.
    reread(ledger, docs["r1.png"], items=(("EGGS", 4000, "groceries"),), issues=(OTHER, "Item line totals (40.00 USD) do not equal the subtotal (50.50 USD)."))
    issues = stored_issues(store, rid)
    assert issues[0] == OTHER and sum(issue.startswith(ITEM_SUM) for issue in issues) == 1
    assert [issue for issue in issues if issue.startswith(ITEM_SUM)] == ["Item line totals (40.20 USD) do not equal the subtotal (50.50 USD)."]


def test_r31_a_fresh_reading_of_a_short_receipt_with_nothing_changed_stores_the_readings_own_issues_exactly(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    for number, issues in enumerate(((SHORT,), (OTHER, SHORT), (SHORT, OTHER)), 1):
        doc = docs[f"r{number}.png"]
        rid = receipt(ledger, doc, issues=issues)
        assert stored_issues(store, rid) == list(issues)
        reread(ledger, doc, issues=issues)
        assert stored_issues(store, rid) == list(issues)
        assert review_state(store, rid) == ("needs_review", None)


def test_r33_a_return_change_signs_the_warning_and_its_undo_puts_the_sale_numbers_back(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], issues=(OTHER, SHORT))
    add(api, rid, 1, price="0.20")
    sale = [OTHER, "Item line totals (50.20 USD) do not equal the subtotal (50.50 USD)."]
    assert stored_issues(store, rid) == sale
    ids = ledger.correct("receipt", rid, {"direction": "return"})["correction_ids"]
    assert [row[2] for row in items_of(store, rid)] == [-4000, -1000, -20]
    assert stored_issues(store, rid) == [OTHER, "Item line totals (-50.20 USD) do not equal the subtotal (-50.50 USD)."]
    assert undo(api, "receipt", rid, *ids).status_code == 200
    assert [row[2] for row in items_of(store, rid)] == [4000, 1000, 20]
    assert stored_issues(store, rid) == sale
    # Switching a receipt whose lines add up leaves no warning behind, either way.
    even = receipt(ledger, docs["r2.png"], issues=(OTHER,))
    add(api, even, 2)
    ledger.correct("receipt", even, {"direction": "return"})
    assert stored_issues(store, even) == [OTHER]


def test_sl10_a_warning_added_back_to_an_automatically_verified_receipt_sends_it_to_review_and_removing_it_changes_no_status(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], subtotal=5000, total=5000, issues=(), status="verified")
    assert review_state(store, rid) == ("verified", "automatic")
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.50"}).status_code == 200  # Breaks a sum that matched.
    assert stored_issues(store, rid) == ["Item line totals (50.50 USD) do not equal the subtotal (50.00 USD)."]
    assert review_state(store, rid) == ("needs_review", None)
    # Removing or updating the warning leaves the status where it is.
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.20"}).status_code == 200
    assert review_state(store, rid) == ("needs_review", None)
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.00"}).status_code == 200
    assert stored_issues(store, rid) == [] and review_state(store, rid) == ("needs_review", None)
    other = receipt(ledger, docs["r2.png"], issues=(SHORT,), status="verified")
    assert review_state(store, other) == ("verified", "automatic")
    add(api, other, 3)
    assert stored_issues(store, other) == [] and review_state(store, other) == ("verified", "automatic")


def test_sl10_a_receipt_you_confirmed_keeps_its_status_when_the_warning_comes_back(client):
    api, manager, docs = client
    store, ledger = manager.store, manager.ledger
    rid = receipt(ledger, docs["r1.png"], subtotal=5000, total=5000, issues=(), status="needs_review")
    ledger.review("receipt", rid, "verified")
    assert review_state(store, rid) == ("verified", "user")
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"price": "40.50"}).status_code == 200
    assert stored_issues(store, rid) == ["Item line totals (50.50 USD) do not equal the subtotal (50.00 USD)."]
    assert review_state(store, rid) == ("verified", "user")
