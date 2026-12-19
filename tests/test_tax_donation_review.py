"""SC-30 and SC-38, through a synthetic reading and the receipt review API."""

from copy import deepcopy
import json
import zipfile

import pytest

from document_forms_fixtures import amount_on, item, receipt_replies, record_document
from donation_fixtures import confirm, correct, snapshot
from home_manager.finance.tools import ReceiptSearchInput
from receipt_item_fixtures import tax_line_reply
from seed_documents import _models
from test_dining_receipts import read_again_of
from test_donate_bulk import app  # noqa: F401
from test_receipt_tax_evidence import A1, ADD1, CHOICE, T2, patch_tax, undo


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
    from contextlib import closing
    from pathlib import Path
    import sqlite3

    from home_manager.app.family_sync import copy_database
    from home_manager.library import share
    from home_manager.library.backup import DATABASE, BackupService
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


def export_one(service, cid):
    result = service.export([cid])
    path = service.bundle_file(result["name"])
    with zipfile.ZipFile(path) as archive:
        case, = json.loads(archive.read("manifest.json"))["cases"]
        data = archive.read(f"cases/{case['case_id']}/answers.json")
        assert data == service.row(cid)["answers_json"].encode()
        answers = json.loads(data)
        assert case["answers_format"] == answers["format"]
        return path, answers


def test_sc29_sc30_bulk_and_unopened_coverage(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    confirm(manager, "receipt", rid)
    service = manager.donations()
    assert service.add_reviewed()["added"] == 1
    assert service.add_reviewed()["added"] == 0
    check = service.donate("receipt", rid)
    cid = check["id"]
    assert "tax" not in check and check["rows_state"] == "correct"
    assert export_one(service, cid)[1]["format"] == "home-manager-answers/2"
    service.tax_review(rid, service.tax_review(rid)["version"])
    tax = service.get(cid)["tax"]
    assert tax["marks"] == [{"row": i, "value": value, "state": "correct"} for i, value in enumerate("XXRN")]
    assert tax["lines_complete"] and not tax["coverage"]
    assert [[part["value"] for part in line.values()] for line in tax["lines"]] == [
        ["TAX1", "7.750", 1500, 116], ["TAX2", "3.750", 382, 14]]
    assert all(part["state"] == "correct" for line in tax["lines"] for part in line.values())
    path = f"/api/receipts/{rid}/tax-coverage"
    assert api.get(path + "/suggestion").json() == CHOICE
    assert not service.get(cid)["tax"]["coverage"]
    saved = api.put(path, json=CHOICE).json()
    tax["coverage"] = [{"mark": "X", "lines": [0]}, {"mark": "R", "lines": [1]}, {"mark": "N", "lines": []}]
    assert export_one(service, cid)[1]["tax"] == tax
    undo(api, rid, saved["correction_ids"]).raise_for_status()
    assert not service.get(cid)["tax"]["coverage"]


def test_sc31_waiting_clear_undo_and_retry(app):
    api, manager, model = app
    rid = seed_tax(manager, model, blank=True)["rid"]
    manager.ledger.review("receipt", rid, "needs_review")
    service = manager.donations()
    path = f"/api/receipts/{rid}/items/3"
    api.patch(path, json={"tax_code": "R"}).raise_for_status()
    cleared = api.patch(path, json={"tax_code": ""}).json()
    assert service.record_state("receipt", rid)["action"] == "donate"
    assert service.add_reviewed()["added"] == 0
    cid = service.donate("receipt", rid)["id"]
    tax = {"marks": [{"row": 2, "state": "fixed", "value": None}], "lines": [], "lines_complete": False, "coverage": []}
    assert service.get(cid)["tax"] == tax
    first, answers = export_one(service, cid)
    assert answers["tax"] == tax and answers["rows_state"] == "unchecked" and answers["rows_complete"] is None
    assert all(field["state"] == "unchecked" for field in answers["fields"].values())
    data = first.read_bytes()
    undo(api, rid, cleared["correction_ids"]).raise_for_status()
    assert service.get(cid)["tax"]["marks"][0]["value"] == "R"
    assert first.read_bytes() == data


def test_sc31_only_clear_loses_eligibility(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    manager.ledger.review("receipt", rid, "needs_review")
    service = manager.donations()
    path = f"/api/receipts/{rid}/items/3"
    cleared = api.patch(path, json={"tax_code": ""}).json()
    cid = service.donate("receipt", rid)["id"]
    first, answers = export_one(service, cid)
    assert answers["tax"] == {"marks": [{"row": 2, "state": "fixed", "value": None}], "lines": [], "coverage": [], "lines_complete": False}
    data = first.read_bytes()
    undo(api, rid, cleared["correction_ids"]).raise_for_status()
    with pytest.raises(ValueError, match="Nothing"):
        service.export([cid])
    assert list(first.parent.iterdir()) == [first] and first.read_bytes() == data
    api.patch(path, json={"tax_code": "Z"}).raise_for_status()
    assert export_one(service, cid)[1]["tax"]["marks"][0]["value"] == "Z"


def test_sc32_held_and_reapplied(app):
    api, manager, model = app
    seed = seed_tax(manager, model)
    rid = seed["rid"]
    service = manager.donations()
    patch_tax(api, rid, rate="3.76")
    service.tax_review(rid, service.tax_review(rid)["version"])
    manager.ledger.set_tax_coverage(rid, **CHOICE)
    check = service.donate("receipt", rid)
    assert check["tax"]["lines"][1]["rate_text"]["state"] == "fixed"
    missing = deepcopy(seed["replies"])
    missing["ReceiptSummary"][0]["tax_lines"].pop()
    read_again_of(manager, model, rid, missing)
    with pytest.raises(ValueError, match="read again"):
        service.export([check["id"]])
    service.delete(check["id"])
    confirm(manager, "receipt", rid)
    reduced = service.donate("receipt", rid)
    assert "tax" not in reduced
    service.delete(reduced["id"])
    manager.ledger.review("receipt", rid, "needs_review")
    read_again_of(manager, model, rid, seed["replies"])
    tax = service.donate("receipt", rid)["tax"]
    assert not tax["lines_complete"] and len(tax["coverage"]) == 3
    assert all(mark["state"] == "unchecked" for mark in tax["marks"])
    assert [part for line in tax["lines"] for part in line.values() if part["state"] != "unchecked"] == [
        {"value": "3.76", "state": "fixed"}]


def test_sc31_added_line_clear_and_undo(app):
    api, manager, model = app
    rid = seed_tax(manager, model, blank=True)["rid"]
    service = manager.donations()
    path = f"/api/receipts/{rid}/tax-lines"
    api.post(path, json={"key": ADD1["key"], "label": "LOCAL", "amount": "0.00"}).raise_for_status()
    cid = service.donate("receipt", rid)["id"]
    line, = service.get(cid)["tax"]["lines"]
    assert [v["state"] for v in line.values()] == ["fixed", "unchecked", "unchecked", "fixed"]
    assert line["amount_minor"]["value"] == 0
    change = patch_tax(api, rid, A1, rate="2")
    undo(api, rid, change["correction_ids"]).raise_for_status()
    assert service.get(cid)["tax"]["lines"] == [line]
    patch_tax(api, rid, A1, rate="2")
    patch_tax(api, rid, A1, rate="")
    assert service.get(cid)["tax"]["lines"][0]["rate_text"] == {"value": None, "state": "fixed"}
    confirm(manager, "receipt", rid)
    api.delete(path + "/" + A1).raise_for_status()
    assert "tax" not in service.get(cid)


@pytest.mark.parametrize("failure", ["interrupt", "boxes", "revision"])
def test_sc36_archive_publication(app, monkeypatch, failure):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    confirm(manager, "receipt", rid)
    cid = service.donate("receipt", rid)["id"]
    original = service.original
    exports = service.root / "exports"

    def race(row):
        pending, = exports.iterdir()
        with pytest.raises(ValueError, match="Unknown"):
            service.bundle_file(pending.name)
        if failure == "interrupt":
            raise InterruptedError
        if failure == "boxes":
            with manager.store.connection() as db:
                db.execute("UPDATE donation_checks SET redactions_json='[ ]' WHERE id=?", (cid,))
        else:
            api.patch(f"/api/receipts/{rid}/items/3", json={"tax_code": "Z"}).raise_for_status()
        return original(row)

    monkeypatch.setattr(service, "original", race)
    with pytest.raises(InterruptedError if failure == "interrupt" else ValueError):
        service.export([cid])
    assert not list(exports.iterdir()) and not service.row(cid)["exported_in"]
    if failure == "boxes":
        assert service.row(cid)["redactions_json"] == "[ ]"
    monkeypatch.setattr(service, "original", original)
    export_one(service, cid)


def test_sc36_stored_manual_wire_versions_and_bad_last_case(app):
    from test_donate_bulk import shop
    from test_tax_answer_format import V1, V2, V3, receipt

    _, manager, model = app
    service = manager.donations()
    ids, payloads = [], []
    for i, version in enumerate((V1, V2, V3)):
        rid = shop(manager, model, i)["record_id"]
        cid = service.start("receipt", rid)["id"]
        ids.append(cid)
        payloads.append(json.dumps(receipt(version), indent=1))
        with manager.store.connection() as db:
            db.execute("UPDATE donation_checks SET status='checked',answers_json=? WHERE id=?", (payloads[-1], cid))
    bad = receipt(V3)
    bad["tax"]["coverage"][0]["lines"] = [2]
    with manager.store.connection() as db:
        db.execute("UPDATE donation_checks SET answers_json=? WHERE id=?", (json.dumps(bad), ids[-1]))
    with pytest.raises(ValueError, match=f"Check {ids[-1]}: invalid tax.coverage"):
        service.export(ids)
    assert not list((service.root / "exports").glob("*"))
    with manager.store.connection() as db:
        db.execute("UPDATE donation_checks SET answers_json=? WHERE id=?", (payloads[-1], ids[-1]))
    result = service.export(ids)
    with zipfile.ZipFile(service.bundle_file(result["name"])) as archive:
        cases = json.loads(archive.read("manifest.json"))["cases"]
        assert [case["answers_format"] for case in cases] == [V1, V2, V3]
        assert [archive.read(f"cases/{case['case_id']}/answers.json") for case in cases] == [text.encode() for text in payloads]


def test_sc36_restart_only_removes_owned_temps(tmp_path):
    from home_manager.library.storage import Store

    root = tmp_path / "managed"
    Store(root).close()
    exports = root / "Donations" / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    pending = exports / (".donation-" + "a" * 32 + ".tmp")
    finished = exports / "donation-aaaaaaaaaaaa.zip"
    other = exports / ".donation-other.tmp"
    for file in [pending, finished, other]:
        file.write_bytes(b"synthetic")
    Store(root).close()
    assert not pending.exists()
    assert finished.read_bytes() == other.read_bytes() == b"synthetic"


def test_sc38_blank_and_concurrent_donate(app):
    from concurrent.futures import ThreadPoolExecutor

    _, manager, model = app
    rid = seed_tax(manager, model, blank=True)["rid"]
    service = manager.donations()
    service.tax_review(rid, service.tax_review(rid)["version"])
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: service.donate("receipt", rid), range(2))
    assert first["id"] == second["id"] and len(service.checks()) == 1
    _, answers = export_one(service, first["id"])
    assert answers["tax"] == {"marks": [{"row": i, "value": None, "state": "correct"} for i in range(4)],
                              "lines": [], "lines_complete": True, "coverage": []}


def test_sc30_coverage_alone_tracks_occurrence(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    manager.ledger.set_tax_coverage(rid, **CHOICE)
    cid = service.donate("receipt", rid)["id"]
    tax = service.get(cid)["tax"]
    assert not tax["lines_complete"] and len(tax["coverage"]) == 3
    assert all(mark["state"] == "unchecked" for mark in tax["marks"])
    assert all(component["state"] == "unchecked" for line in tax["lines"] for component in line.values())
    patch_tax(api, rid, label="COUNTY")
    api.patch(f"/api/receipts/{rid}/items/1", json={"tax_code": "Z"}).raise_for_status()
    changed = export_one(service, cid)[1]["tax"]
    assert changed["coverage"] == tax["coverage"]
    assert changed["lines"][1]["code"] == {"value": "COUNTY", "state": "fixed"}
    assert changed["marks"][0] == {"row": 0, "value": "Z", "state": "fixed"}
    with manager.store.connection() as db:
        db.execute("UPDATE receipt_tax_lines SET covers_json=NULL WHERE receipt_id=? AND position=1", (rid,))
    with pytest.raises(ValueError, match="Inconsistent tax coverage"):
        service.export([cid])


def test_sc30_equivalent_rate_is_fixed_until_confirmed(app):
    api, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    patch_tax(api, rid, rate="3.75%")
    check = service.donate("receipt", rid)
    assert check["tax"]["lines"][1]["rate_text"] == {"value": "3.75", "state": "fixed"}
    service.tax_review(rid, service.tax_review(rid)["version"])
    assert service.get(check["id"])["tax"]["lines"][1]["rate_text"] == {"value": "3.75", "state": "correct"}


@pytest.mark.parametrize("action", ["confirm", "undo_reject"])
def test_sc29_ordinary_review_preserves_grades_without_tax_credit(app, action):
    from donation_fixtures import reject_and_undo
    from test_tax_grading import candidate, evaluate

    _, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    record = candidate()
    baseline = None
    for review in (None, confirm if action == "confirm" else reject_and_undo):
        if review:
            review(manager, "receipt", rid)
        cid = service.donate("receipt", rid)["id"]
        assert "tax" not in service.get(cid)
        answers = export_one(service, cid)[1]
        assert answers["format"] == "home-manager-answers/2" and "tax" not in answers
        if baseline is None:
            record.update({k: field["value"] for k, field in answers["fields"].items()})
        grades, counts = evaluate(answers, record)
        assert counts is None and grades["rows"]["matched"] == 4
        assert grades["rows"]["missing"] == grades["rows"]["extra"] == 0
        assert grades["document"]["perfect"]
        if baseline is not None:
            assert grades == baseline
        baseline = grades
        service.delete(cid)


@pytest.mark.parametrize("reason", ["rejected", "page images are missing"])
def test_sc32_tax_confirmation_does_not_override_stale_refusal(app, reason):
    _, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    confirm(manager, "receipt", rid)
    service.tax_review(rid, service.tax_review(rid)["version"])
    check = service.donate("receipt", rid)
    assert check["tax"]["lines_complete"]
    cid = check["id"]
    if reason == "rejected":
        manager.ledger.review("receipt", rid, "rejected")
    else:
        for page in (service.folder(cid) / "pages").glob("page-*.png"):
            page.unlink()
    assert reason in service.get(cid)["stale"]
    with pytest.raises(ValueError, match=reason):
        service.export([cid])
    assert not list((service.root / "exports").glob("*.zip")) and not service.row(cid)["exported_in"]


def test_sc36_failure_recording_export_after_rename(app):
    import sqlite3

    _, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    service.tax_review(rid, service.tax_review(rid)["version"])
    cid = service.donate("receipt", rid)["id"]
    with manager.store.connection() as db:
        db.execute("""CREATE TRIGGER fail_export BEFORE UPDATE OF exported_in ON donation_checks
                      BEGIN SELECT RAISE(ABORT, 'failed after rename'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="failed after rename"):
        service.export([cid])
    assert not list((service.root / "exports").iterdir()) and not service.row(cid)["exported_in"]
    with manager.store.connection() as db:
        db.execute("DROP TRIGGER fail_export")
    assert export_one(service, cid)[1]["tax"]["lines_complete"]
