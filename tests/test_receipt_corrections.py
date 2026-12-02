"""A receipt item correction after a re-read (specs/pdf-table-engine-receipts/test-contract.md SC-162; FR-170, FR-172 for corrections, FR-173), slice SL-08.

Journey A and its variants seed RC-ONLINE the way the contract says: the version patched to v58 with the engine fault double, so the model's own reading (two goods,
no Wireless Mouse) is what the previous version left; the correction rows are made through the ledger (or by SQL where the variant says), and the new version then reads
the file through the real services with the engine. Journey C is an image receipt read through the vision double. Expected values are the contract's literals.
"""

import json

from conftest import assert_ledger_healthy
from home_manager.documents import extraction
from home_manager.finance.ledger import Ledger
import receipt_engine_fixtures as rf
from test_extraction import MISSING, cite, extract, transcribe, value
from test_pdf import pdf_store  # noqa: F401
from test_receipt_engine_record import (  # noqa: F401  (no_network is autouse: C-net)
    ONLINE_LABELS,
    V58,
    fault,
    finished,
    items_of,
    no_network,
    online_stub,
    reasons,
    started,
    started_as,
)
from test_returns import item as returns_item

HOME = "furniture & decor"  # The contract says `home`; the category list has no such name, and a lamp is furniture and decor.
CODE = "Your change to line 2 (code: LAMP-01) wasn't applied:"


def seed_online(pdf_store, local_model, monkeypatch, goods=(0, 2)):
    """RC-ONLINE as the previous version left it: v58, the engine fault double, the model's stub listing only `goods` (default: no Wireless Mouse)."""
    run = started_as(started(pdf_store, local_model, rf.FIXTURES["RC-ONLINE"]()))
    items = [run.item(ONLINE_LABELS[number], ONLINE_LABELS[number], rf.ONLINE_ROWS[number][3], taxed=True, quantity=rf.ONLINE_ROWS[number][1],
                      unit_price=rf.ONLINE_ROWS[number][2]) for number in goods]
    online_stub(run, wrong=False, items=items, final=len(items), single=True)
    with monkeypatch.context() as patch:
        patch.setattr(extraction, "EXTRACTION_VERSION", V58)
        fault(patch)
        run.extract()
    assert run.run["prompt_version"] == V58
    receipt_id = run.run["publication"]["id"]
    assert items_of(run.record) == [(ONLINE_LABELS[number], int(round(float(rf.ONLINE_ROWS[number][3]) * 100))) for number in goods]
    assert run.record["review_status"] == "needs_review"
    return run, receipt_id


def read_again(run, receipt_id):
    """The new version reads the file again with STUB-ONLINE (the engine adds the Wireless Mouse and Shipping); a new run, the same receipt."""
    before = run.run["id"]
    online_stub(run, wrong=False)
    run.extract_again(force=False)
    assert run.run["id"] != before and run.run["prompt_version"] == extraction.EXTRACTION_VERSION and run.run["publication"]["id"] == receipt_id
    return run.record


def codes(record):
    return [item["product_code"] for item in record["items"]]


def correction_rows(run, receipt_id):
    """run: anything with a `store` (a Run, or the Manager)."""
    with run.store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT id,field,value,previous FROM record_corrections WHERE record_type='receipt_item' AND record_id=? ORDER BY id",
                                                 (receipt_id,))]


def lamp_and_code(run, receipt_id):
    """Step 1: the code correction on line 2 and the Desk Lamp's category (HOME) (PATCH /api/receipts/{id}/items/2, PUT .../category)."""
    ledger = Ledger(run.store)
    ledger.correct_item_fields(receipt_id, 2, {"product_code": "LAMP-01"})
    ledger.set_item_category(receipt_id, 2, HOME)
    record = run.record
    assert (record["items"][1]["description"], record["items"][1]["category"], record["items"][1]["category_source"]) == ("Desk Lamp", HOME, "user")
    assert [row[1:3] for row in correction_rows(run, receipt_id)] == [("product_code:2", "LAMP-01")]
    return record["items"][1]["id"]


def held(run, receipt_id, lamp_id, reason=CODE):
    """Steps 2 and 3 (and their variants): EXP-ONLINE's lines, the Desk Lamp kept at line 3 by description and line total with its category, and one held reason."""
    record = read_again(run, receipt_id)
    assert items_of(record) == [("USB-C Cable 2m", 1598), ("Wireless Mouse", 2499), ("Desk Lamp", 3999), ("Shipping", 599)]
    assert codes(record)[:3] == [None, None, None]  # LAMP-01 was written onto nothing.
    lamp = record["items"][2]
    assert (lamp["id"], lamp["category"], lamp["category_source"]) == (lamp_id, HOME, "user")
    reasons(record, "line 2", "wasn't applied", "24.99", "39.99")
    assert len(record["issues"]) == 1 and record["issues"][0].startswith(reason)
    assert record["issues"][0].endswith("Check the receipt's items and make the change again on the right line.")
    return record


# === Journey A: RC-ONLINE =====================================================================================================

def test_sc162_a_a_code_correction_on_a_line_that_moved_is_held_kept_and_applied_when_its_line_prints_that_amount_again(pdf_store, local_model, monkeypatch):
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch)
    assert [(item["position"], item["description"], item["line_total_minor"]) for item in run.record["items"]] == [(1, "USB-C Cable 2m", 1598), (2, "Desk Lamp", 3999)]
    lamp_id = lamp_and_code(run, receipt_id)
    before = correction_rows(run, receipt_id)
    record = held(run, receipt_id, lamp_id)  # Steps 2 and 3
    # 4. Kept: the row is unchanged, still the latest of its field, and History lists it.
    assert correction_rows(run, receipt_id) == before
    entries = Ledger(run.store).history("receipt", receipt_id)
    assert [entry for entry in entries if entry.get("field") == "product_code:2" or "LAMP-01" in json.dumps(entry)]
    with run.store.connection() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM receipt_items WHERE receipt_id=?", (receipt_id,)).fetchone()[0] == 4
        assert db.execute("SELECT count(*) FROM record_corrections").fetchone()[0] == 1
    assert record["review_status"] == "needs_review"
    # 5. Extract again on the unchanged reading: the same held reason, nothing applied, the same item ids.
    ids = [item["id"] for item in record["items"]]
    online_stub(run, wrong=False)
    run.extract_again(force=True)
    again = run.record
    assert [item["id"] for item in again["items"]] == ids and codes(again)[:3] == [None, None, None]
    reasons(again, "line 2", "wasn't applied", "24.99", "39.99")
    assert len(again["issues"]) == 1
    assert correction_rows(run, receipt_id) == before
    # 6. The same code on line 3 and line 2's code cleared: line 2's reason is gone; reading again gives line 3 its code and no held reason.
    ledger = Ledger(run.store)
    ledger.correct_item_fields(receipt_id, 3, {"product_code": "LAMP-01"})
    ledger.correct_item_fields(receipt_id, 2, {"product_code": ""})
    assert [issue for issue in run.record["issues"] if "wasn't applied" in issue] == []
    online_stub(run, wrong=False)
    run.extract_again(force=True)
    final = run.record
    assert codes(final) == [None, None, "LAMP-01", None]
    assert [issue for issue in final["issues"] if "wasn't applied" in issue] == []
    assert final["items"][2]["id"] == lamp_id and final["items"][2]["category"] == HOME
    assert final["review_status"] == "verified" and final["issues"] == []
    assert_ledger_healthy(run.store)


def test_sc162_a_final_state_after_step_4_is_one_receipt_four_items_one_correction_and_needs_review(pdf_store, local_model, monkeypatch):
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch)
    lamp_id = lamp_and_code(run, receipt_id)
    record = held(run, receipt_id, lamp_id)
    with run.store.connection() as db:
        counts = [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("receipts", "receipt_items", "record_corrections")]
    assert counts == [1, 4, 1] and record["review_status"] == "needs_review"
    finished(run)


# === Journey B: nothing shifted ===============================================================================================

def test_sc162_b_a_correction_on_a_line_that_did_not_move_is_applied_with_no_reason(pdf_store, local_model, monkeypatch):
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch, goods=(0, 1, 2))
    Ledger(run.store).correct_item_fields(receipt_id, 2, {"product_code": "MOUSE-9"})
    record = read_again(run, receipt_id)
    assert items_of(record) == [("USB-C Cable 2m", 1598), ("Wireless Mouse", 2499), ("Desk Lamp", 3999), ("Shipping", 599)]
    assert codes(record) == [None, "MOUSE-9", None, None]
    assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
    assert record["review_status"] == "verified" and record["issues"] == []
    finished(run)


# === Journey C: an image receipt ==============================================================================================

CAFE = ["SYNTH CAFE", "COFFEE 4.50", "MUFFIN 3.52", "SUBTOTAL 7.75", "TAX 0.64", "TOTAL 8.39"]
CAFE_AGAIN = ["SYNTH CAFE", "COFFEE 4.50", "WATER 1.00", "MUFFIN 3.25", "SUBTOTAL 8.75", "TAX 0.64", "TOTAL 9.39"]


def cafe_replies(lines):
    """The model double for a photographed cafe receipt: its items are the lines between the merchant and the subtotal."""
    text = lambda start: next((number, line) for number, line in enumerate(lines, 1) if line.startswith(start))  # noqa: E731
    item_lines = [(number, line) for number, line in enumerate(lines, 1) if 1 < number and not line.split()[0] in ("SUBTOTAL", "TAX", "TOTAL")]
    amount = lambda line: line.split()[-1]  # noqa: E731
    value = lambda number, line, quote=None: {"value": quote or amount(line), "status": "proposed", "evidence": cite(number, line)}  # noqa: E731
    summary = {"merchant": {"value": "SYNTH CAFE", "status": "proposed", "evidence": cite(1, lines[0])}, "purchase_date": MISSING, "currency": MISSING,
               "subtotal": value(*text("SUBTOTAL")), "tax": value(*text("TAX")), "tip": MISSING, "total": value(*text("TOTAL"))}
    issuer = {"value": "SYNTH CAFE", "status": "proposed", "evidence": cite(1, lines[0])}
    return {"Classification": [{"document_type": "receipt", "evidence": cite(1, lines[0]), "issuer": issuer, "document_date": MISSING, "receipt_kind": "general",
                                "receipt_kind_evidence": cite(1, lines[0])}],
            "ReceiptSummary": [summary], "ReceiptIdentity": [{"seller": issuer, "seller_basis": "printed", "location": MISSING}],
            "Items": [{"items": [{"description": line.rsplit(" ", 1)[0].title(), "product_code": None, "quantity": None, "unit_price": None, "line_total": amount(line),
                                  "discount": None, "taxed": None, "tax_code": None, "returned": None, "evidence": cite(number, line)} for number, line in item_lines]}],
            "PurchaseDescription": [{"description": None, "category": "dining", "recurrence": None, "item_categories": ["dining"] * len(item_lines)}],
            "Rewards": [{"rewards": []}]}


def test_sc162_c_an_image_receipts_price_correction_is_held_when_a_line_is_added_above_it_and_applied_when_it_prints_again(tmp_path, local_model):
    from model_server import vision_answer
    manager, doc, parse_id = transcribe(tmp_path, local_model, CAFE)
    try:
        local_model["by_schema"] = cafe_replies(CAFE)
        run = extract(manager, doc, parse_id)
        assert run["status"] == "succeeded", run["error"]
        receipt_id = run["publication"]["id"]
        assert [(item["position"], item["description"], item["line_total_minor"]) for item in manager.ledger.record("receipt", receipt_id)["items"]] == [(1, "Coffee", 450), (2, "Muffin", 352)]
        manager.ledger.correct_item(receipt_id, 2, "3.25")
        assert [item["line_total_minor"] for item in manager.ledger.record("receipt", receipt_id)["items"]] == [450, 325]

        def read(lines):
            local_model["output"] = vision_answer("\n".join(lines))
            manager.start_receipt(doc["id"], force=True)
            manager.future.result(timeout=30)
            again_id = manager.receipts.history(doc["id"])[0]["id"]
            local_model["by_schema"] = cafe_replies(lines)
            ran = extract(manager, doc, again_id, force=True)
            assert ran["status"] == "succeeded", ran["error"]
            assert ran["publication"]["id"] == receipt_id
            return manager.ledger.record("receipt", receipt_id)
        # 1. A line above it: line 2 now prints 1.00, not the 3.52 the corrected line printed.
        record = read(CAFE_AGAIN)
        assert [(item["position"], item["description"], item["line_total_minor"]) for item in record["items"]] == [(1, "Coffee", 450), (2, "Water", 100), (3, "Muffin", 325)]
        reasons(record, "line 2", "1.00", "3.52")
        assert any(issue.startswith("Your change to line 2 (price: 3.25) wasn't applied:") for issue in record["issues"])
        # 2. The first transcription again: line 2 prints 3.52 again, so the correction applies and its reason goes.
        record = read(CAFE)
        assert [(item["position"], item["description"], item["line_total_minor"]) for item in record["items"]] == [(1, "Coffee", 450), (2, "Muffin", 325)]
        assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Variants =================================================================================================================

def test_sc162_variant_a_correction_made_before_this_change_is_compared_with_the_amount_the_previous_reading_stored(pdf_store, local_model, monkeypatch):
    """The code correction row is inserted by SQL in today's shape (field, value, previous: no remembered amount)."""
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch)
    with run.store.connection() as db:
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,created_at) VALUES('receipt_item',?,'product_code:2','LAMP-01',NULL,'2026-10-21T00:00:00Z')",
                   (receipt_id,))
        db.execute("UPDATE receipt_items SET product_code='LAMP-01' WHERE receipt_id=? AND position=2", (receipt_id,))
    Ledger(run.store).set_item_category(receipt_id, 2, HOME)
    lamp_id = run.record["items"][1]["id"]
    before = correction_rows(run, receipt_id)
    record = held(run, receipt_id, lamp_id)
    assert correction_rows(run, receipt_id) == before and record["review_status"] == "needs_review"
    assert_ledger_healthy(run.store)


def test_sc162_variant_a_receipt_you_decided_is_never_rewritten(pdf_store, local_model, monkeypatch):
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch)
    lamp_and_code(run, receipt_id)
    Ledger(run.store).review("receipt", receipt_id, "verified")

    def rows():
        with run.store.connection() as db:
            return [[tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")] for table in ("receipts", "receipt_items")]
    before = rows()
    online_stub(run, wrong=False)
    run.extract_again(force=False)
    assert run.run["prompt_version"] == extraction.EXTRACTION_VERSION
    assert rows() == before
    assert [issue for issue in run.record["issues"] if "wasn't applied" in issue] == []
    finished(run)


def test_sc162_variant_a_member_and_a_description_correction_on_a_line_that_moved_are_held_like_the_code(pdf_store, local_model, monkeypatch):
    """`member:2` (blair) is inserted by SQL (receipts have no API to set it); `description:2` (Lamp) goes through the ledger."""
    run, receipt_id = seed_online(pdf_store, local_model, monkeypatch)
    with run.store.connection() as db:
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,created_at) VALUES('receipt_item',?,'member:2','blair',NULL,'2026-10-21T00:00:00Z')",
                   (receipt_id,))
        db.execute("UPDATE receipt_items SET member_id='blair',member_source='user' WHERE receipt_id=? AND position=2", (receipt_id,))
    Ledger(run.store).correct_item_fields(receipt_id, 2, {"description": "Lamp"})
    before = correction_rows(run, receipt_id)
    record = read_again(run, receipt_id)
    mine = [issue for issue in record["issues"] if "wasn't applied" in issue]
    assert len(mine) == 2, record["issues"]
    for prefix in ("Your change to line 2 (person: blair) wasn't applied:", "Your change to line 2 (name: Lamp) wasn't applied:"):
        found = [issue for issue in mine if issue.startswith(prefix)]
        assert len(found) == 1 and "24.99" in found[0] and "39.99" in found[0], (prefix, mine)
    assert correction_rows(run, receipt_id) == before
    # The renamed line no longer matches Desk Lamp by description, so it is the "worked on" item the reading did not find again and is kept at the end (today's rule);
    # blair is on it, not on any line the reading printed.
    assert [item["member_id"] for item in record["items"][:4]] == [None, None, None, None]
    assert [(item["description"], item["member_id"]) for item in record["items"][4:]] == [("Lamp", "blair")]
    assert record["review_status"] == "needs_review"
    assert_ledger_healthy(run.store)


# === Code review round 1 (CR1-1, FR-170): the sign of a line on a mixed receipt ===============================================

EXCHANGE_LINES = ["TARGET", "2026-09-19", "USD", "RETURN LAMP -4.50", "RETURN PAN -5.00", "MUG 4.50", "Subtotal 5.00", "Tax 0.40", "Total 5.40"]
EXCHANGE_SUMMARY = ("5.00", "Subtotal 5.00"), ("0.40", "Tax 0.40"), ("5.40", "Total 5.40")


def exchange_items(order):
    """The model double's lines of EXCHANGE_LINES in the order given (the lamp and the pan are returned, the mug is bought)."""
    rows = {"LAMP": ("RETURN LAMP -4.50", "4.50", True), "PAN": ("RETURN PAN -5.00", "5.00", True), "MUG": ("MUG 4.50", "4.50", False)}
    return [returns_item(EXCHANGE_LINES, rows[name][0], name, rows[name][1], rows[name][2]) for name in order]


def exchange_outputs(order):
    from test_returns import summary_of
    return [{"document_type": "receipt", "evidence": cite(1, "TARGET"), "issuer": value("Target", 1, "TARGET"), "document_date": value("2026-09-19", 2)},
            summary_of(EXCHANGE_LINES, *EXCHANGE_SUMMARY), {"seller": value("Target", 1, "TARGET"), "seller_basis": "printed", "location": MISSING},
            {"items": exchange_items(order)}, {"description": None, "category": None, "recurrence": None, "item_categories": [None] * len(order)}, {"rewards": []}]


def test_cr1_1_a_purchases_correction_is_held_when_a_returned_item_of_the_same_size_moves_into_its_place(tmp_path, local_model):
    """FR-170: on an exchange each line keeps its own sign, so a +4.50 mug's code never lands on a -4.50 returned lamp."""
    manager, doc, parse_id = transcribe(tmp_path, local_model, EXCHANGE_LINES)
    try:
        local_model["outputs"] = exchange_outputs(["LAMP", "PAN", "MUG"])
        run = extract(manager, doc, parse_id)
        assert run["status"] == "succeeded", run["error"]
        receipt_id = run["publication"]["id"]
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["position"], item["description"], item["line_total_minor"]) for item in record["items"]] == [(1, "LAMP", -450), (2, "PAN", -500), (3, "MUG", 450)]
        assert (record["total_minor"], record["sale_label"]) == (-540, "Exchange")
        manager.ledger.correct_item_fields(receipt_id, 3, {"product_code": "MUG-01"})
        assert [item["product_code"] for item in manager.ledger.record("receipt", receipt_id)["items"]] == [None, None, "MUG-01"]
        before = correction_rows(manager, receipt_id)
        # The rows swap: line 3 is now the returned lamp, -4.50, the same size as the mug.
        local_model["outputs"] = exchange_outputs(["PAN", "MUG", "LAMP"])
        again = extract(manager, doc, parse_id, force=True)
        assert again["status"] == "succeeded" and again["publication"]["id"] == receipt_id
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["position"], item["description"], item["line_total_minor"], item["product_code"]) for item in record["items"]] == [
            (1, "PAN", -500, None), (2, "MUG", 450, None), (3, "LAMP", -450, None)]
        assert len(record["issues"]) == 1 and record["issues"][0].startswith("Your change to line 3 (code: MUG-01) wasn't applied:")
        assert "that line now prints -4.50, not 4.50." in record["issues"][0]
        assert record["review_status"] == "needs_review"
        assert correction_rows(manager, receipt_id) == before
        # Read as the first time, the mug is line 3 again and its code applies, with no reason left.
        local_model["outputs"] = exchange_outputs(["LAMP", "PAN", "MUG"])
        extract(manager, doc, parse_id, force=True)
        record = manager.ledger.record("receipt", receipt_id)
        assert [item["product_code"] for item in record["items"]] == [None, None, "MUG-01"]
        assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr1_1_a_whole_returns_correction_still_applies_when_its_lines_print_unsigned_and_is_signed_after_the_guard(tmp_path, local_model):
    """SL-08's case: a return's lines are signed only after the guard, so its amounts are compared without the sign."""
    from test_returns import RETURN, summary_of
    lines = RETURN
    summary = summary_of(lines, ("25.00", "Subtotal 25.00"), ("2.00", "Tax 2.00"), ("27.00", "REFUND TOTAL 27.00"), ("REFUND TOTAL", "REFUND TOTAL 27.00"))
    sale = [returns_item(lines, "TOWEL SET 25.00", "TOWEL SET", "25.00", True)]
    outputs = [{"document_type": "receipt", "evidence": cite(1, "TARGET"), "issuer": value("Target", 1, "TARGET"), "document_date": value("2026-09-19", 2)},
               summary, {"seller": value("Target", 1, "TARGET"), "seller_basis": "printed", "location": MISSING}, {"items": sale},
               {"description": None, "category": None, "recurrence": None, "item_categories": [None]}, {"rewards": []}]
    manager, doc, parse_id = transcribe(tmp_path, local_model, lines)
    try:
        local_model["outputs"] = list(outputs)
        run = extract(manager, doc, parse_id)
        receipt_id = run["publication"]["id"]
        assert [item["line_total_minor"] for item in manager.ledger.record("receipt", receipt_id)["items"]] == [-2500]
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "TWL-1"})
        local_model["outputs"] = list(outputs)
        extract(manager, doc, parse_id, force=True)
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["product_code"], item["line_total_minor"]) for item in record["items"]] == [("TWL-1", -2500)]
        assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 2 (CR2-1, FR-170): the previous reading was an exchange ================================================

def test_cr2_1_a_purchases_correction_is_held_when_the_exchange_is_read_again_with_only_returned_lines(tmp_path, local_model):
    """FR-170: MUG +4.50, PAN -5.00, LAMP -4.50 and the mug's code on line 1; read again with only LAMP and PAN, every line prints a negative amount, but the
    correction was made on a bought line, so it never lands on the returned lamp that now stands at line 1."""
    manager, doc, parse_id = transcribe(tmp_path, local_model, EXCHANGE_LINES)
    try:
        local_model["outputs"] = exchange_outputs(["MUG", "PAN", "LAMP"])
        run = extract(manager, doc, parse_id)
        assert run["status"] == "succeeded", run["error"]
        receipt_id = run["publication"]["id"]
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["position"], item["description"], item["line_total_minor"]) for item in record["items"]] == [(1, "MUG", 450), (2, "PAN", -500), (3, "LAMP", -450)]
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        before = correction_rows(manager, receipt_id)
        local_model["outputs"] = exchange_outputs(["LAMP", "PAN"])
        again = extract(manager, doc, parse_id, force=True)
        assert again["status"] == "succeeded" and again["publication"]["id"] == receipt_id
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["position"], item["description"], item["line_total_minor"], item["product_code"]) for item in record["items"]] == [(1, "LAMP", -450, None), (2, "PAN", -500, None)]
        [reason] = [issue for issue in record["issues"] if "wasn't applied" in issue]  # The other reason is the item sum of the two lines left (not this correction's).
        assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:") and "that line now prints -4.50, not 4.50." in reason
        assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before
        with manager.store.connection() as db:
            assert [tuple(row) for row in db.execute("SELECT position,description,product_code FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,))] == [
                (1, "LAMP", None), (2, "PAN", None)]
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr2_1_a_returned_lines_correction_is_held_when_a_bought_line_takes_its_place_in_an_exchange(tmp_path, local_model):
    """FR-170, signed comparison across a change of exchange membership: the lamp's code (line 1, -4.50) never lands on a bought mug of the same size."""
    manager, doc, parse_id = transcribe(tmp_path, local_model, EXCHANGE_LINES)
    try:
        local_model["outputs"] = exchange_outputs(["LAMP", "PAN", "MUG"])
        receipt_id = extract(manager, doc, parse_id)["publication"]["id"]
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
        local_model["outputs"] = exchange_outputs(["MUG", "PAN", "LAMP"])
        extract(manager, doc, parse_id, force=True)
        record = manager.ledger.record("receipt", receipt_id)
        assert [(item["description"], item["product_code"]) for item in record["items"]] == [("MUG", None), ("PAN", None), ("LAMP", None)]
        [reason] = [issue for issue in record["issues"] if "wasn't applied" in issue]
        assert reason.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:")
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 3 (CR3-1, FR-170, FR-173): a correction remembers the printed amount and is compared signed ============

def exchange_read(tmp_path, local_model, order=("LAMP", "PAN", "MUG")):
    """An exchange read through Extract and the real services; returns (manager, doc, parse_id, receipt_id)."""
    manager, doc, parse_id = transcribe(tmp_path, local_model, EXCHANGE_LINES)
    local_model["outputs"] = exchange_outputs(list(order))
    run = extract(manager, doc, parse_id)
    assert run["status"] == "succeeded", run["error"]
    return manager, doc, parse_id, run["publication"]["id"]


def read_exchange(manager, doc, parse_id, receipt_id, local_model, order):
    local_model["outputs"] = exchange_outputs(list(order))
    again = extract(manager, doc, parse_id, force=True)
    assert again["status"] == "succeeded" and again["publication"]["id"] == receipt_id
    return manager.ledger.record("receipt", receipt_id)


def lines_of(manager, receipt_id):
    with manager.store.connection() as db:
        return [tuple(row) for row in db.execute("SELECT position,description,line_total_minor,product_code FROM receipt_items WHERE receipt_id=? ORDER BY position", (receipt_id,))]


def line_state_of(manager, receipt_id):
    with manager.store.connection() as db:
        return Ledger.line_state(db, receipt_id)


def test_cr3_1_a_correction_held_on_a_reread_is_still_held_on_the_identical_reread_when_the_receipt_is_a_saved_return(tmp_path, local_model):
    """The reviewer's repro: LAMP -4.50, PAN -5.00, MUG +4.50 saved as a return; LAMP's code on line 1; read again with only MUG. MUG prints +4.50 against the
    -4.50 remembered, the saved return then signs it -4.50, and the identical reading must not then take the code (the printed amount is what is compared)."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model)
    try:
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
        assert lines_of(manager, receipt_id) == [(1, "LAMP", -450, "LAMP-01"), (2, "PAN", -500, None), (3, "MUG", 450, None)]
        before = correction_rows(manager, receipt_id)
        for reading in (1, 2):  # The second is the identical reading again.
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            [reason] = [issue for issue in record["issues"] if "wasn't applied" in issue]
            assert reason.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:"), reading
            assert "that line now prints 4.50, not -4.50." in reason, reading
            assert [row[3] for row in lines_of(manager, receipt_id)] == [None], reading  # The persisted MUG has no LAMP-01, whatever sign it ends with.
            assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, reading
        state = line_state_of(manager, receipt_id)
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:1"]
        assert state["amounts"][correction_id] == -450 and correction_id in state["printed"]  # As printed, kept with the correction.
        # Read as the first time, line 1 is the -4.50 lamp again: the correction applies and its reason goes.
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN", "MUG"])
        assert [row[1:4:2] for row in lines_of(manager, receipt_id)] == [("LAMP", "LAMP-01"), ("PAN", None), ("MUG", None)]
        assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def forget_printed_amounts(manager, receipt_id, keep_amounts):
    """The state a correction made before this change has: its remembered amount in the stored convention, or none at all, and no mark that it is printed."""
    with manager.store.connection() as db:
        details = json.loads(db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
        state = details["line_corrections"]
        state["printed"] = []
        if not keep_amounts:
            state["amounts"] = {}
        db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))


def test_cr3_1_b_a_correction_made_before_printed_amounts_were_kept_is_held_on_a_return_never_guessed(tmp_path, local_model):
    for keep_amounts in (False, True):  # No remembered amount at all, and one marked as not printed (the stored amount, -4.50).
        manager, doc, parse_id, receipt_id = exchange_read(tmp_path / str(keep_amounts), local_model)
        try:
            manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
            manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
            forget_printed_amounts(manager, receipt_id, keep_amounts)
            before = correction_rows(manager, receipt_id)
            for reading in (1, 2):
                record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
                [reason] = [issue for issue in record["issues"] if "wasn't applied" in issue]
                assert reason.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:") and "can't tell that line 1" in reason, (keep_amounts, reading)
                assert [row[3] for row in lines_of(manager, receipt_id)] == [None], (keep_amounts, reading)
                assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, (keep_amounts, reading)
            # Even read as the first time it is not applied: the convention of its remembered amount can't be known, so it is held, not dropped.
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN", "MUG"])
            assert [row[3] for row in lines_of(manager, receipt_id)] == [None, None, None]
            assert any(issue.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:") for issue in record["issues"])
            assert correction_rows(manager, receipt_id) == before
            # Making the change again is the way out: it is remembered as printed and applies from then on.
            manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN", "MUG"])
            assert [row[3] for row in lines_of(manager, receipt_id)] == ["LAMP-01", None, None]
            assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
            assert_ledger_healthy(manager.store)
        finally:
            manager.close()


def test_cr3_1_c_a_whole_return_you_made_from_a_printed_sale_keeps_its_correction_across_rereads(tmp_path, local_model):
    """SL-08's case through the printed convention: MUG prints +4.50, the saved return signs it -4.50, and the correction (remembered as +4.50) applies again
    on every identical reading."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        assert lines_of(manager, receipt_id) == [(1, "MUG", -450, None)]
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id)]
        assert line_state_of(manager, receipt_id)["amounts"][correction_id] == 450  # What the reading printed, not the -4.50 stored.
        for _ in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert lines_of(manager, receipt_id) == [(1, "MUG", -450, "MUG-01")]
            assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr3_1_d_a_purchases_corrections_keep_applying_across_rereads(tmp_path, local_model):
    """FR-119 behaviour: a plain purchase's correction is applied on every reading that prints the same amount, and no sign is involved."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        for _ in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert lines_of(manager, receipt_id) == [(1, "MUG", 450, "MUG-01")]
            assert [issue for issue in record["issues"] if "wasn't applied" in issue] == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 4 (CR4-1, CR4-2, FR-170, FR-173): printed amounts come only from the reading's own items ==============

def held_reasons(record):
    return [issue for issue in record["issues"] if "wasn't applied" in issue]


def test_cr4_1_a_a_price_you_corrected_is_never_remembered_as_what_the_line_printed(tmp_path, local_model):
    """The reviewer's repro: LAMP prints -4.50; its price is corrected to -5.00; the direction is set to Sale; then its code is corrected. The code remembers the
    -4.50 the reading printed, so a reading where the PAN prints -5.00 at line 1 doesn't take it (the corrected price is not a printed amount)."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["LAMP"])
    try:
        manager.ledger.correct_item_fields(receipt_id, 1, {"price": "5.00"})
        manager.ledger.correct("receipt", receipt_id, {"direction": "sale"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
        before = correction_rows(manager, receipt_id)
        [correction_id] = [str(row[0]) for row in before if row[1] == "product_code:1"]
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["PAN"])
            [reason] = held_reasons(record)
            assert reason.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:") and "that line now prints -5.00, not -4.50." in reason, reading
            assert [row[1] for row in lines_of(manager, receipt_id)] == ["PAN"] and [row[3] for row in lines_of(manager, receipt_id)] == [None], reading
            assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, reading
        assert line_state_of(manager, receipt_id)["amounts"][correction_id] == -450 and correction_id in line_state_of(manager, receipt_id)["printed"]
        # Read as the first time, the lamp prints -4.50 again: the code applies and the reason goes.
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["LAMP"])
        assert [row[3] for row in lines_of(manager, receipt_id)] == ["LAMP-01"] and held_reasons(record) == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr4_1_b_the_mirror_an_identical_reading_still_takes_the_code_after_a_price_correction_and_a_return(tmp_path, local_model):
    """MUG prints +4.50; its price is corrected to 4.00; the receipt is saved as a return; then its code is corrected. The code remembers +4.50, so the identical
    reading applies it and holds nothing (it must not have remembered the 4.00 the user typed)."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        manager.ledger.correct_item_fields(receipt_id, 1, {"price": "4.00"})
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:1"]
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert [row[3] for row in lines_of(manager, receipt_id)] == ["MUG-01"], reading
            assert held_reasons(record) == [], reading
        assert line_state_of(manager, receipt_id)["amounts"][correction_id] == 450
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr4_2_a_line_kept_for_your_work_is_never_a_printed_amount_across_identical_empty_rereads(tmp_path, local_model):
    """The reviewer's repro: LAMP -4.50, PAN -5.00, MUG +4.50 saved as a return; LAMP's code corrected; MUG given a category of yours. A reading with no items keeps
    only MUG (position 1, signed -4.50 by the return). It printed nothing, so LAMP's code is held, on the first such reading and on the identical one after it."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model)
    try:
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "LAMP-01"})
        manager.ledger.set_item_category(receipt_id, 3, "household supplies")
        before = correction_rows(manager, receipt_id)
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
            [reason] = held_reasons(record)
            assert reason.startswith("Your change to line 1 (code: LAMP-01) wasn't applied:"), reading
            assert [row[1:4:2] for row in lines_of(manager, receipt_id)] == [("MUG", None)], reading  # Still kept, and without the lamp's code.
            with manager.store.connection() as db:
                assert db.execute("SELECT category,category_source FROM receipt_items WHERE receipt_id=? AND position=1", (receipt_id,)).fetchone()[:] == ("household supplies", "user")
            assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, reading
        assert "the receipt no longer has a line 1; it printed -4.50." in reason  # The kept MUG printed nothing, so there is no line 1 to compare.
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN", "MUG"])
        assert [row[1:4:2] for row in lines_of(manager, receipt_id)][:3] == [("LAMP", "LAMP-01"), ("PAN", None), ("MUG", None)]  # The kept MUG follows them.
        assert held_reasons(record) == []
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 5 (CR5-1, CR5-2, FR-170, FR-173): every receipt keeps its reading's own amounts ======================

def read_with(manager, doc, parse_id, receipt_id, local_model, order, no_amount=(), as_mug=(), mug_price="4.50"):
    """A reading of EXCHANGE_LINES whose lines in `no_amount` print no amount and whose lines in `as_mug` print the mug's +4.50 (or `mug_price`) under their own name."""
    outputs = exchange_outputs(list(order))
    for line in outputs[3]["items"]:
        if line["description"] in no_amount:
            line["line_total"] = None
        if line["description"] in as_mug:
            line.update(line_total=mug_price, returned=False, evidence=cite(EXCHANGE_LINES.index("MUG 4.50") + 1, "MUG 4.50"))
    local_model["outputs"] = outputs
    again = extract(manager, doc, parse_id, force=True)
    assert again["status"] == "succeeded" and again["publication"]["id"] == receipt_id
    return manager.ledger.record("receipt", receipt_id)


def test_cr5_1_a_correction_made_on_a_retained_line_is_never_a_printed_amount_across_rereads(tmp_path, local_model):
    """The reviewer's repro: MUG +4.50 with a category of yours; a reading with no items keeps it at position 1; its code is corrected there; another empty
    reading holds it; then PAN +4.50 printed at position 1 must not take MUG-01, on that reading or the identical one after it."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        manager.ledger.set_item_category(receipt_id, 1, "household supplies")
        read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:1"]
        before = correction_rows(manager, receipt_id)
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
        [reason] = held_reasons(record)
        assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:") and "no longer has a line 1" in reason
        for reading in (1, 2):  # The second is the identical reading again.
            record = read_with(manager, doc, parse_id, receipt_id, local_model, ["PAN"], as_mug=("PAN",))  # PAN prints +4.50 at position 1, the mug's amount.
            [reason] = held_reasons(record)
            assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:"), reading
            assert [row[1:4:2] for row in lines_of(manager, receipt_id)][0] == ("PAN", None), reading  # PAN never gets MUG's code.
            assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, reading
        state = line_state_of(manager, receipt_id)  # The correction was made on a position the reading did not print: remembered so, never as printed.
        assert correction_id in state["unprinted"] and correction_id not in state["printed"] and state["read"] == {"1": 450}
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr5_2_a_price_correction_on_a_line_printed_with_no_amount_reapplies_on_identical_rereads(tmp_path, local_model):
    """The reviewer's repro: a return reading has LAMP with no amount and PAN -5.00; LAMP's price is corrected to 4.00 (stored -4.00). The identical reading again
    applies it with no reason, as before FR-170: the line printed no amount, and that is the amount the correction was made on."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["LAMP", "PAN"])
    try:
        record = read_with(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN"], no_amount=("LAMP",))
        assert [row[2] for row in lines_of(manager, receipt_id)] == [None, -500]
        manager.ledger.correct("receipt", receipt_id, {"direction": "return"})
        manager.ledger.correct_item_fields(receipt_id, 1, {"price": "4.00"})
        assert [row[2] for row in lines_of(manager, receipt_id)] == [-400, -500]
        before = correction_rows(manager, receipt_id)
        for reading in (1, 2):
            record = read_with(manager, doc, parse_id, receipt_id, local_model, ["LAMP", "PAN"], no_amount=("LAMP",))
            assert held_reasons(record) == [], reading
            assert [row[2] for row in lines_of(manager, receipt_id)] == [-400, -500], reading
            assert correction_rows(manager, receipt_id) == before, reading
        assert line_state_of(manager, receipt_id)["read"] == {"1": None, "2": -500}  # A line with no amount is a present key with no value.
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr5_3_an_empty_reading_is_stored_and_a_correction_made_afterwards_on_the_retained_line_applies_when_the_same_line_returns(tmp_path, local_model):
    """An empty reading is stored as `{}`. A correction made afterwards on the retained line applies when the same mug is printed again at that position with the
    amount it last printed (FR-170, CR6-1): it was held for ever before, whatever a later reading printed there."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        manager.ledger.set_item_category(receipt_id, 1, "household supplies")
        read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
        with manager.store.connection() as db:
            stored = json.loads(db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])  # The same mug, printed again at position 1, +4.50.
        assert held_reasons(record) == []
        assert [row[3] for row in lines_of(manager, receipt_id)] == ["MUG-01"]
        assert stored["line_corrections"]["read"] == {}  # The empty reading was stored as a reading.
        assert line_state_of(manager, receipt_id)["read"] == {"1": 450}
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr5_4_every_receipt_keeps_its_readings_amounts_and_a_plain_purchases_corrections_reapply(tmp_path, local_model):
    """A receipt with no correction at all stores its reading's amounts, and a plain purchase's correction applies on identical rereads (FR-119)."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    try:
        assert line_state_of(manager, receipt_id)["read"] == {"1": 450}
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert [row[3] for row in lines_of(manager, receipt_id)] == ["MUG-01"] and held_reasons(record) == [], reading
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 6 (CR6-1, FR-170, FR-173): a kept line's correction applies again on a matching reading ======================

def worked_on_and_kept(tmp_path, local_model):
    """MUG +4.50 given your category, then a reading with no items: the mug is kept at position 1, remembering what it last printed."""
    manager, doc, parse_id, receipt_id = exchange_read(tmp_path, local_model, ["MUG"])
    manager.ledger.set_item_category(receipt_id, 1, "household supplies")
    read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
    assert lines_of(manager, receipt_id) == [(1, "MUG", 450, None)]
    return manager, doc, parse_id, receipt_id


def test_cr6_1_a_the_kept_line_comes_back_and_its_correction_applies_on_each_reading(tmp_path, local_model):
    """The reviewer's repro: MUG +4.50, your category, a reading with no items keeps it, its code is corrected to MUG-01 there (held on another empty reading), and
    the same MUG returns at position 1 printing +4.50: the code applies, on that reading and on the identical one after it, and the reason goes."""
    manager, doc, parse_id, receipt_id = worked_on_and_kept(tmp_path, local_model)
    try:
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:1"]
        state = line_state_of(manager, receipt_id)
        assert correction_id in state["unprinted"] and state["unprinted_basis"] == {correction_id: ["MUG", 450, 0]} and correction_id not in state["printed"]
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, [])
        [reason] = held_reasons(record)
        assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:")  # Held: nothing prints at line 1 (the kept row keeps what it has).
        before = correction_rows(manager, receipt_id)
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            assert [row[3] for row in lines_of(manager, receipt_id)] == ["MUG-01"], reading
            assert held_reasons(record) == [] and correction_rows(manager, receipt_id) == before, reading
        state = line_state_of(manager, receipt_id)
        assert state["held"] == [] and state["read"] == {"1": 450} and state["basis"] == {}  # Printed again: nothing is kept any more.
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


MUG_LINES = ["TARGET", "2026-09-19", "USD", "MUG 4.50", "MUG 4.00", "Subtotal 4.50", "Tax 0.40", "Total 4.90"]


def mug_outputs(prices):
    """The model double's reading of MUG_LINES: one mug line for each price in `prices` ("4.50" or "4.00"), in that order."""
    from test_returns import summary_of
    items = [returns_item(MUG_LINES, f"MUG {price}", "MUG", price, False) for price in prices]
    return [{"document_type": "receipt", "evidence": cite(1, "TARGET"), "issuer": value("Target", 1, "TARGET"), "document_date": value("2026-09-19", 2)},
            summary_of(MUG_LINES, ("4.50", "Subtotal 4.50"), ("0.40", "Tax 0.40"), ("4.90", "Total 4.90")), {"seller": value("Target", 1, "TARGET"), "seller_basis": "printed", "location": MISSING},
            {"items": items}, {"description": None, "category": None, "recurrence": None, "item_categories": [None] * len(items)}, {"rewards": []}]


def test_cr6_1_b_exactly_the_corrected_price_applies_to_a_correction_made_on_a_kept_line(tmp_path, local_model):
    """The reviewer's repro: the kept MUG's price is corrected to 4.00 (stored 400); a reading printing 400 at position 1 applies it: not held. (The reading
    prints a mug at 4.00, a different amount from the 4.50 the kept line last printed, so only the exact corrected price can apply it.)"""
    manager, doc, parse_id = transcribe(tmp_path, local_model, MUG_LINES)
    try:
        def read(prices):
            local_model["outputs"] = mug_outputs(prices)
            run = extract(manager, doc, parse_id, force=True)
            assert run["status"] == "succeeded", run["error"]
            return manager.ledger.record("receipt", run["publication"]["id"])
        record = read(["4.50"])
        receipt_id = record["id"]
        manager.ledger.set_item_category(receipt_id, 1, "household supplies")
        read([])
        manager.ledger.correct_item_fields(receipt_id, 1, {"price": "4.00"})
        assert [row[2] for row in lines_of(manager, receipt_id)] == [400]
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "price:1"]
        assert correction_id in line_state_of(manager, receipt_id)["unprinted"]
        [reason] = held_reasons(read([]))  # Held on a reading that prints nothing there.
        assert reason.startswith("Your change to line 1 (price: 4.00) wasn't applied:")
        for reading in (1, 2):
            record = read(["4.00"])
            assert held_reasons(record) == [], reading
            assert [row[2] for row in lines_of(manager, receipt_id)] == [400], reading
        assert line_state_of(manager, receipt_id)["read"] == {"1": 400}
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr6_1_c_another_item_printing_the_kept_lines_amount_is_still_held_and_the_same_item_later_applies(tmp_path, local_model):
    """CR5-1 stays fixed: PAN printing the mug's +4.50 at position 1 does not take MUG-01 (the amount matches, the item does not), on two readings, with its reason;
    when MUG itself is printed there, the correction applies."""
    manager, doc, parse_id, receipt_id = worked_on_and_kept(tmp_path, local_model)
    try:
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        before = correction_rows(manager, receipt_id)
        for reading in (1, 2):
            record = read_with(manager, doc, parse_id, receipt_id, local_model, ["PAN"], as_mug=("PAN",))
            [reason] = held_reasons(record)
            assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:") and "had not printed" in reason, reading
            assert [row[1:4:2] for row in lines_of(manager, receipt_id)][0] == ("PAN", None), reading
            assert record["review_status"] == "needs_review" and correction_rows(manager, receipt_id) == before, reading
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
        assert held_reasons(record) == [] and [row[1:4:2] for row in lines_of(manager, receipt_id)] == [("MUG", "MUG-01")]
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr6_1_d_a_correction_on_a_kept_line_with_no_known_basis_and_one_beside_an_added_line_stay_held(tmp_path, local_model):
    """A kept line no real reading is known to have printed (its basis is not in the stored state, as for a line kept before the basis was carried) has nothing
    to match: its correction is held when the same mug prints +4.50 there. A line you added keeps its corrections in its own chain, not by
    position (docs/money.md "Corrections"): they never reach this guard, so they are never held or given a basis, and a reading never prints over it."""
    manager, doc, parse_id, receipt_id = worked_on_and_kept(tmp_path, local_model)
    try:
        with manager.store.connection() as db:
            details = json.loads(db.execute("SELECT details_json FROM receipts WHERE id=?", (receipt_id,)).fetchone()[0])
            del details["line_corrections"]["basis"]
            db.execute("UPDATE receipts SET details_json=? WHERE id=?", (json.dumps(details), receipt_id))
        manager.ledger.correct_item_fields(receipt_id, 1, {"product_code": "MUG-01"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:1"]
        state = line_state_of(manager, receipt_id)
        assert correction_id in state["unprinted"] and state["unprinted_basis"] == {}
        for reading in (1, 2):
            record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
            [reason] = held_reasons(record)
            assert reason.startswith("Your change to line 1 (code: MUG-01) wasn't applied:"), reading
            assert [row[3] for row in lines_of(manager, receipt_id)] == [None], reading
        manager.ledger.add_item(receipt_id, "a" * 32, {"description": "Bag fee", "price": "0.50"})
        assert [row[:2] for row in lines_of(manager, receipt_id)] == [(1, "MUG"), (2, "Bag fee")]
        before = line_state_of(manager, receipt_id)
        manager.ledger.correct_item_fields(receipt_id, 2, {"product_code": "BAG"})  # Through the added line's own chain, not a correction by position.
        assert line_state_of(manager, receipt_id) == before and [row[1:4:2] for row in lines_of(manager, receipt_id)][1] == ("Bag fee", "BAG")
        record = read_exchange(manager, doc, parse_id, receipt_id, local_model, ["MUG"])
        assert [row[1:4:2] for row in lines_of(manager, receipt_id)] == [("MUG", None), ("Bag fee", "BAG")]
        assert line_state_of(manager, receipt_id)["unprinted_basis"] == {} and len(held_reasons(record)) == 1  # Only the mug's code, still held.
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


# === Code review round 7 (CR7-1, FR-170, FR-173): a kept line's ordinal counts printed amounts only ===============================

def two_mugs_kept(tmp_path, local_model, correct_price):
    """MUG 4.50 and MUG 4.00, both given your category (optionally line 1's price corrected to 4.00), then a reading with no items keeps both. Returns
    (manager, read, receipt_id), where read(prices) reads the mugs again through Extract."""
    manager, doc, parse_id = transcribe(tmp_path, local_model, MUG_LINES)

    def read(prices):
        local_model["outputs"] = mug_outputs(prices)
        run = extract(manager, doc, parse_id, force=True)
        assert run["status"] == "succeeded", run["error"]
        return manager.ledger.record("receipt", run["publication"]["id"])
    receipt_id = read(["4.50", "4.00"])["id"]
    for position in (1, 2):
        manager.ledger.set_item_category(receipt_id, position, "household supplies")
    if correct_price:
        manager.ledger.correct_item_fields(receipt_id, 1, {"price": "4.00"})
    read([])
    assert [row[:3] for row in lines_of(manager, receipt_id)] == [(1, "MUG", 400 if correct_price else 450), (2, "MUG", 400)]
    return manager, read, receipt_id


def test_cr7_1_a_a_kept_lines_ordinal_ignores_a_price_you_corrected_on_an_earlier_line(tmp_path, local_model):
    """The reviewer's repro: two mugs printed at 4.50 and 4.00, line 1's price corrected to 4.00, both kept by an empty reading, line 2's code corrected to
    MUG-SECOND. The reading before printed one mug at 4.00, so line 2 is ordinal 0, not 1 (your 4.00 on line 1 is not a printed amount): the original
    reading, twice, applies the code, with no reason."""
    manager, read, receipt_id = two_mugs_kept(tmp_path, local_model, correct_price=True)
    try:
        state = line_state_of(manager, receipt_id)
        assert state["read"] == {} and sorted(state["basis"].values()) == [["MUG", 400, 0], ["MUG", 450, 0]]  # The empty reading kept both; the basis is what they printed.
        manager.ledger.correct_item_fields(receipt_id, 2, {"product_code": "MUG-SECOND"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:2"]
        assert line_state_of(manager, receipt_id)["unprinted_basis"] == {correction_id: ["MUG", 400, 0]}
        for reading in (1, 2):
            record = read(["4.50", "4.00"])
            assert held_reasons(record) == [], reading
            assert [row[3] for row in lines_of(manager, receipt_id) if row[0] == 2] == ["MUG-SECOND"], reading
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()


def test_cr7_1_b_the_same_with_no_price_correction_is_unchanged(tmp_path, local_model):
    """Two mugs at 4.50 and 4.00 kept, line 2's code corrected, no price corrected: line 2's basis is ordinal 0 and the original reading, twice, applies the code."""
    manager, read, receipt_id = two_mugs_kept(tmp_path, local_model, correct_price=False)
    try:
        manager.ledger.correct_item_fields(receipt_id, 2, {"product_code": "MUG-SECOND"})
        [correction_id] = [str(row[0]) for row in correction_rows(manager, receipt_id) if row[1] == "product_code:2"]
        assert line_state_of(manager, receipt_id)["unprinted_basis"] == {correction_id: ["MUG", 400, 0]}
        for reading in (1, 2):
            record = read(["4.50", "4.00"])
            assert held_reasons(record) == [], reading
            assert [row[3] for row in lines_of(manager, receipt_id) if row[0] == 2] == ["MUG-SECOND"], reading
        assert_ledger_healthy(manager.store)
    finally:
        manager.close()
