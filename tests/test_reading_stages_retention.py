"""Raw replies and stage records stay in their run folder (specs/reading-stages: SC-13, SC-17, FR-19, the Invariants' retention rules, OD-2, D5, G6).

A reading's kept replies and its stage record are files directly inside `extracted/<run_id>/`. This file proves where they are not and when they go, with the
real services on synthetic libraries and the model doubles:
- SC-13: the database holds none of them; a backup and a `.hmshare` hold only `extracted/<run_id>/preview.png` of that folder; a family push sends the database
  copy and the sealed originals the records cite (the same set as before the feature: tests/reading_stages_data/ch5.json `family_push`) and no run-folder file;
  Move to Trash and Empty trash remove the whole run folder and leave the control document's folder byte-unchanged.
- SC-17: a library restored from a backup, or opened from a `.hmshare`, has no reply or record; its readings open, cite, search and extract as the source's do.

A file leaving the run folder would be a leak: no `src/` change is made here (plan SL-08); such a finding goes to the orchestrator.
"""

import contextlib
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import sqlite3
import tarfile
import zipfile

import pytest

import donate_raw_replies_fixtures as drf
from home_manager.app.family_sync import BLOB_MAGIC, SNAPSHOT_MAGIC, _open, cited_blobs, seal_blob, seal_copy
from home_manager.app.manager import Manager
from home_manager.app.profiles import decode_key
from home_manager.core.jobs import Work
from home_manager.documents import reading_stages
from home_manager.documents.extraction import ExtractionService
from home_manager.documents.layout_context import citation_lines, saved_lines, viewer_context
from home_manager.documents.pdf_reader import read_result
from home_manager.library import text_index
from home_manager.library.backup import BackupService, restore_backup
from home_manager.library.scanner import ScanLimits
from home_manager.library.share import DecryptingReader, export_share, open_share
from home_manager.library.trash import empty
from reading_format_fixtures import INPUT_FILES
from receipt_review_fixtures import check_unconfirmed_receipts
import reading_stages_fixtures as rsf
import statement_account_fixtures as sf
import table_engine_generator as statement_gen
import test_table_engine_generator as statement_record
import test_table_engine_record as statement_engine_record

DATA = Path(__file__).resolve().parent / "reading_stages_data"
CH5_FAMILY = json.loads((DATA / "ch5.json").read_text(encoding="utf-8"))["family_push"]
PASSPHRASE = "correct horse battery staple"
REPLIES = rsf.replies()
RAW = "ZQX-RAW-PH1"
REPLY = "raw-reply-page-1-main.txt"
RECORD = reading_stages.RECORD_FILE
OWN = reading_stages.OWN_FILE


@pytest.fixture
def base():
    return rsf.baseline()


def tp1_stub(lines):
    """The statement-grade reasoning replies of TP-1 (case 0 of the statement generator), by schema: the engine-record tests' stub (`record_spec` of the case, `replies` of it) over the reading's lines."""
    return statement_engine_record.replies(statement_record.record_spec(statement_gen.layout(0)))(lines)


class Source:
    """A synthetic library holding PH-1 (read with R-MAIN, so a reply and a record are kept; Recorded, so its original is cited) and TP-1 (read: a record, no reply; Recorded
    with the statement-grade stub unless `record_pdf` is False, which a test that counts the originals the library cites asks for)."""

    def __init__(self, base, model, root, store, record_pdf=True):
        self.base, self.model, self.root, self.store = base, model, root, store
        self.photo = base.add_document(store, "ph1.png", INPUT_FILES["receipt.png"])
        self.photo_run, self.service = base.read(store, model, self.photo, raw=[REPLIES["R-MAIN"]])
        self.photo_record, _ = base.record(store, model, self.service, self.photo, self.photo_run, rsf.ph1_reasoning_stub())
        path = root / "tp1.pdf"
        # TP-1 as the engine-record tests print it: case 0 of the statement generator with the `$` footer every native page has, so its Record can resolve a currency and publish.
        rsf.make_pdf(path, statement_record.with_dollar_footer(statement_gen.layout(0).pages))
        self.pdf = base.add_document(store, "tp1.pdf", path)
        self.pdf_run, _ = base.read(store, model, self.pdf)
        self.pdf_record = None
        if record_pdf:
            self.pdf_record, _ = base.record(store, model, self.service, self.pdf, self.pdf_run, tp1_stub(sf.reading_lines(read_result(self.service.get(self.pdf_run)["result"]))))

    def run_folder(self, run_id):
        return self.store.root / "extracted" / run_id

    def runs(self):
        return {"photo": self.photo_run, "pdf": self.pdf_run}


@contextlib.contextmanager
def source(base, model):
    with base.library() as (store, root):
        found = Source(base, model, root, store)
        # The premise of every test below: the source does hold what must not leave its run folder.
        assert found.service.get(found.photo_run)["status"] == "succeeded" and found.service.get(found.pdf_run)["status"] == "succeeded"
        assert found.photo_record["status"] == "succeeded" and found.pdf_record["status"] == "succeeded"
        assert files(found.run_folder(found.photo_run)) >= {REPLY, RECORD} and RECORD in files(found.run_folder(found.pdf_run))
        assert [item["bytes"] for item in reading_stages.raw_replies(store, found.photo_run)] == [REPLIES["R-MAIN"].encode("utf-8")]
        assert reading_stages.record(store, found.photo_run) is not None and reading_stages.record(store, found.pdf_run) is not None
        yield found


def files(folder):
    return {path.name for path in folder.iterdir() if path.is_file()}


def tree(folder):
    """Every file under `folder`, relative, with the SHA-256 of its bytes."""
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.rglob("*")) if path.is_file()}


def reply_or_record_files(folder):
    """The files under `folder` named like a kept reply or a stage record (the names the keeper writes, `.pending` leftovers too)."""
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() and OWN.fullmatch(path.name))


def holding(folder, *needles):
    """The files under `folder` whose bytes hold any of `needles`."""
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            if any(needle.encode("utf-8") in data for needle in needles):
                found.append(path.relative_to(folder).as_posix())
    return found


def database_values(path):
    """Every TEXT and BLOB value of every ordinary table of the database file `path`, as text, by table (SC-13.1)."""
    db = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
    try:
        found = {}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            values = []
            try:
                for row in db.execute(f'SELECT * FROM "{table}"'):
                    values += [value.decode("utf-8", "replace") if isinstance(value, bytes) else value for value in row if isinstance(value, (str, bytes))]
            except sqlite3.Error:  # a virtual table that cannot be read whole: its shadow tables are ordinary tables and are read
                continue
            found[table] = "\n".join(values)
        return found
    finally:
        db.close()


def record_strings(store, run_id):
    """The record's own version strings that no other column of the library names, the 'unique version strings' of SC-13.1: the new stages' (not the five saved-reading constants)."""
    found = reading_stages.record(store, run_id)
    versions = {stage["version"] for page in found["pages"] for stage in page["stages"] if stage["name"] in ("format_parser", "converter", "handoff") and stage.get("version")}
    assert versions, "the record names a version string for the new stages"
    return sorted(versions)


def reading_view(found, store, service, run_id):
    """What SC-17.3 compares: the `get` row, the saved lines, the citation lines, the viewer context (a PDF's), the search hits of a word of the reading, the stage record and replies."""
    with store.connection() as db:
        value = json.loads(db.execute("SELECT result_json FROM parse_runs WHERE id=?", (run_id,)).fetchone()[0])
    evidence = read_result(value)
    row = service.get(run_id)
    word = "ZQX LINE PH1" if run_id == found.photo_run else "Statement"
    return {"get": rsf.strip_run(row), "saved_lines": saved_lines(value), "citation_lines": [line.model_dump() for line in citation_lines(evidence)],
            "viewer_context": viewer_context(evidence) if hasattr(evidence, "pages") else None, "search": text_index.search(store, word)}


def recorded(base, model, store, service, doc, run_id):
    """Record the reading as the source library did (stub by schema): the stripped run, the evidence links, the ledger rows and the request bodies."""
    reset_requests(model)
    stub = rsf.ph1_reasoning_stub() if doc["relative_path"].endswith("ph1.png") else tp1_stub(sf.reading_lines(read_result(service.get(run_id)["result"])))
    extraction, requests = base.record(store, model, service, doc, run_id, stub, force=True)
    record = base.plain(base.capture_record(store, extraction, requests))
    check_unconfirmed_receipts(record["ledger"]["receipts"])
    return record


def reset_requests(model):
    model["requests"].clear()


# --- SC-13.1: the database ---------------------------------------------------------------------------------------------------------------------------

def test_sc13_1_the_database_holds_no_reply_no_record_and_none_of_the_records_version_strings(base, local_model):
    with source(base, local_model) as found:
        store = found.store
        # The files are where they should be, so the scans below look at something.
        assert holding(found.run_folder(found.photo_run), RAW) == [REPLY]
        needles = [RAW, REPLY, RECORD, "stage-record", "raw-reply", *record_strings(store, found.photo_run), *record_strings(store, found.pdf_run)]
        tables = database_values(store.db_path)
        for needle in needles:
            assert not [table for table, text in tables.items() if needle in text], f"{needle!r} is in a table of the database"
        # Nowhere in the library but the run folders' own files: not the database, not an original, not a Library file, not a `page-N/` folder.
        assert holding(store.root, RAW) == [f"extracted/{found.photo_run}/{REPLY}"]
        assert reply_or_record_files(store.root) == sorted([f"extracted/{found.photo_run}/{REPLY}", f"extracted/{found.photo_run}/{RECORD}", f"extracted/{found.pdf_run}/{RECORD}"])
        # The raw bytes of the database and its log too (a value in a free page or the write-ahead log would show here).
        for path in [store.db_path, store.db_path.with_name(store.db_path.name + "-wal")]:
            if path.exists():
                data = path.read_bytes()
                assert RAW.encode() not in data and RECORD.encode() not in data and b"raw-reply-page" not in data, path.name
        # `parse_runs` and `result_json` carry the reading and nothing of the stages (C-OUTSIDE).
        with store.connection() as db:
            columns = [row[1] for row in db.execute("PRAGMA table_info(parse_runs)")]
            assert not [name for name in columns if "stage" in name or "raw" in name or "record" in name], columns
            payloads = [row[0] for row in db.execute("SELECT result_json FROM parse_runs WHERE result_json IS NOT NULL")]
        assert payloads and not [text for text in payloads if RAW in text or '"raw_reply"' in text or '"stages"' in text]


# --- SC-13.2: a backup -------------------------------------------------------------------------------------------------------------------------------

def make_backup(store, root):
    destination = root / "backups"
    destination.mkdir()
    service = BackupService(store)
    service.run(service.begin(destination), destination, Work.detached())
    [folder] = [path for path in destination.iterdir() if path.is_dir()]
    return folder


def extracted_entries(manifest):
    return sorted(item["path"] for item in manifest["files"] if item["path"].startswith("extracted/"))


def check_backup(found, folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    # Only previews, and the photo's preview is one of them: so the list is the whole of what a run folder gives a backup.
    assert extracted_entries(manifest) == [f"extracted/{found.photo_run}/preview.png"]
    assert all(PurePosixPath(item["path"]).name not in (REPLY, RECORD) for item in manifest["files"])
    assert reply_or_record_files(folder) == [] and holding(folder, RAW, "raw-reply-page", "stage-record") == []
    # The database snapshot in it holds none of them either.
    assert not [table for table, text in database_values(folder / "inventory.sqlite3").items() if RAW in text or REPLY in text or RECORD in text]


def test_sc13_2_a_backup_holds_only_the_preview_of_the_run_folder(base, local_model):
    with source(base, local_model) as found:
        folder = make_backup(found.store, found.root)
        check_backup(found, folder)
        # The source is untouched: its reply and record are still there.
        assert (found.run_folder(found.photo_run) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        assert reading_stages.record(found.store, found.photo_run) is not None


def test_sc13_2_the_check_sees_a_backup_that_carries_a_reply(base, local_model, monkeypatch):
    """The same check against a backup that does copy a run folder's reply (a planted leak): it fails, so a pass above is not vacuous."""
    real = BackupService.write

    def leaking(self, staging, backup_id, work):
        manifest = real(self, staging, backup_id, work)
        target = staging / "extracted" / found.photo_run / REPLY
        data = (found.run_folder(found.photo_run) / REPLY).read_bytes()
        target.write_bytes(data)
        manifest["files"].append({"path": f"extracted/{found.photo_run}/{REPLY}", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "kind": "preview"})
        return manifest

    with source(base, local_model) as found:
        monkeypatch.setattr(BackupService, "write", leaking)
        folder = make_backup(found.store, found.root)
        with pytest.raises(AssertionError):
            check_backup(found, folder)
        assert (folder / "extracted" / found.photo_run / REPLY).is_file() and holding(folder, RAW) == [f"extracted/{found.photo_run}/{REPLY}"]


# --- SC-13.3: a share --------------------------------------------------------------------------------------------------------------------------------

def share_entries(share, passphrase=PASSPHRASE):
    """(the entry names of a `.hmshare`, the entry bytes by name): decrypted and read without writing anything."""
    names, data = [], {}
    with open(share, "rb") as raw, tarfile.open(fileobj=DecryptingReader(raw, passphrase), mode="r|") as archive:
        for entry in archive:
            names.append(entry.name)
            data[entry.name] = archive.extractfile(entry).read()
    return names, data


def make_share(store, root):
    outbox = root / "outbox"
    outbox.mkdir()
    result = export_share(store, outbox, PASSPHRASE, "Synthetic library")
    return Path(result["path"])


def test_sc13_3_a_share_holds_only_the_preview_of_the_run_folder(base, local_model):
    with source(base, local_model) as found:
        share = make_share(found.store, found.root)
        raw_bytes = share.read_bytes()
        assert RAW.encode() not in raw_bytes and REPLY.encode() not in raw_bytes  # sealed: nothing readable in the file itself
        names, data = share_entries(share)
        assert sorted(name for name in names if name.startswith("extracted/")) == [f"extracted/{found.photo_run}/preview.png"]
        assert not [name for name in names if OWN.fullmatch(PurePosixPath(name).name)]
        assert not [name for name, content in data.items() if RAW.encode() in content or b"raw-reply-page" in content or RECORD.encode() in content]
        # The same decrypted database holds none.
        database = found.root / "share-database.sqlite3"
        database.write_bytes(data["inventory.sqlite3"])
        assert not [table for table, text in database_values(database).items() if RAW in text or REPLY in text or RECORD in text]
        # What opening it gives: no file of the run folder's own kind anywhere in the new library.
        target = found.root / "opened"
        open_share(share, PASSPHRASE, target)
        assert reply_or_record_files(target) == [] and holding(target, RAW, "raw-reply-page", "stage-record") == []
        assert sorted(path.relative_to(target).as_posix() for path in (target / "extracted").rglob("*") if path.is_file()) == [f"extracted/{found.photo_run}/preview.png"]


# --- SC-13.4: a family copy --------------------------------------------------------------------------------------------------------------------------

def read_sealed(path, key, magic):
    """The decrypted bytes (header line included) of a sealed copy or document."""
    raw, reader, header = _open(path, key=key, magic=magic, noun="family")
    try:
        return header, reader.read()
    finally:
        raw.close()


def test_sc13_4_a_family_push_sends_the_database_copy_and_the_cited_originals_and_no_run_folder_file(base, local_model, tmp_path):
    mom = Manager(tmp_path / "mom-pc", ScanLimits(stability_seconds=0), hub_port=0, hub_loopback=True)
    dad = Manager(tmp_path / "dad-pc", ScanLimits(stability_seconds=0))
    try:
        mom.configure(str(tmp_path / "mom-lib"))
        profile = mom.create_family("The Smiths", str(tmp_path / "family"), ["Dad", "Kid"])
        folder = mom.family_for(profile["id"])[0]
        dad_id = folder.data["members"][0]["member_id"]
        (tmp_path / "invites").mkdir()
        invite = mom.invite_member(profile["id"], dad_id, str(tmp_path / "invites"), PASSPHRASE)["path"]
        dad.configure(str(tmp_path / "dad-lib"))
        base.add_document(dad.store, "dad.csv", b"dad,amount\n")
        dad.join_family(invite, PASSPHRASE)
        dad.future.result(timeout=30)
        (tmp_path / "scratch").mkdir()
        found = Source(base, local_model, tmp_path / "scratch", dad.store, record_pdf=False)  # TP-1 stays unrecorded: the cited originals are CH-5's oracle (PH-1's alone)
        run_folder = found.run_folder(found.photo_run)
        assert files(run_folder) >= {REPLY, RECORD} and holding(dad.store.root, RAW) == [f"extracted/{found.photo_run}/{REPLY}"]
        # The push: Dad's copy and the documents it cites.
        cited = cited_blobs(dad.store)
        dad.start_family_publish()
        dad.future.result(timeout=60)
        link = dad.profiles.get(dad.profile["id"])["family"]
        assert link["hub_state"] == "ok" and link["documents_due"] is False, link["hub_error"]
        # The set of sealed original blobs is the one the same push sent before the feature (CH-5, `family_push`): PH-1's original, and what the hub holds is exactly it.
        assert CH5_FAMILY["cited_blobs"] == [CH5_FAMILY["original_hash"]] == CH5_FAMILY["held_by_the_hub"]
        assert found.photo["current_hash"] == CH5_FAMILY["original_hash"]  # the same original bytes, so the same hash
        assert cited == [found.photo["current_hash"]], cited
        blobs = sorted(path for path in (folder.root / "blobs").rglob("*") if path.is_file())
        assert [path.name.split(".")[0] for path in blobs] == [CH5_FAMILY["original_hash"]]
        assert folder.missing_blobs(cited) == []
        key = decode_key(link["key"])
        # What the family computer holds: the sealed original (the photo's bytes), the member's database copy, views built from it. No kept file of a run folder.
        header, original = read_sealed(blobs[0], key, BLOB_MAGIC)
        assert header["hash"] == CH5_FAMILY["original_hash"] and original == INPUT_FILES["receipt.png"].read_bytes()
        assert RAW.encode() not in original
        assert reply_or_record_files(folder.root) == [] and holding(folder.root, RAW, "raw-reply-page", "stage-record") == []
        member_copy = folder.members_dir / f"{dad_id}.sqlite3"
        assert member_copy.is_file() and not [table for table, text in database_values(member_copy).items() if RAW in text or REPLY in text or RECORD in text]
        # The sealed copy and the sealed original as Dad's computer makes them: decrypted, they hold no reply and no record file.
        sealed = tmp_path / "copy.hmfamily"
        seal_copy(dad.store, link, sealed, 99, "Dad")
        header, copy = read_sealed(sealed, key, SNAPSHOT_MAGIC)
        assert RAW.encode() not in copy and RECORD.encode() not in copy and b"raw-reply-page" not in copy
        document = tmp_path / "document.hmfamily"
        seal_blob(dad.store, link, found.photo["current_hash"], document)
        _, original = read_sealed(document, key, BLOB_MAGIC)
        assert original == INPUT_FILES["receipt.png"].read_bytes()
        # The reading in Dad's library is untouched by all of it.
        assert (run_folder / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
    finally:
        mom.close()
        dad.close()


# --- SC-13.5: Trash ----------------------------------------------------------------------------------------------------------------------------------

def test_sc13_5_emptying_trash_removes_the_whole_run_folder_and_leaves_the_other_documents_folder_alone(base, local_model):
    with source(base, local_model) as found:
        store = found.store
        photo_folder, control_folder = found.run_folder(found.photo_run), found.run_folder(found.pdf_run)
        control = tree(control_folder)
        assert {REPLY, RECORD, "result.json"} <= set(files(photo_folder)) and RECORD in control
        store.library_action(found.photo["id"], found.photo["current_hash"], "trash")
        assert (photo_folder / REPLY).is_file()  # Trash keeps the reading until it is emptied (restore brings it back).
        assert empty(store) == {"deleted": 1, "cleanup_pending": 0}
        assert not photo_folder.exists()
        assert not holding(store.root, RAW) and reply_or_record_files(store.root / "extracted") == [f"{found.pdf_run}/{RECORD}"]
        with store.connection() as db:
            assert db.execute("SELECT count(*) FROM parse_runs WHERE id=?", (found.photo_run,)).fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM trash_cleanup").fetchone()[0] == 0
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not [table for table, text in database_values(store.db_path).items() if RAW in text]
        # The control document's folder is byte-unchanged and its reading still loads with its record.
        assert tree(control_folder) == control
        assert reading_stages.record(store, found.pdf_run) is not None and found.service.get(found.pdf_run)["status"] == "succeeded"


def test_sc13_5_v1_a_run_folder_that_cannot_be_removed_keeps_its_files_queued_and_the_next_cleanup_removes_them(base, local_model, monkeypatch):
    """The existing retry (tests/test_trash.py): the reply goes with the folder when the removal finally succeeds, never earlier and never left behind."""
    from home_manager.library import trash
    with source(base, local_model) as found:
        store, folder = found.store, found.run_folder(found.photo_run)
        store.library_action(found.photo["id"], found.photo["current_hash"], "trash")
        real = Path.unlink

        def refuse(path, *args, **options):
            if path.name == REPLY:
                raise PermissionError("in use")
            return real(path, *args, **options)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", refuse)
            assert empty(store) == {"deleted": 1, "cleanup_pending": 1}
        assert (folder / REPLY).is_file()  # Still queued, not forgotten
        with store.connection() as db:
            assert db.execute("SELECT relative_path FROM trash_cleanup").fetchall()[0][0] == f"extracted/{found.photo_run}"
        assert trash.cleanup(store) == 0
        assert not folder.exists()


# --- SC-17: a restored library behaves as pre-feature ------------------------------------------------------------------------------------------------

def open_library(root, name, library):
    manager = Manager(root / name, ScanLimits(stability_seconds=0))
    manager.configure(str(library))
    return manager


def check_restored(model, found, restored_root, manager):
    """SC-17.2 and .3: no reply or record under `extracted/`, `stages.record` "none" and `raw_replies` [], and the readings equal the source's."""
    store, service = manager.store, manager.receipts
    assert reply_or_record_files(restored_root) == [] and holding(restored_root, RAW, "raw-reply-page", "stage-record") == []
    for kind, run_id in found.runs().items():
        assert reading_stages.record(store, run_id) is None, kind
        assert reading_stages.raw_replies(store, run_id) == [], kind
        assert not (restored_root / "extracted" / run_id / REPLY).exists() and not (restored_root / "extracted" / run_id / RECORD).exists()
        now_view, then_view = reading_view(found, store, service, run_id), reading_view(found, found.store, found.service, run_id)
        assert now_view == then_view, kind
    # Only the photo's preview was carried (a PDF has none); its bytes are the source's.
    assert sorted(path.relative_to(restored_root).as_posix() for path in (restored_root / "extracted").rglob("*") if path.is_file()) == [f"extracted/{found.photo_run}/preview.png"]
    assert (restored_root / "extracted" / found.photo_run / "preview.png").read_bytes() == (found.run_folder(found.photo_run) / "preview.png").read_bytes()
    # The extraction run the source library recorded came with the database: the same run in both.
    for record_id in (found.photo_record["id"], found.pdf_record["id"]):
        stored = [rsf.strip_run(ExtractionService(library, svc).get(record_id)) for library, svc in ((store, service), (found.store, found.service))]
        assert stored[0] == stored[1] and stored[0]["status"] == "succeeded"
    # Extract: the same Record, from the same reading, in both libraries, gives the same recorded fields, ledger rows and request bodies. TP-1 (a PDF) is recorded with the
    # statement-grade stub, so its Record succeeds in the restored or opened library as in the source: its fields and ledger are compared, not just its failure.
    for doc, kind in ((found.photo, "photo"), (found.pdf, "pdf")):
        now_record = recorded(found.base, model, store, service, doc, found.runs()[kind])
        assert now_record == recorded(found.base, model, found.store, found.service, doc, found.runs()[kind]), kind
        assert now_record["run"]["status"] == "succeeded" and now_record["run"]["result"], kind
        assert now_record["ledger"].get("transactions" if kind == "pdf" else "receipts"), kind
        assert now_record["run"]["publication"]["status"] != "blocked", kind
    # Opening the library and the first extraction have not written a file of the run folder's own kind either.
    assert reply_or_record_files(restored_root) == []


def check_source_untouched(found):
    assert (found.run_folder(found.photo_run) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
    assert reading_stages.record(found.store, found.photo_run) is not None and reading_stages.record(found.store, found.pdf_run) is not None
    assert [item["bytes"] for item in reading_stages.raw_replies(found.store, found.photo_run)] == [REPLIES["R-MAIN"].encode("utf-8")]


def test_sc17_a_library_restored_from_a_backup_has_no_reply_and_no_record_and_reads_as_before(base, local_model):
    with source(base, local_model) as found:
        folder = make_backup(found.store, found.root)
        restored = found.root / "restored"
        restore_backup(folder, restored)
        manager = open_library(found.root, "restored-pc", restored)
        try:
            check_restored(local_model, found, restored, manager)
        finally:
            manager.close()
        check_source_untouched(found)


def test_sc17_4_a_library_opened_from_a_share_has_no_reply_and_no_record_and_reads_as_before(base, local_model):
    with source(base, local_model) as found:
        share = make_share(found.store, found.root)
        opened = found.root / "opened"
        open_share(share, PASSPHRASE, opened)
        manager = open_library(found.root, "shared-pc", opened)
        try:
            check_restored(local_model, found, opened, manager)
        finally:
            manager.close()
        check_source_untouched(found)


# --- SC-15 (specs/donate-raw-replies): a saved donation file changes none of the above -----------------------------------------------------------------------
# A library that keeps replies, has a finished check of each reading and holds a saved donation zip that carries both replies: its backup, its `.hmshare` and a family push
# hold no reply file, no reply bytes and nothing from `Donations/`. Synthetic libraries only; no `src/` change is made here (plan SL-06): a failure is a finding.

def reply_bytes(data):
    """The reply markers in `data`, also inside a zip it is (every member opened)."""
    found = set(drf.leaks(data))
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as zipped:
            for name in zipped.namelist():
                found |= set(drf.leaks(zipped.read(name))) | ({"raw-replies/"} if "/raw-replies/" in name else set())
    return sorted(found)


class Donated:
    """The SC-15 state of one library: FX-PH (marker PH-1) and FX-MX (marker MX-1) recorded, a finished check of each, one saved zip carrying both replies."""

    MARKERS = [drf.marker("PH"), drf.marker("MX")]

    def __init__(self, manager, model):
        self.manager = manager
        self.photo = drf.fx_ph(manager, model)
        self.mixed = drf.fx_mx(manager, model)
        checks = [drf.hand_check(manager, found["record_id"]) for found in (self.photo, self.mixed)]
        self.exported, self.zip_path = drf.export_zip(manager, checks)
        # The premise (C-ZIP first), so that every search below is not vacuous: the saved zip does carry both replies, the run folders keep them, and the donation file is in `Donations/`.
        bundle = drf.read_zip(self.zip_path)
        replies = {name: data for name, data in bundle.members.items() if "/raw-replies/" in name}
        assert sorted(drf.leaks(b"".join(replies.values()))) == sorted(self.MARKERS) and len(replies) == 2, sorted(replies)
        assert self.exported["with_reading"] == 2
        assert self.zip_path.is_file() and self.zip_path.is_relative_to(self.donations_root)
        for found, marker in ((self.photo, self.MARKERS[0]), (self.mixed, self.MARKERS[1])):
            kept = [path for path in found["folder"].iterdir() if OWN.fullmatch(path.name) and path.name.startswith("raw-reply-")]
            assert kept and any(marker.encode() in path.read_bytes() for path in kept), found["folder"]
        # The zip is deflated, so its own bytes do not show a marker: a search opens any zip it meets (`reply_bytes`), and the zip is also found by its name and its SHA-256.
        self.zip_files = [path for path in sorted(self.donations_root.rglob("*")) if path.is_file()]
        assert self.zip_path in self.zip_files and hashlib.sha256(self.zip_path.read_bytes()).hexdigest() in self.donation_hashes and drf.leaks(self.zip_path.read_bytes()) == [] and reply_bytes(self.zip_path.read_bytes())
        assert not [path for path in self.zip_files if path != self.zip_path and reply_bytes(path.read_bytes())]  # the check folders hold no reply of their own: only the zip does

    @property
    def donations_root(self):
        return self.manager.store.root / "Donations"

    @property
    def donation_hashes(self):
        """The SHA-256 of every file under `Donations/` (the saved zip, every check's own files) that the library does not also keep outside it: a check's page image is the
        library's own preview or original, which a backup, a share and a copy do carry."""
        elsewhere = {hashlib.sha256(path.read_bytes()).hexdigest() for path in self.manager.store.root.rglob("*") if path.is_file() and path not in self.zip_files}
        return {hashlib.sha256(path.read_bytes()).hexdigest() for path in self.zip_files} - elsewhere

    @property
    def originals(self):
        return sorted(self.manager.store.document(found["doc_id"])["current_hash"] for found in (self.photo, self.mixed))

    def problems(self, names, blobs):
        """What a backup, a share or a family copy must not hold, found in `names` (its entry names) and `blobs` ({entry name: bytes}). Empty means clean."""
        found = []
        for name in names:
            parts = PurePosixPath(name.replace("\\", "/")).parts
            if "Donations" in parts or OWN.fullmatch(parts[-1]) or parts[-1].startswith("raw-reply-"):
                found.append(f"entry {name}")
        for name, data in blobs.items():
            if reply_bytes(data) or any(item.encode() in data for item in ("raw-replies/", "raw-reply-page")):
                found.append(f"reply bytes in {name}")
            if hashlib.sha256(data).hexdigest() in self.donation_hashes:
                found.append(f"a file of Donations/ in {name}")
        return found


@contextlib.contextmanager
def donated(tmp_path, model):
    with drf.library(tmp_path / "sc15", model) as manager:
        yield Donated(manager, model)


def folder_blobs(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(Path(folder).rglob("*")) if path.is_file()}


def check_backup_of_donated(found, folder):
    """SC-15.1 over an unpacked backup `folder`."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert found.problems([item["path"] for item in manifest["files"]], {}) == []
    assert not [item["path"] for item in manifest["files"] if item["path"].startswith("Donations")]
    # The only files of the run folders that a backup holds are their previews.
    assert sorted(item["path"] for item in manifest["files"] if item["path"].startswith("extracted/")) == sorted(
        f"extracted/{item['parse_run_id']}/preview.png" for item in (found.photo, found.mixed) if (item["folder"] / "preview.png").is_file())
    blobs = folder_blobs(folder)
    assert found.problems(blobs, blobs) == []
    assert drf.tree_leaks(folder) == {}
    # The database snapshot in it holds no marker either, and no reply file name.
    assert drf.leaks(database_values(folder / "inventory.sqlite3")) == []


def test_sc15_1_a_backup_holds_no_reply_and_nothing_from_donations_even_with_a_saved_donation_file(local_model, tmp_path):
    with donated(tmp_path, local_model) as found:
        before = drf.tree(found.manager.store.root / "extracted")
        folder = make_backup(found.manager.store, tmp_path / "sc15")
        check_backup_of_donated(found, folder)
        assert drf.tree(found.manager.store.root / "extracted") == before and found.zip_path.is_file()  # the source is untouched


def test_sc15_2_a_share_holds_no_reply_and_nothing_from_donations_even_with_a_saved_donation_file(local_model, tmp_path):
    with donated(tmp_path, local_model) as found:
        share = make_share(found.manager.store, tmp_path / "sc15")
        sealed = share.read_bytes()
        assert drf.leaks(sealed) == [] and b"raw-reply-page" not in sealed and b"Donations" not in sealed  # sealed: nothing readable in the file itself
        names, data = share_entries(share)
        assert found.problems(names, data) == []
        assert not [name for name in names if name.startswith("Donations")]
        assert sorted(name for name in names if name.startswith("extracted/")) == sorted(
            f"extracted/{item['parse_run_id']}/preview.png" for item in (found.photo, found.mixed) if (item["folder"] / "preview.png").is_file())
        database = tmp_path / "share-database.sqlite3"
        database.write_bytes(data["inventory.sqlite3"])
        assert drf.leaks(database_values(database)) == []
        # Opened, the new library holds nothing either (a reading made later is a new one).
        target = tmp_path / "opened"
        open_share(share, PASSPHRASE, target)
        assert reply_or_record_files(target) == [] and not (target / "Donations").exists() and drf.tree_leaks(target) == {}


def test_sc15_3_a_family_push_sends_no_reply_and_nothing_from_donations_even_with_a_saved_donation_file(local_model, tmp_path):
    mom = Manager(tmp_path / "mom-pc", ScanLimits(stability_seconds=0), hub_port=0, hub_loopback=True)
    dad = Manager(tmp_path / "dad-pc", ScanLimits(stability_seconds=0))
    try:
        mom.configure(str(tmp_path / "mom-lib"))
        profile = mom.create_family("The Smiths", str(tmp_path / "family"), ["Dad", "Kid"])
        folder = mom.family_for(profile["id"])[0]
        dad_id = folder.data["members"][0]["member_id"]
        (tmp_path / "invites").mkdir()
        invite = mom.invite_member(profile["id"], dad_id, str(tmp_path / "invites"), PASSPHRASE)["path"]
        dad.configure(str(tmp_path / "dad-lib"))
        drf.df._models(dad, local_model)
        found = Donated(dad, local_model)
        dad.join_family(invite, PASSPHRASE)
        dad.future.result(timeout=30)
        cited = cited_blobs(dad.store)
        dad.start_family_publish()
        dad.future.result(timeout=60)
        link = dad.profiles.get(dad.profile["id"])["family"]
        assert link["hub_state"] == "ok" and link["documents_due"] is False, link["hub_error"]
        # The payload set is the one the same push sends without a donation file (CH-5 `family_push`, reading-stages): the sealed originals the records cite, and nothing else of a run folder.
        assert len(CH5_FAMILY["cited_blobs"]) == 1 and CH5_FAMILY["cited_blobs"] == CH5_FAMILY["held_by_the_hub"]
        assert cited == found.originals and len(set(cited)) == 2
        blobs = sorted(path for path in (folder.root / "blobs").rglob("*") if path.is_file())
        assert sorted(path.name.split(".")[0] for path in blobs) == found.originals and folder.missing_blobs(cited) == []
        key = decode_key(link["key"])
        payloads = {path.name: read_sealed(path, key, BLOB_MAGIC)[1] for path in blobs}
        sealed = tmp_path / "copy.hmfamily"
        seal_copy(dad.store, link, sealed, 99, "Dad")
        payloads["copy"] = read_sealed(sealed, key, SNAPSHOT_MAGIC)[1]
        for blob in cited:
            document = tmp_path / f"document-{blob[:8]}.hmfamily"
            seal_blob(dad.store, link, blob, document)
            payloads[document.name] = read_sealed(document, key, BLOB_MAGIC)[1]
        member_copy = folder.members_dir / f"{dad_id}.sqlite3"
        assert member_copy.is_file() and drf.leaks(database_values(member_copy)) == []
        everything = folder_blobs(folder.root)
        assert found.problems(list(everything), {**everything, **payloads}) == []
        assert reply_or_record_files(folder.root) == [] and drf.tree_leaks(folder.root) == {}
        assert not [path for path in folder.root.rglob("*") if "Donations" in path.parts]
        # Dad's library is untouched by all of it: the replies and the saved donation file are still his.
        assert found.zip_path.is_file() and reply_bytes(found.zip_path.read_bytes())
    finally:
        mom.close()
        dad.close()


def test_sc15_4_the_database_holds_no_reply_after_the_export(local_model, tmp_path):
    with donated(tmp_path, local_model) as found:
        assert drf.database_leaks(found.manager) == {}
        assert drf.database_leaks(found.manager, found.MARKERS) == {}
        # The export is recorded (donation_checks.exported_in), so the check ran on a database that does know of it.
        with found.manager.store.connection() as db:
            assert db.execute("SELECT COUNT(*) FROM donation_checks WHERE exported_in IS NOT NULL").fetchone()[0] == 2


def test_sc15_5_the_check_sees_a_backup_that_carries_a_reply_or_a_donation_file(local_model, tmp_path, monkeypatch):
    """The checks of SC-15.1 against a backup that does copy a reply, or the saved donation file (planted leaks): each fails, so a pass above is not vacuous."""
    real = BackupService.write
    plant = {}

    def leaking(self, staging, backup_id, work):
        manifest = real(self, staging, backup_id, work)
        for relative, source_path in plant["copies"].items():
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            data = source_path.read_bytes()
            target.write_bytes(data)
            manifest["files"].append({"path": relative, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "kind": "preview"})
        return manifest

    with donated(tmp_path, local_model) as found:
        reply = found.photo["folder"] / REPLY
        assert reply.is_file() and drf.leaks(reply.read_bytes()) == [found.MARKERS[0]]
        monkeypatch.setattr(BackupService, "write", leaking)
        # A backup that copies a run folder's reply (the reading-stages double).
        plant["copies"] = {f"extracted/{found.photo['parse_run_id']}/{REPLY}": reply}
        planted = make_backup(found.manager.store, tmp_path)
        with pytest.raises(AssertionError):
            check_backup_of_donated(found, planted)
        assert drf.tree_leaks(planted) == {f"extracted/{found.photo['parse_run_id']}/{REPLY}": [found.MARKERS[0]]}
        # A backup that copies the saved donation file.
        plant["copies"] = {f"Donations/{found.zip_path.relative_to(found.donations_root).as_posix()}": found.zip_path}
        (tmp_path / "second").mkdir()
        planted = make_backup(found.manager.store, tmp_path / "second")
        with pytest.raises(AssertionError):
            check_backup_of_donated(found, planted)
        assert (planted / next(iter(plant["copies"]))).is_file() and drf.tree_leaks(planted) == {}  # deflated: only the name and the hash (and opening the zip) give it away
        # The same search finds a reply in a share-shaped and a copy-shaped payload.
        assert found.problems([], {"x": reply.read_bytes()}) and found.problems(["Donations/exports/x.zip"], {}) and found.problems([], {"y": found.zip_path.read_bytes()})
