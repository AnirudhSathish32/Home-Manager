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
