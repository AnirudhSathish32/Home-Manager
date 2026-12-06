"""Crash recovery, the library-open sweep and a batch error during a running reading (specs/reading-stages: SC-21, SC-22, FR-10, FR-13, FR-14, FR-23, FR-24; OD-7, OD-9).

`recover()` publishes what finished and sets `interrupted` on what did not, and it removes nothing, wherever it is called. Raw replies and the stage record of a run that did not publish are
removed by its own handler, or, after a crash or a failed removal, by `reading_stages.sweep` when a library opens (a new `Manager` runs `recover()` and then the sweep) and only for runs not
active in this process. The oracles for what a crash leaves are CH-7 and CH-3 (never regenerated); the new files are the contract's.

Threads: every wait has a 10 s timeout, every Hold is released and every thread joined in a `finally`, and nothing synchronises with a sleep.
"""

import collections
import contextlib
import hashlib
import json
import logging
from pathlib import Path
import threading

import pytest

from home_manager.app.manager import Manager
from home_manager.core.jobs import Work
from home_manager.documents import reading_stages
from home_manager.documents import receipt_service as receipt_service_module
from home_manager.documents.receipt_service import ReceiptService
from home_manager.library.scanner import ScanLimits
from home_manager.models import vision as vision_module
from reading_format_fixtures import INPUT_FILES
import reading_stages_fixtures as rsf
from reading_stages_fixtures import WAIT, Crash, Thread
from test_reading_stages import CH3, RECORD, REPLIES, REPLY, check_photo_entry, check_record, gone, no_marker, same_as_ch3

INTERRUPTED = "Parsing was interrupted. Previous completed runs remain available; select Parse receipt to retry."
BAD_BAD = "Model output did not contain valid full text after a text-only retry."


@pytest.fixture
def base():
    return rsf.baseline()


# --- A Manager library that can be closed and opened again -----------------------------------------------------------------------------------------------------

class Library:
    """A Manager on a control folder. `reopen()` closes it and constructs a new one on the same folder: a library open (`recover()`, then the sweep)."""

    def __init__(self, base, root):
        self.base, self.root, self.control = base, Path(root), Path(root) / "control"
        self.manager = Manager(self.control, ScanLimits(stability_seconds=0))
        self.manager.configure(str(self.root / "managed"))

    @property
    def store(self):
        return self.manager.store

    @property
    def service(self):
        return self.manager.receipts

    def reopen(self):
        self.manager.close()
        self.manager = Manager(self.control, ScanLimits(stability_seconds=0))
        return self.manager

    def add(self, name, source):
        """A document: `source` is a path, or `writer(path)` that makes the input file."""
        if callable(source):
            path = self.root / name
            source(path)
            source = path
        return self.base.add_document(self.store, name, source)

    def enqueue(self, doc, model, force=False):
        run_id, created = self.service.enqueue(doc["id"], vision=model["config"], force=force)
        assert created
        return run_id

    def read(self, doc, model, raw, work=None):
        self.base.reset(model)
        model["raw_outputs"] = list(raw)
        run_id = self.enqueue(doc, model)
        self.service.run(run_id, work or Work.detached())
        return run_id

    def crash(self, monkeypatch, doc, model, raw, where):
        """Read `doc` and crash at `where` (`publish`, `record`, `result`); the row stays `running`."""
        self.base.reset(model)
        model["raw_outputs"] = list(raw)
        run_id = self.enqueue(doc, model)
        with monkeypatch.context() as patch:
            crashes(patch, where)
            with pytest.raises(Crash):
                self.service.run(run_id, Work.detached())
        assert self.service.get(run_id)["status"] == "running"
        assert reading_stages.ACTIVE.snapshot() == frozenset(), "a crash leaves no run active in this process"
        return run_id

    def close(self):
        self.manager.close()


@contextlib.contextmanager
def library(base, root):
    lib = Library(base, root)
    try:
        yield lib
    finally:
        lib.close()


def crashes(patch, where):
    if where == "publish":
        def publish(self, run_id):
            raise Crash("crash after result.json and the record")
        patch.setattr(ReceiptService, "publish", publish)
    elif where == "record":
        real = reading_stages.write_atomic

        def write(path, *args, **options):
            if path.name == RECORD:
                raise Crash("crash at the record write")
            return real(path, *args, **options)
        patch.setattr(reading_stages, "write_atomic", write)
    else:
        real = vision_module.write_atomic

        def write(path, *args, **options):
            if Path(path).name == "result.json":
                raise Crash("crash at the result.json write")
            return real(path, *args, **options)
        patch.setattr(vision_module, "write_atomic", write)


def removal_double(patch, fail=lambda path: path.name.startswith("raw-reply")):
    """Removal failure (OD-7): the first attempt to remove each of the run's own files for which `fail(path)` is true raises `PermissionError(13, "file locked")`. Every attempt on a
    file the library holds is counted by path."""
    real, calls = Path.unlink, collections.Counter()

    def unlink(self, missing_ok=False):
        if reading_stages.OWN_FILE.fullmatch(self.name):
            calls[self] += 1
            if fail(self) and calls[self] == 1:
                raise PermissionError(13, "file locked")
        return real(self, missing_ok=missing_ok)

    patch.setattr(Path, "unlink", unlink)
    return calls


def snapshot(folder):
    """{relative path: sha256} of every file under `folder` (nothing for a folder that does not exist)."""
    folder = Path(folder)
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.rglob("*")) if path.is_file()}


def extracted(lib):
    return snapshot(lib.store.root / "extracted")


def row(lib, run_id):
    found = lib.service.get(run_id)
    return found["status"], found["error"]


def folder_of(lib, run_id):
    return lib.service.folder(run_id)


def listing(lib, run_id):
    return sorted(snapshot(folder_of(lib, run_id)))


def removal_logs(caplog, run_id):
    found = [record for record in caplog.records if "raw replies not removed" in record.getMessage()]
    assert all(run_id in record.getMessage() and "PermissionError" in record.getMessage() for record in found)
    return found


# --- SC-21 (a): a crash after result.json ----------------------------------------------------------------------------------------------------------------------

def test_sc21_a1_a_crash_after_result_json_and_the_record_publishes_at_reopen_with_its_reply_and_record(base, local_model, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        run_id = lib.crash(monkeypatch, doc, local_model, [REPLIES["R-MAIN"]], "publish")
        written = reading_stages.record(lib.store, run_id)
        assert written is not None and (folder_of(lib, run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        lib.reopen()
        assert row(lib, run_id) == ("succeeded", None)
        same_as_ch3(base, local_model, lib.service, run_id, "PH-1/R-MAIN", new=(REPLY, RECORD))
        assert (folder_of(lib, run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        assert reading_stages.record(lib.store, run_id) == written
        check_record(written, run_id, ["photo"], texts=rsf.PH1_TEXTS)
        check_photo_entry(written["pages"][0], "main")
        assert [item["bytes"] for item in reading_stages.raw_replies(lib.store, run_id)] == [REPLIES["R-MAIN"].encode("utf-8")]
        before = extracted(lib)
        lib.reopen()  # a second open changes nothing
        assert extracted(lib) == before and row(lib, run_id) == ("succeeded", None)
    no_marker(caplog)


def test_sc21_a2_a_crash_at_the_record_write_publishes_at_reopen_with_no_record(base, local_model, monkeypatch, tmp_path):
    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        run_id = lib.crash(monkeypatch, doc, local_model, [REPLIES["R-MAIN"]], "record")
        assert listing(lib, run_id) == ["prepared.json", "preview.png", "raw-reply-page-1-main.txt", "result.json"]
        lib.reopen()
        assert row(lib, run_id) == ("succeeded", None)
        same_as_ch3(base, local_model, lib.service, run_id, "PH-1/R-MAIN", new=(REPLY,))
        assert reading_stages.record(lib.store, run_id) is None
        assert listing(lib, run_id) == ["prepared.json", "preview.png", "raw-reply-page-1-main.txt", "result.json"], "`recover()` wrote no record file"
        assert (folder_of(lib, run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")


# --- SC-21 (b): a crash before result.json ---------------------------------------------------------------------------------------------------------------------

def crashed_before_result(lib, monkeypatch, model, name="ph1.png"):
    doc = lib.add(name, INPUT_FILES["receipt.png"])
    run_id = lib.crash(monkeypatch, doc, model, [REPLIES["R-MAIN"]], "result")
    assert listing(lib, run_id) == ["prepared.json", "preview.png", REPLY], "premise: the reply is on disk when the run crashes"
    return doc, run_id


def test_sc21_b_recover_alone_removes_nothing_and_the_next_open_sweeps_the_reply(base, local_model, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with library(base, tmp_path) as lib:
        doc, run_id = crashed_before_result(lib, monkeypatch, local_model)
        kept = (folder_of(lib, run_id) / REPLY).read_bytes()
        assert kept == REPLIES["R-MAIN"].encode("utf-8")
        ReceiptService(lib.store).recover()  # no sweep
        assert row(lib, run_id) == ("interrupted", INTERRUPTED)
        assert (folder_of(lib, run_id) / REPLY).read_bytes() == kept
        assert listing(lib, run_id) == ["prepared.json", "preview.png", REPLY]
        lib.reopen()  # recover(), then the sweep
        assert row(lib, run_id) == ("interrupted", INTERRUPTED)
        assert listing(lib, run_id) == sorted(ch7_files("crash_before_result")) == ["prepared.json", "preview.png"], "the files today's code leaves (CH-7) are all still there"
        assert reading_stages.record(lib.store, run_id) is None and reading_stages.raw_replies(lib.store, run_id) == []
        gone(lib.service, run_id, lib.store)
        before = extracted(lib)
        lib.reopen()  # idempotent
        assert extracted(lib) == before and row(lib, run_id) == ("interrupted", INTERRUPTED)
    no_marker(caplog)


def ch7_files(name):
    return json.loads((Path(__file__).resolve().parent / "reading_stages_data" / "ch7.json").read_text(encoding="utf-8"))[name]["files_after"]


def test_sc21_v1_a_removal_that_fails_in_the_sweep_is_retried_at_the_next_open(base, local_model, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with library(base, tmp_path) as lib:
        doc, run_id = crashed_before_result(lib, monkeypatch, local_model)
        with monkeypatch.context() as patch:
            calls = removal_double(patch)
            lib.reopen()
            assert row(lib, run_id) == ("interrupted", INTERRUPTED)
            assert (folder_of(lib, run_id) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
            [entry] = removal_logs(caplog, run_id)
            assert "ZQX-" not in entry.getMessage() and "locked" not in entry.getMessage()
            lib.reopen()
            assert listing(lib, run_id) == ["prepared.json", "preview.png"] and row(lib, run_id) == ("interrupted", INTERRUPTED)
            assert calls[folder_of(lib, run_id) / REPLY] == 2
            assert len(removal_logs(caplog, run_id)) == 1
    no_marker(caplog)


# --- SC-21 (c), V3: a run that fails or is cancelled while its removal fails ----------------------------------------------------------------------------------------------

def test_sc21_c_a_failed_removal_leaves_the_reply_for_the_next_open(base, local_model, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with library(base, tmp_path) as lib:
        doc = lib.add("sc3.pdf", rsf.write_sc3)
        with monkeypatch.context() as patch:
            calls = removal_double(patch, lambda path: path.name == "raw-reply-page-1-main.txt")
            run_id = lib.read(doc, local_model, rsf.sc3_replies())
            assert row(lib, run_id) == ("failed", CH3["SC3-PDF"]["error"])  # the removal error changes neither status nor message
            [entry] = removal_logs(caplog, run_id)
            assert "ZQX-" not in entry.getMessage()
            assert [name for name in listing(lib, run_id) if name.startswith(("raw-reply", "stage-record"))] == ["raw-reply-page-1-main.txt"]
            assert reading_stages.record(lib.store, run_id) is None
            folder = folder_of(lib, run_id)
            lib.reopen()
            assert row(lib, run_id) == ("failed", CH3["SC3-PDF"]["error"])
            gone(lib.service, run_id, lib.store, "SC3-PDF", base, local_model)
            assert calls[folder / "raw-reply-page-1-main.txt"] == 2 and calls[folder / "raw-reply-page-2-main.txt"] == 1
            before = extracted(lib)
            lib.reopen()
            assert extracted(lib) == before and calls[folder / "raw-reply-page-1-main.txt"] == 2
            assert len(removal_logs(caplog, run_id)) == 1
    no_marker(caplog)


def test_sc21_v3_a_cancelled_run_whose_removal_fails_keeps_its_message_and_is_swept_at_the_next_open(base, local_model, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    real = receipt_service_module.transcribe_preview

    def cancelling(folder, config, work=None, *args, **more):
        real(folder, config, work, *args, **more)
        work.cancel()
        work.check()

    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        with monkeypatch.context() as patch:
            patch.setattr(receipt_service_module, "transcribe_preview", cancelling)
            calls = removal_double(patch)
            run_id = lib.read(doc, local_model, [REPLIES["R-MAIN"]])
            status, message = row(lib, run_id)
            assert status == "cancelled" and message
            assert (folder_of(lib, run_id) / REPLY).is_file() and len(removal_logs(caplog, run_id)) == 1
            assert calls[folder_of(lib, run_id) / REPLY] == 1
        lib.reopen()
        assert row(lib, run_id) == ("cancelled", message)
        assert listing(lib, run_id) == ["prepared.json", "preview.png", "result.json"]
    no_marker(caplog)


# --- SC-21-V2: what the sweep touches --------------------------------------------------------------------------------------------------------------------------

def test_sc21_v2_the_sweep_removes_replies_and_records_of_failed_cancelled_and_interrupted_runs_only(base, local_model, monkeypatch, tmp_path):
    real = receipt_service_module.transcribe_preview

    def cancelling(folder, config, work=None, *args, **more):
        real(folder, config, work, *args, **more)
        work.cancel()
        work.check()

    with library(base, tmp_path) as lib:
        ph1 = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        ph2 = lib.add("ph2.png", rsf.write_ph2)
        sc3 = lib.add("sc3.pdf", rsf.write_sc3)
        prefeature = lib.read(ph1, local_model, [REPLIES["R-BAD"], REPLIES["R-BAD"]])  # failed, with only the files today's code leaves
        assert row(lib, prefeature) == ("failed", BAD_BAD)
        interrupted = lib.crash(monkeypatch, ph1, local_model, [REPLIES["R-MAIN"]], "result")
        ReceiptService(lib.store).recover()
        assert row(lib, interrupted) == ("interrupted", INTERRUPTED)
        with monkeypatch.context() as patch:
            removal_double(patch)
            failed = lib.read(sc3, local_model, rsf.sc3_replies())
            patch.setattr(receipt_service_module, "transcribe_preview", cancelling)
            cancelled = lib.read(ph2, local_model, [rsf.valid_reply("PH2", ["Row 1.00"])])
        published = lib.read(ph2, local_model, [rsf.valid_reply("PH2", ["Row 1.00"])])
        assert [row(lib, failed)[0], row(lib, cancelled)[0], row(lib, interrupted)[0], row(lib, published)[0], row(lib, prefeature)[0]] == [
            "failed", "cancelled", "interrupted", "succeeded", "failed"]
        for run_id in (failed, cancelled, interrupted):
            assert [name for name in listing(lib, run_id) if name.startswith("raw-reply")], "premise: each holds a raw reply before the open"
        others = {run_id: snapshot(folder_of(lib, run_id)) for run_id in (published, prefeature)}
        rest = {run_id: {name: digest for name, digest in snapshot(folder_of(lib, run_id)).items() if not name.startswith(("raw-reply", "stage-record"))}
                for run_id in (failed, cancelled, interrupted)}
        statuses = {run_id: row(lib, run_id) for run_id in (failed, cancelled, interrupted, published, prefeature)}
        lib.reopen()
        assert {run_id: row(lib, run_id) for run_id in statuses} == statuses
        for run_id in (failed, cancelled, interrupted):
            assert snapshot(folder_of(lib, run_id)) == rest[run_id], "every other file in those folders is still there, unchanged"
            assert reading_stages.record(lib.store, run_id) is None and reading_stages.raw_replies(lib.store, run_id) == []
        assert {run_id: snapshot(folder_of(lib, run_id)) for run_id in others} == others
        assert [item["bytes"] for item in reading_stages.raw_replies(lib.store, published)] == [rsf.valid_reply("PH2", ["Row 1.00"]).encode("utf-8")]
        assert reading_stages.record(lib.store, published) is not None
        assert listing(lib, prefeature) == ["prepared.json", "preview.png"]


def place(lib, run_id, name="raw-reply-page-1-main.txt", data=b"hand placed"):
    folder = folder_of(lib, run_id)
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(data)
    return folder / name


def test_sc21_v2_unit_a_queued_or_running_run_is_never_swept_and_the_active_set_is_what_is_skipped(base, local_model, tmp_path):
    with library(base, tmp_path) as lib:
        queued, running = lib.enqueue(lib.add("ph2.png", rsf.write_ph2), local_model), lib.enqueue(lib.add("rg1.png", rsf.write_rg1), local_model)
        lib.service.state(running, "running")
        files_placed = {run_id: place(lib, run_id) for run_id in (queued, running)}
        reading_stages.sweep(lib.store, active=frozenset())
        assert all(path.is_file() for path in files_placed.values()) and row(lib, queued)[0] == "queued" and row(lib, running)[0] == "running"
        for status in ("failed", "cancelled", "interrupted"):
            lib.service.state(queued, status, "x")
            reading_stages.sweep(lib.store, active=frozenset({queued}))  # active in this process: skipped
            assert files_placed[queued].is_file(), status
            reading_stages.sweep(lib.store, active=frozenset())
            assert not files_placed[queued].exists(), status
            files_placed[queued] = place(lib, queued)
        for status in ("succeeded", "partial"):
            lib.service.state(queued, status)
            reading_stages.sweep(lib.store)
            assert files_placed[queued].is_file(), status
        assert files_placed[running].is_file()


def test_the_sweep_never_raises_removes_nothing_else_and_does_not_look_at_the_active_set_unless_asked(base, local_model, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        run_id = lib.enqueue(doc, local_model)
        lib.service.state(run_id, "failed", "x")
        reply, other = place(lib, run_id), place(lib, run_id, "result.json", b"{}")
        nested = folder_of(lib, run_id) / "page-1"
        nested.mkdir()
        (nested / "raw-reply-page-1-main.txt").write_bytes(b"below")
        with reading_stages.active_run(run_id):
            assert run_id in reading_stages.ACTIVE.snapshot()
            reading_stages.sweep(lib.store)  # the default is the set of runs active now
            assert reply.is_file()
        assert reading_stages.ACTIVE.snapshot() == frozenset()
        reading_stages.sweep(lib.store)
        assert not reply.exists() and other.is_file() and (nested / "raw-reply-page-1-main.txt").is_file()
        reading_stages.sweep(lib.store)  # idempotent
        assert other.is_file()

        class Broken:
            def connection(self):
                raise RuntimeError("database is gone ZQX-DB")

        reading_stages.sweep(Broken())
        [entry] = [record for record in caplog.records if "reading sweep stopped" in record.getMessage()]
        assert "RuntimeError" in entry.getMessage() and "ZQX-" not in entry.getMessage()


def test_a_run_active_on_a_thread_is_active_until_its_handler_has_finished(base, local_model, monkeypatch, tmp_path):
    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        seen = []
        real = ReceiptService.discard

        def discard(self, run_id):
            seen.append(run_id in reading_stages.ACTIVE.snapshot())
            return real(self, run_id)

        lib.base.reset(local_model)
        local_model["raw_outputs"] = [REPLIES["R-BAD"], REPLIES["R-BAD"]]
        run_id = lib.enqueue(doc, local_model)
        monkeypatch.setattr(ReceiptService, "discard", discard)
        lib.service.run(run_id, Work.detached())
        assert seen == [True] and reading_stages.ACTIVE.snapshot() == frozenset()


# --- SC-21-V4: recover() mid-session ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["E", "R"])
def test_sc21_v4_recover_in_an_open_library_removes_nothing_and_the_next_open_sweeps(base, local_model, monkeypatch, tmp_path, path):
    with library(base, tmp_path) as lib:
        crashed_doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        published_doc = lib.add("ph2.png", rsf.write_ph2)
        batch_doc = lib.add("page1.png", INPUT_FILES["page1.png"])
        published = lib.read(published_doc, local_model, [rsf.valid_reply("PH2", ["Row 1.00"])])
        crashed = lib.crash(monkeypatch, crashed_doc, local_model, [REPLIES["R-MAIN"]], "result")
        before = extracted(lib)
        assert any(name.endswith(REPLY) for name in before)
        batches = lib.manager.batches
        with monkeypatch.context() as patch:
            if path == "E":
                real = ReceiptService.enqueue

                def enqueue(self, document_id, *args, **options):
                    if document_id == batch_doc["id"]:
                        raise RuntimeError("synthetic batch error")
                    return real(self, document_id, *args, **options)
                patch.setattr(ReceiptService, "enqueue", enqueue)
                with pytest.raises(RuntimeError, match="synthetic batch error"):
                    batches.enqueue(local_model["config"], document_ids=[batch_doc["id"]])
            else:
                batch = batches.enqueue(local_model["config"], document_ids=[batch_doc["id"]])
                queued = lib.service.history(batch_doc["id"])[0]["id"]
                real_run = ReceiptService.run

                def run(self, run_id, work=None, timeout=180):
                    if run_id == queued:
                        raise RuntimeError("synthetic batch error")
                    return real_run(self, run_id, work, timeout)
                patch.setattr(ReceiptService, "run", run)
                batches.run(batch, Work.detached())  # the handler calls `recover()` and the error is not raised out of it, as today
                assert batches.get(batch)["status"] == "interrupted"
                assert row(lib, queued) == ("interrupted", INTERRUPTED) and not folder_of(lib, queued).exists()
        assert row(lib, crashed) == ("interrupted", INTERRUPTED)
        assert extracted(lib) == before, "no file anywhere in extracted/ was removed, and none was written"
        assert (folder_of(lib, crashed) / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8")
        lib.reopen()
        assert row(lib, crashed) == ("interrupted", INTERRUPTED) and listing(lib, crashed) == ["prepared.json", "preview.png"]
        assert reading_stages.record(lib.store, published) is not None and reading_stages.raw_replies(lib.store, published)


# --- R-6: a partial reading is not touched ---------------------------------------------------------------------------------------------------------------------

def test_the_sweep_leaves_a_partial_reading_untouched(base, local_model, tmp_path):
    reply = rsf.main_reply("PH1", [*rsf.PH1_TEXTS[:1], "[unreadable]", *rsf.PH1_TEXTS[2:]])
    with library(base, tmp_path) as lib:
        doc = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        run_id = lib.read(doc, local_model, [reply])
        assert row(lib, run_id) == ("partial", None)
        before = snapshot(folder_of(lib, run_id))
        lib.reopen()
        assert snapshot(folder_of(lib, run_id)) == before and row(lib, run_id) == ("partial", None)
        assert [item["bytes"] for item in reading_stages.raw_replies(lib.store, run_id)] == [reply.encode("utf-8")]
        assert reading_stages.record(lib.store, run_id) is not None


# --- SC-22: a batch error during a running reading -------------------------------------------------------------------------------------------------------------

class Hold:
    """The Hold double: the reading thread named `thread` blocks just before its `result.json` write (its raw reply is already written) until the test sets `release`; then it writes as
    usual (`mode` "write"), or raises a `Crash` ("crash"), or writes and then corrupts the file as SC-04-V3 does ("invalid"). Other threads are unaffected."""

    def __init__(self, thread):
        self.thread, self.reached, self.release, self.mode = thread, threading.Event(), threading.Event(), "write"

    def install(self, patch):
        real = vision_module.write_atomic

        def write(path, *args, **options):
            if Path(path).name != "result.json" or threading.current_thread().name != self.thread:
                return real(path, *args, **options)
            self.reached.set()
            if not self.release.wait(WAIT):
                raise TimeoutError("the hold was never released")
            if self.mode == "crash":
                raise Crash("crash at the result.json write")
            result = real(path, *args, **options)
            if self.mode == "invalid":
                data = json.loads(Path(path).read_text(encoding="utf-8"))
                data["input_hash"] = "0" * 64
                Path(path).write_text(json.dumps(data), encoding="utf-8")
            return result

        patch.setattr(vision_module, "write_atomic", write)


@contextlib.contextmanager
def held_reading(base, local_model, monkeypatch, tmp_path, mode="write"):
    """Reading A (PH-1, R-MAIN) on its own thread, blocked at its result.json write with its reply on disk. Yields (library, A's run id, hold, A's thread, document B, a leftover run).
    The Hold is released and A joined however the block ends."""
    with library(base, tmp_path) as lib:
        doc_a = lib.add("ph1.png", INPUT_FILES["receipt.png"])
        doc_b = lib.add("ph2.png", rsf.write_ph2)
        leftover = lib.enqueue(lib.add("page1.png", INPUT_FILES["page1.png"]), local_model)  # a run no one is reading: the sweep's proof of life (SC-22-V4)
        lib.service.state(leftover, "interrupted", INTERRUPTED)
        place(lib, leftover)
        base.reset(local_model)
        local_model["raw_outputs"] = [REPLIES["R-MAIN"]]
        run_id = lib.enqueue(doc_a, local_model)
        hold = Hold("reading-A")
        hold.mode = mode
        reader = Thread("reading-A", lambda: lib.service.run(run_id, Work.detached()))
        with monkeypatch.context() as patch:
            hold.install(patch)
            try:
                reader.start()
                assert hold.reached.wait(WAIT), "reading A never reached its result.json write"
                yield lib, run_id, hold, reader, doc_b, leftover
            finally:
                hold.release.set()
                reader.join(WAIT)
        assert not reader.is_alive()


def a_is_held(lib, run_id):
    """Step 1: A's raw reply is on disk and byte-equal, result.json is absent, the row is running and A is active in this process."""
    folder = folder_of(lib, run_id)
    assert (folder / REPLY).read_bytes() == REPLIES["R-MAIN"].encode("utf-8") and not (folder / "result.json").exists()
    assert row(lib, run_id)[0] == "running" and reading_stages.ACTIVE.snapshot() == frozenset({run_id})
    return snapshot(folder)


def batch_error(lib, local_model, monkeypatch, doc_b, path):
    """Step 2 on a second thread: a batch error that makes `ReceiptBatches` call `recover()`. Path E: `ReceiptService.enqueue` raises for B's document only; path R: `ReceiptService.run`
    raises, before reading, for B's run only (inside `ReceiptBatches.run`'s loop). Returns the error the batch thread ended with."""
    with monkeypatch.context() as patch:
        if path == "E":
            real = ReceiptService.enqueue

            def enqueue(self, document_id, *args, **options):
                if document_id == doc_b["id"]:
                    raise RuntimeError("synthetic batch error")
                return real(self, document_id, *args, **options)
            patch.setattr(ReceiptService, "enqueue", enqueue)
            thread = Thread("batch", lambda: lib.manager.batches.enqueue(local_model["config"], document_ids=[doc_b["id"]]))
            thread.start()
            return None, thread.finish()
        batch = lib.manager.batches.enqueue(local_model["config"], document_ids=[doc_b["id"]])
        queued = lib.service.history(doc_b["id"])[0]["id"]
        real_run = ReceiptService.run

        def run(self, run_id, work=None, timeout=180):
            if run_id == queued:
                raise RuntimeError("synthetic batch error")
            return real_run(self, run_id, work, timeout)
        patch.setattr(ReceiptService, "run", run)
        thread = Thread("batch", lambda: lib.manager.batches.run(batch, Work.detached()))
        thread.start()
        error = thread.finish()
        return (batch, queued), error


def after_the_batch_error(lib, run_id, held, path, local_model, monkeypatch, doc_b):
    """Steps 2 and 3: the batch error and, right after that `recover()`, A is interrupted with today's message and nothing of A's was removed or written."""
    found, error = batch_error(lib, local_model, monkeypatch, doc_b, path)
    assert row(lib, run_id) == ("interrupted", INTERRUPTED)
    assert snapshot(folder_of(lib, run_id)) == held, "A's reply stays; no record is written by recover(); no file of A was removed"
    return found, error


@pytest.mark.parametrize("path", ["E", "R"])
def test_sc22_a_batch_error_during_a_running_reading_removes_nothing_and_a_publishes_intact(base, local_model, monkeypatch, tmp_path, path):
    with held_reading(base, local_model, monkeypatch, tmp_path) as (lib, run_id, hold, reader, doc_b, leftover):
        removed = removal_double(monkeypatch, lambda path: False)  # observe only: it counts every removal of a reply or record and fails none
        held = a_is_held(lib, run_id)
        found, error = after_the_batch_error(lib, run_id, held, path, local_model, monkeypatch, doc_b)
        if path == "E":
            assert isinstance(error, RuntimeError) and str(error) == "synthetic batch error"  # as today, the batch's thread re-raises it
            with lib.store.connection() as db:
                assert [item["status"] for item in db.execute("SELECT status FROM receipt_batches")] == ["interrupted"]
            assert len(lib.service.history(doc_b["id"])) == 0, "B has no parse run (its enqueue raised)"
        else:
            batch, queued = found
            assert error is None and lib.manager.batches.get(batch)["status"] == "interrupted"
            assert row(lib, queued) == ("interrupted", INTERRUPTED) and not folder_of(lib, queued).exists(), "V1: B's run never started reading"
        hold.release.set()
        assert reader.finish() is None
        assert row(lib, run_id) == ("succeeded", None)
        same_as_ch3(base, local_model, lib.service, run_id, "PH-1/R-MAIN", new=(REPLY, RECORD))
        [item] = reading_stages.raw_replies(lib.store, run_id)
        assert (item["page"], item["region"], item["attempt"], item["bytes"]) == (1, None, "main", REPLIES["R-MAIN"].encode("utf-8"))
        found_record = reading_stages.record(lib.store, run_id)
        check_record(found_record, run_id, ["photo"], texts=rsf.PH1_TEXTS)
        check_photo_entry(found_record["pages"][0], "main")
        assert (folder_of(lib, run_id) / REPLY).is_file()
        end = snapshot(folder_of(lib, run_id))
        assert set(held) <= set(end) and {name: digest for name, digest in end.items() if name in held} == held
        lib.reopen()  # step 6: the sweep leaves A alone, it is succeeded
        assert snapshot(folder_of(lib, run_id)) == end and row(lib, run_id) == ("succeeded", None)
        assert not [path for path in removed if path.parent == folder_of(lib, run_id)], "no file of A was ever removed"
        occurrences = [path for path in lib.store.root.rglob("*") if path.is_file() and path.suffix in ("", ".txt", ".json") and b"ZQX-RAW-PH1" in path.read_bytes()]
        assert [path.name for path in occurrences if path.parent.name == run_id] == [REPLY]


def test_sc22_v2_a_stops_without_publishing_and_keeps_its_reply_until_the_next_open(base, local_model, monkeypatch, tmp_path):
    with held_reading(base, local_model, monkeypatch, tmp_path, mode="crash") as (lib, run_id, hold, reader, doc_b, leftover):
        held = a_is_held(lib, run_id)
        after_the_batch_error(lib, run_id, held, "E", local_model, monkeypatch, doc_b)
        hold.release.set()
        assert isinstance(reader.finish(), Crash)
        assert row(lib, run_id) == ("interrupted", INTERRUPTED) and reading_stages.ACTIVE.snapshot() == frozenset()
        assert snapshot(folder_of(lib, run_id)) == held, "mid-session nothing removes the reply"
        lib.reopen()
        assert row(lib, run_id) == ("interrupted", INTERRUPTED)
        gone(lib.service, run_id, lib.store)
        assert listing(lib, run_id) == ["prepared.json", "preview.png"]


def test_sc22_v3_a_that_fails_in_its_own_handler_removes_its_replies_in_that_step(base, local_model, monkeypatch, tmp_path):
    with held_reading(base, local_model, monkeypatch, tmp_path, mode="invalid") as (lib, run_id, hold, reader, doc_b, leftover):
        held = a_is_held(lib, run_id)
        after_the_batch_error(lib, run_id, held, "E", local_model, monkeypatch, doc_b)
        hold.release.set()
        assert reader.finish() is None
        assert row(lib, run_id) == ("failed", "Parser output does not match the requested evidence/version.")
        gone(lib.service, run_id, lib.store)  # before any reopen
        assert reading_stages.ACTIVE.snapshot() == frozenset()


def test_sc22_v4_the_sweep_skips_a_run_active_in_this_process(base, local_model, monkeypatch, tmp_path):
    with held_reading(base, local_model, monkeypatch, tmp_path) as (lib, run_id, hold, reader, doc_b, leftover):
        held = a_is_held(lib, run_id)
        after_the_batch_error(lib, run_id, held, "E", local_model, monkeypatch, doc_b)
        assert (folder_of(lib, leftover) / REPLY).is_file()
        reading_stages.sweep(lib.store)  # this process's active-run set: A is in it
        assert snapshot(folder_of(lib, run_id)) == held and row(lib, run_id) == ("interrupted", INTERRUPTED)
        assert not (folder_of(lib, leftover) / REPLY).exists(), "the sweep ran: a run no one is reading was cleaned"
        hold.release.set()
        assert reader.finish() is None
        assert row(lib, run_id) == ("succeeded", None)
        assert [item["bytes"] for item in reading_stages.raw_replies(lib.store, run_id)] == [REPLIES["R-MAIN"].encode("utf-8")]
        check_record(reading_stages.record(lib.store, run_id), run_id, ["photo"])
