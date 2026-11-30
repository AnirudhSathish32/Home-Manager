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
