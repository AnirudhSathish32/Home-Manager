"""Receipt tax evidence through the real ledger and API, with synthetic readings."""

from copy import deepcopy
import hashlib
import json

import pytest

from conftest import assert_ledger_healthy
from home_manager.finance.family_routing import FamilyRouting, apply_delivery
from home_manager.finance.ledger import Ledger
from home_manager.library.storage import Store
from receipt_tax_evidence_fixtures import s0
from test_add_missed_line import add, client  # noqa: F401
from test_receipt_tax_codes import (
    R_PRINTED,
    SHOP,
    legend_entry,
    r0_replies,
    r_derived_receipt,
    read_again,
    reading,
    rows,
    shares_of,
    shop_replies,
    stored,
)
from test_reconcile_tools import source_of


def publish(manager, docs, record):
    return manager.ledger.publish_receipt(record, source_of(docs["r1.png"], "extraction:r1"), "verified")["id"]


def test_sc01_record_keeps_all_marks_and_lines_under_fallback(client):
    api, manager, docs = client
    rid = publish(manager, docs, s0())
    assert stored(manager.store, rid)[0] == (2082, 130, 2212)
    record = api.get(f"/api/finance/records/receipt/{rid}").json()
    assert [item["tax_code"] for item in record["items"]] == ["X", "X", "R", "N"]
    assert [field["field"] for field in record["items"][0]["correctable"]][-2:] == ["tax_code", "paid"]
    assert [(line["code"], line["rate_display"], line["taxable_minor"], line["amount_minor"], line["line_ids"])
            for line in record["tax_lines"]] == [("TAX1", "7.75%", 1500, 116, ["line-8"]), ("TAX2", "3.75%", 382, 14, ["line-9"])]
    assert not record["tax_lines_used"]
    assert any("TAX1 tax line has no items" in issue for issue in record["tax_issues"])
    assert not rows(manager.store, "SELECT id FROM record_corrections")


def test_sc16_clear_mark_and_undo(tmp_path, local_model):
    with reading(tmp_path, local_model, R_PRINTED, r0_replies()) as (manager, again, rid):
        store, ledger = manager.store, manager.ledger
        assert stored(store, rid)[0] == (5918, 274, 6192)
        assert shares_of(store, rid)[0] == [445, 4347, 1400]
        change = ledger.correct_item_fields(rid, 3, {"tax_code": " "})
        assert not change["record"]["tax_lines_used"]
        assert stored(store, rid)[1] == [("BF", 1), ("BF", 1), (None, 0)]
        assert ledger.history("receipt", rid)[0]["label"] == "Tax code of WATER FILTER"
        assert read_again(manager, again, local_model, r0_replies())["status"] == "succeeded"
        assert stored(store, rid)[1][-1] == (None, 0)
        ledger.undo_corrections("receipt", rid, change["correction_ids"])
        assert stored(store, rid)[1][-1] == ("T", 1)
        assert ledger.record("receipt", rid)["tax_lines_used"]
        assert shares_of(store, rid)[0] == [445, 4347, 1400]
        assert_ledger_healthy(store)


def test_legend_mark_replay_and_undo(tmp_path, local_model):
    legend = [legend_entry(SHOP, "T = TAXABLE", "T", True), legend_entry(SHOP, "N = NON-TAXABLE", "N", False)]
    replies = shop_replies(SHOP, ("T", "N"), (False, True), legend)
    with reading(tmp_path, local_model, SHOP, deepcopy(replies)) as (manager, again, rid):
        assert stored(manager.store, rid)[0] == (1100, 62, 1162)
        change = manager.ledger.correct_item_fields(rid, 2, {"tax_code": " t "})
        assert stored(manager.store, rid)[1] == [("T", 1), ("T", 1)]
        assert read_again(manager, again, local_model, replies)["status"] == "succeeded"
        assert stored(manager.store, rid)[1] == [("T", 1), ("T", 1)]
        manager.ledger.undo_corrections("receipt", rid, change["correction_ids"])
        assert stored(manager.store, rid)[1] == [("T", 1), ("N", 0)]
        assert shares_of(manager.store, rid)[0] == [862, 300]


@pytest.mark.parametrize("source", ["printed", None, "legend"])
def test_no_stored_meanings_preserves_read_flags(client, source):
    api, manager, docs = client
    record = dict(s0(), tax_source=source, tax_lines=[])
    record["items"][0]["taxed"] = True
    rid = publish(manager, docs, record)
    path = f"/api/receipts/{rid}/items/1"
    assert api.patch(path, json={"tax_code": "a" * 11}).status_code == 400
    assert api.patch(path, json={"tax_code": "a b cdefghij"}).status_code == 200
    assert stored(manager.store, rid)[1][:2] == [("ABCDEFGHIJ", 1), ("X", 0)]


def test_removing_an_item_removes_its_tax_code_correction(client):
    api, manager, docs = client
    rid = publish(manager, docs, s0())
    path = f"/api/receipts/{rid}/items/3"
    assert api.patch(path, json={"tax_code": "x"}).status_code == 200
    sql = "SELECT value FROM record_corrections WHERE record_type='receipt_item' AND field='tax_code:3' AND record_id=?"
    assert rows(manager.store, sql, rid) == [("X",)]
    assert api.delete(path).status_code == 200
    assert not rows(manager.store, sql, rid)


def test_added_mark_survives_edit_reread_removal_and_undo(client):
    api, manager, docs = client
    rid = publish(manager, docs, r_derived_receipt())
    path = f"/api/receipts/{rid}/items/4"
    added = add(api, rid, 1, tax_code="b f").json()
    assert stored(manager.store, rid)[1][-1] == ("BF", 1)
    cleared = api.patch(path, json={"tax_code": ""}).json()
    assert stored(manager.store, rid)[1][-1] == (None, 0)
    versions = rows(manager.store, "SELECT value FROM record_corrections WHERE field LIKE 'added_line:%' ORDER BY id")
    assert json.loads(versions[0][0])["tax_code"] == "BF" and "tax_code" not in json.loads(versions[1][0])
    manager.ledger.undo_corrections("receipt", rid, cleared["correction_ids"])
    changed = deepcopy(r_derived_receipt())
    changed["tax_lines"][1] = dict(changed["tax_lines"][1], amount_minor=0)
    publish(manager, docs, changed)
    assert stored(manager.store, rid)[1][-1] == ("BF", 0)
    assert api.delete(path).status_code == 200
    removed = manager.ledger.history("receipt", rid)[0]
    manager.ledger.undo_corrections("receipt", rid, [removed["id"]])
    assert stored(manager.store, rid)[1][-1] == ("BF", 0)
    assert added["correction_ids"]


T1, T2 = b"TAX1#1".hex(), b"TAX2#1".hex()
CHOICE = {"coverage": {T1: ["X"], T2: ["R"]}, "none": ["N"]}
BASE = [1077, 539, 396, 200]
MOVED = [1068, 534, 396, 214]


def start(client, record=None, totals=(2082, 130, 2212)):
    api, manager, docs = client
    rid = publish(manager, docs, record or s0())
    assert stored(manager.store, rid)[0] == totals
    return api, manager, rid, f"/api/receipts/{rid}/tax-coverage"


def check(store, rid, expected=None, totals=(2082, 130, 2212)):
    assert stored(store, rid)[0] == totals
    assert rows(store, "SELECT tip_minor FROM receipts WHERE id=?", rid) == [(None,)]
    shares, amounts = shares_of(store, rid)
    assert all(type(n) is int for n in amounts) and sum(amounts) == totals[-1]
    if expected is not None:
        assert shares == expected
    assert_ledger_healthy(store)


def undo(api, rid, ids):
    return api.post(f"/api/finance/records/receipt/{rid}/corrections/undo", json={"ids": ids})


def test_sc02_sc03_suggest_save_undo_and_retry(client):
    api, manager, rid, path = start(client)
    before = shares_of(manager.store, rid)[0]
    assert api.get(path + "/suggestion").json() == CHOICE
    assert not rows(manager.store, "SELECT id FROM record_corrections")
    saved = api.put(path, json=CHOICE).json()
    record = saved["record"]
    assert record["tax_coverage_set"] and record["tax_lines_used"] and not record["tax_issues"]
    assert record["items"][0]["table"]["tax_note"] == "with TAX1 tax"
    assert stored(manager.store, rid)[1] == [("X", 1), ("X", 1), ("R", 1), ("N", 0)]
    assert rows(manager.store, "SELECT record_type,field FROM record_corrections") == [("receipt", "tax_coverage")]
    entry, = manager.ledger.history("receipt", rid)
    assert (entry["label"], entry["to"]) == ("Which marks each tax line covers", "TAX1: X · TAX2: R · N: none")
    check(manager.store, rid, BASE)
    assert not undo(api, rid, saved["correction_ids"]).json()["record"]["tax_lines_used"]
    publish(manager, client[2], s0())
    check(manager.store, rid, before)
    for _ in range(2):
        assert api.put(path, json=CHOICE).status_code == 200
        check(manager.store, rid, BASE)


def test_invalid_coverage_is_atomic(client):
    api, manager, rid, path = start(client)
    for body in [dict(CHOICE, none=[]), dict(CHOICE, none=["N", "x"]), dict(CHOICE, none=["N", "Z"]),
                 dict(CHOICE, coverage={T1: ["X", "R"]}), dict(CHOICE, coverage={T1: ["X"], "wrong": ["R"]})]:
        assert api.put(path, json=body).status_code == 400
    assert not rows(manager.store, "SELECT id FROM record_corrections")
    assert rows(manager.store, "SELECT covers_json FROM receipt_tax_lines") == [(None,), (None,)]
    check(manager.store, rid)


def test_sc05_to_sc07_mark_moves_then_holds_and_recovers(client):
    api, manager, rid, path = start(client)
    assert api.put(path, json=CHOICE).status_code == 200
    item = f"/api/receipts/{rid}/items/4"
    assert api.patch(item, json={"tax_code": " "}).json()["record"]["tax_issues"] == []
    assert stored(manager.store, rid)[1][-1] == (None, 0)
    assert api.patch(item, json={"tax_code": "N"}).status_code == 200
    for attempt in range(2):
        change = api.patch(item, json={"tax_code": " x "}).json()
        entry = manager.ledger.history("receipt", rid)[0]
        assert (entry["field"], entry["label"]) == ("tax_code:4", "Tax code of D ITEM")
        check(manager.store, rid, MOVED)
        if not attempt:
            assert undo(api, rid, change["correction_ids"]).status_code == 200
            assert stored(manager.store, rid)[1][-1] == ("N", 0)
            check(manager.store, rid, BASE)
    publish(manager, client[2], s0())
    assert stored(manager.store, rid)[1][-1] == ("X", 1)
    check(manager.store, rid, MOVED)
    changed = dict(s0(), subtotal_minor=2132, total_minor=2262)
    changed["items"][-1]["line_total_minor"] = 250
    publish(manager, client[2], changed)
    assert stored(manager.store, rid)[1][-1] == ("N", 0)
    status, issues = rows(manager.store, "SELECT review_status,validation_json FROM receipts WHERE id=?", rid)[0]
    assert status == "needs_review" and "line 4 (tax code: X)" in issues
    check(manager.store, rid, totals=(2132, 130, 2262))
    publish(manager, client[2], s0())
    assert not manager.ledger.record("receipt", rid)["issues"]
    check(manager.store, rid, MOVED)


@pytest.mark.parametrize("action", ["release", "undo", "replace"])
def test_missing_line_holds_entire_choice(client, action):
    api, manager, rid, path = start(client)
    change = api.put(path, json=CHOICE).json()
    missing = s0()
    missing["tax_lines"].pop()
    publish(manager, client[2], missing)
    record = manager.ledger.record("receipt", rid)
    held, = record["tax_held"]
    assert held["id"] == change["correction_ids"][0] and "TAX2 #1" in held["reason"]
    assert record["review_status"] == "needs_review" and record["tax_lines"][0]["covers"] is None
    if action == "undo":
        assert undo(api, rid, change["correction_ids"]).status_code == 200
    elif action == "replace":
        replacement = api.put(path, json={"coverage": {T1: ["X", "R"]}, "none": ["N"]}).json()
        assert not replacement["record"]["tax_held"]
        assert undo(api, rid, replacement["correction_ids"]).json()["record"]["tax_held"]
    publish(manager, client[2], s0())
    record = manager.ledger.record("receipt", rid)
    assert not record["tax_held"] and record["tax_coverage_set"] == (action != "undo")
    check(manager.store, rid, BASE if action != "undo" else None)


def test_sc12_unmentioned_mark(client):
    api, manager, rid, path = start(client)
    api.put(path, json=CHOICE)
    before = rows(manager.store, "SELECT covers_json FROM receipt_tax_lines ORDER BY position")
    record = api.patch(f"/api/receipts/{rid}/items/2", json={"tax_code": "Z"}).json()["record"]
    assert "B ITEM's tax code Z isn't in the tax lines' coverage" in record["tax_issues"][0]
    assert stored(manager.store, rid)[1][1] == ("Z", 0)
    assert rows(manager.store, "SELECT covers_json FROM receipt_tax_lines ORDER BY position") == before
    check(manager.store, rid, [1116, 500, 396, 200])


@pytest.mark.parametrize("edit", [False, True])
def test_sc13_added_item_retry_reread_and_undo(client, edit):
    api, manager, rid, path = start(client)
    api.put(path, json=CHOICE)
    added = add(api, rid, 1, "E ITEM", "4.00", tax_code="X").json()
    assert add(api, rid, 1, "E ITEM", "4.00", tax_code="X").json()["correction_ids"] == []
    sql = "SELECT value FROM record_corrections WHERE field LIKE 'added_line:%' ORDER BY id"
    for reread in (False, True):
        if reread:
            publish(manager, client[2], s0())
        version, = rows(manager.store, sql)
        assert json.loads(version[0])["tax_code"] == "X"
        assert stored(manager.store, rid)[1][-1] == ("X", 1)
        with manager.store.connection() as db:
            receipt, items, *_ = manager.ledger.split_inputs(db, rid)
            plan = manager.ledger.tax_plan(receipt, items)
            assert plan.lines[4] == [T1] and plan.parts[0][:2] == (116, [1000, 500, 0, 0, 400])
        assert shares_of(manager.store, rid)[0][-1] == 360
        check(manager.store, rid)
    if not edit:
        assert undo(api, rid, added["correction_ids"]).status_code == 200
        check(manager.store, rid, BASE)
        return
    item = f"/api/receipts/{rid}/items/5"
    changed = api.patch(item, json={"tax_code": "R"}).json()["record"]
    assert changed["items"][-1]["table"]["tax_note"] == "with TAX2 tax"
    versions = rows(manager.store, sql)
    assert len(versions) == 2
    assert undo(api, rid, added["correction_ids"]).status_code == 400
    assert rows(manager.store, sql) == versions
    assert api.delete(item).status_code == 200
    check(manager.store, rid, BASE)
    removed = manager.ledger.history("receipt", rid)[0]
    assert undo(api, rid, [removed["id"]]).status_code == 200
    assert stored(manager.store, rid)[1][-1] == ("R", 1)
    check(manager.store, rid)


def test_sc04_several_assignments(client):
    record = dict(s0(), subtotal_minor=2000, tax_minor=100, total_minor=2100)
    record["items"] = record["items"][:2]
    record["items"][1].update(line_total_minor=1000, tax_code="Y")
    for i, line in enumerate(record["tax_lines"], 1):
        line.update(code=f"L{i}", rate_text="5.000", taxable_minor=None, amount_minor=50)
    api, manager, rid, path = start(client, record, (2000, 100, 2100))
    assert api.get(path + "/suggestion").json() == {"message": "More than one assignment fits; choose by hand."}
    assert not rows(manager.store, "SELECT id FROM record_corrections")
    check(manager.store, rid, totals=(2000, 100, 2100))


def test_sc11_state_and_county(client):
    record = dict(s0(), subtotal_minor=1800, tax_minor=75, total_minor=1875)
    record["items"].pop(2)
    record["items"][-1]["line_total_minor"] = 300
    for line, code, rate, amount in zip(record["tax_lines"], ["STATE", "COUNTY"], ["4.000", "1.000"], [60, 15]):
        line.update(code=code, rate_text=rate, taxable_minor=1500, amount_minor=amount)
    api, manager, rid, path = start(client, record, (1800, 75, 1875))
    choice = {f"{code}#1".encode().hex(): ["X"] for code in ("STATE", "COUNTY")}
    result = api.put(path, json={"coverage": choice, "none": ["N"]}).json()["record"]
    assert not result["tax_issues"] and result["items"][0]["table"]["tax_note"] == "with STATE and COUNTY tax"
    check(manager.store, rid, [1050, 525, 300], (1800, 75, 1875))


def test_sc14_typed_paid_wins(client):
    api, manager, rid, path = start(client)
    api.put(path, json=CHOICE)
    assert api.patch(f"/api/receipts/{rid}/items/3", json={"paid": "4.00"}).status_code == 200
    assert api.put(path, json=CHOICE).status_code == 200
    assert shares_of(manager.store, rid)[0][2] == 400
    check(manager.store, rid)


def test_sc18_return(client):
    api, manager, rid, path = start(client)
    manager.ledger.correct("receipt", rid, {"direction": "return"})
    assert api.put(path, json=CHOICE).status_code == 200
    assert [line[-1] for line in stored(manager.store, rid)[3]] == [116, 14]
    check(manager.store, rid, [-1077, -539, -396, -200], (-2082, -130, -2212))


def test_sc19_no_fit_manual_choice(client):
    record = dict(s0(), tax_minor=134, total_minor=2216)
    record["tax_lines"][0]["amount_minor"] = 120
    api, manager, rid, path = start(client, record, (2082, 134, 2216))
    assert "No assignment" in api.get(path + "/suggestion").json()["message"]
    assert api.put(path, json=CHOICE).status_code == 200
    check(manager.store, rid, [1080, 540, 396, 200], (2082, 134, 2216))


def test_coverage_fallback_uses_membership_even_when_a_line_is_zero(client):
    record = s0()
    record["tax_lines"][1]["amount_minor"] = 0
    api, manager, rid, path = start(client, record)
    result = api.put(path, json=CHOICE).json()["record"]
    assert not result["tax_lines_used"] and "don't add up" in result["tax_issues"][0]
    assert stored(manager.store, rid)[1] == [("X", 1), ("X", 1), ("R", 1), ("N", 0)]
    check(manager.store, rid, [1069, 535, 408, 200])


def test_coverage_rejects_bills_and_missing_lines(client):
    api, manager, rid, path = start(client, dict(s0(), tax_lines=[], tax_source="printed"))
    for bill in (False, True):
        if bill:
            publish(manager, client[2], s0())
            manager.ledger.correct("receipt", rid, {"document_kind": "bill"})
        assert api.put(path, json=CHOICE).status_code == 400
        assert api.get(path + "/suggestion").status_code == 400
    assert not rows(manager.store, "SELECT id FROM record_corrections WHERE field='tax_coverage'")


def s15(amount=15):
    record = s0()
    record["tax_lines"][1]["amount_minor"] = amount
    return record


def patch_tax(api, rid, ref=T2, **fields):
    response = api.patch(f"/api/receipts/{rid}/tax-lines/{ref}", json=fields)
    assert response.status_code == 200, response.text
    return response.json()


def test_sc08_correction_undo_redo(client):
    api, manager, rid, path = start(client, s15())
    store = manager.store
    locator = rows(store, "SELECT locator_json FROM receipt_tax_lines WHERE receipt_id=? AND position=2", rid)
    record = api.put(path, json=CHOICE).json()["record"]
    for attempt in range(2):
        assert not record["tax_lines_used"] and any("don't add up" in issue for issue in record["tax_issues"])
        check(store, rid, [1069, 535, 408, 200])
        saved = patch_tax(api, rid, amount="0.14")
        assert saved["record"]["tax_lines_used"] and not saved["record"]["tax_issues"]
        assert manager.ledger.history("receipt", rid)[0]["label"] == "Tax line TAX2 amount"
        assert rows(store, "SELECT locator_json FROM receipt_tax_lines WHERE receipt_id=? AND position=2", rid) == locator
        check(store, rid, BASE)
        if not attempt:
            record = undo(api, rid, saved["correction_ids"]).json()["record"]
            assert record["tax_lines"][1]["amount_minor"] == 15


@pytest.mark.parametrize("action", ["return", "undo", "different"])
def test_sc09_holds(client, action):
    api, manager, rid, path = start(client, s15())
    coverage = api.put(path, json=CHOICE).json()["correction_ids"]
    ids = patch_tax(api, rid, amount="0.14")["correction_ids"]
    changed = s15(20)
    if action != "different":
        changed["tax_lines"].pop()
    publish(manager, client[2], changed)
    record = manager.ledger.record("receipt", rid)
    assert not record["tax_lines_used"] and record["review_status"] == "needs_review"
    held = {entry["id"]: entry["reason"] for entry in record["tax_held"]}
    assert "TAX2 #1" in held[ids[0]]
    assert rows(manager.store, "SELECT id FROM record_corrections WHERE id=?", ids[0]) == [(ids[0],)]
    if action == "different":
        assert "now prints 0.20, not 0.15" in held[ids[0]]
    else:
        assert "TAX2 #1" in held[coverage[0]] and not record["tax_coverage_set"]
        assert stored(manager.store, rid)[1] == [("X", 0), ("X", 0), ("R", 0), ("N", 0)]
    if action == "undo":
        remaining, = undo(api, rid, ids).json()["record"]["tax_held"]
        assert remaining["id"] == coverage[0]
    publish(manager, client[2], s0() if action == "different" else s15())
    record = manager.ledger.record("receipt", rid)
    assert not record["tax_held"] and record["tax_coverage_set"]
    assert not any("wasn't applied" in issue for issue in record["issues"])
    assert record["tax_lines"][1]["amount_minor"] == (15 if action == "undo" else 14)
    check(manager.store, rid, [1069, 535, 408, 200] if action == "undo" else BASE)


def test_tax_field_read_amount_is_independent_of_corrected_amount(client):
    api, manager, rid, _ = start(client, s15())
    patch_tax(api, rid, amount="0.14")
    rate = patch_tax(api, rid, rate="3.5")["correction_ids"]
    publish(manager, client[2], s15())
    assert stored(manager.store, rid)[3][1] == ("TAX2", "3.5", 382, 14)
    publish(manager, client[2], s0())
    assert stored(manager.store, rid)[3][1] == ("TAX2", "3.750", 382, 14)
    held, = manager.ledger.record("receipt", rid)["tax_held"]
    assert held["id"] == rate[0]
    assert not patch_tax(api, rid, rate="4")["record"]["tax_held"]
    assert undo(api, rid, rate).status_code == 400


def test_sc10_atomic_validation_and_independent_fields(client):
    api, manager, rid, _ = start(client)
    path = f"/api/receipts/{rid}/tax-lines/{T2}"
    before = rows(manager.store, "SELECT * FROM receipt_tax_lines")
    for bad in ({"rate": "abc"}, {"rate": "120"}, {"rate": "NaN"}, {"amount": "-1"}, {"taxable": "1.2.3"},
                {"label": ""}, {"label": "x" * 21}, {"label": "tax 1"}):
        response = api.patch(path, json={"amount": "0.11", **bad})
        assert response.status_code == 400 and response.json()["detail"]
        assert not rows(manager.store, "SELECT id FROM record_corrections")
        assert rows(manager.store, "SELECT * FROM receipt_tax_lines") == before
    saved = patch_tax(api, rid, label="tax 2", rate="3.75%", taxable="")
    assert len(saved["correction_ids"]) == 2
    assert stored(manager.store, rid)[3][1] == ("TAX2", "3.75", None, 14)
    assert [f["field"] for f in saved["record"]["tax_lines"][1]["correctable"]] == ["label", "rate", "taxable", "amount"]
    entries = manager.ledger.history("receipt", rid)
    rate = next(e for e in entries if e["label"] == "Tax line TAX2 rate")
    assert undo(api, rid, [rate["id"]]).status_code == 200
    publish(manager, client[2], s0())
    assert stored(manager.store, rid)[3][1] == ("TAX2", "3.750", None, 14)


def test_sc21_tax_and_line(client):
    api, manager, rid, path = start(client)
    api.put(path, json=CHOICE)
    tax = api.patch(f"/api/finance/records/receipt/{rid}", json={"changes": {"tax": "1.40"}}).json()
    assert any("don't add up" in issue for issue in tax["record"]["tax_issues"])
    check(manager.store, rid, totals=(2082, 140, 2212))
    line = patch_tax(api, rid, T1, amount="1.26")
    assert line["record"]["tax_lines_used"] and not line["record"]["tax_issues"]
    check(manager.store, rid, totals=(2082, 140, 2212))
    assert not undo(api, rid, line["correction_ids"]).json()["record"]["tax_lines_used"]
    assert undo(api, rid, tax["correction_ids"]).json()["record"]["tax_lines_used"]
    check(manager.store, rid, BASE)


@pytest.mark.parametrize("action", ["release", "undo"])
def test_sc22_duplicate_holds(client, action):
    dup = s0()
    for line in dup["tax_lines"]:
        line["code"] = "TAX"
    api, manager, rid, path = start(client, dup)
    first, second = [f"TAX#{i}".encode().hex() for i in (1, 2)]
    two = patch_tax(api, rid, second, rate="3.5")["correction_ids"][0]
    publish(manager, client[2], dup)
    assert [line[1] for line in stored(manager.store, rid)[3]] == ["7.750", "3.5"]
    assert api.put(path, json={"coverage": {first: ["X"], second: ["R"]}, "none": ["N"]}).status_code == 200
    check(manager.store, rid, BASE)
    one = patch_tax(api, rid, first, rate="3.5")["correction_ids"][0]
    changed = deepcopy(dup)
    for line in changed["tax_lines"]:
        line["amount_minor"] += 1
    publish(manager, client[2], changed)
    held = {entry["id"]: entry["reason"] for entry in manager.ledger.record("receipt", rid)["tax_held"]}
    assert "TAX #1" in held[one] and "TAX #2" in held[two]
    if action == "release":
        changed["tax_lines"][0]["amount_minor"] = 116
        publish(manager, client[2], changed)
        assert stored(manager.store, rid)[3][0][1] == "3.5"
    else:
        assert undo(api, rid, [one]).status_code == 200
    record = manager.ledger.record("receipt", rid)
    assert record["tax_held"] == [{"id": two, "reason": held[two]}]
    assert record["review_status"] == "needs_review" and held[one] not in record["issues"]


def test_tax_field_punctuation_relabel_and_restore_prior_version(client):
    record = s0()
    record["tax_lines"][1]["code"] = "T:#/É"
    ref = "T:#/É#1".encode().hex()
    api, manager, rid, path = start(client, record)
    assert api.put(path, json={"coverage": {T1: ["X"], ref: ["R"]}, "none": ["N"]}).status_code == 200
    patch_tax(api, rid, ref, label="new code")
    later = patch_tax(api, rid, ref, label="SECOND")
    assert undo(api, rid, later["correction_ids"]).status_code == 200
    publish(manager, client[2], record)
    line = manager.ledger.record("receipt", rid)["tax_lines"][1]
    assert line["code"] == "NEWCODE" and line["ref"] == ref and line["covers"]["marks"] == ["R"]
    check(manager.store, rid, BASE)


def test_sc20_restore_earlier_extraction(client, local_model):
    from document_forms_fixtures import amount_on, item, receipt_replies, record_document
    from home_manager.documents.reasoning import ReasoningConfig
    from receipt_item_fixtures import tax_line_reply
    from test_dining_receipts import read_again_of

    api, manager, _ = client
    manager.configure_vision(local_model["config"])
    manager.configure_reasoning(ReasoningConfig(base_url=local_model["config"].base_url, model="synthetic-reasoning"))
    manager.configure_household(manager.household.model_copy(update={"auto_identify_items": False}))
    lines = ["SYNTH SUPER", "2026-12-01", "A ITEM 10.00 X", "B ITEM 5.00 X", "C ITEM 3.82 R", "D ITEM 2.00 N",
             "SUBTOTAL 20.82", "TAX1 7.750 % 15.00 1.16", "TAX2 3.750 % 3.82 0.15", "TAX 1.30", "TOTAL 22.12"]

    def replies(count):
        taxes = [tax_line_reply(lines, "TAX1", "TAX1", "1.16", "15.00", "7.750"),
                 tax_line_reply(lines, "TAX2", "TAX2", "0.15", "3.82", "3.750")]
        summary = {"subtotal": amount_on(lines, "SUBTOTAL"), "tax": amount_on(lines, "TAX "),
                   "total": amount_on(lines, "TOTAL "), "tax_lines": taxes[:count]}
        items = [item(lines, line[:6], line, line.split()[2], tax_code=line[-1]) for line in lines[2:6]]
        return receipt_replies(lines, "general", "Synth Super", lines[0], lines[1], summary, items, category="groceries")

    _, _, good = record_document(manager, local_model, "super.png", lines, replies(2))
    rid = good["publication"]["id"]
    assert stored(manager.store, rid)[0] == (2082, 130, 2212)
    assert api.put(f"/api/receipts/{rid}/tax-coverage", json=CHOICE).status_code == 200
    patch_tax(api, rid, amount="0.14")
    read_again_of(manager, local_model, rid, replies(1))
    assert len(manager.ledger.record("receipt", rid)["tax_held"]) == 2
    assert api.post(f"/api/receipts/{rid}/extractions/{good['id']}/restore").status_code == 200
    record = manager.ledger.record("receipt", rid)
    assert record["tax_coverage_set"] and not record["tax_held"] and record["tax_lines_used"]
    assert record["tax_lines"][1]["amount_minor"] == 14
    check(manager.store, rid, BASE)


ADD1 = {"key": "a" * 32, "label": "TAX1", "rate": "7.750", "taxable": "15.00", "amount": "1.16"}
ADD2 = {"key": "b" * 32, "label": "TAX2", "rate": "3.750", "taxable": "3.82", "amount": "0.14"}
A1, A2 = "added:" + ADD1["key"], "added:" + ADD2["key"]


def s_one():
    record = dict(s0(), tax_lines=[], tax_source="printed")
    record["items"][1]["taxed"] = record["items"][3]["taxed"] = True
    return record


def test_sc17_sc23_added_lines_coverage_retry_and_undo(client):
    api, manager, rid, coverage = start(client, s_one())
    path = f"/api/receipts/{rid}/tax-lines"
    record = f"/api/finance/records/receipt/{rid}"
    assert api.get(record).json()["tax_lines"] == []
    for body in (ADD1, ADD2):
        assert len(api.post(path, json=body).json()["correction_ids"]) == 1
        assert api.post(path, json=body).json()["correction_ids"] == []
    assert {e["label"] for e in manager.ledger.history("receipt", rid)} == {"Added tax line: TAX1", "Added tax line: TAX2"}
    store = manager.store
    assert stored(store, rid)[1:] == ([("X", 0), ("X", 0), ("R", 0), ("N", 0)], "tax_lines",
                                     [("TAX1", "7.750", 1500, 116), ("TAX2", "3.750", 382, 14)])
    saved = api.put(coverage, json={"coverage": {A1: ["X"], A2: ["R"]}, "none": ["N"]}).json()
    assert any(e["to"] == "TAX1: X · TAX2: R · N: none" for e in manager.ledger.history("receipt", rid))

    def covered():
        value = api.get(record).json()
        assert value["tax_lines_used"] and not value["tax_held"] and not value["tax_issues"]
        assert [(line["ref"], line["added"], line["line_ids"]) for line in value["tax_lines"]] == [(A1, True, []), (A2, True, [])]
        assert stored(store, rid)[1] == [("X", 1), ("X", 1), ("R", 1), ("N", 0)]
        check(store, rid, BASE)

    covered()
    publish(manager, client[2], s_one())
    covered()
    removed = api.delete(f"{path}/{A2}").json()
    value = removed["record"]
    assert not value["tax_lines_used"] and not value["tax_coverage_set"]
    assert any("don't add up" in reason for reason in value["tax_issues"])
    assert value["review_status"] == "needs_review" and "TAX2" in value["tax_held"][0]["reason"]
    assert [entry["id"] for entry in value["tax_held"]] == saved["correction_ids"]
    assert api.post(path, json=ADD2).json()["correction_ids"] == []
    check(store, rid)
    publish(manager, client[2], s_one())
    assert [line["ref"] for line in api.get(record).json()["tax_lines"]] == [A1]
    assert undo(api, rid, removed["correction_ids"]).status_code == 200
    covered()
    publish(manager, client[2], s_one())
    covered()


@pytest.mark.parametrize("held", [True, False])
def test_sc23_remove_read_replay_and_undo(client, held):
    from home_manager.finance.family_routing import record_payload

    api, manager, rid, coverage = start(client)
    api.put(coverage, json=CHOICE).raise_for_status()
    patch_tax(api, rid, rate="4")
    removed = api.delete(f"/api/receipts/{rid}/tax-lines/{T2}").json()
    assert removed["record"]["tax_held"] and not removed["record"]["tax_lines_used"]
    assert [line["code"] for line in record_payload(manager.store, "receipt", rid)[0]["tax_lines"]] == ["TAX1"]
    publish(manager, client[2], s0())
    assert rows(manager.store, "SELECT removed FROM receipt_tax_lines ORDER BY position") == [(0,), (1,)]
    if held:
        publish(manager, client[2], s15())
        value = manager.ledger.record("receipt", rid)
        assert value["review_status"] == "needs_review" and value["tax_coverage_set"]
        reasons = {entry["id"]: entry["reason"] for entry in value["tax_held"]}
        assert "now prints 0.15" in reasons[removed["correction_ids"][0]]
        assert value["tax_lines"][1]["amount_minor"] == 15
    restored = undo(api, rid, removed["correction_ids"]).json()["record"]
    assert restored["tax_lines"][1]["line_ids"] == ["line-9"]
    if not held:
        assert restored["tax_lines"][1]["rate_text"] == "4"
        check(manager.store, rid, BASE)
    publish(manager, client[2], s0())
    value = manager.ledger.record("receipt", rid)
    assert not value["tax_held"] and value["tax_lines"][1]["rate_text"] == "4"
    check(manager.store, rid, BASE)


def test_sc23_added_edit_order_and_restore_model_flags(client):
    api, manager, rid, _ = start(client, s_one())
    path = f"/api/receipts/{rid}/tax-lines"
    before = stored(manager.store, rid)
    first = api.post(path, json=ADD1).json()
    edit = patch_tax(api, rid, A1, label="x", rate="4%", amount="1.30")
    assert len(edit["correction_ids"]) == 1
    assert undo(api, rid, first["correction_ids"]).status_code == 400
    publish(manager, client[2], s_one())
    assert stored(manager.store, rid)[3] == [("X", "4", 1500, 130)]
    assert stored(manager.store, rid)[1] == [("X", 1), ("X", 1), ("R", 0), ("N", 0)]
    assert undo(api, rid, edit["correction_ids"]).json()["record"]["tax_lines"][0]["code"] == "TAX1"
    second = api.post(path, json=ADD2).json()
    removal = api.delete(f"{path}/{A1}").json()
    restored = undo(api, rid, removal["correction_ids"]).json()["record"]
    assert [line["ref"] for line in restored["tax_lines"]] == [A1, A2]
    api.delete(f"{path}/{A1}").raise_for_status()
    assert undo(api, rid, second["correction_ids"]).status_code == 200
    assert stored(manager.store, rid) == before
    check(manager.store, rid)


def test_sc23_add_validation_and_all_printed_lines_removed(client):
    api, manager, rid, _ = start(client)
    path = f"/api/receipts/{rid}/tax-lines"
    before = rows(manager.store, "SELECT * FROM receipt_tax_lines")
    for bad in ({"key": "bad"}, {"rate": "abc"}, {"rate": "120"}, {"amount": "-1"}, {"taxable": "1.2.3"},
                {"label": ""}, {"label": "x" * 21}, {"label": "tax 1"}):
        response = api.post(path, json={**ADD2, "label": "NEW", **bad})
        assert response.status_code == 400 and response.json()["detail"]
        assert not rows(manager.store, "SELECT id FROM record_corrections")
        assert rows(manager.store, "SELECT * FROM receipt_tax_lines") == before
    for ref in (T1, T2):
        api.delete(f"{path}/{ref}").raise_for_status()
        assert api.delete(f"{path}/{ref}").status_code == 400
    assert stored(manager.store, rid)[2] == "tax_lines"
    added = api.post(path, json=dict(ADD2, label="tax 2", rate="3.75%", taxable="")).json()
    line, = added["record"]["tax_lines"]
    assert (line["code"], line["rate_text"], line["taxable_minor"]) == ("TAX2", "3.75", None)
    manager.ledger.correct("receipt", rid, {"document_kind": "bill"})
    assert api.post(path, json=ADD1).status_code == 400
    assert api.delete(f"{path}/{A2}").status_code == 400


def test_sc23_mixed_lines_hold_release_and_stable_order(client):
    api, manager, rid, _ = start(client)
    path = f"/api/receipts/{rid}/tax-lines"
    api.post(path, json=dict(ADD1, label="LOCAL")).raise_for_status()
    api.post(path, json=dict(ADD2, label="OTHER")).raise_for_status()
    store = manager.store
    other = rows(store, "SELECT * FROM receipt_tax_lines WHERE code='OTHER'")
    patch_tax(api, rid, A1, label="NEW")
    removal = api.delete(f"{path}/{A1}").json()
    assert undo(api, rid, removal["correction_ids"]).status_code == 200
    assert rows(store, "SELECT * FROM receipt_tax_lines WHERE code='OTHER'") == other
    removed = api.delete(f"{path}/{T2}").json()
    publish(manager, client[2], s15())
    assert manager.ledger.record("receipt", rid)["tax_held"][0]["id"] == removed["correction_ids"][0]
    publish(manager, client[2], s0())
    record = manager.ledger.record("receipt", rid)
    assert not record["tax_held"]
    assert [line["ref"] for line in record["tax_lines"]] == [T1, A1, A2]
    check(store, rid)


@pytest.fixture
def member(tmp_path):
    store = Store(tmp_path / "member")
    try:
        yield store
    finally:
        store.close()


def family_delivery(store, rid):
    record, name, document = FamilyRouting(store).payload("receipt", rid)
    return {"key": "tax-evidence", "action": "record", "record_type": "receipt", "record": record,
            "name": name, "blob_hash": hashlib.sha256(document).hexdigest()}, document


@pytest.mark.parametrize("paid, expected", [(None, MOVED), (400, [1066, 533, 400, 213])], ids=["sc15", "sc14_and_sc15"])
def test_sc15_family_copy(client, member, paid, expected):
    api, manager, rid, path = start(client, s15())
    assert api.put(path, json=CHOICE).status_code == 200
    patch_tax(api, rid, amount="0.14")
    assert api.patch(f"/api/receipts/{rid}/items/4", json={"tax_code": "X"}).status_code == 200
    if paid is not None:
        assert api.patch(f"/api/receipts/{rid}/items/3", json={"paid": "4.00"}).status_code == 200
        # D was the last N. Pinning C leaves 1812/1816 of the other shares, with spare cents for B then A.
        assert api.put(path, json={**CHOICE, "none": []}).status_code == 200

    _, copy = apply_delivery(member, *family_delivery(manager.store, rid))["record"]
    assert stored(member, copy) == stored(manager.store, rid)
    assert Ledger(member).history("receipt", copy) == []
    for store, receipt_id in [(manager.store, rid), (member, copy)]:
        record = Ledger(store).record("receipt", receipt_id)
        assert record["items"][3]["tax_code"] == "X"
        assert record["items"][2]["paid_set"] is (paid is not None)
        assert rows(store, "SELECT paid_minor FROM receipt_items WHERE receipt_id=? ORDER BY position", receipt_id) == [
            (None,), (None,), (paid,), (None,)]
        assert record["tax_lines_used"] and record["tax_lines"][1]["amount_minor"] == 14
        assert [line["covers"] for line in record["tax_lines"]] == [
            {"marks": [mark], "none": ["N"] if paid is None else []} for mark in ("X", "R")]
        assert shares_of(store, receipt_id)[1] == expected
        check(store, receipt_id, expected)


def test_family_replacement_zero_legacy_and_local_paid(client, member):
    api, manager, rid, path = start(client)
    assert api.put(path, json=CHOICE).status_code == 200
    delivery, document = family_delivery(manager.store, rid)
    item = delivery["record"]["items"][0]
    original = None
    for paid in (0, 300, 0, None):
        if paid is None:
            for incoming in delivery["record"]["items"]:
                del incoming["paid_minor"]
            for line in delivery["record"]["tax_lines"]:
                del line["covers"]
            del delivery["record"]["tax_legend"]
        else:
            item["paid_minor"] = paid
        _, copy = apply_delivery(member, delivery, document)["record"]
        current = Ledger(member).record("receipt", copy)
        assert current["tax_coverage_set"] is (paid is not None)
        assert current["items"][0]["paid_minor"] == paid
        if original is None:
            original = current["items"][0]["id"]
        assert current["items"][0]["id"] == original

    manager.ledger.correct_item_fields(rid, 1, {"paid": "3.00"})
    reading = s0()
    for item in reading["items"]:
        item["paid_minor"] = 1
    publish(manager, client[2], reading)
    assert rows(manager.store, "SELECT paid_minor FROM receipt_items WHERE receipt_id=? ORDER BY position", rid) == [
        (300,), (None,), (None,), (None,)]


def test_family_legend_survives_for_local_mark_changes(client, member):
    record = dict(s0(), tax_source="legend", tax_lines=[], tax_legend={"X": True, "N": False})
    _, manager, rid, _ = start(client, record)
    _, copy = apply_delivery(member, *family_delivery(manager.store, rid))["record"]
    Ledger(member).correct_item_fields(copy, 4, {"tax_code": "X"})
    assert stored(member, copy)[1][-1] == ("X", 1)


@pytest.mark.parametrize("action", ["add", "remove", "partial"])
def test_family_coverage_needs_the_whole_reading(client, member, action):
    api, manager, rid, path = start(client)
    assert api.put(path, json=CHOICE).status_code == 200
    delivery, document = family_delivery(manager.store, rid)
    if action == "partial":
        del delivery["record"]["tax_lines"][1]["covers"]
    _, copy = apply_delivery(member, delivery, document)["record"]
    ledger = Ledger(member)
    snapshots = "SELECT read_json FROM receipt_tax_lines WHERE receipt_id=? AND read_key IS NOT NULL ORDER BY position"
    original = rows(member, snapshots, copy)
    if action == "add":
        change = ledger.add_tax_line(copy, ADD1["key"], {"label": "EXTRA", "amount": "0.01"})
    elif action == "remove":
        change = ledger.remove_tax_line(copy, T2)
    record = ledger.record("receipt", copy)
    assert not record["tax_coverage_set"] and all(line["covers"] is None for line in record["tax_lines"])
    assert not rows(member, "SELECT id FROM receipt_tax_lines WHERE receipt_id=? AND covers_json IS NOT NULL", copy)
    assert rows(member, snapshots, copy) == original
    assert sum("family copy" in issue for issue in record["issues"]) == 1
    if action == "partial":
        ledger.set_tax_coverage(copy, **CHOICE)
    else:
        ledger.undo_corrections("receipt", copy, change["correction_ids"])
    restored = ledger.record("receipt", copy)
    assert restored["tax_coverage_set"] and restored["tax_lines_used"]
    assert not any("family copy" in issue for issue in restored["issues"])
    assert rows(member, snapshots, copy) == original
    check(member, copy, BASE)


def test_undo_held_rate_keeps_prior_version_for_replay(client):
    api, manager, rid, _ = start(client, s15())
    patch_tax(api, rid, rate="3.5")
    latest = patch_tax(api, rid, rate="4")
    publish(manager, client[2], s15(20))
    assert manager.ledger.record("receipt", rid)["tax_held"]
    record = undo(api, rid, latest["correction_ids"]).json()["record"]
    assert not record["tax_held"] and record["tax_lines"][1]["rate_text"] == "3.750"
    publish(manager, client[2], s15())
    assert manager.ledger.record("receipt", rid)["tax_lines"][1]["rate_text"] == "3.5"


def test_restore_legacy_legend_with_corrected_mark(tmp_path, local_model):
    legend = [legend_entry(SHOP, "T = TAXABLE", "T", True), legend_entry(SHOP, "N = NON-TAXABLE", "N", False)]
    replies = shop_replies(SHOP, ("T", "N"), (False, True), legend)
    with reading(tmp_path, local_model, SHOP, deepcopy(replies)) as (manager, again, rid):
        with manager.store.connection() as db:
            run, result = db.execute("SELECT id,result_json FROM extraction_runs").fetchone()
            result = json.loads(result)
            del result["normalized"]["tax_legend"]
            db.execute("UPDATE extraction_runs SET result_json=? WHERE id=?", (json.dumps(result), run))
        assert read_again(manager, again, local_model, deepcopy(replies))["status"] == "succeeded"
        manager.ledger.correct_item_fields(rid, 2, {"tax_code": "T"})
        record = manager.ledger.restore_extraction(rid, run)
        assert stored(manager.store, rid)[1] == [("T", 1), ("T", 0)]
        assert any("lacks the tax legend" in issue for issue in record["tax_issues"])
        assert read_again(manager, again, local_model, replies)["status"] == "succeeded"
        assert stored(manager.store, rid)[1] == [("T", 1), ("T", 1)]
        assert not any("lacks the tax legend" in issue for issue in manager.ledger.record("receipt", rid)["issues"])
