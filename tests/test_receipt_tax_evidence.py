"""Receipt tax evidence through the real ledger and API, with synthetic readings."""

from copy import deepcopy
import json

import pytest

from conftest import assert_ledger_healthy
from receipt_tax_evidence_fixtures import s0
from test_add_missed_line import add, client  # noqa: F401
from test_receipt_tax_codes import (
    R_PRINTED, SHOP, legend_entry, r0_replies, r_derived_receipt, read_again, reading, rows, shares_of,
    shop_replies, stored,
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


T1, T2 = "TAX1#1".encode().hex(), "TAX2#1".encode().hex()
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
