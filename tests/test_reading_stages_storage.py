"""Replies and records count toward the 2 GiB cap (specs/reading-stages: SC-19, FR-21; CH-7 as the oracle for what the cap counted before).

The cap check sums the files directly inside each run folder (`extracted/*/*`), once, before a run starts. A reply and a record sit there, so they are counted;
a combined document's `page-N/` files are not, as before.
"""

import json
from pathlib import Path

import pytest

from home_manager.documents import reading_stages
from home_manager.documents import receipt_service as receipt_service_module
import reading_stages_fixtures as rsf
from test_reading_stages import RECORD, group

DATA = Path(__file__).resolve().parent / "reading_stages_data"
CH7 = json.loads((DATA / "ch7.json").read_text(encoding="utf-8"))
CH5 = json.loads((DATA / "ch5.json").read_text(encoding="utf-8"))
GIB2 = 2 * 1024**3
NEW = {"stage-record.json", "raw-reply-page-1-main.txt"}


@pytest.fixture
def base():
    return rsf.baseline()


def counted(service):
    """What the cap sums: the files directly inside each run folder."""
    return {path: path.stat().st_size for path in service.root.glob("*/*") if path.is_file()}


def test_sc19_the_replies_and_the_record_of_a_combined_document_are_in_the_cap_total(base, local_model, monkeypatch):
    with group(base, local_model, rsf.gr1_replies()) as (manager, row):
        service, run_id, first = manager.receipts, row["id"], row["id"]
        document = row["document_id"]
        assert service.get(run_id)["status"] == "succeeded"
        folder = service.folder(run_id)
        total = counted(service)
        own = [folder / "raw-reply-page-1-main.txt", folder / "raw-reply-page-2-main.txt", folder / RECORD]
        assert all(path in total for path in own)
        assert not [path for path in total if path.parent.name.startswith("page-")]  # page-N/ files are not counted
        new = sum(total[path] for path in own)
        before = sum(total.values()) - new
        # T = the bytes before the replies and the record, plus one: the new files push the library over it.
        monkeypatch.setattr(receipt_service_module, "PDF_RUN_RESERVATION", GIB2 - (before + 1))
        refused, created = service.enqueue(document, vision=local_model["config"], force=True)
        assert created
        service.run(refused, rsf_work())
        assert service.get(refused)["status"] == "failed" and service.get(refused)["error"] == CH7["above"]["error"]
        # T = the full total: admitted.
        monkeypatch.setattr(receipt_service_module, "PDF_RUN_RESERVATION", GIB2 - sum(counted(service).values()))
        admitted, created = service.enqueue(document, vision=local_model["config"], force=True)
        local_model["raw_outputs"] = list(rsf.gr1_replies())
        service.run(admitted, rsf_work())
        assert service.get(admitted)["status"] == "succeeded"
        assert first != admitted


def rsf_work():
    from home_manager.core.jobs import Work
    return Work.detached()


def test_sc19_cap_admission_is_what_it_was_before_the_feature(base, local_model):
    """CH-7 replayed: a library at T - 1 admits and at T + 1 refuses with the same message, and 10 MiB under page-N/ changes nothing."""
    threshold = CH7["threshold"]
    for name, total, page_folder in (("below", threshold - 1, False), ("above", threshold + 1, False), ("below_with_page_folder", threshold - 1, True)):
        got = base.cap_case(local_model, total, page_folder)
        assert (got["status"], got["error"]) == (CH7[name]["status"], CH7[name]["error"]), name
        assert set(got["files"]) - set(CH7[name]["files"]) <= NEW, name
        assert set(CH7[name]["files"]) <= set(got["files"]), name


def test_sc19_a_crash_before_and_after_result_json_recovers_as_it_did(base, local_model):
    for name, after in (("crash_after_result", True), ("crash_before_result", False)):
        got = base.crash_case(local_model, after)
        want = CH7[name]
        for key in ("crashed", "status_after_crash", "status", "error", "result_present"):
            assert got[key] == want[key], (name, key)
        assert set(got["files_after"]) - set(want["files_after"]) <= NEW and set(want["files_after"]) <= set(got["files_after"])
        assert set(got["files"]) - set(want["files"]) <= NEW | {"raw-reply-page-1-main.txt"}


def test_sc19_the_check_runs_once_per_run(base, local_model, monkeypatch):
    calls = []
    real = Path.glob

    def counting(self, pattern, *args, **options):
        if pattern == "*/*":
            calls.append(self)
        return real(self, pattern, *args, **options)

    monkeypatch.setattr(Path, "glob", counting)
    with base.library() as (store, root):
        doc = base.add_document(store, "ph1.png", rsf.INPUT_FILES["receipt.png"])
        run_id, service = base.read(store, local_model, doc, raw=[rsf.replies()["R-MAIN"]])
        assert service.get(run_id)["status"] == "succeeded" and len(calls) == 1
        assert reading_stages.record(store, run_id) is not None


def test_sc19_no_new_setting_the_settings_responses_equal_the_characterization(base, local_model):
    found = base.plain(base.ch5(local_model))
    assert found["settings"] == CH5["settings"]
