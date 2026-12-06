"""Kept raw replies and per-reading stage records (specs/reading-stages: SC-01 - SC-08, SC-12, SC-15, C-REC, C-NOTEXT, C-FOLDER, C-SAME, C-GONE).

The expected values of what a reading leaves unchanged are the committed characterization (tests/reading_stages_data/ch3.json, never regenerated); the new files
and the record are the contract's. Every scenario reads through the real service with the model doubles: `local_model` for every reply but R-HUGE and R-EDGE,
which `chunked_model` delivers (Amendment 2026-12-05 (E1)).
"""

import contextlib
import hashlib
import json
import logging
from pathlib import Path
import subprocess

import pytest

from home_manager.core.jobs import Cancelled, Work
from home_manager.documents import reading_stages
from home_manager.documents import receipt_service as receipt_service_module
from home_manager.documents.layout_context import HANDOFF_VERSION
from home_manager.documents.page_converters import PDF_CONVERTER_VERSION
from home_manager.documents.pdf_reader import PDF_VERSION
from home_manager.documents.receipt_service import ReceiptService
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.models import vision as vision_module
from home_manager.models.vision import VISION_VERSION
from reading_format_fixtures import INPUT_FILES
import reading_stages_fixtures as rsf

DATA = Path(__file__).resolve().parent / "reading_stages_data"
CH3 = json.loads((DATA / "ch3.json").read_text(encoding="utf-8"))["cases"]
REPLY = "raw-reply-page-1-main.txt"
RECORD = reading_stages.RECORD_FILE
PDF_STAGES = ["pdf_extraction", "converter", "shared_page", "table_engine", "handoff", "reasoning"]
PHOTO_STAGES = ["image_reader", "format_parser", "shared_page", "table_engine", "handoff", "reasoning"]
REPLIES = rsf.replies()


@pytest.fixture
def base():
    return rsf.baseline()


@pytest.fixture
def chunked():
    with rsf.chunked_model() as state:
        yield state


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextlib.contextmanager
def reading(base, model, name, writer, raw):
    """A temporary library with `writer(path)`'s document read once with `raw` replies: (store, service, doc, run id)."""
    with base.library() as (store, root):
        source = root / name
        writer(source)
        doc = base.add_document(store, name, source)
        run_id, service = base.read(store, model, doc, raw=raw)
        yield store, service, doc, run_id


def photo(base, model, raw):
    return reading(base, model, "ph1.png", base.copy_to(INPUT_FILES["receipt.png"]), raw)


def files(service, run_id):
    return sorted(path.name for path in service.folder(run_id).iterdir() if path.is_file())


def same_as_ch3(base, model, service, run_id, case, new=()):
    """C-SAME and C-FOLDER: the reading equals CH-3's capture of the same input, and the run folder is CH-3's listing plus exactly the `new` files."""
    got = json.loads(json.dumps(base.plain(base.capture_reading(rsf_store(service), service, run_id, model))))
    want = json.loads(json.dumps(CH3[case]))
    folder, expected = got.pop("folder"), want.pop("folder")
    want.pop("record", None)
    want.pop("requests_made", None)
    got.pop("requests_made", None)
    assert {name: size for name, size in folder.items() if name not in new} == expected
    assert sorted(set(folder) - set(expected)) == sorted(new)
    assert got == want


def rsf_store(service):
    return service.store


def check_record(found, run_id, paths, texts=()):
    """C-REC: the record's run id, per page and region the stages in path order, statuses, versions, `not_run` with a reason and no version, reasoning."""
    assert found["schema"] == 1 and found["run_id"] == run_id
    assert [entry["path"] for entry in found["pages"]] == paths
    for entry in found["pages"]:
        stages = entry["stages"]
        assert [stage["name"] for stage in stages] == (PDF_STAGES if entry["path"] == "pdf" else PHOTO_STAGES)
        for stage in stages:
            assert stage["status"] in ("ran", "eligible", "not_run")
            if stage["status"] == "not_run":
                assert stage["reason"] and "version" not in stage
            else:
                assert stage["version"]
        assert stages[-1] == {"name": "reasoning", "status": "not_run", "reason": "runs_at_extraction"}
        assert stages[-2] == {"name": "handoff", "status": "ran", "version": HANDOFF_VERSION}
    # C-NOTEXT
    text = json.dumps(found)
    assert "ZQX-" not in text and not [line for line in texts if line and line in text]


def stage(entry, name):
    return next(item for item in entry["stages"] if item["name"] == name)


def check_photo_entry(entry, attempt, status="kept", reason=None):
    reader, parser, table = stage(entry, "image_reader"), stage(entry, "format_parser"), stage(entry, "table_engine")
    assert reader["status"] == "ran" and reader["version"] == VISION_VERSION and reader["model_id"] == "synthetic-vision"
    assert reader["prompt_version"] == "receipt-vision-v7-indent" and reader["attempt"] == attempt
    assert reader["raw_reply"]["status"] == status and reader["raw_reply"].get("reason") == reason
    assert parser == {"name": "format_parser", "status": "ran", "version": "v7-lines-parser-1"}
    assert stage(entry, "shared_page") == {"name": "shared_page", "status": "ran", "version": "1"}
    assert table == {"name": "table_engine", "status": "not_run", "reason": "no_positions"}


def no_marker(caplog, marker="ZQX-"):
    assert not [record for record in caplog.records if marker in record.getMessage() or marker in json.dumps(record.__dict__, default=str)]


# --- SC-01: a text PDF -----------------------------------------------------------------------------------------------------------------------------------

def test_sc01_a_text_pdf_is_recorded_with_its_stages_and_no_raw_reply(base, local_model):
    with reading(base, local_model, "tp1.pdf", rsf.write_tp1, None) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded" and local_model["requests"] == []
        assert files(service, run_id) == ["page-1.png", "pages.json", "result.json", RECORD]
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["pdf"])
        entry = found["pages"][0]
        assert entry["page"] == 1 and entry["region"] is None
        assert [(item["name"], item["status"], item.get("version")) for item in entry["stages"]] == [
            ("pdf_extraction", "ran", PDF_VERSION), ("converter", "ran", PDF_CONVERTER_VERSION), ("shared_page", "ran", "1"),
            ("table_engine", "eligible", ENGINES_VERSION), ("handoff", "ran", HANDOFF_VERSION), ("reasoning", "not_run", None)]
        assert reading_stages.raw_replies(store, run_id) == []


@pytest.mark.parametrize("name, injection, reason", [("TP-U-OVL", None, "untrusted_positions"), ("TP-U-UNI", ("unicode_mapping",), "untrusted_positions"),
                                                     ("TP-U-DEG", ("degenerate_glyph",), "untrusted_positions"), ("TP-V", None, "model_tables_preferred")])
def test_sc01_v1_a_text_page_no_engine_reads_has_no_engine_version(base, local_model, name, injection, reason):
    writer = {"TP-U-OVL": rsf.write_tp_u_ovl, "TP-U-UNI": rsf.write_tp1, "TP-U-DEG": rsf.write_tp1, "TP-V": rsf.write_tp_v}[name]

    def read_now(code):
        with base.library() as (store, root):
            writer(root / "x.pdf")
            doc = base.add_document(store, "x.pdf", root / "x.pdf")
            with (rsf.injected_issue(*code[0], **code[1]) if code else contextlib.nullcontext()):
                run_id, service = base.read(store, local_model, doc)
            assert service.get(run_id)["status"] == "succeeded"
            return reading_stages.record(store, run_id), run_id, base.stored_result(service, run_id)[0]

    found, run_id, result = read_now((injection, {}) if injection else None)
    if name == "TP-V" and (result.pages[0].layout.tables or not result.pages[0].vision_tables):
        found, run_id, result = read_now((("pdf_table_ambiguous",), {"plain_tables": True}))
    check_record(found, run_id, ["pdf"])
    engine = stage(found["pages"][0], "table_engine")
    assert engine == {"name": "table_engine", "status": "not_run", "reason": reason}
    assert stage(found["pages"][0], "converter")["version"] == PDF_CONVERTER_VERSION


# --- SC-02, SC-03, SC-04: one photo ----------------------------------------------------------------------------------------------------------------------

def test_sc02_a_photo_read_on_the_first_try_keeps_its_reply_and_a_record(base, local_model, caplog):
    caplog.set_level(logging.DEBUG)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded" and len(local_model["requests"]) == 1
        same_as_ch3(base, local_model, service, run_id, "PH-1/R-MAIN", new=(REPLY, RECORD))
        assert json.loads((service.folder(run_id) / "result.json").read_text(encoding="utf-8"))["engine"]["prompt_version"] == "receipt-vision-v7-indent"
        assert reading_stages.raw_replies(store, run_id) == [{"page": 1, "region": None, "attempt": "main", "status": "kept", "bytes": REPLIES["R-MAIN"].encode("utf-8")}]
        assert (service.folder(run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["photo"], texts=rsf.PH1_TEXTS)
        check_photo_entry(found["pages"][0], "main")
        # The Record of it: payload and recorded fields equal the characterization, and the reply-only marker is in no request.
        extraction, requests = base.record(store, local_model, service, doc, run_id, rsf.ph1_reasoning_stub())
        got = json.loads(json.dumps(base.plain(base.capture_record(store, extraction, requests))))
        assert got == json.loads(json.dumps(CH3["PH-1/R-MAIN"]["record"]))
        assert "ZQX-RAW-" not in json.dumps(local_model["requests"])
    no_marker(caplog, "ZQX-")


def test_sc03_the_rescue_reply_is_the_one_kept(base, local_model, caplog):
    caplog.set_level(logging.DEBUG)
    with photo(base, local_model, [REPLIES["R-BAD"], REPLIES["R-RESCUE"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        assert [request["response_format"]["json_schema"]["name"] for request in local_model["requests"]] == ["document_transcription", "document_text_fallback"]
        same_as_ch3(base, local_model, service, run_id, "PH-1/R-BAD+R-RESCUE", new=("raw-reply-page-1-rescue.txt", RECORD))
        assert reading_stages.raw_replies(store, run_id) == [{"page": 1, "region": None, "attempt": "rescue", "status": "kept", "bytes": REPLIES["R-RESCUE"].encode("utf-8")}]
        for path in service.folder(run_id).iterdir():
            assert b"ZQX-RAW-BAD" not in path.read_bytes()
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["photo"])
        check_photo_entry(found["pages"][0], "rescue")
    no_marker(caplog, "ZQX-RAW-BAD")


def test_sc03_v1_a_main_reply_with_invalid_tables_is_kept_as_main(base, local_model):
    with photo(base, local_model, [rsf.table_bad_reply()]) as (store, service, doc, run_id):
        same_as_ch3(base, local_model, service, run_id, "PH-1/R-TABLE-INVALID", new=(REPLY, RECORD))
        [item] = reading_stages.raw_replies(store, run_id)
        assert item["attempt"] == "main" and item["bytes"] == rsf.table_bad_reply().encode("utf-8")


def gone(service, run_id, store, case=None, base=None, model=None):
    """C-GONE: nothing of the reading's own is left, and the files today's code leaves are."""
    assert reading_stages.raw_replies(store, run_id) == [] and reading_stages.record(store, run_id) is None
    leftovers = [path.name for path in service.folder(run_id).rglob("*") if path.is_file() and (reading_stages.OWN_FILE.fullmatch(path.name))]
    assert leftovers == []
    for path in service.folder(run_id).rglob("*"):
        if path.is_file() and path.suffix in (".json", ".txt"):
            data = path.read_bytes()
            assert b"ZQX-RAW-" not in data  # a reply-only marker is in no file, result.json included
            if path.name not in ("result.json", "prepared.json"):  # the files today's code leaves (CH-3's listing): a failed run's result.json may hold the lines it read, as it does today
                assert b"ZQX-LINE-" not in data
    if case:
        got = json.loads(json.dumps(base.plain(base.capture_reading(store, service, run_id, model))))
        assert got["folder"] == CH3[case]["folder"]
        assert (got["status"], got["error"]) == (CH3[case]["status"], CH3[case]["error"])


def test_r3_gone_fails_on_a_reply_only_marker_in_result_json_and_allows_the_lines_there(base, local_model):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        for path in service.folder(run_id).iterdir():
            if reading_stages.OWN_FILE.fullmatch(path.name):
                path.unlink()
        # The record and the replies are gone, and result.json holds the lines the run read: today's behaviour, allowed.
        assert b"ZQX-LINE-" in (service.folder(run_id) / "result.json").read_bytes()
        gone(service, run_id, store)
        # A reply-only marker in result.json is a leak: the helper now fails on it.
        (service.folder(run_id) / "result.json").write_bytes((service.folder(run_id) / "result.json").read_bytes() + b" ZQX-RAW-PH1")
        with pytest.raises(AssertionError):
            gone(service, run_id, store)


def test_sc04_both_attempts_failing_leaves_no_reply_and_no_record(base, local_model, caplog):
    caplog.set_level(logging.DEBUG)
    with photo(base, local_model, [REPLIES["R-BAD"], REPLIES["R-BAD"]]) as (store, service, doc, run_id):
        row = service.get(run_id)
        assert row["status"] == "failed" and row["error"] == "Model output did not contain valid full text after a text-only retry." and row["result"] is None
        gone(service, run_id, store, "PH-1/R-BAD+R-BAD", base, local_model)
    no_marker(caplog)


def test_sc04_v1_a_scanned_pdf_failing_on_page_3_removes_the_replies_of_pages_1_and_2(base, local_model):
    with reading(base, local_model, "sc3.pdf", rsf.write_sc3, rsf.sc3_replies()) as (store, service, doc, run_id):
        row = service.get(run_id)
        assert row["status"] == "failed" and row["error"] == CH3["SC3-PDF"]["error"]
        gone(service, run_id, store, "SC3-PDF", base, local_model)


def test_sc04_v1_the_replies_of_pages_1_and_2_exist_before_page_3_fails(base, local_model, monkeypatch):
    """The replies are written as soon as they parse: at the moment page 3 is read, pages 1 and 2 are on disk."""
    folders = []
    real = receipt_service_module.ReceiptService.discard

    def look(self, run_id):
        folders.append(sorted(path.name for path in self.folder(run_id).iterdir() if path.name.startswith("raw-reply")))
        return real(self, run_id)

    monkeypatch.setattr(receipt_service_module.ReceiptService, "discard", look)
    with reading(base, local_model, "sc3.pdf", rsf.write_sc3, rsf.sc3_replies()) as (store, service, doc, run_id):
        assert folders == [["raw-reply-page-1-main.txt", "raw-reply-page-2-main.txt"]]


def test_sc04_v3_a_failed_publish_removes_the_reply_and_the_record(base, local_model, monkeypatch):
    real = receipt_service_module.transcribe_preview

    def altered(folder, config, work=None, *args, **more):
        real(folder, config, work, *args, **more)
        path = folder / "result.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["input_hash"] = "0" * 64
        path.write_text(json.dumps(data), encoding="utf-8")

    monkeypatch.setattr(receipt_service_module, "transcribe_preview", altered)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        row = service.get(run_id)
        assert row["status"] == "failed" and row["error"] == "Parser output does not match the requested evidence/version."
        gone(service, run_id, store)


def test_a_cancelled_run_removes_its_replies_in_its_own_handler(base, local_model, monkeypatch):
    real = receipt_service_module.transcribe_preview

    def cancelling(folder, config, work=None, *args, **more):
        real(folder, config, work, *args, **more)
        work.cancel()
        work.check()

    monkeypatch.setattr(receipt_service_module, "transcribe_preview", cancelling)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "cancelled"
        gone(service, run_id, store)


# --- SC-05: the reply can't be saved ---------------------------------------------------------------------------------------------------------------------

def reply_fault(monkeypatch):
    error = OSError(28, "No space left on device")
    real = reading_stages.write_atomic

    def write(path, data, limit=None):
        if reading_stages.REPLY_FILE.fullmatch(path.name):
            raise error
        return real(path, data, limit)

    monkeypatch.setattr(reading_stages, "write_atomic", write)


def test_sc05_a_reply_that_cannot_be_written_leaves_the_reading_as_it_was(base, local_model, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    reply_fault(monkeypatch)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        same_as_ch3(base, local_model, service, run_id, "PH-1/R-MAIN", new=(RECORD,))
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["photo"])
        check_photo_entry(found["pages"][0], "main", "missing", "write_failed")
        assert reading_stages.raw_replies(store, run_id) == []
    no_marker(caplog)


def test_sc05_a_reply_whose_write_fails_halfway_leaves_no_pending_file(base, local_model, monkeypatch):
    real = reading_stages.write_atomic

    def broken(path, data, limit=None):
        if reading_stages.REPLY_FILE.fullmatch(path.name):
            path.with_name(path.name + ".pending").write_bytes(b"partial")
            raise OSError(28, "No space left on device")
        return real(path, data, limit)

    monkeypatch.setattr(reading_stages, "write_atomic", broken)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert files(service, run_id) == ["prepared.json", "preview.png", "result.json", RECORD]


def test_sc05_a_reply_over_1_mib_is_too_large_and_one_of_exactly_1_mib_is_kept(base, chunked, caplog):
    caplog.set_level(logging.DEBUG)
    with photo(base, chunked, [REPLIES["R-HUGE"]]) as (store, service, doc, run_id):
        assert len(REPLIES["R-HUGE"].encode("utf-8")) == 1_048_577
        assert service.get(run_id)["status"] == "succeeded"
        same_as_ch3(base, chunked, service, run_id, "PH-1/R-HUGE", new=(RECORD,))
        check_photo_entry(reading_stages.record(store, run_id)["pages"][0], "main", "missing", "too_large")
        assert reading_stages.raw_replies(store, run_id) == []
    with photo(base, chunked, [REPLIES["R-EDGE"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        same_as_ch3(base, chunked, service, run_id, "PH-1/R-EDGE", new=(REPLY, RECORD))
        [item] = reading_stages.raw_replies(store, run_id)
        assert len(item["bytes"]) == 1_048_576 and item["bytes"] == REPLIES["R-EDGE"].encode("utf-8")
        check_photo_entry(reading_stages.record(store, run_id)["pages"][0], "main")
    no_marker(caplog)


# --- SC-06 - SC-08: other paths --------------------------------------------------------------------------------------------------------------------------

def test_sc06_a_mixed_pdf_takes_two_paths(base, local_model):
    with reading(base, local_model, "mx1.pdf", rsf.write_mx1, [rsf.mx1_reply()]) as (store, service, doc, run_id):
        row = service.get(run_id)
        assert row["status"] == "succeeded" and [page["method"] for page in row["result"]["pages"]] == ["embedded_text", "vision_model"]
        assert len(local_model["requests"]) == 1
        same_as_ch3(base, local_model, service, run_id, "MX-1", new=("raw-reply-page-2-main.txt", RECORD))
        assert reading_stages.raw_replies(store, run_id) == [{"page": 2, "region": None, "attempt": "main", "status": "kept", "bytes": rsf.mx1_reply().encode("utf-8")}]
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["pdf", "photo"])
        assert [entry["page"] for entry in found["pages"]] == [1, 2]
        assert stage(found["pages"][0], "table_engine")["status"] == "eligible"
        check_photo_entry(found["pages"][1], "main")


def test_sc07_two_receipts_in_one_photo_keep_a_reply_per_region(base, local_model):
    with reading(base, local_model, "rg1.png", rsf.write_rg1, rsf.rg1_replies()) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        names = ("raw-reply-page-1-region-1-main.txt", "raw-reply-page-1-region-2-main.txt")
        same_as_ch3(base, local_model, service, run_id, "RG-1", new=(*names, RECORD))
        assert [(item["page"], item["region"], item["attempt"], item["bytes"]) for item in reading_stages.raw_replies(store, run_id)] == [
            (1, 1, "main", rsf.rg1_replies()[0].encode("utf-8")), (1, 2, "main", rsf.rg1_replies()[1].encode("utf-8"))]
        found = reading_stages.record(store, run_id)
        check_record(found, run_id, ["photo", "photo"])
        assert [(entry["page"], entry["region"]) for entry in found["pages"]] == [(1, 1), (1, 2)]
        for entry in found["pages"]:
            check_photo_entry(entry, "main")


def test_sc07_v1_a_region_read_by_its_rescue_keeps_that_reply(base, local_model):
    first, second = rsf.rg1_replies()
    rescue = rsf.rescue_reply(["ZQX-LINE-RG1-B", "Item B 2.00", "Total 2.00"], [0, 0, 0])
    with reading(base, local_model, "rg1.png", rsf.write_rg1, [first, REPLIES["R-BAD"], rescue]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        assert [(item["region"], item["attempt"], item["bytes"]) for item in reading_stages.raw_replies(store, run_id)] == [
            (1, "main", first.encode("utf-8")), (2, "rescue", rescue.encode("utf-8"))]
        found = reading_stages.record(store, run_id)
        check_photo_entry(found["pages"][0], "main")
        check_photo_entry(found["pages"][1], "rescue")


def test_sc07_v2_a_second_region_failing_removes_the_first_regions_reply(base, local_model):
    first = rsf.rg1_replies()[0]
    with reading(base, local_model, "rg1.png", rsf.write_rg1, [first, REPLIES["R-BAD"], REPLIES["R-BAD"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "failed"
        gone(service, run_id, store)


@contextlib.contextmanager
def group(base, model, raw, before=None):
    """GR-1 (page1.png and page2.png as one confirmed document) read through the Manager with `raw` replies; `before` runs just before the group is confirmed: (manager, run row)."""
    import tempfile

    from home_manager.app.manager import Manager
    from home_manager.library.scanner import ScanLimits

    with tempfile.TemporaryDirectory(prefix="hm-reading-stages-") as temporary:
        root = Path(temporary)
        manager = Manager(root / "control", ScanLimits(stability_seconds=0))
        try:
            manager.configure(str(root / "managed"))
            for name, source in (("receipt_p1.png", "page1.png"), ("receipt_p2.png", "page2.png")):
                (manager.store.library.inbox / name).write_bytes(INPUT_FILES[source].read_bytes())
            manager.start_inbox()
            manager.future.result(timeout=60)
            [grouped] = manager.suggested_groups()
            first = grouped["pages"][0]["document_id"]
            manager.configure_vision(model["config"])
            base.reset(model)
            model["raw_outputs"] = list(raw)
            if before:
                before()
            manager.change_group(grouped["id"], "confirmed")
            with contextlib.suppress(Cancelled):  # the manager's own check after a cancelled run raises it out of the future
                manager.future.result(timeout=60)
            [row] = [row for row in manager.receipts.history(first) if row["parser_version"] == base.GROUP_VERSION]
            yield manager, {**row, "document_id": first}
        finally:
            manager.close()


def test_sc08_a_combined_document_keeps_a_reply_per_page_in_the_run_folder(base, local_model):
    with group(base, local_model, rsf.gr1_replies()) as (manager, row):
        service, run_id = manager.receipts, row["id"]
        assert service.get(run_id)["status"] == "succeeded"
        same_as_ch3(base, local_model, service, run_id, "GR-1", new=("raw-reply-page-1-main.txt", "raw-reply-page-2-main.txt", RECORD))
        assert [(item["page"], item["region"], item["bytes"]) for item in reading_stages.raw_replies(manager.store, run_id)] == [
            (1, None, rsf.gr1_replies()[0].encode("utf-8")), (2, None, rsf.gr1_replies()[1].encode("utf-8"))]
        found = reading_stages.record(manager.store, run_id)
        check_record(found, run_id, ["photo", "photo"], texts=["Item 1.00", "Total 1.00"])
        assert [entry["page"] for entry in found["pages"]] == [1, 2]
        assert not [path for path in (service.folder(run_id) / "page-1").iterdir() if path.name.startswith(("raw-reply", "stage-record"))]


def test_sc04_v2_a_cancelled_combined_document_removes_page_1s_reply(base, local_model, monkeypatch):
    calls = []
    real = ReceiptService.child

    def child(module, source, folder, rotation, env, work, timeout):
        calls.append(folder.name)
        if len(calls) == 2:
            work.cancel()
        return real(module, source, folder, rotation, env, work, timeout)

    with group(base, local_model, rsf.gr1_replies(), before=lambda: monkeypatch.setattr(ReceiptService, "child", staticmethod(child))) as (manager, row):
        service, run_id = manager.receipts, row["id"]
        assert service.get(run_id)["status"] == "cancelled" and len(local_model["requests"]) == 1
        gone(service, run_id, manager.store)


def test_sc04_v4_a_timeout_on_page_2_removes_page_1s_reply(base, local_model, monkeypatch):
    calls = []
    real = ReceiptService.child

    def child(module, source, folder, rotation, env, work, timeout):
        calls.append(folder.name)
        if len(calls) == 2:
            raise subprocess.TimeoutExpired("child", 1)
        return real(module, source, folder, rotation, env, work, timeout)

    with group(base, local_model, rsf.gr1_replies(), before=lambda: monkeypatch.setattr(ReceiptService, "child", staticmethod(child))) as (manager, row):
        service, run_id = manager.receipts, row["id"]
        got = service.get(run_id)
        assert got["status"] == "failed" and got["error"] == "Receipt parsing exceeded 180 seconds. Try an individual receipt or a smaller scan."
        assert len(local_model["requests"]) == 1
        gone(service, run_id, manager.store)


# --- Pipe rows: the loaded reading's restored tables (FR-13, C-REC; review round 1, R1) ------------------------------------------------------------------------

PIPE_ROWS = ["Description | Amount", "Coffee | 3.00"]


def pipe_reply(case):
    return rsf.valid_reply(case, PIPE_ROWS)


def loaded(service, run_id):
    return reading_stages.read_result(json.loads((service.folder(run_id) / "result.json").read_text(encoding="utf-8")))


def check_pipe_record(store, service, run_id, replies, paths):
    """A reading whose lines hold pipe rows has its saved tables rebuilt from them on load (origin `text_separators`); its record is still complete and every reply is kept."""
    assert service.get(run_id)["status"] == "succeeded"
    result = loaded(service, run_id)
    sources = result.pages if hasattr(result, "pages") else [result]
    restored = [source for source in sources if source.vision_tables and source.vision_tables.tables]
    assert restored and {source.vision_tables.origin for source in restored} == {"text_separators"}
    found = reading_stages.record(store, run_id)
    assert found is not None
    check_record(found, run_id, paths)
    assert [stage(entry, "image_reader")["raw_reply"]["status"] for entry in found["pages"] if entry["path"] == "photo"] == ["kept"] * len(replies)
    assert [item["bytes"] for item in reading_stages.raw_replies(store, run_id)] == [reply.encode("utf-8") for reply in replies]


def test_r1_a_photo_with_pipe_rows_has_a_complete_record(base, local_model):
    reply = pipe_reply("PIPE1")
    with photo(base, local_model, [reply]) as (store, service, doc, run_id):
        check_pipe_record(store, service, run_id, [reply], ["photo"])
        check_photo_entry(reading_stages.record(store, run_id)["pages"][0], "main")


def test_r1_a_rescue_reply_with_pipe_rows_has_a_complete_record(base, local_model):
    rescue = rsf.rescue_reply([rsf.line_marker("PIPE2"), *PIPE_ROWS], [0, 0, 0])
    with photo(base, local_model, [REPLIES["R-BAD"], rescue]) as (store, service, doc, run_id):
        check_pipe_record(store, service, run_id, [rescue], ["photo"])
        check_photo_entry(reading_stages.record(store, run_id)["pages"][0], "rescue")


def test_r1_a_scanned_pdf_page_with_pipe_rows_has_a_complete_record(base, local_model):
    reply = pipe_reply("PIPE3")
    with reading(base, local_model, "mx1.pdf", rsf.write_mx1, [reply]) as (store, service, doc, run_id):
        check_pipe_record(store, service, run_id, [reply], ["pdf", "photo"])
        assert [item["page"] for item in reading_stages.raw_replies(store, run_id)] == [2]


def test_r1_a_combined_image_page_with_pipe_rows_has_a_complete_record(base, local_model):
    replies = [pipe_reply("PIPE4-P1"), rsf.valid_reply("PIPE4-P2", ["Total 1.00"])]
    with group(base, local_model, replies) as (manager, row):
        check_pipe_record(manager.store, manager.receipts, row["id"], replies, ["photo", "photo"])


def test_r1_a_reply_that_is_not_the_reading_still_gets_no_record(base, local_model):
    """The comparison stays honest: no record is written when the kept reply parses to other lines than the reading's."""
    from types import SimpleNamespace
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        keeper = reading_stages.ReplyKeeper(service.folder(run_id), run_id, "synthetic-vision")
        keeper.keep(1, None, SimpleNamespace(reply=rsf.valid_reply("OTHER", PIPE_ROWS), attempt="main"))
        assert reading_stages.write_record(service.folder(run_id), run_id, "x", keeper) is False


# --- SC-12: reuse and Read again -------------------------------------------------------------------------------------------------------------------------

def test_sc12_reuse_writes_nothing_and_read_again_has_its_own_record(base, local_model):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, first):
        before = {path.name: sha(path) for path in service.folder(first).iterdir()}
        again, created = service.enqueue(doc["id"], vision=local_model["config"])
        assert (again, created) == (first, False) and len(local_model["requests"]) == 1
        assert {path.name: sha(path) for path in service.folder(first).iterdir()} == before
        local_model["raw_outputs"] = [REPLIES["R-MAIN"]]
        second, created = service.enqueue(doc["id"], vision=local_model["config"], force=True)
        assert created and second != first
        service.run(second, Work.detached())
        assert {path.name: sha(path) for path in service.folder(first).iterdir()} == before
        for run_id in (first, second):
            found = reading_stages.record(store, run_id)
            check_record(found, run_id, ["photo"])
            assert [item["bytes"] for item in reading_stages.raw_replies(store, run_id)] == [REPLIES["R-MAIN"].encode("utf-8")]
        assert len(local_model["requests"]) == 2


def test_sc12_v1_a_model_with_other_weights_is_not_a_reuse_and_has_its_own_record(base, local_model):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, first):
        local_model["model_meta"] = {"size": 5_000_000_000, "n_params": 7_000_000_000}
        local_model["raw_outputs"] = [REPLIES["R-MAIN"]]
        second, created = service.enqueue(doc["id"], vision=local_model["config"])
        assert created and second != first
        service.run(second, Work.detached())
        assert reading_stages.record(store, second)["run_id"] == second


# --- SC-15, FR-14, FR-17 ---------------------------------------------------------------------------------------------------------------------------------

def record_fault(monkeypatch):
    real = reading_stages.write_atomic

    def write(path, data, limit=None):
        if path.name == RECORD:
            path.with_name(path.name + ".pending").write_bytes(b"{")
            raise OSError(28, "No space left on device")
        return real(path, data, limit)

    monkeypatch.setattr(reading_stages, "write_atomic", write)


def stage_logs(caplog):
    return [record for record in caplog.records if "stage record not written" in record.getMessage()]


def test_sc15_a_record_that_cannot_be_written_leaves_the_photo_reading_succeeded(base, local_model, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    record_fault(monkeypatch)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        same_as_ch3(base, local_model, service, run_id, "PH-1/R-MAIN", new=(REPLY,))
        assert reading_stages.record(store, run_id) is None
        assert (service.folder(run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        [entry] = stage_logs(caplog)
        assert run_id in entry.getMessage() and "OSError" in entry.getMessage()
        extraction, requests = base.record(store, local_model, service, doc, run_id, rsf.ph1_reasoning_stub())
        assert json.loads(json.dumps(base.plain(base.capture_record(store, extraction, requests)))) == json.loads(json.dumps(CH3["PH-1/R-MAIN"]["record"]))
    no_marker(caplog)


def test_sc15_the_same_fault_on_a_text_pdf(base, local_model, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    record_fault(monkeypatch)
    with reading(base, local_model, "tp1.pdf", rsf.write_tp1, None) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "succeeded"
        assert files(service, run_id) == ["page-1.png", "pages.json", "result.json"]
        assert reading_stages.record(store, run_id) is None
        assert len(stage_logs(caplog)) == 1
    no_marker(caplog)


def test_fr14_a_run_made_before_the_feature_has_no_record_and_no_reply(base, local_model):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        for path in service.folder(run_id).iterdir():
            if reading_stages.OWN_FILE.fullmatch(path.name):
                path.unlink()
        assert service.get(run_id)["status"] == "succeeded"
        assert reading_stages.record(store, run_id) is None and reading_stages.raw_replies(store, run_id) == []
        assert service.view(run_id)["status"] == "succeeded"
        assert reading_stages.record(store, "f" * 32) is None
        with pytest.raises(ValueError):
            reading_stages.record(store, "../x")


def test_an_unreadable_record_reads_as_none(base, local_model, caplog):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        (service.folder(run_id) / RECORD).write_text("{ not json", encoding="utf-8")
        assert reading_stages.record(store, run_id) is None and reading_stages.raw_replies(store, run_id) == []


# --- Plan-level tests ------------------------------------------------------------------------------------------------------------------------------------

def test_a_reading_with_unreadable_text_is_partial_and_keeps_its_reply_and_record(base, local_model):
    texts = [*rsf.PH1_TEXTS[:1], "[unreadable]", *rsf.PH1_TEXTS[2:]]
    reply = rsf.main_reply("PH1", texts)
    with photo(base, local_model, [reply]) as (store, service, doc, run_id):
        assert service.get(run_id)["status"] == "partial"
        assert [item["bytes"] for item in reading_stages.raw_replies(store, run_id)] == [reply.encode("utf-8")]
        check_record(reading_stages.record(store, run_id), run_id, ["photo"])


def test_n10_each_reply_is_on_disk_before_result_json_is_written(base, local_model, monkeypatch):
    seen = []
    real = vision_module.write_atomic

    def watch(path, data, limit=None):
        if path.name == "result.json":
            seen.append(((path.parent / REPLY).is_file(), path.is_file()))
        return real(path, data, limit)

    monkeypatch.setattr(vision_module, "write_atomic", watch)
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        assert seen == [(True, False)]


def test_n10_a_scanned_page_reply_is_on_disk_before_the_next_page_is_read(base, local_model):
    with reading(base, local_model, "mx1.pdf", rsf.write_mx1, [rsf.mx1_reply()]) as (store, service, doc, run_id):
        assert (service.folder(run_id) / "raw-reply-page-2-main.txt").is_file()


def test_the_keeper_never_raises_and_a_reply_is_kept_byte_for_byte(tmp_path):
    from types import SimpleNamespace
    keeper = reading_stages.ReplyKeeper(tmp_path, "a" * 32, "m")
    text = "Réçu ✓\n" * 3
    keeper.keep(2, 1, SimpleNamespace(reply=text, attempt="rescue"))
    assert (tmp_path / "raw-reply-page-2-region-1-rescue.txt").read_bytes() == text.encode("utf-8")
    keeper.keep(3, None, SimpleNamespace(reply="x" * 1_048_577, attempt="main"))
    assert [(item.status, item.reason) for item in keeper.kept] == [("kept", None), ("missing", "too_large")]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["raw-reply-page-2-region-1-rescue.txt"]


def test_discard_removes_only_replies_and_the_record_and_never_raises(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    keep = ["result.json", "prepared.json", "preview.png", "page-1.png", "raw-reply.txt", "notes-raw-reply-page-1-main.txt"]
    own = ["raw-reply-page-1-main.txt", "raw-reply-page-2-region-1-rescue.txt", "raw-reply-page-3-main.txt.pending", RECORD, RECORD + ".pending"]
    for name in (*keep, *own):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "page-1").mkdir()
    (tmp_path / "page-1" / "raw-reply-page-1-main.txt").write_text("x", encoding="utf-8")
    real, tried = Path.unlink, []

    def locked(self, missing_ok=False):
        tried.append(self.name)
        if self.name == "raw-reply-page-1-main.txt" and tried.count(self.name) == 1:
            raise PermissionError(13, "file locked")
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    reading_stages.discard(tmp_path, "a" * 32)
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == sorted([*keep, "raw-reply-page-1-main.txt"])
    messages = [record.getMessage() for record in caplog.records if "not removed" in record.getMessage()]
    assert len(messages) == 1 and "a" * 32 in messages[0] and "PermissionError" in messages[0] and "locked" not in messages[0]
    reading_stages.discard(tmp_path, "a" * 32)
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == sorted(keep)
    assert (tmp_path / "page-1" / "raw-reply-page-1-main.txt").is_file()
    reading_stages.discard(tmp_path / "missing", "a" * 32)


def test_the_reading_stage_files_are_not_in_a_migration():
    result = subprocess.run(["git", "diff", "--quiet", "b98b017", "--", "src/home_manager/library/migrations"], cwd=Path(__file__).resolve().parent.parent, capture_output=True)
    if result.returncode not in (0, 1):
        pytest.skip("git or b98b017 not available")
    assert result.returncode == 0


def test_the_database_has_no_reading_stage_column_and_no_row_holds_a_marker(base, local_model):
    with photo(base, local_model, [REPLIES["R-MAIN"]]) as (store, service, doc, run_id):
        with store.connection() as db:
            columns = [row["name"] for row in db.execute("PRAGMA table_info(parse_runs)")]
            assert not [name for name in columns if "stage" in name or "reply" in name]
            payload = db.execute("SELECT result_json FROM parse_runs WHERE id=?", (run_id,)).fetchone()[0]
            assert "raw_reply" not in payload and "stage" not in json.loads(payload)
            rows = [dict(row) for row in db.execute("SELECT * FROM model_runs")]
        assert "ZQX-" not in json.dumps(rows, default=str)
