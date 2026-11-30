"""Bulk donation by file type (specs/donate-from-viewer: FR-12, FR-13 kind decided once; SC-15 at service and API level).

Receipts are drawn in each file type (tests/donation_fixtures.py), read by the fake models and recorded; the counts and the checks Add makes are read
back with SQL and through the service."""

import subprocess

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from donation_fixtures import confirm, record_paystub, record_receipt, reject_and_undo, snapshot, trash, wait_for_review
from home_manager.app.api import create_app
from home_manager.app.manager import Manager
from home_manager.core.paths import safe_path
from home_manager.documents import donations as module
from home_manager.documents.donations import Donations
from home_manager.library.scanner import ScanLimits

URL = "http://127.0.0.1:8765"
AUTH = {"Authorization": "Bearer t"}


@pytest.fixture
def library(tmp_path, local_model):
    manager = Manager(tmp_path / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(tmp_path / "managed"))
        yield manager, local_model
    finally:
        manager.close()


@pytest.fixture
def app(tmp_path, local_model):
    """The real app on a managed library: (client, manager, model)."""
    api = create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0))
    with TestClient(api, base_url=URL, headers=AUTH) as client:
        manager = api.state.manager
        manager.configure(str(tmp_path / "managed"))
        yield client, manager, local_model


def shop(manager, model, number, form="scan", confirmed=True, waiting=False):
    """A receipt from its own merchant (so its file differs from the others'), in one file type; confirmed by the person unless asked not to (then the
    app's own verification stands), or waiting for review when asked."""
    receipt = record_receipt(manager, model, name=f"shop-{number}.png", merchant=f"SHOP {number}", form=form)
    if waiting:
        wait_for_review(manager, "receipt", receipt["record_id"])
    elif confirmed:
        confirm(manager, "receipt", receipt["record_id"])
    return {**receipt, "form": form}


def checks(manager):
    with manager.store.connection() as db:
        return [dict(row) for row in db.execute("SELECT * FROM donation_checks ORDER BY id")]


def kinds(**counts):
    return {"phone_photo": 0, "scan": 0, "screenshot": 0, "image_pdf": 0, "native_pdf": 0, **counts}


def test_each_file_type_donates_its_own_kind_and_the_counts_put_it_under_the_same_kind(library):
    manager, model = library
    records = [shop(manager, model, number, form) for number, form in enumerate(("scan", "phone_photo", "native_pdf", "image_pdf"), 1)]
    assert manager.donations().reviewed_counts() == {"kinds": kinds(scan=1, phone_photo=1, native_pdf=1, image_pdf=1)}
    for record in records:  # One type at a time: Add for a type donates only its records.
        result = manager.donations().add_reviewed(record["form"])
        assert (result["added"], result["skipped"], result["remaining"]) == (1, [], 0)
    stored = {row["record_id"]: row["source_kind"] for row in checks(manager)}
    assert stored == {record["record_id"]: record["form"] for record in records}  # What donate() stored is what the counts said (FR-13).
    assert manager.donations().reviewed_counts() == {"kinds": kinds()}



def test_a_jpeg_from_a_scanning_app_with_only_an_orientation_is_a_scan_and_a_camera_photo_is_a_phone_photo(library):
    """Genius Scan saves a JPEG whose EXIF holds only an orientation; a phone camera also names itself (Make, Model). Only a named camera makes a
    phone photo, for the counts and for the check donate() stores."""
    manager, model = library
    app = shop(manager, model, 1, "app_scan")
    camera = shop(manager, model, 2, "phone_photo")
    assert manager.donations().reviewed_counts() == {"kinds": kinds(scan=1, phone_photo=1)}
    assert manager.donations().add_reviewed()["added"] == 2
    assert {row["record_id"]: row["source_kind"] for row in checks(manager)} == {app["record_id"]: "scan", camera["record_id"]: "phone_photo"}


def test_a_png_screenshot_is_a_screenshot_and_so_is_an_image_that_says_it_is_one(library, tmp_path):
    manager, model = library
    shot = shop(manager, model, 1, "screenshot")
    assert manager.donations().reviewed_counts() == {"kinds": kinds(screenshot=1)}
    manager.donations().add_reviewed("screenshot")
    assert [(row["record_id"], row["source_kind"]) for row in checks(manager)] == [(shot["record_id"], "screenshot")]
    marked = tmp_path / "mac.jpg"  # macOS and iOS mark their screenshots in the EXIF comment, whatever the format.
    exif = Image.Exif()
    exif.get_ifd(module.EXIF_IFD)[module.USER_COMMENT] = b"ASCII\x00\x00\x00Screenshot"
    Image.new("RGB", (8, 8), "white").save(marked, format="JPEG", exif=exif)
    assert module.image_source(marked) == "screenshot"


def test_an_image_that_cant_be_read_for_its_tags_is_a_scan(tmp_path):
    (tmp_path / "broken.jpg").write_bytes(b"not an image")
    assert module.image_source(tmp_path / "broken.jpg") == "scan" and module.source_kind(False, [], None) == "scan"

def test_sc15_counts_every_accepted_record_by_type_add_one_type_add_all_and_again(library):
    manager, model = library
    photos = [shop(manager, model, number, "phone_photo") for number in (1, 2, 3)]
    pdfs = [shop(manager, model, number, "native_pdf") for number in (4, 5)]
    photos.append(shop(manager, model, 6, "phone_photo", confirmed=False))  # Verified by the app: accepted into the ledger all the same.
    undone = shop(manager, model, 7, "phone_photo", confirmed=False)  # Rejected and the rejection undone: accepted again.
    reject_and_undo(manager, "receipt", undone["record_id"])
    photos.append(undone)
    waiting = shop(manager, model, 8, "phone_photo", waiting=True)  # Waiting for review: never counted or added.
    assert manager.donations().reviewed_counts() == {"kinds": kinds(phone_photo=5, native_pdf=2)}
    before = snapshot(manager.store)
    donations = manager.donations()
    photos_added = donations.add_reviewed("phone_photo")
    assert (photos_added["added"], photos_added["skipped"], photos_added["remaining"]) == (5, [], 0)
    assert {row["record_id"] for row in checks(manager)} == {record["record_id"] for record in photos}
    assert donations.reviewed_counts() == {"kinds": kinds(native_pdf=2)}
    everything = donations.add_reviewed()
    assert (everything["added"], everything["skipped"], everything["remaining"]) == (2, [], 0)
    assert {row["record_id"] for row in checks(manager)} == {record["record_id"] for record in photos + pdfs}
    assert all(row["status"] == "checked" and row["built_from"] == "review" and row["opened_at"] is None for row in checks(manager))
    again = donations.add_reviewed()
    assert again == {"added": 0, "skipped": [], "next": None, "remaining": 0}
    assert donations.reviewed_counts() == {"kinds": kinds()}
    assert waiting["record_id"] not in {row["record_id"] for row in checks(manager)}
    assert snapshot(manager.store) == before  # Add all writes only donation checks (FR-06).


def test_records_donate_would_refuse_are_not_counted_and_donate_refuses_them_too(library, monkeypatch):
    manager, model = library
    plain = shop(manager, model, 1)
    trashed, grouped, by_hand, earlier, long_pdf, several = (shop(manager, model, number) for number in range(2, 8))
    donations = manager.donations()
    assert donations.reviewed_counts() == {"kinds": kinds(scan=7)}
    trash(manager, trashed["doc_id"])
    check = donations.start("receipt", by_hand["record_id"])
    with manager.store.connection() as db:
        db.execute("INSERT INTO document_groups(id,status,reason,created_at,updated_at) VALUES(1,'confirmed','test','2026-09-22','2026-09-22')")
        db.execute("INSERT INTO document_group_pages(group_id,occurrence_id,page_no) VALUES(1,?,1)", (grouped["doc_id"],))
        db.execute("INSERT INTO blobs(hash,size,created_at) VALUES(?,?,?)", ("b" * 64, 1, "2026-09-23T00:00:00Z"))  # A newer version of the document.
        db.execute("INSERT INTO versions(occurrence_id,hash,captured_at,source_mtime_ns) VALUES(?,?,?,?)", (earlier["doc_id"], "b" * 64, "2026-09-23T00:00:00Z", 1))
        db.execute("UPDATE occurrences SET current_hash=? WHERE id=?", ("b" * 64, earlier["doc_id"]))
        db.execute("UPDATE occurrences SET relative_path=replace(relative_path,'.jpg','.pdf') WHERE id=?", (long_pdf["doc_id"],))
        db.execute("UPDATE parse_runs SET result_json=json_set(result_json,'$.pages',json('[{\"method\":\"embedded_text\"},{\"method\":\"embedded_text\"}]')) "
                   "WHERE id=(SELECT parse_run_id FROM extraction_runs WHERE id=(SELECT extraction_run_id FROM receipts WHERE id=?))", (long_pdf["record_id"],))
        db.execute("UPDATE extraction_runs SET result_json=json_set(result_json,'$.segments',json('[{\"first_line\":\"line-1\"}]')) "
                   "WHERE id=(SELECT extraction_run_id FROM receipts WHERE id=?)", (several["record_id"],))
    monkeypatch.setattr(module, "MAX_PAGES", 1)
    assert donations.reviewed_counts() == {"kinds": kinds(scan=1)}
    for refused in (trashed, grouped, earlier, long_pdf, several):  # The counts agree with what Donate itself refuses.
        with pytest.raises(ValueError):
            donations.donate("receipt", refused["record_id"])
    assert donations.donate("receipt", by_hand["record_id"])["id"] == check["id"]  # A check by hand is never replaced.
    result = donations.add_reviewed()
    assert (result["added"], result["skipped"], result["remaining"]) == (1, [], 0)
    assert sorted(row["record_id"] for row in checks(manager)) == sorted([plain["record_id"], by_hand["record_id"]])
    assert [row["built_from"] for row in checks(manager) if row["record_id"] == by_hand["record_id"]] == [None]


def test_the_limit_stops_the_batch_and_next_and_remaining_continue_it_across_record_types(library):
    manager, model = library
    stub = record_paystub(manager, model)
    confirm(manager, "income_record", stub["record_id"])
    receipts = [shop(manager, model, number) for number in (1, 2, 3)]
    donations = manager.donations()
    first = donations.add_reviewed(limit=2)  # Pay stubs come before receipts in the cursor's order.
    assert (first["added"], first["skipped"], first["next"], first["remaining"]) == (2, [], f"receipt:{receipts[0]['record_id']}", 2)
    assert [(row["record_type"], row["record_id"]) for row in checks(manager)] == [("income_record", stub["record_id"]), ("receipt", receipts[0]["record_id"])]
    second = donations.add_reviewed(after=first["next"], limit=1)
    assert (second["added"], second["next"], second["remaining"]) == (1, f"receipt:{receipts[1]['record_id']}", 1)
    third = donations.add_reviewed(after=second["next"])
    assert (third["added"], third["next"], third["remaining"]) == (1, f"receipt:{receipts[2]['record_id']}", 0)
    assert len(checks(manager)) == 4
    with pytest.raises(ValueError, match="Choose phone photo"):
        donations.add_reviewed("tiff")
    with pytest.raises(ValueError, match="isn't a place in the donation list"):
        donations.add_reviewed(after="statement:1")


def test_with_no_time_left_a_call_still_tries_one_record_and_returns_where_to_go_on(library, monkeypatch):
    manager, model = library
    records = [shop(manager, model, number) for number in (1, 2, 3)]
    monkeypatch.setattr(module, "BULK_SECONDS", 0)
    first = manager.donations().add_reviewed()
    assert (first["added"], first["next"], first["remaining"]) == (1, f"receipt:{records[0]['record_id']}", 2)
    second = manager.donations().add_reviewed(after=first["next"])
    assert (second["added"], second["next"], second["remaining"]) == (1, f"receipt:{records[1]['record_id']}", 1)
    assert len(checks(manager)) == 2


def test_records_whose_pages_fail_are_skipped_and_following_next_adds_the_good_ones(library, monkeypatch):
    manager, model = library
    records = [shop(manager, model, number) for number in (1, 2, 3, 4)]
    real, calls = Donations.child, []

    def flaky(source, folder, mode):
        calls.append(folder)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired("worker", 120)
        if len(calls) == 2:
            raise ValueError("The page worker refused it.")
        return real(source, folder, mode)

    monkeypatch.setattr(Donations, "child", staticmethod(flaky))
    donations = manager.donations()
    first = donations.add_reviewed(limit=2)
    assert first["added"] == 0 and first["next"] == f"receipt:{records[1]['record_id']}" and first["remaining"] == 2
    named = [manager.store.document(record["doc_id"])["title"] for record in records]  # Named as the Documents list names them.
    assert first["skipped"] == [{"name": named[0], "reason": "Its pages couldn't be prepared for donation. Try again."},
                                {"name": named[1], "reason": "The page worker refused it."}]
    assert checks(manager) == [] and not list((donations.root / "checks").glob("*"))  # No row and no folder left by the two that failed.
    second = donations.add_reviewed(after=first["next"], limit=2)  # The cursor moved past the failures, so the loop reaches the good ones.
    assert (second["added"], second["skipped"], second["remaining"]) == (2, [], 0)
    assert [row["record_id"] for row in checks(manager)] == [records[2]["record_id"], records[3]["record_id"]]
    third = donations.add_reviewed()  # Run again: the two that failed are tried afresh and now work.
    assert (third["added"], third["skipped"], third["remaining"]) == (2, [], 0)
    assert len(checks(manager)) == 4
    for row in checks(manager):
        assert safe_path(donations.folder(row["id"]) / "pages" / "page-1.png").is_file()


def test_an_unexpected_error_on_one_record_is_skipped_with_a_plain_reason(library, monkeypatch):
    manager, model = library
    shop(manager, model, 1)
    shop(manager, model, 2)
    real = Donations.donate

    def broken(self, record_type, record_id):
        if record_id == 1:
            raise RuntimeError("secret detail")
        return real(self, record_type, record_id)

    monkeypatch.setattr(Donations, "donate", broken)
    result = manager.donations().add_reviewed()
    assert result["added"] == 1 and result["skipped"] == [{"name": "Shop 1 - Lunch", "reason": "It couldn't be donated. Try again."}]
    assert "secret detail" not in str(result)


def test_the_api_counts_adds_by_type_and_continues_from_next(app):
    client, manager, model = app
    for number in (1, 2):
        shop(manager, model, number, "phone_photo")
    shop(manager, model, 3, "native_pdf")
    shop(manager, model, 4, "scan", waiting=True)
    assert client.get("/api/donations/from-review").json() == {"kinds": kinds(phone_photo=2, native_pdf=1)}
    added = client.post("/api/donations/from-review", json={"source_kind": "phone_photo", "after": None})
    assert added.status_code == 200 and added.json()["added"] == 2 and added.json()["skipped"] == [] and added.json()["remaining"] == 0
    assert client.get("/api/donations/from-review").json() == {"kinds": kinds(native_pdf=1)}
    rest = client.post("/api/donations/from-review", json={}).json()
    assert (rest["added"], rest["remaining"]) == (1, 0) and len(checks(manager)) == 3
    assert client.post("/api/donations/from-review", json={}).json() == {"added": 0, "skipped": [], "next": None, "remaining": 0}
    assert client.post("/api/donations/from-review", json={"source_kind": "tiff"}).status_code == 422
    assert client.post("/api/donations/from-review", json={"after": "statement:1"}).status_code == 422
    assert client.post("/api/donations/from-review", json={"limit": 1000}).status_code == 422
    assert client.post("/api/donations/from-review", json={"after": "receipt:1"}).status_code == 200


def test_the_api_refuses_a_shared_session(app):
    client, manager, _ = app
    manager.session = {"shared": True}
    try:
        assert client.get("/api/donations/from-review").status_code == 409
        assert client.post("/api/donations/from-review", json={}).status_code == 409
    finally:
        manager.session = None
