import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from home_manager.app.api import create_app
from home_manager.finance.ledger import Ledger
from home_manager.library.scanner import ScanLimits
from home_manager.library.storage import Store, now
from home_manager.library.trash import cleanup, empty
from test_managed_library import library, scan  # noqa: F401 (library is a fixture)


def capture(store, source, name, content=b"date,amount\n2026-09-24,25.00\n"):
    original = source / name
    original.write_bytes(content)
    scan(store, source)
    return next(doc for doc in store.documents()["items"] if doc["relative_path"].endswith(name))


def trash(store, source, doc):
    store.library_action(doc["id"], doc["current_hash"], "trash")


def test_empty_trash_preserves_live_duplicates_and_removes_all_versions(library):
    store, source = library
    first = capture(store, source, "first.csv")
    second = capture(store, source, "second.csv")
    old_path = store.library.path(first["managed_path"])
    first = capture(store, source, "first.csv", b"date,amount\n2026-09-25,99.00\n")
    new_path = store.library.path(first["managed_path"])
    trash(store, source, first)
    assert empty(store) == {"deleted": 1, "cleanup_pending": 0}
    assert not old_path.exists() and not new_path.exists()
    assert store.blob_path(second["current_hash"]).exists()
    assert not store.blob_path(first["current_hash"]).exists()
    assert store.documents()["total"] == 1
    assert store.documents(folder="trash")["total"] == 0
    with store.connection() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    trash(store, source, second)
    assert empty(store)["deleted"] == 1
    assert not store.blob_path(second["current_hash"]).exists()
    assert empty(store)["deleted"] == 0


def test_empty_trash_removes_readings_artifacts_and_ledger(library):
    store, source = library
    doc = capture(store, source, "read.csv")
    run_id = "a" * 32
    folder = store.root / "extracted" / run_id
    folder.mkdir(parents=True)
    (folder / "preview.png").write_bytes(b"preview")
    with store.connection() as db:
        db.execute("INSERT INTO parse_runs(id,blob_hash,parser_version,options_json,status,created_at,updated_at) VALUES(?,?,'test','{}','succeeded',?,?)",
                   (run_id, doc["current_hash"], now(), now()))
        db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,total_minor,currency,review_status,created_at,updated_at) VALUES(?,?,'2026-09-24',2500,'USD','verified',?,?)",
                   (doc["id"], doc["current_hash"], now(), now()))
        receipt_id = db.execute("SELECT id FROM receipts").fetchone()[0]
        db.execute("INSERT INTO receipt_items(receipt_id,position,description,review_status) VALUES(?,1,'Lunch','verified')", (receipt_id,))
        db.execute("INSERT INTO financial_evidence_links(record_type,record_id,document_id,blob_hash,parse_run_id,source_key,locator_json,created_at) VALUES('receipt',?,?,?,?,?,'{}',?)",
                   (receipt_id, doc["id"], doc["current_hash"], run_id, "test", now()))
    trash(store, source, doc)
    assert empty(store)["deleted"] == 1
    assert not folder.exists()
    with store.connection() as db:
        for table in ("receipts", "receipt_items", "financial_evidence_links", "parse_runs", "versions", "occurrences", "trash_cleanup"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_empty_trash_removes_a_shared_receipts_family_rows(library):
    # Left behind, the share would scale the next receipt given the same id (ids are reused).
    store, source = library
    doc = capture(store, source, "shared.csv")
    with store.connection() as db:
        receipt_id = db.execute("INSERT INTO receipts(document_id,blob_hash,total_minor,currency,review_status,created_at,updated_at) VALUES(?,?,2000,'USD','verified',?,?)",
                                (doc["id"], doc["current_hash"], now(), now())).lastrowid
        db.execute("INSERT INTO record_shares VALUES('receipt',?,500,2000,'[]','key',?,NULL)", (receipt_id, now()))
        db.execute("INSERT INTO family_assignments(record_type,record_id,family_record_key,mode,status,updated_at) VALUES('receipt',?,'key','shared','delivered',?)",
                   (receipt_id, now()))
    trash(store, source, doc)
    assert empty(store)["deleted"] == 1
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM record_shares").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM family_assignments").fetchone()[0] == 0


def test_empty_trash_keeps_shared_imported_transactions(library):
    store, source = library
    content = b"Date,Description,Amount\n2026-09-24,COFFEE,-5.00\n"
    first = capture(store, source, "first.csv", content)
    second = capture(store, source, "second.csv", content)
    ledger = Ledger(store)
    account = ledger.create_account("Bank", "checking", "USD")
    ledger.import_transactions(first["id"], account["id"])
    ledger.import_transactions(second["id"], account["id"])
    trash(store, source, first)
    empty(store)
    with store.connection() as db:
        transaction = db.execute("SELECT * FROM transactions").fetchone()
        assert transaction["source_document_id"] == second["id"]
        assert db.execute("SELECT count(*) FROM financial_evidence_links").fetchone()[0] > 0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    trash(store, source, second)
    empty(store)
    with store.connection() as db:
        assert not db.execute("SELECT * FROM transactions").fetchall()


def publish_test_statement(ledger, doc):
    return ledger.publish_statement({
        "statement_type": "bank", "institution": "Bank", "last_four": None, "currency": "USD",
        "period_start": "2026-09-01", "period_end": "2026-09-30", "summary": {}, "issues": [],
        "locator": {"line_ids": ["line-1"]},
        "transactions": [{"posted_date": "2026-09-24", "description": "COFFEE", "amount_minor": -500,
                          "currency": "USD", "locator": {"line_ids": ["line-2"]}}],
    }, {"document_id": doc["id"], "blob_hash": doc["current_hash"],
        "source_key": f"extraction:{doc['id']}", "run_id": f"statement-{doc['id']}"}, "proposed")["id"]


@pytest.mark.parametrize("import_first", [True, False])
def test_deleting_statement_preserves_transaction_supported_by_csv(library, import_first):
    store, source = library
    csv = capture(store, source, "transactions.csv", b"Date,Description,Amount\n2026-09-24,COFFEE,-5.00\n")
    statement = capture(store, source, "statement.pdf", b"synthetic statement")
    ledger = Ledger(store)
    account = ledger.create_account("Bank", "checking", "USD")
    if import_first:
        ledger.import_transactions(csv["id"], account["id"])
    statement_id = publish_test_statement(ledger, statement)
    if not import_first:
        ledger.import_transactions(csv["id"], account["id"])
    with store.connection() as db:
        [before] = db.execute("SELECT * FROM transactions").fetchall()
        assert before["statement_id"] == statement_id
        assert db.execute("SELECT count(*) FROM financial_evidence_links WHERE record_type='transaction'").fetchone()[0] == 2
    trash(store, source, statement)
    assert empty(store) == {"deleted": 1, "cleanup_pending": 0}
    transaction = ledger.record("transaction", before["id"])
    assert transaction["source_document_id"] == csv["id"]
    assert transaction["statement_id"] is None
    assert transaction["amount_minor"] == -500
    with store.connection() as db:
        assert not db.execute("SELECT * FROM statements").fetchall()
        assert {row[0] for row in db.execute("SELECT document_id FROM financial_evidence_links WHERE record_type='transaction'")} == {csv["id"]}
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    # Removing the last independent source still deletes the transaction.
    trash(store, source, csv)
    empty(store)
    with store.connection() as db:
        assert not db.execute("SELECT * FROM transactions").fetchall()


@pytest.mark.parametrize("decision", ["verified", "rejected"])
def test_duplicate_statement_keeps_transactions_and_review_propagation(library, decision):
    store, source = library
    first = capture(store, source, "statement.pdf", b"synthetic statement")
    duplicate = capture(store, source, "statement-copy.pdf", b"synthetic statement")
    ledger = Ledger(store)
    statement_id = publish_test_statement(ledger, first)
    transaction_id = ledger.record("statement", statement_id)["transactions"][0]["id"]
    trash(store, source, first)
    empty(store)
    retained = ledger.record("statement", statement_id)
    assert retained["document_id"] == duplicate["id"]
    assert [row["id"] for row in retained["transactions"]] == [transaction_id]
    assert retained["transactions"][0]["source_document_id"] == duplicate["id"]
    ledger.review("statement", statement_id, decision)
    assert ledger.record("transaction", transaction_id)["review_status"] == decision
    with store.connection() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    trash(store, source, duplicate)
    empty(store)
    with store.connection() as db:
        assert not db.execute("SELECT * FROM statements").fetchall()
        assert not db.execute("SELECT * FROM transactions").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_edited_files_block_deletion_and_failed_cleanup_can_retry(library, monkeypatch):
    store, source = library
    doc = capture(store, source, "edited.csv")
    path = store.library.path(doc["managed_path"])
    original = path.read_bytes()
    path.write_bytes(b"edited")
    trash(store, source, doc)
    with pytest.raises(ValueError, match="edited"):
        empty(store)
    assert store.documents(folder="trash")["total"] == 1
    path.write_bytes(original)
    unlink = Path.unlink
    def locked(self, *args, **kwargs):
        if self == path:
            raise PermissionError("open elsewhere")
        return unlink(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", locked)
    assert empty(store) == {"deleted": 1, "cleanup_pending": 1}
    assert path.exists()
    monkeypatch.setattr(Path, "unlink", unlink)
    assert cleanup(store) == 0
    assert not path.exists()


def test_empty_trash_api_requires_confirmation(tmp_path):
    app = create_app(tmp_path / "control", "test-token", limits=ScanLimits(stability_seconds=0))
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        app.state.manager.configure(str(tmp_path / "managed"))
        source = app.state.manager.store.library.inbox
        doc = capture(app.state.manager.store, source, "test.csv")
        trash(app.state.manager.store, source, doc)
        assert client.post("/api/trash/empty", json={"confirmed": True}).status_code == 401
        headers = {"Authorization": "Bearer test-token"}
        for body in ({}, {"confirmed": False}, {"confirmed": True}, {"confirmed": True, "scope": "everything"}):
            assert client.post("/api/trash/empty", headers=headers, json=body).status_code == 422
        response = client.post("/api/trash/empty", headers=headers, json={"confirmed": True, "scope": "documents"})
        assert response.status_code == 200, response.text
        assert response.json() == {"deleted": 1, "cleanup_pending": 0}


def test_empty_trash_empties_only_its_sections_trash(library):
    store, source = library
    receipt = capture(store, source, "receipt.csv")
    store.library_action(receipt["id"], receipt["current_hash"], "move", "Receipts")
    receipt = store.document(receipt["id"])
    other = capture(store, source, "other.csv", b"date,amount\n2026-09-25,99.00\n")
    trash(store, source, receipt)
    trash(store, source, other)
    assert store.folders("money")["counts"]["trash"] == 1 and store.folders("documents")["counts"]["trash"] == 1
    assert empty(store, "money") == {"deleted": 1, "cleanup_pending": 0}
    assert [doc["id"] for doc in store.documents(folder="trash")["items"]] == [other["id"]]
    assert empty(store, "money")["deleted"] == 0
    assert empty(store, "documents")["deleted"] == 1
    assert store.documents(folder="trash")["total"] == 0


# === Donation checks go with their document (specs/donate-from-viewer, spec "Retention") ======================================

def png(shade):
    buffer = io.BytesIO()
    Image.new("L", (40, 40), shade).save(buffer, "PNG")
    return buffer.getvalue()


def add_check(store, doc, record_id, built_from=None, status="checked", folder=True):
    """A donation check made by SQL, the way an upgraded library has them, with its page-image folder."""
    with store.connection() as db:
        check = db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,proposal_json,"
                           "answers_json,source_kind,status,created_at,updated_at,built_from) VALUES(?,?,'receipt',?,'receipt','run','v','{}','{}','scan',?,?,?,?)",
                           (doc["id"], doc["current_hash"], record_id, status, now(), now(), built_from)).lastrowid
    if folder:
        pages = store.root / "Donations" / "checks" / str(check)
        pages.mkdir(parents=True)
        (pages / "page-1.png").write_bytes(b"page")
    return check


def check_ids(store):
    with store.connection() as db:
        return [row[0] for row in db.execute("SELECT id FROM donation_checks ORDER BY id")]


def check_folder(store, check):
    return store.root / "Donations" / "checks" / str(check)


def queued(store):
    with store.connection() as db:
        return {row[0] for row in db.execute("SELECT relative_path FROM trash_cleanup")}


def test_moving_a_document_to_trash_deletes_its_checks_and_page_images_and_restore_brings_neither_back(library):
    store, source = library
    doc = capture(store, source, "a.csv")
    other = capture(store, source, "b.csv", b"date,amount\n2026-09-25,10.00\n")
    manual, built, kept = add_check(store, doc, 1), add_check(store, doc, 2, "review"), add_check(store, other, 3)
    with store.connection() as db:
        receipt = db.execute("INSERT INTO receipts(document_id,blob_hash,purchase_date,total_minor,currency,review_status,created_at,updated_at) "
                             "VALUES(?,?,'2026-09-24',2500,'USD','verified',?,?)", (doc["id"], doc["current_hash"], now(), now())).lastrowid
        db.execute("INSERT INTO review_events(record_type,record_id,previous_status,new_status,note,created_at,actor) "
                   "VALUES('receipt',?,'needs_review','verified','',?,'user')", (receipt, now()))
        db.execute("INSERT INTO record_corrections(record_type,record_id,field,value,previous,created_at) VALUES('receipt',?,'tip','1.00','0.00',?)", (receipt, now()))
        before = {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table}")] for table in ("receipts", "review_events", "record_corrections")}
    trash(store, source, doc)
    assert check_ids(store) == [kept]
    assert not check_folder(store, manual).exists() and not check_folder(store, built).exists() and check_folder(store, kept).exists()
    assert queued(store) == set()
    with store.connection() as db:
        assert {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table}")] for table in before} == before
    store.library_action(doc["id"], doc["current_hash"], "restore")
    assert check_ids(store) == [kept] and not check_folder(store, manual).exists() and not check_folder(store, built).exists()


def test_a_document_grouped_as_a_later_page_under_the_trashed_one_loses_its_check_too(library):
    from home_manager.documents.grouping import Groups
    store, source = library
    first, second, unrelated = (capture(store, source, f"{name}.png", png(shade)) for name, shade in (("first", 200), ("second", 150), ("third", 100)))
    Groups(store).create([first["id"], second["id"]])
    own, later, kept = add_check(store, first, 1), add_check(store, second, 2), add_check(store, unrelated, 3)
    trash(store, source, second)  # A later page trashed alone takes only its own check.
    assert check_ids(store) == [own, kept]
    later = add_check(store, second, 4)
    trash(store, source, first)
    assert check_ids(store) == [kept] and not check_folder(store, own).exists() and not check_folder(store, later).exists()


def test_a_folder_that_cannot_be_removed_stays_queued_and_the_next_open_removes_it(library, monkeypatch):
    store, source = library
    doc = capture(store, source, "held.csv")
    check = add_check(store, doc, 1)
    rmdir = Path.rmdir
    def held(self):
        if self == check_folder(store, check):
            raise OSError("held open")
        return rmdir(self)
    monkeypatch.setattr(Path, "rmdir", held)
    trash(store, source, doc)
    assert check_ids(store) == [] and queued(store) == {f"Donations/checks/{check}"}
    monkeypatch.setattr(Path, "rmdir", rmdir)
    root = store.root
    store.close()
    reopened = Store(root)
    try:
        assert not check_folder(reopened, check).exists() and queued(reopened) == set()
    finally:
        reopened.close()


def test_a_trash_action_leaves_other_queued_paths_for_the_next_open(library):
    store, source = library
    doc = capture(store, source, "queued.csv")
    add_check(store, doc, 1)
    run = store.root / "extracted" / ("b" * 32)
    run.mkdir(parents=True)
    (run / "preview.png").write_bytes(b"preview")
    with store.connection() as db:
        db.execute("INSERT INTO trash_cleanup VALUES(?,1)", (f"extracted/{run.name}",))
    trash(store, source, doc)
    assert run.exists() and queued(store) == {f"extracted/{run.name}"}
    root = store.root
    store.close()
    reopened = Store(root)
    try:
        assert not run.exists() and queued(reopened) == set()
    finally:
        reopened.close()


def test_empty_trash_removes_a_check_left_on_a_trashed_document_with_its_folder(library):
    store, source = library
    doc = capture(store, source, "left.csv")
    trash(store, source, doc)
    check = add_check(store, doc, 1, "review")  # Made by SQL after the Trash action, as a library upgraded with the document already in Trash has.
    assert empty(store) == {"deleted": 1, "cleanup_pending": 0}
    assert check_ids(store) == [] and not check_folder(store, check).exists() and queued(store) == set()


def test_cleanup_leaves_a_queued_check_folder_alone_when_a_live_check_has_its_id(library):
    store, source = library
    doc = capture(store, source, "live.csv")
    check = add_check(store, doc, 1)
    with store.connection() as db:
        db.execute("INSERT INTO trash_cleanup VALUES(?,1)", (f"Donations/checks/{check}",))
    assert cleanup(store) == 0
    assert check_folder(store, check).exists() and (check_folder(store, check) / "page-1.png").exists() and queued(store) == set()


def test_cleanup_refuses_every_donations_path_but_a_check_folder(library):
    store, _ = library
    exports = store.root / "Donations" / "exports"
    exports.mkdir(parents=True)
    zipped = exports / "donation-0123456789ab.zip"
    zipped.write_bytes(b"zip")
    other = store.root / "Donations" / "checks" / "notes"
    other.mkdir(parents=True)
    refused = {"Donations/exports/donation-0123456789ab.zip": 0, "Donations/exports": 1, "Donations/checks": 1, "Donations/checks/notes": 1, "Donations/checks/1/page-1.png": 0,
               "Donations/checks/../exports": 1, "Donations": 1}
    with store.connection() as db:
        db.executemany("INSERT INTO trash_cleanup VALUES(?,?)", list(refused.items()))
    assert cleanup(store) == len(refused)
    assert zipped.exists() and other.exists() and queued(store) == set(refused)


def test_a_check_folder_with_no_row_is_removed_when_the_store_opens_and_a_live_checks_stays(library):
    store, source = library
    doc = capture(store, source, "orphan.csv")
    live = add_check(store, doc, 1)
    orphan = check_folder(store, live + 5)
    orphan.mkdir(parents=True)
    (orphan / "page-1.png").write_bytes(b"page")
    named = store.root / "Donations" / "checks" / "notes"
    named.mkdir()
    root = store.root
    store.close()
    reopened = Store(root)
    try:
        assert not orphan.exists() and check_folder(reopened, live).exists() and named.exists() and queued(reopened) == set()
    finally:
        reopened.close()
