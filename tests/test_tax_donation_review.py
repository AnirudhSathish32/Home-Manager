"""SC-30 and SC-38, through a synthetic reading and the receipt review API."""

from copy import deepcopy

from document_forms_fixtures import amount_on, item, receipt_replies, record_document
from donation_fixtures import correct, snapshot
from home_manager.finance.tools import ReceiptSearchInput
from receipt_item_fixtures import tax_line_reply
from seed_documents import _models
from test_dining_receipts import read_again_of
from test_donate_bulk import app  # noqa: F401
from test_receipt_tax_evidence import CHOICE, T2, patch_tax, undo


def seed_tax(manager, model, blank=False):
    _models(manager, model)
    lines = ["SYNTH SUPER", "2026-12-01", "A ITEM 10.00 X", "B ITEM 5.00 X", "C ITEM 3.82 R", "D ITEM 2.00 N",
             "SUBTOTAL 20.82", "TAX1 7.750 % 15.00 1.16", "TAX2 3.750 % 3.82 0.14", "TAX 1.30", "TOTAL 22.12"]
    if blank:
        lines[2:6] = [line[:-2] for line in lines[2:6]]
        del lines[7:9]
    taxes = [] if blank else [tax_line_reply(lines, "TAX1", "TAX1", "1.16", "15.00", "7.750"),
                              tax_line_reply(lines, "TAX2", "TAX2", "0.14", "3.82", "3.750")]
    summary = {"subtotal": amount_on(lines, "SUBTOTAL"), "tax": amount_on(lines, "TAX "),
               "total": amount_on(lines, "TOTAL "), "tax_lines": taxes}
    items = [item(lines, line[:6], line, line.split()[2], tax_code=None if blank else line[-1]) for line in lines[2:6]]
    replies = receipt_replies(lines, "general", "Synth Super", lines[0], lines[1], summary, items, category="groceries")
    doc, _, run = record_document(manager, model, "super.png", lines, deepcopy(replies))
    return {"tax_doc": doc["id"], "rid": run["publication"]["id"], "replies": replies}


def revisions(manager):
    with manager.store.connection() as db:
        assert not db.execute("SELECT id FROM donation_checks").fetchall()
        return tuple(db.execute("SELECT tax_revision,tax_confirmed_revision FROM receipts").fetchone())


def test_sc30_confirmation(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    path = f"/api/donations/records/receipt/{rid}/tax-review"
    before = snapshot(manager.store)
    state = api.get(path).json()
    assert not state["confirmed"]
    assert [i["tax_code"] for i in state["items"]] == ["X", "X", "R", "N"]
    assert [(l["code"], l["rate_text"], l["taxable_minor"], l["amount_minor"]) for l in state["lines"]] == [
        ("TAX1", "7.750", 1500, 116), ("TAX2", "3.750", 382, 14)]
    version = state["version"]
    assert revisions(manager) == (version["revision"], None)
    assert api.put(path, json={**version, "items": []}).status_code == 422
    for key in version:
        assert api.put(path, json={**version, key: 999 if isinstance(version[key], int) else "wrong"}).status_code == 409
    for _ in range(2):
        assert api.put(path, json=version).json()["confirmed"]
    before["receipts"][0][-1] = version["revision"]
    assert snapshot(manager.store) == before
    assert "tax_revision" not in api.get(f"/api/finance/records/receipt/{rid}").json()
    assert "tax_confirmed_revision" not in manager.tools.find_receipt(ReceiptSearchInput())["receipts"][0]
    saved = api.put(f"/api/receipts/{rid}/tax-coverage", json=CHOICE).json()
    assert undo(api, rid, saved["correction_ids"]).status_code == 200
    assert revisions(manager) == (version["revision"],) * 2
    change = patch_tax(api, rid, rate="4.00")
    assert revisions(manager)[1] is None
    assert undo(api, rid, change["correction_ids"]).status_code == 200
    assert api.put(path, json=version).status_code == 409


def test_sc38_blank_undo_and_restore(app):
    api, manager, model = app
    seed = seed_tax(manager, model, blank=True)
    rid = seed["rid"]
    path = f"/api/donations/records/receipt/{rid}/tax-review"
    state = api.get(path).json()
    assert [i["tax_code"] for i in state["items"]] == [None] * 4 and state["lines"] == []
    version = state["version"]
    assert api.put(path, json=version).status_code == 200
    correct(manager, "receipt", rid, merchant="Corner Shop")
    assert api.get(path).json()["confirmed"]
    change = api.patch(f"/api/receipts/{rid}/items/3", json={"tax_code": "R"}).json()
    assert api.put(path, json=version).status_code == 409
    assert undo(api, rid, change["correction_ids"]).status_code == 200
    assert revisions(manager)[1] is None
    assert api.put(path, json=version).status_code == 409
    current = api.get(path).json()["version"]
    assert api.put(path, json=current).status_code == 200
    read_again_of(manager, model, rid, seed["replies"])
    assert api.put(path, json=current).status_code == 409
    assert revisions(manager)[1] is None
    assert api.put(path, json=api.get(path).json()["version"]).status_code == 200
    assert api.post(f"/api/receipts/{rid}/extractions/{version['run_id']}/restore").status_code == 200
    assert revisions(manager)[1] is None
    assert api.put(path, json=current).status_code == 409


def test_removing_and_restoring_a_line_releases_held_coverage_and_requires_fresh_confirmation(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    path = f"/api/donations/records/receipt/{rid}/tax-review"
    api.put(f"/api/receipts/{rid}/tax-coverage", json=CHOICE).raise_for_status()
    patch_tax(api, rid, rate="4")
    current = api.get(path).json()["version"]
    assert api.put(path, json=current).status_code == 200
    removed = api.delete(f"/api/receipts/{rid}/tax-lines/{T2}").json()
    assert removed["record"]["tax_held"]
    reduced = api.get(path).json()
    assert not reduced["confirmed"] and [line["code"] for line in reduced["lines"]] == ["TAX1"]
    assert api.put(path, json=reduced["version"]).status_code == 200
    assert not undo(api, rid, removed["correction_ids"]).json()["record"]["tax_held"]
    restored = api.get(path).json()
    assert not restored["confirmed"] and restored["lines"][1]["rate_text"] == "4"
    assert api.put(path, json=current).status_code == 409
    assert revisions(manager)[1] is None


def test_review_is_private_to_owner_and_backup(app, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from pathlib import Path

    from home_manager.app.family_sync import copy_database
    from home_manager.library import share
    from home_manager.library.backup import BackupService, DATABASE
    from test_backup import backup
    from test_share import PASSPHRASE

    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    path = f"/api/donations/records/receipt/{rid}/tax-review"
    version = api.get(path).json()["version"]
    api.put(path, json=version).raise_for_status()
    monkeypatch.setattr(share, "SCRYPT_LOG_N", 10)
    store = manager.store
    copy_database(store.db_path, tmp_path / "family.sqlite3")
    result = share.export_share(store, tmp_path, PASSPHRASE, "Test")
    share.open_share(Path(result["path"]), PASSPHRASE, tmp_path / "shared")
    personal = backup(BackupService(store), tmp_path)
    expected = (version["revision"],) * 2
    for file, values in [(tmp_path / "family.sqlite3", (0, None)), (tmp_path / "shared" / DATABASE, (0, None)),
                         (Path(personal["destination"]) / DATABASE, expected)]:
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT tax_revision,tax_confirmed_revision FROM receipts").fetchone() == values
    assert revisions(manager) == expected
    manager.start_session(result["path"], PASSPHRASE)
    manager.future.result(timeout=30)
    assert manager.session_opening["status"] == "succeeded"
    assert api.get(path).status_code == api.put(path, json=version).status_code == 409
    manager.end_session()
    assert api.get(path).json()["confirmed"]
