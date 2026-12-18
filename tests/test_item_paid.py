"""An item's Paid set by hand, in its row's Correct and in Add a line (docs/money.md "Item categories and splits", "Corrections").

Synthetic receipts only, published straight from dicts (test_add_missed_line.receipt) or read through the fake model (test_receipt_corrections).
The oracle is SQL on receipt_items, record_corrections and category_splits, read independently of the code under test."""

from fractions import Fraction
import json

from conftest import assert_ledger_healthy
from home_manager.finance import splits
from test_add_missed_line import add, chain, client, key, query, receipt, split_sum, state_of  # noqa: F401  (client is a fixture)
from test_bills_ledger import bill, line
from test_receipt_corrections import exchange_read, read_exchange  # noqa: F401
from test_receipt_engine_record import no_network  # noqa: F401  (autouse)

ITEMS = (("EGGS", 4000, "groceries"), ("SOAP", 1000, "household supplies"))


def shares(store, receipt_id):
    """{description: the item's share of the receipt's own split}."""
    return dict(query(store, "SELECT i.description,s.amount_minor FROM category_splits s JOIN receipt_items i ON i.id=s.receipt_item_id "
                             "WHERE s.receipt_id=? AND s.transaction_id IS NULL", receipt_id))


def paid_of(store, receipt_id):
    return query(store, "SELECT position,paid_minor FROM receipt_items WHERE receipt_id=? ORDER BY position", receipt_id)


def plain(manager, doc, total=5000):
    """EGGS 40.00 and SOAP 10.00, adding up to the subtotal; total 50.00, or more (tax) when given."""
    return receipt(manager.ledger, doc, items=ITEMS, subtotal=5000, total=total, issues=())


# splits.pin ------------------------------------------------------------------------------------------------------------------------

ROWS_ITEMS = [{"description": "A"}, {"description": "B"}, {"description": "C"}]


def test_pin_gives_the_pinned_item_its_amount_and_shares_the_rest_by_the_other_items_shares():
    rows = [(0, "groceries", 6000), (1, "groceries", 3000), (2, "dining", 1000), (None, "dining", 500)]  # The last is a tip.
    found = splits.pin(rows, {0: 5000}, 10500, ROWS_ITEMS)
    assert found.rows == [(0, "groceries", 5000), (1, "groceries", 3750), (2, "dining", 1250), (None, "dining", 500)]
    assert (found.unplaced, found.flipped) == (0, None)
    assert sum(amount for _, _, amount in found.rows) == 10500


def test_pin_rounds_to_whole_cents_that_still_add_up_exactly():
    rows = [(0, "a", 1000), (1, "b", 1000), (2, "c", 1000)]
    found = splits.pin(rows, {0: 1001}, 3000, ROWS_ITEMS)
    assert found.rows[0] == (0, "a", 1001) and sum(amount for _, _, amount in found.rows) == 3000


def test_pin_with_every_item_pinned_carries_the_difference_as_an_amount_no_item_carries():
    rows = [(0, "a", 700), (1, "b", 300)]
    found = splits.pin(rows, {0: 600, 1: 300}, 1000, ROWS_ITEMS[:2], "groceries")
    assert found.rows == [(0, "a", 600), (1, "b", 300), (None, "groceries", 100)] and found.unplaced == Fraction(100)


def test_pin_names_an_item_the_rest_would_turn_the_other_way_round():
    rows = [(0, "a", 700), (1, "b", 300)]
    found = splits.pin(rows, {0: 1200}, 1000, ROWS_ITEMS[:2])
    assert found.flipped == "B" and found.rows == [(0, "a", 1200), (1, "b", -200)]


# Correct on a read line ------------------------------------------------------------------------------------------------------------

def test_a_paid_you_set_on_a_read_line_is_its_share_and_the_rest_goes_to_the_other_items(client):
    api, manager, docs = client
    store = manager.store
    rid = plain(manager, docs["r1.png"], total=5500)  # 5.00 of tax, shared by amount: EGGS 44.00, SOAP 11.00.
    assert shares(store, rid) == {"EGGS": 4400, "SOAP": 1100}
    answer = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "42.00", "reason": "Coupon at the till"})
    assert answer.status_code == 200 and len(answer.json()["correction_ids"]) == 1
    assert shares(store, rid) == {"EGGS": 4200, "SOAP": 1300} and split_sum(store, rid) == 5500
    assert paid_of(store, rid) == [(1, 4200), (2, None)]
    assert query(store, "SELECT field,previous,value,reason FROM record_corrections WHERE record_type='receipt_item' AND record_id=?", rid) == [
        ("paid:1", None, "42.00", "Coupon at the till")]
    eggs, soap = answer.json()["record"]["items"]
    assert (eggs["paid_set"], eggs["share_minor"], soap["paid_set"]) == (True, 4200, False)
    assert eggs["correctable"][-1] == {"field": "paid", "label": "Paid", "kind": "receipt_money", "value": "42.00",
                                       "hint": "Leave blank to have it worked out from the receipt."}
    assert soap["correctable"][-1]["value"] == "13.00"  # Not set: the share worked out.
    # The category totals follow the shares.
    assert dict(query(store, "SELECT category,sum(amount_minor) FROM category_splits WHERE receipt_id=? AND transaction_id IS NULL GROUP BY category", rid)) == {
        "groceries": 4200, "household supplies": 1300}
    assert_ledger_healthy(store)


def test_a_blank_paid_is_worked_out_again_and_undo_puts_back_the_one_you_set(client):
    api, manager, docs = client
    store = manager.store
    rid = plain(manager, docs["r1.png"], total=5500)
    first = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "42.00"}).json()["correction_ids"]
    cleared = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": ""})
    assert cleared.status_code == 200 and shares(store, rid) == {"EGGS": 4400, "SOAP": 1100} and paid_of(store, rid)[0] == (1, None)
    history = api.get(f"/api/finance/records/receipt/{rid}/history").json()["entries"]
    paid = [entry for entry in history if entry.get("field") == "paid:1"]
    assert [(entry["label"], entry["from"], entry["to"], entry["value_kind"]) for entry in paid] == [
        ("Paid for EGGS", "42.00 USD", None, "money"), ("Paid for EGGS", None, "42.00 USD", "money")]
    undo = api.post(f"/api/finance/records/receipt/{rid}/corrections/undo", json={"ids": cleared.json()["correction_ids"]})
    assert undo.status_code == 200 and shares(store, rid) == {"EGGS": 4200, "SOAP": 1300}
    assert first  # The first save made a correction of its own.
    assert_ledger_healthy(store)


def test_clearing_a_paid_that_was_never_set_writes_nothing(client):
    api, manager, docs = client
    rid = plain(manager, docs["r1.png"])
    before = state_of(manager.store, rid)
    answer = api.patch(f"/api/receipts/{rid}/items/2", json={"paid": None})
    assert answer.status_code == 200 and answer.json()["correction_ids"] == []
    assert state_of(manager.store, rid) == before


def test_paid_amounts_that_cannot_add_up_are_refused_and_nothing_is_saved(client):
    api, manager, docs = client
    store = manager.store
    rid = plain(manager, docs["r1.png"])
    before = state_of(store, rid)
    over = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "60.00"})  # SOAP would take -10.00.
    assert over.status_code == 400
    assert over.json()["detail"] == ("The Paid amounts you set come to more than this receipt paid (50.00 USD): SOAP would be left with less than nothing. "
                                     "Lower one, or clear one so it's worked out.")
    for text in ("-1.00", "abc"):
        assert api.patch(f"/api/receipts/{rid}/items/1", json={"paid": text}).status_code == 400
    assert state_of(store, rid) == before
    assert api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "45.00"}).status_code == 200
    middle = state_of(store, rid)
    short = api.patch(f"/api/receipts/{rid}/items/2", json={"paid": "4.00"})  # 45.00 + 4.00 against 50.00, and no item left to take 1.00.
    assert short.status_code == 400 and short.json()["detail"].startswith("The Paid amounts you set don't add up to what this receipt paid (50.00 USD)")
    assert state_of(store, rid) == middle
    assert api.patch(f"/api/receipts/{rid}/items/2", json={"paid": "5.00"}).status_code == 200  # Both set, adding up exactly.
    assert shares(store, rid) == {"EGGS": 4500, "SOAP": 500} and split_sum(store, rid) == 5000
    assert_ledger_healthy(store)


def test_a_bill_line_and_a_receipt_with_no_total_take_no_paid(client):
    api, manager, docs = client
    rid = receipt(manager.ledger, docs["r1.png"], items=ITEMS, subtotal=5000, total=None, issues=())
    answer = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "4.00"})
    assert answer.status_code == 400 and answer.json()["detail"] == "Record the receipt's total first: an item's Paid is its share of it."
    assert all(field["field"] != "paid" for item in api.get(f"/api/finance/records/receipt/{rid}").json()["items"] for field in item["correctable"])


# Add a line ------------------------------------------------------------------------------------------------------------------------

def test_a_line_you_add_takes_a_paid_kept_in_its_chain_and_changed_or_cleared_from_its_row(client):
    api, manager, docs = client
    store = manager.store
    rid = receipt(manager.ledger, docs["r1.png"])  # EGGS 40.00 and SOAP 10.00 against 50.50: the 0.50 line was missed.
    answer = add(api, rid, 1, paid="0.40")
    assert answer.status_code == 200
    assert shares(store, rid) == {"EGGS": 4008, "SOAP": 1002, "Bag fee": 40} and split_sum(store, rid) == 5050
    [(_, _, stored, _, _)] = chain(store, rid)
    assert json.loads(stored)["paid"] == "0.40"
    bag = answer.json()["record"]["items"][2]
    assert bag["paid_set"] and bag["added"]
    # Cleared from its row: one new version of its chain, and the line's share is worked out again.
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"paid": " "}).status_code == 200
    assert shares(store, rid) == {"EGGS": 4000, "SOAP": 1000, "Bag fee": 50}
    versions = chain(store, rid)
    assert len(versions) == 2 and json.loads(versions[1][1])["paid"] == "0.40" and "paid" not in json.loads(versions[1][2])
    history = api.get(f"/api/finance/records/receipt/{rid}/history").json()["entries"]
    assert any(entry.get("from") == "Bag fee · 0.50 USD · paid 0.40 USD" for entry in history)
    # Undo the change: the Paid comes back.
    last = query(store, "SELECT max(id) FROM record_corrections WHERE record_type='receipt' AND record_id=?", rid)[0][0]
    assert api.post(f"/api/finance/records/receipt/{rid}/corrections/undo", json={"ids": [last]}).status_code == 200
    assert shares(store, rid)["Bag fee"] == 40
    assert_ledger_healthy(store)


def test_an_add_whose_paid_cannot_add_up_is_refused_and_adds_nothing(client):
    api, manager, docs = client
    rid = plain(manager, docs["r1.png"])
    before = state_of(manager.store, rid)
    answer = add(api, rid, 1, paid="60.00")
    assert answer.status_code == 400 and "would be left with less than nothing" in answer.json()["detail"]
    assert state_of(manager.store, rid) == before
    assert add(api, rid, 2, paid="").status_code == 200  # Blank: worked out, as before this change.


def test_a_bill_line_takes_no_paid_when_added_or_corrected(client):
    api, manager, docs = client
    rid = bill(manager.ledger, docs["bill.png"], "Oakwood Apartments", "2026-09-28", [line("Rent", 150000, "housing")])
    before = state_of(manager.store, rid)
    answer = add(api, rid, 1, paid="1.00")
    assert answer.status_code == 400 and answer.json()["detail"] == "A bill's line takes a description, an amount and a line holder."
    corrected = api.patch(f"/api/receipts/{rid}/items/1", json={"paid": "1.00"})
    assert corrected.status_code == 400 and corrected.json()["detail"] == "A bill's line has no Paid to set; correct its amount."
    assert state_of(manager.store, rid) == before


# Reading again ---------------------------------------------------------------------------------------------------------------------

def test_a_paid_you_set_is_kept_by_printed_position_across_readings(tmp_path, local_model):
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        share = shares(manager.store, receipt_id)["MUG"]
        manager.ledger.correct_item_fields(receipt_id, 1, {"paid": f"{share / 100:.2f}"})
        for _ in (1, 2):
            read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert paid_of(manager.store, receipt_id) == [(1, share)]
            assert shares(manager.store, receipt_id) == {"MUG": share}
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()
