"""Donate from the document page, through the API (specs/donate-from-viewer: SC-04, SC-08, SC-13, OD-5, shared and family views refused).

Records are drawn and recorded by tests/donation_fixtures.py on the app's own manager; the check rows are read back with SQL."""

from fastapi.testclient import TestClient
import pytest

from donation_fixtures import confirm, record_receipt, wait_for_review
from home_manager.app.api import create_app
from home_manager.core.paths import safe_path
from home_manager.library.scanner import ScanLimits
from seed_documents import seed_statement

URL = "http://127.0.0.1:8765"
AUTH = {"Authorization": "Bearer t"}


@pytest.fixture
def app(tmp_path, local_model):
    """The real app on a managed library: (client, manager, model)."""
    api = create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0))
    with TestClient(api, base_url=URL, headers=AUTH) as client:
        manager = api.state.manager
        manager.configure(str(tmp_path / "managed"))
        yield client, manager, local_model


def rows(manager):
    with manager.store.connection() as db:
        return [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]


def test_post_donates_once_and_says_created_and_get_reads_the_state(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    path = f"/api/donations/records/receipt/{receipt['record_id']}"
    assert client.get(path).json()["action"] == "donate" and rows(manager) == []
    first = client.post(path, json={})
    assert first.status_code == 200 and first.json()["created"] is True and first.json()["action"] == "in_donation"
    second = client.post(path, json={})
    assert second.json()["created"] is False and second.json()["check"] == first.json()["check"]
    assert client.get(path).json()["check"]["built_from"] == "review" and len(rows(manager)) == 1
    assert client.post(path, json={"extra": 1}).status_code == 422
    assert client.get("/api/donations/records/receipt/999").status_code == 400
    assert client.get("/api/donations/records/bill/1").status_code == 400


def test_sc08_removing_a_donated_document_offers_donate_again_and_donating_again_leaves_one_row(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    path = f"/api/donations/records/receipt/{receipt['record_id']}"
    check = client.post(path, json={}).json()["check"]
    assert client.delete(f"/api/donations/checks/{check['id']}").status_code == 204
    state = client.get(path).json()
    assert (state["action"], state["check"]) == ("donate", None) and rows(manager) == []
    assert not safe_path(manager.store.root / "Donations" / "checks" / str(check["id"])).exists()
    assert client.post(path, json={}).json()["created"] is True and len(rows(manager)) == 1


def test_sc04_a_receipt_waiting_for_review_is_offered_check_and_donate_and_post_refuses_to_build_it(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    wait_for_review(manager, "receipt", receipt["record_id"])
    path = f"/api/donations/records/receipt/{receipt['record_id']}"
    state = client.get(path).json()
    assert (state["action"], state["check"], state["reviewed"]) == ("check_and_donate", None, False) and rows(manager) == []
    refused = client.post(path, json={})
    assert refused.status_code == 400 and "Nothing on this record is reviewed or corrected by you yet" in refused.json()["detail"] and rows(manager) == []


def test_a_statement_has_no_action_and_post_refuses_it(app):
    client, manager, model = app
    statement = seed_statement(manager, model)
    path = f"/api/donations/records/statement/{statement['record_id']}"
    state = client.get(path).json()
    assert (state["action"], state["reason"]) == (None, "Statements are donated by checking them on the Donate page.")
    refused = client.post(path, json={})
    assert refused.status_code == 400 and "Statements are donated" in refused.json()["detail"] and rows(manager) == []


def test_od5_moving_a_donated_document_to_trash_removes_its_check_and_restore_offers_donate_again(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    path = f"/api/donations/records/receipt/{receipt['record_id']}"
    check = client.post(path, json={}).json()["check"]
    version = manager.store.document_version(receipt["doc_id"])[1]["hash"]
    assert client.post(f"/api/documents/{receipt['doc_id']}/trash", json={"expected_hash": version, "confirmed": True}).status_code == 200
    assert rows(manager) == [] and not safe_path(manager.store.root / "Donations" / "checks" / str(check["id"])).exists()
    assert client.get(path).json()["action"] is None
    assert client.post(path, json={}).status_code == 400  # In Trash: Restore it first.
    assert client.post(f"/api/documents/{receipt['doc_id']}/restore", json={"expected_hash": version}).status_code == 200
    state = client.get(path).json()
    assert (state["action"], state["check"]) == ("donate", None)
    assert client.post(path, json={}).json()["created"] is True


def test_a_shared_library_session_refuses_donation_state_and_donating(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    path = f"/api/donations/records/receipt/{receipt['record_id']}"
    manager.session = {"id": "s", "label": "Mom"}  # What a shared library session sets; Manager.donations() refuses while it is open.
    try:
        for response in (client.get(path), client.post(path, json={})):
            assert response.status_code == 409 and "shared library" in response.json()["detail"]
    finally:
        manager.session = None
    assert rows(manager) == []


def test_the_family_view_refuses_donation_state_and_donating(tmp_path):
    """A real family profile, opened as in tests/test_family_inbox.py; the routes map the refusal to 409 (Manager.donations() raises RuntimeError)."""
    api = create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0))
    with TestClient(api, base_url=URL, headers=AUTH) as client:
        manager = api.state.manager
        manager.configure(str(tmp_path / "mine"))
        manager.rename_profile(manager.profile["id"], "Mom")
        family = manager.create_family("The Smiths", str(tmp_path / "family"), ["Dad"], my_profile=manager.profile["id"])
        manager.switch_profile(family["id"])
        manager.future.result(timeout=30)
        assert manager.family is not None and manager.store.root == tmp_path / "family" / "library"
        for response in (client.get("/api/donations/records/receipt/1"), client.post("/api/donations/records/receipt/1", json={})):
            assert response.status_code == 409 and "family view holds other people's documents" in response.json()["detail"]
        with pytest.raises(RuntimeError, match="donate from your own profile"):
            manager.donations()


def test_od7_the_check_views_own_request_marks_a_check_opened_once_and_nothing_else_does(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    check = client.post(f"/api/donations/records/receipt/{receipt['record_id']}", json={}).json()["check"]
    assert check["opened_at"] is None
    assert client.get(f"/api/donations/records/receipt/{receipt['record_id']}").json()["check"]["opened_at"] is None
    assert [row["opened_at"] for row in client.get("/api/donations").json()["checks"]] == [None]
    first = client.get(f"/api/donations/checks/{check['id']}").json()
    assert first["opened_at"] and first["built_from"] == "review" and first["answers_from"] == "review" and first["stale"] is None
    assert rows(manager)[0]["opened_at"] == first["opened_at"]
    assert client.get(f"/api/donations/checks/{check['id']}").json()["opened_at"] == first["opened_at"]  # Kept, not set again.
    assert [(row["name"], row["built_from"], row["opened_at"]) for row in client.get("/api/donations").json()["checks"]] == [("Corner Deli - Lunch", "review", first["opened_at"])]



def test_the_donate_page_names_each_document_as_the_documents_list_does_not_by_the_file_it_was_added_as(app):
    client, manager, model = app
    receipt = record_receipt(manager, model, name="IMG_0042.jpg")
    listed = manager.store.document(receipt["doc_id"])
    assert listed["title"] == "Corner Deli - Lunch" and listed["relative_path"].endswith("IMG_0042.jpg")
    donate = client.get("/api/donations").json()
    assert [(row["id"], row["name"]) for row in donate["candidates"]] == [(receipt["record_id"], "Corner Deli - Lunch")]
    assert client.get(f"/api/donations/records/receipt/{receipt['record_id']}").json()["name"] == "Corner Deli - Lunch"
    confirm(manager, "receipt", receipt["record_id"])
    client.post(f"/api/donations/records/receipt/{receipt['record_id']}", json={})
    assert [row["name"] for row in client.get("/api/donations").json()["checks"]] == ["Corner Deli - Lunch"]

def test_saving_answers_on_a_built_check_through_the_api_is_a_400_and_a_box_is_saved(app):
    client, manager, model = app
    receipt = record_receipt(manager, model)
    confirm(manager, "receipt", receipt["record_id"])
    check = client.post(f"/api/donations/records/receipt/{receipt['record_id']}", json={}).json()["check"]
    path = f"/api/donations/checks/{check['id']}"
    refused = client.put(path, json={"fields": {"total_minor": {"text": "1.00", "state": "fixed"}}})
    assert refused.status_code == 400 and "Edit answers here" in refused.json()["detail"]
    saved = client.put(path, json={"redactions": [{"page": 1, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}], "source_kind": "phone_photo"})
    assert saved.status_code == 200 and saved.json()["source_kind"] == "phone_photo" and len(saved.json()["redactions"]) == 1
    reopened = client.post(f"{path}/reopen")
    assert reopened.status_code == 200 and (reopened.json()["built_from"], reopened.json()["status"]) == (None, "draft")


def manual_body(check):
    return {"rows": [{k: v["input"] for k, v in item.items()} for item in check["rows"]], "tax": check["tax_edit"]}


def test_sc39_bindings_survive_reorder_only_and_require_repair(app):
    from copy import deepcopy

    from donation_fixtures import snapshot
    from test_tax_donation_review import export_one, seed_tax

    client, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    before = snapshot(manager.store)
    service = manager.donations()
    check = service.start("receipt", rid)
    path = f"/api/donations/checks/{check['id']}"
    body = manual_body(check)
    edit = body["tax"]
    assert [i["mark"]["text"] for i in edit["items"]] == ["X", "X", "R", "N"]
    assert all(i["mark"]["state"] == "unchecked" for i in edit["items"])
    items = [dict(handle=edit["items"][i]["handle"], **body["rows"][i]) for i in (0, 1)]
    target = dict(handle=edit["lines"][0]["handle"], code="TAX1", rate_text="7.750", taxable_minor="15.00", amount_minor="1.16")
    edit["coverage"] = [dict(decision="assign", mark="X", items=items, lines=[target])]
    client.put(path, json=body).raise_for_status()
    client.get(path).raise_for_status()
    saved, = rows(manager)
    assert client.put(path, json=body).status_code == 400
    body = manual_body(client.get(path).json())
    for mutate in [
        lambda e: e["lines"].pop(0),
        lambda e: e["lines"][0].update(handle="new-1"),
        lambda e: e["items"][0].update(handle="new-2"),
        lambda e: e["items"][0]["mark"].update(text="Y"),
        lambda e: e["lines"][0]["code"].update(text="COUNTY"),
        lambda e: e.update(coverage=[]),
        lambda e: e["coverage"][0].update(lines=[0]),
        lambda e: e["coverage"][0].update(lines=[]),
        lambda e: e["lines"][0].update(handle=e["lines"][1]["handle"]),
    ]:
        bad = deepcopy(body)
        mutate(bad["tax"])
        assert client.put(path, json=bad).status_code in (400, 422)
        assert rows(manager) == [saved]
    bad = deepcopy(body)
    bad["rows"][0]["description"] = "Replacement"
    assert client.put(path, json=bad).status_code == 400
    assert client.put(path, json={"rows": bad["rows"]}).status_code == 400
    body["tax"]["lines"].reverse()
    body["tax"]["items"].reverse()
    body["rows"].reverse()
    result = client.put(path, json=body).json()
    assert result["tax"]["coverage"] == [{"mark": "X", "lines": [1]}]
    body = manual_body(result)
    edit = body["tax"]
    edit["lines"].pop(1)
    edit["coverage"][0]["decision"] = "assign"
    edit["coverage"][0]["lines"] = [dict(handle=edit["lines"][0]["handle"], code="TAX2", rate_text="3.750",
                                        taxable_minor="3.82", amount_minor="0.14")]
    for _ in range(2):
        result = client.put(path, json=body)
        result.raise_for_status()
        body = manual_body(result.json())
    client.put(path, json={**body, "finish": True}).raise_for_status()
    tax = export_one(service, check["id"])[1]["tax"]
    assert tax["coverage"] == [{"mark": "X", "lines": [0]}] and not tax["lines_complete"]
    assert len(rows(manager)) == 1 and snapshot(manager.store) == before


def test_sc31_sparse_check_conversion_and_stale_refusal(app):
    from test_receipt_tax_evidence import undo
    from test_tax_donation_review import seed_tax

    client, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    manager.ledger.review("receipt", rid, "needs_review")
    change = client.patch(f"/api/receipts/{rid}/items/3", json={"tax_code": ""}).json()
    service = manager.donations()
    check = service.donate("receipt", rid)
    path = f"/api/donations/checks/{check['id']}"
    assert client.put(path, json={"tax": None}).status_code == 400
    assert client.put(path, json=manual_body(check)).status_code == 400
    assert len(check["tax"]["marks"]) == 1 and not check["tax"]["lines"]
    manual = client.post(path + "/reopen").json()
    assert [m["value"] for m in manual["tax"]["marks"]] == ["X", "X", None, "N"]
    assert manual["tax"]["marks"][2]["state"] == "fixed"
    assert [l["code"]["value"] for l in manual["tax"]["lines"]] == ["TAX1", "TAX2"]
    assert all(c["state"] == "unchecked" for l in manual["tax"]["lines"] for c in l.values())
    client.delete(path).raise_for_status()
    cid = service.donate("receipt", rid)["id"]
    undo(client, rid, change["correction_ids"]).raise_for_status()
    before = rows(manager)
    assert client.post(f"/api/donations/checks/{cid}/reopen").status_code == 400
    assert rows(manager) == before


def test_sc36_private_validation(app, caplog):
    import json

    from test_tax_donation_review import seed_tax

    client, manager, model = app
    service = manager.donations()
    check = service.start("receipt", seed_tax(manager, model)["rid"])
    path = f"/api/donations/checks/{check['id']}"
    key, value = "PRIVATE_UNKNOWN_KEY", "PRIVATE_REJECTED_VALUE"
    client.get(path).raise_for_status()
    before = rows(manager)
    for name, raw in [(key, value), ("text", value), ("state", value), ("text", [value])]:
        body = manual_body(client.get(path).json())
        body["tax"]["lines"][0]["rate_text"][name] = raw
        response = client.put(path, json=body)
        assert response.status_code in (400, 422) and "rate_text" in response.text
        assert key not in response.text and value not in response.text
    assert rows(manager) == before
    body = manual_body(check)
    body["tax"]["lines"][0]["amount_minor"] = {"text": "0.00", "state": "fixed"}
    saved = client.put(path, json={**body, "finish": True}).json()
    assert saved["tax"]["lines"][0]["amount_minor"]["value"] == 0
    assert saved["tax_edit"]["lines"][0]["amount_minor"]["text"] == "0.00"
    stored = json.loads(rows(manager)[0]["answers_json"])
    stored["tax"]["lines"][0][key] = value
    with manager.store.connection() as db:
        db.execute("UPDATE donation_checks SET answers_json=?", (json.dumps(stored),))
    refused = client.post("/api/donations/bundles", json={"check_ids": [check["id"]]})
    assert refused.status_code == 400 and "tax.lines.0" in refused.text
    assert key not in refused.text + caplog.text and value not in refused.text + caplog.text


def test_sc33_redacted_built_tax(app):
    import io
    import json

    from PIL import Image

    from test_donations import bundle_files
    from test_tax_donation_review import seed_tax

    client, manager, model = app
    rid = seed_tax(manager, model)["rid"]
    service = manager.donations()
    service.tax_review(rid, service.tax_review(rid)["version"])
    built = service.donate("receipt", rid)
    box = dict(page=1, x=.25, y=.25, w=.5, h=.5)
    client.put(f"/api/donations/checks/{built['id']}", json={"redactions": [box]}).raise_for_status()
    files = bundle_files(manager, service.export([built["id"]]))
    case, = json.loads(files["manifest.json"])["cases"]
    assert case["redacted"] and case["raw_replies"] == {"status": "left_out", "reason": "redacted"}
    image = Image.open(io.BytesIO(files[case["original"]])).convert("RGB")
    assert image.getpixel((image.width // 2, image.height // 2)) == (0, 0, 0)
    tax = json.loads(files[f"cases/{case['case_id']}/answers.json"])["tax"]
    assert tax == built["tax"] and set(tax) == {"lines", "marks", "coverage", "lines_complete"}


def test_sc33_restart_preserves_manual_draft_after_interrupted_update(tmp_path, local_model, monkeypatch):
    from test_tax_donation_review import seed_tax

    def session():
        return TestClient(create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0)), base_url=URL, headers=AUTH)

    with session() as client:
        manager = client.app.state.manager
        manager.configure(str(tmp_path / "managed"))
        service = manager.donations()
        check = service.start("receipt", seed_tax(manager, local_model)["rid"])
        path = f"/api/donations/checks/{check['id']}"
        body = manual_body(check)
        body["tax"]["items"][2]["mark"] = {"text": "", "state": "fixed"}
        body["tax"]["lines"][1]["amount_minor"] = {"text": "0.00", "state": "unchecked"}
        client.put(path, json=body).raise_for_status()
        saved = rows(manager)

        def interrupt(*args):
            raise RuntimeError("interrupted")

        monkeypatch.setattr(service, "get", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            service.save(check["id"], {"merchant": {"text": "New", "state": "fixed"}})
    with session() as client:
        manager = client.app.state.manager
        assert rows(manager) == saved
        reopened = client.get(path).json()
        assert reopened["status"] == "draft"
        assert reopened["tax"]["marks"][2] == {"row": 2, "state": "fixed", "value": None}
        assert reopened["tax"]["lines"][1]["amount_minor"] == {"state": "unchecked", "value": 0}
        client.put(path, json={**manual_body(reopened), "finish": True}).raise_for_status()
        assert len(rows(manager)) == 1 and rows(manager)[0]["status"] == "checked"


def test_large_manual_save_and_finish_with_dense_coverage(app):
    from test_tax_donation_review import export_one, seed_tax

    client, manager, model = app
    service = manager.donations()
    check = service.start("receipt", seed_tax(manager, model)["rid"])
    path = f"/api/donations/checks/{check['id']}"
    body = manual_body(check)
    edit = body["tax"]
    body["rows"] = [body["rows"][0]] * 500
    edit.update(items=[], lines=[], bindings=[])
    targets = list(range(500))
    for i in targets:
        mark = f"M{i}"
        item = f"new-{i}"
        binding = dict(handle=f"new-{500+i}", code=f"TAX{i}", rate_text="+7.750%", taxable_minor="15.00", amount_minor="1.16")
        edit["items"].append(dict(handle=item, mark=dict(text=mark, state="fixed")))
        edit["lines"].append(dict(handle=binding["handle"], **{
            k: dict(text=v, state="fixed") for k, v in binding.items() if k != "handle"}))
        edit["bindings"].append(binding)
        edit["coverage"].append(dict(decision="assign", mark=mark, items=[dict(handle=item, **body["rows"][i])], lines=targets))
    saved = client.put(path, json=body)
    saved.raise_for_status()
    assert len(saved.request.content) > 16384
    body = manual_body(client.get(path).json())
    edit = body["tax"]
    assert len(edit["bindings"]) == 500 and all(c["lines"] == targets for c in edit["coverage"])
    edit["bindings"][0]["code"] = "OTHER"
    assert client.put(path, json=body).status_code == 400
    edit["lines"][0]["code"]["text"] = "OTHER"
    assert client.put(path, json=body).status_code == 400  # keep must also match the saved values
    edit["bindings"][0]["code"] = edit["lines"][0]["code"]["text"] = "TAX0"
    client.put(path, json={**body, "finish": True}).raise_for_status()
    answers = export_one(service, check["id"])[1]
    assert answers["format"] == "home-manager-answers/3"
    assert answers["tax"]["coverage"] == [dict(mark=f"M{i}", lines=targets) for i in targets]


def test_only_authenticated_check_put_has_larger_body_limit(app):
    from home_manager.app.api import CHECK_BODY_LIMIT

    client, _, _ = app
    path = "/api/donations/checks/1"
    for method, url, headers, limit in [
        ("PUT", path, {}, CHECK_BODY_LIMIT),
        ("PUT", path, {"Authorization": "Bearer wrong"}, 16384),
        ("PUT", path + "/reopen", {}, 16384),
        ("PUT", path + "x", {}, 16384),
        ("POST", path, {}, 16384),
    ]:
        assert client.request(method, url, headers={**headers, "content-length": str(limit+1)}, content=b"x").status_code == 413
        assert client.request(method, url, headers=headers, content=iter([b"x" * limit, b"x"])).status_code == 413
    for header in ("host", "origin"):
        assert client.put(path, headers={header: "wrong"}, content=b"x" * 17000).status_code == 403
