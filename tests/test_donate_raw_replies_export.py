"""Donate raw replies, export half (specs/donate-raw-replies: SC-01 – SC-06, CK-STATIC, CK-NOSTORE; plan SL-01 holds the `test_ch_*` tests only).

The characterization (CH-1 – CH-7) is today's behaviour, captured once on HEAD before any `src/` or `evals/` change of the feature
(tests/donate_raw_replies_fixtures.py `capture_ch`) and committed under tests/donate_raw_replies_data/. It is never regenerated. The tests here prove the files load, say
what the contract says they say, and that the fixtures build the readings the later slices export, on synthetic libraries and the model doubles only.
"""

import ast
import contextlib
import io
import json
import logging
import os
import re
import tempfile
from types import SimpleNamespace
from unittest import mock
import zipfile

from fastapi.testclient import TestClient
import pytest

import donate_raw_replies_fixtures as dr
from evals import report
from evals.corpus import CaseInfo
from home_manager.app.api import create_app
from home_manager.documents import reading_stages
from home_manager.documents.pdf_reader import PDFPage, PDFResult
from home_manager.documents.receipt_schema import Region
from home_manager.library.scanner import ScanLimits
import reading_stages_fixtures as rsf

TODAYS_MEMBERS = ["cases/<masked>/answers.json", "cases/<masked>/original.jpg", "cases/<masked>/proposal.json", "manifest.json"]
CASE_KEYS = ["answers_format", "answers_from", "case_id", "document_type", "extraction_version", "home_currency", "original", "pages", "redacted", "source_kind"]


def kept(folder):
    """The names of the kept reply files in a run folder."""
    return sorted(path.name for path in folder.iterdir() if path.name.startswith("raw-reply-"))


def only_reply(folder, name):
    return (folder / name).read_text(encoding="utf-8")


# --- CH: the committed characterization ---------------------------------------------------------------------------------------------------------------------

def test_ch_files_load():
    for name in dr.CH_FILES:
        assert dr.ch_path(name).is_file(), name
    for name in dr.CH_FILES:
        if name.endswith(".json"):
            assert isinstance(dr.ch_json(name), dict), name
    assert zipfile.ZipFile(dr.ch_path("pre-feature.zip")).testzip() is None


def test_ch_1_the_pre_feature_bundle_is_todays_four_members_and_carries_no_raw_replies():
    saved = dr.ch_json("pre-feature.json")
    assert saved["members"] == TODAYS_MEMBERS
    with zipfile.ZipFile(dr.ch_path("pre-feature.zip")) as bundle:
        names = bundle.namelist()
        manifest = json.loads(bundle.read("manifest.json"))
        assert all(not dr.leaks(bundle.read(name)) for name in names)
    assert dr.masked_members(manifest, names) == TODAYS_MEMBERS
    assert dr.masked_manifest(manifest) == saved["manifest"]
    assert manifest["format"] == "home-manager-donation/1" and manifest["donor"] == "d07" and len(manifest["cases"]) == 1
    assert "raw_replies" not in manifest["cases"][0] and not [name for name in names if "raw-replies" in name]


def test_ch_6_the_manifest_case_keys_are_the_ten_of_today():
    saved = dr.ch_json("pre-feature.json")
    assert saved["case_keys"] == CASE_KEYS
    assert sorted(saved["manifest"]["cases"][0]) == CASE_KEYS


def test_ch_2_schema_is_a_fresh_librarys(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        assert dr.schema_of(manager) == dr.ch_json("ch2-schema.json")["sql"]


def test_ch_3_the_donate_panel_inventory_is_index_htmls():
    saved = dr.ch_json("ch3-donate-panel.json")
    assert {"ids": saved["ids"], "controls": saved["controls"]} == dr.panel_inventory()
    for name in ("donate-checks", "donate-export", "donate-donor", "donate-clear-boxes", "donate-bulk-all"):
        assert name in saved["ids"]
    assert ["button", "donate-export", "button"] in saved["controls"]


def test_ch_4_the_check_folder_holds_the_page_images_and_the_redaction_files_only():
    saved = dr.ch_json("ch4-check-folder.json")
    assert saved["without_box"] == ["pages/page-1.png"]
    assert saved["with_box"] == ["pages/boxes.json", "pages/page-1.png", "pages/redacted.png"]


def test_ch_5_the_pre_feature_case_loads_and_matches_its_bundle(tmp_path):
    saved = dr.ch_json("ch5-case.json")
    with zipfile.ZipFile(dr.ch_path("pre-feature.zip")) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
    case = saved["case_json"]
    assert case["case_id"] == manifest["cases"][0]["case_id"] and case["bundle_id"] == manifest["bundle_id"] and case["donor"] == "d07"
    assert case["split"] == case["added_at"] == dr.MASK and "raw_replies" not in case
    info = CaseInfo(**{**{key: value for key, value in case.items() if key != "format"}, "split": "test", "added_at": "2026-12-16T00:00:00Z"})
    assert info.status == "pending" and info.document_type == "receipt"
    assert saved["list_line"].startswith(f"{case['case_id']}  d07      pending   test  receipt")
    # Taken in again today, the zip gives the saved case (the same bytes but the two masked values).
    corpus, cases = dr.make_corpus(tmp_path / "corpus", [(dr.ch_path("pre-feature.zip"), "d07")], admit=False)
    assert cases == {"d07": [case["case_id"]]}
    again = json.loads((corpus.case_folder("d07", case["case_id"]) / "case.json").read_text(encoding="utf-8"))
    none = {"status": "none", "clockwise_rotation": None, "replies": [], "reason": None}  # SL-07 (FR-10, G-3): the one key intake now adds to a pre-feature case
    assert {**again, "split": dr.MASK, "added_at": dr.MASK} == {**case, "raw_replies": none}


def test_ch_7_the_head_allowlist_is_sorted_and_still_allowed():
    keys = dr.ch_json("ch7-allowed-keys.json")["keys"]
    assert keys == sorted(set(keys)) and len(keys) > 100
    assert {"stages", "not_run", "missing", "incompatible"} <= set(keys)
    assert set(keys) <= report.allowed_keys()  # a later slice may add the one key HD-3 accepts, and remove none


def test_ch_capture_never_overwrites_a_file(tmp_path):
    for name in dr.CH_FILES:
        (tmp_path / name).write_bytes(b"x")
    with pytest.raises(FileExistsError):
        dr.capture_ch(tmp_path)
    with pytest.raises(FileExistsError):
        dr.capture_ch()  # the committed folder: nothing is regenerated


# --- CH: the marker is in the reply and nowhere else ---------------------------------------------------------------------------------------------------------

def test_ch_fx_mark_is_in_the_run_folders_reply_and_in_no_database_value(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model)
        mark = dr.marker("PH")
        reply = found["folder"] / "raw-reply-page-1-main.txt"
        assert mark == "ZQX-RAW-DON-PH-1" and mark in reply.read_text(encoding="utf-8")
        assert dr.leaks(reply.read_bytes()) == [mark] and dr.leaks(reply.read_bytes(), [mark]) == [mark] and dr.leaks(reply.read_bytes(), ["ZQX-RAW-DON-OTHER-1"]) == []
        assert dr.database_leaks(manager) == {}
        assert dr.tree_leaks(manager.store.root) == {f"extracted/{found['parse_run_id']}/raw-reply-page-1-main.txt": [mark]}
        # The marker is in the reply bytes but in none of the reading's lines: the app never reads it.
        with manager.store.connection() as db:
            assert mark not in db.execute("SELECT result_json FROM parse_runs WHERE id=?", (found["parse_run_id"],)).fetchone()[0]
            assert db.execute("SELECT review_status FROM receipts WHERE id=?", (found["record_id"],)).fetchone()[0] == "verified"


def test_ch_shared_checks_see_a_change_and_an_escaped_marker(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.txt").write_text("one")
    before = dr.tree(tmp_path)
    assert before == dr.tree(tmp_path)
    (tmp_path / "a" / "two.txt").write_text("two")
    assert dr.tree(tmp_path) != before
    assert dr.leaks('{"x": "\\u0041 ZQX-RAW-DON-PH-1 and ZQX-RAW-DON-RS-2"}') == ["ZQX-RAW-DON-PH-1", "ZQX-RAW-DON-RS-2"]
    assert dr.leaks({"files": [b"nothing", "ZQX-RAW-DON-MX-1"]}) == ["ZQX-RAW-DON-MX-1"]
    assert dr.leaks(b"nothing here") == []


# --- CH: the named readings the later slices export ----------------------------------------------------------------------------------------------------------

def test_ch_fixtures_record_the_named_readings(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        rot = dr.fx_ph_rot(manager, local_model, name="rot.png", merchant="ROT CAFE")
        rs = dr.fx_rs(manager, local_model, name="rs.png", merchant="RS CAFE")
        mx = dr.fx_mx(manager, local_model, name="mx.pdf", merchant="MX CAFE")
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        txt = dr.fx_txt(manager, local_model, name="txt.pdf", merchant="TXT CAFE")
        assert kept(ph["folder"]) == ["raw-reply-page-1-main.txt"] and dr.marker("PH") in only_reply(ph["folder"], "raw-reply-page-1-main.txt")
        assert kept(rot["folder"]) == ["raw-reply-page-1-main.txt"] and dr.marker("PHR") in only_reply(rot["folder"], "raw-reply-page-1-main.txt")
        assert kept(rs["folder"]) == ["raw-reply-page-1-rescue.txt"] and dr.marker("RS") in only_reply(rs["folder"], "raw-reply-page-1-rescue.txt")
        assert kept(mx["folder"]) == ["raw-reply-page-2-main.txt"] and dr.marker("MX") in only_reply(mx["folder"], "raw-reply-page-2-main.txt")
        assert kept(sc2["folder"]) == ["raw-reply-page-1-main.txt", "raw-reply-page-2-main.txt"]
        assert dr.marker("S1") in only_reply(sc2["folder"], "raw-reply-page-1-main.txt") and dr.marker("S2") in only_reply(sc2["folder"], "raw-reply-page-2-main.txt")
        assert kept(txt["folder"]) == []
        with manager.store.connection() as db:
            options = {row[0]: json.loads(row[1])["clockwise_rotation"] for row in db.execute("SELECT id,options_json FROM parse_runs")}
        assert options[ph["parse_run_id"]] == 0 and options[rot["parse_run_id"]] == 90
        for found in (ph, rot, rs, mx, sc2, txt):
            record = reading_stages.record(manager.store, found["parse_run_id"])
            assert record is not None and record["pages"]
        # Each reply is a distinct marker, in the reply and in no database value.
        assert dr.database_leaks(manager) == {}
        assert sorted(dr.tree_leaks(manager.store.root).values()) == sorted([[dr.marker("PH")], [dr.marker("PHR")], [dr.marker("RS")], [dr.marker("MX")], [dr.marker("S1")], [dr.marker("S2")]])


def test_ch_fixture_huge_is_refused_by_the_keeper_and_a_hand_check_and_a_built_check_are_one_row(tmp_path):
    with rsf.chunked_model() as model, dr.library(tmp_path, model) as manager:
        huge = dr.fx_huge(manager, model)
        assert kept(huge["folder"]) == []
        record = reading_stages.record(manager.store, huge["parse_run_id"])
        reader = [stage for stage in record["pages"][0]["stages"] if stage["name"] == "image_reader"][0]
        assert reader["raw_reply"] == {"status": "missing", "reason": "too_large"}
        assert len(dr.huge_reply("HUGE", ["x"]).encode("utf-8")) == 1_048_577 and dr.database_leaks(manager) == {}


def test_ch_a_built_check_and_a_check_by_hand_export_one_case_each_and_the_boxed_one_carries_no_reading(tmp_path, local_model):
    """What SL-01 pinned about today's export that still holds: three cases, the originals, the answers' sources, no write into a run folder. The reading is SC-01 and SC-02 below."""
    with dr.library(tmp_path, local_model) as manager:
        built = dr.fx_ph(manager, local_model, name="built.png", merchant="BUILT CAFE")
        by_hand = dr.fx_ph(manager, local_model, case="PHH", name="hand.png", merchant="HAND CAFE")
        boxed = dr.fx_ph(manager, local_model, case="PHB", name="boxed.png", merchant="BOXED CAFE")
        ids = [dr.built_check(manager, built["record_id"]), dr.hand_check(manager, by_hand["record_id"], merchant="HAND CAFE"),
               dr.hand_check(manager, boxed["record_id"], redactions=dr.BOX, merchant="BOXED CAFE")]
        before = dr.tree(manager.store.root / "extracted")
        exported, path = dr.export_zip(manager, ids)
        bundle = dr.read_zip(path)
        assert exported["cases"] == 3 and set(exported) == {"bundle_id", "name", "cases", "bytes", "with_reading"} and exported["with_reading"] == 2
        assert dr.tree(manager.store.root / "extracted") == before  # an export writes nothing into a run folder
        for index in range(3):
            assert sorted(bundle.case(index)) == sorted([*CASE_KEYS, "raw_replies"])
            assert sorted(name for name in bundle.files(index) if not name.startswith("raw-replies/")) in (["answers.json", "original.jpg", "proposal.json"], ["answers.json", "original.png", "proposal.json"])
        assert [case["redacted"] for case in bundle.manifest["cases"]] == [False, False, True]
        assert [case["answers_from"] for case in bundle.manifest["cases"]] == ["review", "check", "check"]
        assert [case["raw_replies"]["status"] for case in bundle.manifest["cases"]] == ["included", "included", "left_out"]
        again, second = dr.export_zip(manager, ids[:1])
        assert dr.same_as(dr.read_zip(second), bundle) == []  # the same check exported twice is the same case but for its ids
        assert "answers.json" in dr.same_as(bundle, bundle, 0, 1)  # two different checks differ


# --- CH: FX-BUNDLE and FX-CORPUS ----------------------------------------------------------------------------------------------------------------------------

def test_ch_bundle_writer_changes_one_thing_and_the_corpus_takes_a_bundle(tmp_path):
    source = dr.ch_path("pre-feature.zip")
    case_id = dr.read_zip(source).case()["case_id"]
    other = dr.rewrite_bundle(source, tmp_path / "other.zip", manifest=lambda manifest: manifest.update(bundle_id="f" * 32), add={"extra.txt": b"x"})
    again = dr.read_zip(other)
    assert again.manifest["bundle_id"] == "f" * 32 and again.names == sorted([*dr.read_zip(source).names, "extra.txt"]) and again.members["extra.txt"] == b"x"
    assert list(zipfile.ZipFile(other).namelist())[-1] == "manifest.json"
    renamed = dr.rewrite_bundle(source, tmp_path / "renamed.zip", rename={f"cases/{case_id}/answers.json": f"cases/{case_id}/answers.txt"}, drop=[f"cases/{case_id}/proposal.json"])
    assert f"cases/{case_id}/answers.txt" in dr.read_zip(renamed).members and f"cases/{case_id}/proposal.json" not in dr.read_zip(renamed).members
    corpus, cases = dr.make_corpus(tmp_path / "corpus", [(source, "d07")])
    assert [case.info.status for case in corpus.cases()] == ["admitted"] and cases == {"d07": [case_id]} and corpus.case(case_id).info.split == "test"
    assert not corpus.synthetic


# --- reader: which replies a reading carries, or why not (FR-02, FR-03, G-1, G-2, G-11; plan SL-03) ---------------------------------------------------------------

def donated(manager, found):
    """`reading_stages.donation_replies` of a recorded reading, given its stored `result_json` as the export will."""
    with manager.store.connection() as db:
        result = json.loads(db.execute("SELECT result_json FROM parse_runs WHERE id=?", (found["parse_run_id"],)).fetchone()[0])
    return reading_stages.donation_replies(manager.store, found["parse_run_id"], result)


def outcome(manager, found):
    """(the reason, or the reply names) of `donated`."""
    reading = donated(manager, found)
    assert (reading.replies is None) != (reading.reason is None), "exactly one of replies and reason is set"
    return reading.reason if reading.replies is None else [reply.name for reply in reading.replies]


@contextlib.contextmanager
def faulted(folder):
    """A fault the block makes in a run folder is undone at its end: every file as it was."""
    saved = {path.name: path.read_bytes() for path in folder.iterdir()}
    try:
        yield
    finally:
        for path in folder.iterdir():  # a fault may have left a folder or a link where a file was
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        for name, data in saved.items():
            (folder / name).write_bytes(data)


def edit_record(folder, change):
    path = folder / reading_stages.RECORD_FILE
    found = json.loads(path.read_text(encoding="utf-8"))
    change(found)
    path.write_text(json.dumps(found, sort_keys=True), encoding="utf-8")


def readers(found):
    """The `image_reader` stages of a record, in page order."""
    return [stage for page in found["pages"] for stage in page["stages"] if stage["name"] == "image_reader"]


def test_reader_gives_each_kind_of_reading_its_replies_byte_identical(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        rot = dr.fx_ph_rot(manager, local_model, name="rot.png", merchant="ROT CAFE")
        rs = dr.fx_rs(manager, local_model, name="rs.png", merchant="RS CAFE")
        mx = dr.fx_mx(manager, local_model, name="mx.pdf", merchant="MX CAFE")
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        txt = dr.fx_txt(manager, local_model, name="txt.pdf", merchant="TXT CAFE")
        assert outcome(manager, ph) == ["page-1-main.txt"] and outcome(manager, rot) == ["page-1-main.txt"]
        assert outcome(manager, rs) == ["page-1-rescue.txt"]
        assert outcome(manager, mx) == ["page-2-main.txt"]  # the text page has none
        assert outcome(manager, sc2) == ["page-1-main.txt", "page-2-main.txt"]
        assert outcome(manager, txt) == "text_only"
        for found, file, case in ((ph, "raw-reply-page-1-main.txt", "PH"), (rs, "raw-reply-page-1-rescue.txt", "RS"), (mx, "raw-reply-page-2-main.txt", "MX")):
            [reply] = donated(manager, found).replies
            assert reply.data == (found["folder"] / file).read_bytes() and dr.marker(case) in reply.data.decode("utf-8")
            assert reply.region is None and reply.attempt == ("rescue" if case == "RS" else "main")
            record = reading_stages.record(manager.store, found["parse_run_id"])
            assert [reply.prompt_version] == [stage["prompt_version"] for stage in readers(record)]
        first, second = donated(manager, sc2).replies
        assert (first.page, second.page) == (1, 2) and dr.marker("S1") in first.data.decode("utf-8") and dr.marker("S2") in second.data.decode("utf-8")
        assert donated(manager, txt).replies is None
        assert reading_stages.read_reply_file(ph["folder"] / "raw-reply-page-1-main.txt") == donated(manager, ph).replies[0].data


def test_reader_a_text_pdf_is_text_only_even_with_no_record_and_a_photo_without_one_is_no_record(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        txt = dr.fx_txt(manager, local_model, name="txt.pdf", merchant="TXT CAFE")
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        mx = dr.fx_mx(manager, local_model, name="mx.pdf", merchant="MX CAFE")
        for found in (txt, ph, mx):
            (found["folder"] / reading_stages.RECORD_FILE).unlink()
        assert outcome(manager, txt) == "text_only"  # G-2: text_only > no_record
        assert outcome(manager, ph) == "no_record" and outcome(manager, mx) == "no_record"


def test_reader_sc05_each_fault_leaves_the_reading_without_replies_and_names_its_reason(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        folder, two = ph["folder"], sc2["folder"]
        reply, second = folder / "raw-reply-page-1-main.txt", two / "raw-reply-page-2-main.txt"
        assert outcome(manager, ph) == ["page-1-main.txt"] and outcome(manager, sc2) == ["page-1-main.txt", "page-2-main.txt"]

        def alter(change, found=ph, expected="incomplete"):
            with faulted(found["folder"]):
                change()
                assert outcome(manager, found) == expected, change

        alter(lambda: (folder / reading_stages.RECORD_FILE).unlink(), expected="no_record")  # V1
        alter(lambda: (folder / reading_stages.RECORD_FILE).write_text("{not json"), expected="no_record")  # V1b
        alter(lambda: edit_record(folder, lambda found: found.update(run_id="0" * 32)), expected="no_record")  # V1b
        alter(lambda: edit_record(folder, lambda found: readers(found)[0]["raw_reply"].update(status="missing", reason="too_large", bytes=None)))  # V2
        alter(lambda: edit_record(folder, lambda found: readers(found)[0].pop("raw_reply")))
        alter(lambda: reply.unlink())  # V3
        alter(lambda: reply.write_bytes(reply.read_bytes() + b" "))  # V4
        alter(lambda: reply.write_bytes(reply.read_bytes()[:-1]))  # V4b
        alter(lambda: reply.write_bytes(reply.read_bytes()[:-1] + b"\xff"))  # V8 (G-1): the same length, not UTF-8
        alter(lambda: reply.write_bytes(reply.read_bytes().replace(b"ZQX", b"ZQ\xc3")))  # V8: a lone lead byte, the same length
        alter(lambda: (reply.unlink(), reply.mkdir()))  # not a regular file
        alter(lambda: (reply.unlink(), os.symlink(two / "raw-reply-page-1-main.txt", reply)))  # a link is not a regular file
        big = reply.read_bytes() + b" " * reading_stages.RAW_REPLY_LIMIT  # V6: over 1 MiB, with the record's bytes edited to match
        alter(lambda: (reply.write_bytes(big), edit_record(folder, lambda found: readers(found)[0]["raw_reply"].update(bytes=len(big)))))
        for name in ("page-1-main.txt", "raw-reply-page-1-rescue.txt", "raw-reply-page-2-main.txt", "../raw-reply-page-1-main.txt", "stage-record.json", None, 7):  # V7
            alter(lambda name=name: edit_record(folder, lambda found: readers(found)[0]["raw_reply"].update(file=name)))
        alter(lambda: edit_record(folder, lambda found: readers(found)[0].update(attempt="rescue")))  # the file is main's
        alter(lambda: edit_record(folder, lambda found: readers(found)[0].update(prompt_version="a/b")))
        alter(lambda: edit_record(folder, lambda found: readers(found)[0]["raw_reply"].update(bytes=True)))
        alter(lambda: edit_record(folder, lambda found: readers(found)[0]["raw_reply"].update(bytes="5")))
        alter(lambda: edit_record(folder, lambda found: found.update(pages="x")))
        alter(lambda: edit_record(folder, lambda found: found["pages"].append(dict(found["pages"][0]))))  # a unit listed twice
        alter(lambda: edit_record(folder, lambda found: found["pages"][0].update(page=[1])))
        alter(lambda: edit_record(folder, lambda found: found["pages"][0].update(region=3)))  # an entry for a unit the reading has no place for
        alter(lambda: edit_record(folder, lambda found: found["pages"].append({"page": 2, "region": None, "path": "photo", "stages": list(found["pages"][0]["stages"][:1])})))
        alter(lambda: second.unlink(), found=sc2)  # V9: page 2 gone, page 1 intact: none at all
        alter(lambda: edit_record(two, lambda found: found["pages"].pop(1)), found=sc2)  # V10
        assert outcome(manager, ph) == ["page-1-main.txt"] and outcome(manager, sc2) == ["page-1-main.txt", "page-2-main.txt"]  # every fault was undone


def test_reader_sc05_v9_gives_no_reply_of_a_reading_missing_one(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        (sc2["folder"] / "raw-reply-page-2-main.txt").unlink()
        reading = donated(manager, sc2)
        assert reading.replies is None and reading.reason == "incomplete"  # page 1's reply is intact and still not given


def test_reader_a_read_error_for_one_reply_is_unreadable_and_logs_only_the_run_and_the_error_class(tmp_path, local_model, monkeypatch, caplog):
    with dr.library(tmp_path, local_model) as manager:
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        real, seen = reading_stages.read_reply_file, []

        def failing(path):
            seen.append(path.name)
            if path.name == "raw-reply-page-2-main.txt":
                raise PermissionError(13, "denied", str(path))
            return real(path)

        monkeypatch.setattr(reading_stages, "read_reply_file", failing)
        caplog.set_level(logging.DEBUG)
        caplog.clear()
        reading = donated(manager, sc2)
        assert (reading.replies, reading.reason) == (None, "unreadable") and seen == ["raw-reply-page-1-main.txt", "raw-reply-page-2-main.txt"]
        assert [record.getMessage() for record in caplog.records] == [f"raw reply not donated run={sc2['parse_run_id']} error=PermissionError"]
        assert not dr.leaks([record.getMessage() for record in caplog.records]) and not dr.leaks(json.dumps([record.__dict__ for record in caplog.records], default=str))
        assert str(tmp_path) not in json.dumps([record.__dict__ for record in caplog.records], default=str)
        caplog.clear()
        assert outcome(manager, ph) == ["page-1-main.txt"] and caplog.records == []  # the other reading, and a healthy one, logs nothing
        # G-2: unreadable > incomplete, whichever unit it is.
        (sc2["folder"] / "raw-reply-page-1-main.txt").unlink()
        assert outcome(manager, sc2) == "unreadable"
        monkeypatch.setattr(reading_stages, "read_reply_file", real)
        assert outcome(manager, sc2) == "incomplete"


def test_reader_a_stat_error_is_unreadable_and_any_other_failure_never_raises(tmp_path, local_model, caplog):
    with dr.library(tmp_path, local_model) as manager:
        ph = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        run = ph["parse_run_id"]
        with manager.store.connection() as db:
            result = json.loads(db.execute("SELECT result_json FROM parse_runs WHERE id=?", (run,)).fetchone()[0])
        caplog.set_level(logging.DEBUG)
        reply = ph["folder"] / "raw-reply-page-1-main.txt"
        real = type(reply).lstat

        def denied(path, *args, **kwargs):
            if path.name == reply.name:
                raise PermissionError(13, "denied")
            return real(path, *args, **kwargs)

        with mock.patch.object(type(reply), "lstat", denied):
            assert reading_stages.donation_replies(manager.store, run, result).reason == "unreadable"
        for store, run_id, value in ((manager.store, run, {}), (manager.store, run, None), (manager.store, "not a run id", result), (SimpleNamespace(root=None), run, result)):
            caplog.clear()
            reading = reading_stages.donation_replies(store, run_id, value)
            assert (reading.replies, reading.reason) == (None, "unreadable")
            assert len(caplog.records) == 1 and caplog.records[0].getMessage().startswith("raw reply not donated run=") and "error=" in caplog.records[0].getMessage()
        assert reading_stages.donation_replies(manager.store, run, result).reason is None


def test_reader_a_reply_over_the_limit_or_failed_to_write_is_incomplete(tmp_path):
    with rsf.chunked_model() as model, dr.library(tmp_path / "huge", model) as manager:
        huge = dr.fx_huge(manager, model)
        assert outcome(manager, huge) == "incomplete"  # V2: the record says missing/too_large


def test_reader_a_reply_that_failed_to_write_at_reading_time_is_incomplete(tmp_path, local_model):
    real = reading_stages.write_atomic

    def failing(path, *args, **kwargs):
        if path.name.startswith("raw-reply-"):
            raise OSError("disk full")
        return real(path, *args, **kwargs)

    with dr.library(tmp_path, local_model) as manager, mock.patch.object(reading_stages, "write_atomic", failing):
        found = dr.fx_ph(manager, local_model)
        assert [stage["raw_reply"] for stage in readers(reading_stages.record(manager.store, found["parse_run_id"]))] == [{"status": "missing", "reason": "write_failed"}]
        assert outcome(manager, found) == "incomplete"  # V2b


def test_reader_raw_replies_keeps_its_behaviour_for_its_callers(tmp_path, local_model):
    """G-11: a reply the donation reader refuses is still listed by `raw_replies`, which does not compare sizes or decode."""
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model)
        reply = found["folder"] / "raw-reply-page-1-main.txt"
        original = reply.read_bytes()
        reply.write_bytes(original + b" ")
        assert outcome(manager, found) == "incomplete"
        assert reading_stages.raw_replies(manager.store, found["parse_run_id"]) == [{"page": 1, "region": None, "attempt": "main", "status": "kept", "bytes": original + b" "}]


def hand_made(tmp_path, pages, entries, files):
    """A result of PDF `pages` (a list of (method, [region numbers])), a record of `entries` ((page, region, attempt, file) as image readers) and `files` {name: bytes}, in a store
    of a temporary folder: (store, run id, result dict)."""
    run_id, store = "ab" * 16, SimpleNamespace(root=tmp_path)
    folder = tmp_path / "extracted" / run_id
    folder.mkdir(parents=True)
    result = PDFResult(input_hash="a" * 64, pages=[PDFPage(number=number, method=method, lines=[], regions=[Region(number=n, bbox=(0, 0, 1, 1)) for n in regions])
                                                    for number, (method, regions) in enumerate(pages, 1)]).model_dump(mode="json")
    record = {"schema": reading_stages.RECORD_SCHEMA, "run_id": run_id, "parser_version": "x", "pages": [
        {"page": page, "region": region, "path": "photo", "stages": [{"name": "image_reader", "status": "ran", "prompt_version": "receipt-vision-v7-lines", "attempt": attempt,
                                                                       "raw_reply": {"status": "kept", "file": file, "bytes": len(files.get(file, b""))}}]}
        for page, region, attempt, file in entries]}
    (folder / reading_stages.RECORD_FILE).write_text(json.dumps(record), encoding="utf-8")
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return store, run_id, result


def test_reader_a_page_subset_keeps_the_original_page_numbers_and_regions_are_named(tmp_path):
    """SC-03-V2 at function level: the vision pages of a hand-made PDF result are 2 and 3, so the replies are page 2 and page 3, never 1 and 2."""
    files = {"raw-reply-page-2-main.txt": b"two", "raw-reply-page-3-region-1-main.txt": "un caf\u00e9".encode("utf-8"), "raw-reply-page-3-region-2-rescue.txt": b"three"}
    entries = [(3, 2, "rescue", "raw-reply-page-3-region-2-rescue.txt"), (2, None, "main", "raw-reply-page-2-main.txt"), (3, 1, "main", "raw-reply-page-3-region-1-main.txt")]
    store, run_id, result = hand_made(tmp_path, [("embedded_text", []), ("vision_model", []), ("vision_model", [1, 2])], entries, files)
    reading = reading_stages.donation_replies(store, run_id, result)
    assert reading.reason is None
    assert [(reply.page, reply.region, reply.attempt, reply.name, reply.data) for reply in reading.replies] == [
        (2, None, "main", "page-2-main.txt", b"two"), (3, 1, "main", "page-3-region-1-main.txt", "un caf\u00e9".encode("utf-8")),
        (3, 2, "rescue", "page-3-region-2-rescue.txt", b"three")]
    assert {reply.prompt_version for reply in reading.replies} == {"receipt-vision-v7-lines"}
    # The same record against a reading that has a region fewer, or an entry for the text page, or one whole page read in regions, is not the reading.
    for pages in ([("embedded_text", []), ("vision_model", []), ("vision_model", [1])], [("vision_model", []), ("vision_model", []), ("vision_model", [1, 2])],
                  [("embedded_text", []), ("vision_model", [1]), ("vision_model", [1, 2])]):
        store, run_id, result = hand_made(tmp_path / str(len(pages)) / str(len(str(pages))), pages, entries, files)
        assert reading_stages.donation_replies(store, run_id, result).reason == "incomplete", pages
    store, run_id, result = hand_made(tmp_path / "text", [("embedded_text", []), ("embedded_text", [])], entries, files)
    assert reading_stages.donation_replies(store, run_id, result).reason == "text_only"


# --- export: SC-01 – SC-06, CK-STATIC, CK-NOSTORE (FR-01 – FR-06, FR-10; plan SL-04) ---------------------------------------------------------------------------

URL = "http://127.0.0.1:8765"
REASONS = {"redacted", "text_only", "no_record", "incomplete", "unreadable"}


@pytest.fixture
def app(tmp_path, local_model):
    """The real app on a managed library (as tests/test_donation_api.py): (client, manager, model)."""
    api = create_app(tmp_path / "control", "t", limits=ScanLimits(stability_seconds=0))
    with TestClient(api, base_url=URL, headers={"Authorization": "Bearer t"}) as client:
        manager = api.state.manager
        manager.configure(str(tmp_path / "managed"))
        yield client, manager, local_model


def post(client, ids, donor="d07"):
    return client.post("/api/donations/bundles", json={"check_ids": list(ids), "donor": donor})


def stage_readers(manager, found):
    return readers(reading_stages.record(manager.store, found["parse_run_id"]))


def options_of(manager, found):
    with manager.store.connection() as db:
        return json.loads(db.execute("SELECT options_json FROM parse_runs WHERE id=?", (found["parse_run_id"],)).fetchone()[0])


def check_man(manager, bundle, index, found, *, forbidden=()):
    """C-MAN of an `included` case whose reading is `found`: the exact key set, each reply member listed and equal to the run folder's file, nothing else under raw-replies/."""
    case = bundle.case(index)
    raw = case["raw_replies"]
    assert set(raw) == {"status", "clockwise_rotation", "replies"} and raw["status"] == "included"
    record = reading_stages.record(manager.store, found["parse_run_id"])
    by_place = {(stage_page["page"], stage_page["region"]): [stage for stage in stage_page["stages"] if stage["name"] == "image_reader"][0] for stage_page in record["pages"]
                if stage_page["path"] != "pdf"}
    assert raw["clockwise_rotation"] == (0 if found.get("pdf") else options_of(manager, found)["clockwise_rotation"])
    listed = []
    for reply in raw["replies"]:
        assert set(reply) == {"file", "page", "region", "attempt", "prompt_version", "bytes"}
        stage = by_place[(reply["page"], reply["region"])]
        name = f"page-{reply['page']}" + (f"-region-{reply['region']}" if reply["region"] else "") + f"-{reply['attempt']}.txt"
        assert reply["file"] == f"cases/{case['case_id']}/raw-replies/{name}" and reply["attempt"] in ("main", "rescue") and reply["attempt"] == stage["attempt"]
        assert reply["prompt_version"] == stage["prompt_version"] and reply["bytes"] == len(bundle.members[reply["file"]]) <= reading_stages.RAW_REPLY_LIMIT
        assert bundle.members[reply["file"]] == (found["folder"] / f"raw-reply-{name}").read_bytes()
        bundle.members[reply["file"]].decode("utf-8")
        listed.append(reply["file"])
    assert sorted(name for name in bundle.members if name.startswith(f"cases/{case['case_id']}/raw-replies/")) == sorted(listed)
    manifest_text = bundle.members["manifest.json"].decode("utf-8")
    for value in (found["parse_run_id"], str(manager.store.root), *(stage["model_id"] for stage in stage_readers(manager, found)), *forbidden):
        assert value and value not in manifest_text
    assert not dr.leaks(manifest_text) and bundle.manifest["format"] == "home-manager-donation/1"
    assert sorted(case) == sorted([*CASE_KEYS, "raw_replies"])
    return raw


def left_out(bundle, index, reason):
    case = bundle.case(index)
    assert case["raw_replies"] == {"status": "left_out", "reason": reason}
    assert not [name for name in bundle.members if name.startswith(f"cases/{case['case_id']}/raw-replies/")]


def reread(manager, model, found, case):
    """The document read again from the start (a new reading with a new marked reply) and Recorded: a new parse run and extraction run. A check by hand keeps the old ones."""
    model["raw_outputs"] = [dr.marked_reply(case, found["lines"])]
    parse = manager.start_receipt(found["doc_id"], force=True)
    dr.settle(manager)
    dr.reasoning_by(model, [json.dumps(output) for output in found["outputs"]])
    manager.start_extraction(found["doc_id"], parse["run_id"], True)
    dr.settle(manager)
    model.pop("by_schema", None)
    assert not model["raw_outputs"]
    return parse["run_id"]


def extract_again(manager, model, found):
    """Extract the same reading again (force): the record moves to a new extraction run, so a built check of it is stale."""
    dr.reasoning_by(model, [json.dumps(output) for output in found["outputs"]])
    manager.start_extraction(found["doc_id"], found["parse_run_id"], True)
    dr.settle(manager)
    model.pop("by_schema", None)


def exports_of(manager):
    return sorted(path.name for path in (manager.store.root / "Donations" / "exports").glob("*") if path.is_file()) if (manager.store.root / "Donations" / "exports").exists() else []


def test_sc01_a_photo_check_carries_its_reply_and_the_reply_is_in_the_zip_and_nowhere_else(app, caplog):
    client, manager, model = app
    found = dr.fx_ph(manager, model, name="ph.png", merchant="PH CAFE")
    caplog.set_level(logging.DEBUG)
    check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
    assert dr.check_folder_files(manager, check) == dr.ch_json("ch4-check-folder.json")["without_box"]
    assert dr.tree_leaks(manager.store.root / "Donations") == {}
    schema, run_tree = dr.schema_of(manager), dr.tree(found["folder"])
    response = post(client, [check])
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"bundle_id", "name", "cases", "bytes", "with_reading"} and body["cases"] == 1 and body["with_reading"] == 1
    assert re.fullmatch(r"[0-9a-f]{32}", body["bundle_id"]) and re.fullmatch(r"donation-[0-9a-f]{12}\.zip", body["name"]) and not dr.leaks(response.text)
    download = client.get(f"/api/donations/bundles/{body['name']}")
    assert download.status_code == 200 and download.content == (manager.store.root / "Donations" / "exports" / body["name"]).read_bytes()
    assert dr.marker("PH").encode() in zipfile.ZipFile(io.BytesIO(download.content)).read("cases/" + dr.read_zip(io.BytesIO(download.content)).case()["case_id"] + "/raw-replies/page-1-main.txt")
    bundle = dr.read_zip(manager.store.root / "Donations" / "exports" / body["name"])
    case_id = bundle.case()["case_id"]
    assert sorted(bundle.names) == sorted(["manifest.json", f"cases/{case_id}/original.jpg", f"cases/{case_id}/answers.json", f"cases/{case_id}/proposal.json",
                                           f"cases/{case_id}/raw-replies/page-1-main.txt"])
    assert list(zipfile.ZipFile(manager.store.root / "Donations" / "exports" / body["name"]).namelist())[-1] == "manifest.json"
    reply = bundle.members[f"cases/{case_id}/raw-replies/page-1-main.txt"]
    assert reply == (found["folder"] / "raw-reply-page-1-main.txt").read_bytes() and dr.marker("PH") in reply.decode("utf-8")
    raw = check_man(manager, bundle, 0, found)
    assert raw["clockwise_rotation"] == 0 and raw["replies"] == [{"file": f"cases/{case_id}/raw-replies/page-1-main.txt", "page": 1, "region": None, "attempt": "main",
                                                                   "prompt_version": stage_readers(manager, found)[0]["prompt_version"], "bytes": len(reply)}]
    for text in (client.get("/api/donations").text, client.get(f"/api/donations/checks/{check}").text, client.get("/api/donations/bundles/not-a-bundle").text):
        assert not dr.leaks(text)
    assert dr.database_leaks(manager) == {}
    assert dr.tree_leaks(manager.store.root / "Donations") == {}  # the zip is deflated, so the marker is not visible in it; nothing else holds it
    assert not dr.leaks([record.getMessage() for record in caplog.records]) and dr.tree(found["folder"]) == run_tree and dr.schema_of(manager) == schema
    assert dr.schema_of(manager) == dr.ch_json("ch2-schema.json")["sql"]
    with manager.store.connection() as db:
        assert db.execute("SELECT exported_in FROM donation_checks WHERE id=?", (check,)).fetchone()[0] == body["name"]


def test_sc01_the_reply_is_in_the_zip_only_and_the_zip_holds_it_for_a_rotated_reading_too(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        rot = dr.fx_ph_rot(manager, local_model, name="rot.png", merchant="ROT CAFE")
        _, path = dr.export_zip(manager, [dr.hand_check(manager, rot["record_id"], merchant="ROT CAFE")])
        bundle = dr.read_zip(path)
        assert check_man(manager, bundle, 0, rot)["clockwise_rotation"] == 90  # R5
        assert dr.leaks(bundle.files()["raw-replies/page-1-main.txt"]) == [dr.marker("PHR")]
        assert dr.leaks({name: data for name, data in bundle.members.items() if "raw-replies" not in name}) == []


def test_sc01_v1_a_built_check_and_a_check_by_hand_carry_the_same_reading(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        by_hand = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
        _, hand = dr.export_zip(manager, [by_hand])
        manager.donations().delete(by_hand)
        _, built = dr.export_zip(manager, [dr.built_check(manager, found["record_id"])])
        first, second = dr.read_zip(hand), dr.read_zip(built)
        assert first.case()["answers_from"] == "check" and second.case()["answers_from"] == "review"
        one, two = check_man(manager, first, 0, found), check_man(manager, second, 0, found)
        names = lambda raw: [{**reply, "file": reply["file"].split("/", 2)[2]} for reply in raw["replies"]]  # noqa: E731
        assert names(one) == names(two) and one["clockwise_rotation"] == two["clockwise_rotation"]
        assert first.files()["raw-replies/page-1-main.txt"] == second.files()["raw-replies/page-1-main.txt"]


def test_sc01_v2_a_check_by_hand_keeps_the_reading_it_started_from_when_the_document_is_read_again(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
        newer = reread(manager, local_model, found, "PH2")
        assert newer != found["parse_run_id"] and dr.leaks((dr.run_folder(manager, newer) / "raw-reply-page-1-main.txt").read_bytes()) == [dr.marker("PH2")]
        _, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        check_man(manager, bundle, 0, found)
        assert dr.leaks(bundle.members) == [dr.marker("PH")] and bundle.files()["raw-replies/page-1-main.txt"] == (found["folder"] / "raw-reply-page-1-main.txt").read_bytes()
        assert dr.marker("PH2").encode() not in b"".join(bundle.members.values())


def test_sc01_v3_a_built_check_of_a_record_read_again_is_refused_as_stale_and_no_zip_is_written(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        check = dr.built_check(manager, found["record_id"])
        extract_again(manager, local_model, found)
        with pytest.raises(ValueError, match="read again after you donated it"):
            manager.donations().export([check])
        assert exports_of(manager) == []


def test_sc01_v4_the_same_check_exported_twice_gives_two_zips_and_stores_nothing_between(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
        with manager.store.connection() as db:
            before = dict(db.execute("SELECT * FROM donation_checks WHERE id=?", (check,)).fetchone())
        schema = dr.schema_of(manager)
        (one, first), (two, second) = dr.export_zip(manager, [check]), dr.export_zip(manager, [check])
        assert one["bundle_id"] != two["bundle_id"] and first != second and one["with_reading"] == two["with_reading"] == 1
        for path in (first, second):
            check_man(manager, dr.read_zip(path), 0, found)
        with manager.store.connection() as db:
            after = dict(db.execute("SELECT * FROM donation_checks WHERE id=?", (check,)).fetchone())
        assert {key for key in before if before[key] != after[key]} <= {"exported_in", "exported_at"} and dr.schema_of(manager) == schema == dr.ch_json("ch2-schema.json")["sql"]
        assert dr.database_leaks(manager) == {}


def test_sc01_v5_sc02_v2_sc02_v3_a_two_case_bundle_follows_each_cases_own_boxes_and_the_manifest_is_the_snapshot(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        plain = dr.fx_ph(manager, local_model, name="plain.png", merchant="PLAIN CAFE")
        boxed = dr.fx_ph(manager, local_model, case="PHB", name="boxed.png", merchant="BOXED CAFE")
        checks = [dr.hand_check(manager, plain["record_id"], merchant="PLAIN CAFE"), dr.hand_check(manager, boxed["record_id"], redactions=dr.BOX, merchant="BOXED CAFE")]
        exported, path = dr.export_zip(manager, checks)
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 1 and exported["cases"] == 2
        check_man(manager, bundle, 0, plain)
        left_out(bundle, 1, "redacted")
        assert [case["redacted"] for case in bundle.manifest["cases"]] == [False, True] and dr.leaks(bundle.members["manifest.json"]) == []
        masked = dr.masked_manifest(bundle.manifest)
        reply = masked["cases"][0]["raw_replies"]["replies"][0]
        assert reply["bytes"] == len(bundle.files(0)["raw-replies/page-1-main.txt"])
        reply.update(bytes=MASK_BYTES, file=reply["file"].replace(bundle.case()["case_id"], dr.MASK))
        masked["cases"][0]["raw_replies"]["replies"][0] = reply
        masked["cases"][0]["pages"] = masked["cases"][1]["pages"] = "<n>"
        masked["donor"], expected_prompt = "d07", reply["prompt_version"]
        assert re.fullmatch(r"[A-Za-z0-9._-]{1,64}", expected_prompt)
        assert masked == {"format": "home-manager-donation/1", "bundle_id": dr.MASK, "donor": "d07", "created_at": dr.MASK, "cases": [
            {"case_id": dr.MASK, "document_type": "receipt", "source_kind": "scan", "redacted": False, "pages": "<n>", "original": f"cases/{dr.MASK}/original.jpg",
             "extraction_version": masked["cases"][0]["extraction_version"], "home_currency": None, "answers_format": masked["cases"][0]["answers_format"], "answers_from": "check",
             "raw_replies": {"status": "included", "clockwise_rotation": 0, "replies": [{"file": f"cases/{dr.MASK}/raw-replies/page-1-main.txt", "page": 1, "region": None,
                                                                                            "attempt": "main", "prompt_version": expected_prompt, "bytes": MASK_BYTES}]}},
            {"case_id": dr.MASK, "document_type": "receipt", "source_kind": "scan", "redacted": True, "pages": "<n>", "original": f"cases/{dr.MASK}/original.png",
             "extraction_version": masked["cases"][0]["extraction_version"], "home_currency": None, "answers_format": masked["cases"][0]["answers_format"], "answers_from": "check",
             "raw_replies": {"status": "left_out", "reason": "redacted"}}]}
        # SC-02-V3: for every case of every zip made here, redacted implies left out for redaction.
        for case in bundle.manifest["cases"]:
            assert not case["redacted"] or case["raw_replies"] == {"status": "left_out", "reason": "redacted"}


MASK_BYTES = "<bytes>"


def test_sc02_a_box_drops_the_reading_and_removing_the_boxes_brings_it_back(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        donations = manager.donations()
        check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
        schema = dr.schema_of(manager)
        donations.save(check, {}, redactions=dr.BOX, finish=True)
        exported, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 0 and bundle.case()["redacted"] is True
        left_out(bundle, 0, "redacted")
        assert dr.leaks(bundle.members) == [] and "prompt_version" not in json.dumps(bundle.case()) and '"bytes"' not in json.dumps(bundle.case())
        assert dr.check_folder_files(manager, check) == dr.ch_json("ch4-check-folder.json")["with_box"]
        donations.save(check, {}, redactions=[], finish=True)
        exported, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 1 and bundle.case()["redacted"] is False
        check_man(manager, bundle, 0, found)
        assert dr.schema_of(manager) == schema == dr.ch_json("ch2-schema.json")["sql"]
        with manager.store.connection() as db:
            assert [column[1] for column in db.execute("PRAGMA table_info(donation_checks)")] == [column[1] for column in db.execute("PRAGMA table_info(donation_checks)")]
        assert dr.database_leaks(manager) == {}


def test_sc02_v1_redaction_beats_every_other_reason(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        txt = dr.fx_txt(manager, local_model, name="txt.pdf", merchant="TXT CAFE")
        bare = dr.fx_ph(manager, local_model, case="PHN", name="bare.png", merchant="BARE CAFE")
        (bare["folder"] / reading_stages.RECORD_FILE).unlink()
        checks = [dr.hand_check(manager, found["record_id"], redactions=dr.BOX, merchant=merchant) for found, merchant in ((txt, "TXT CAFE"), (bare, "BARE CAFE"))]
        _, path = dr.export_zip(manager, checks)
        bundle = dr.read_zip(path)
        left_out(bundle, 0, "redacted")
        left_out(bundle, 1, "redacted")
        assert dr.leaks(bundle.members) == []
        # The same two without a box say what they are.
        for check in checks:
            manager.donations().save(check, {}, redactions=[], finish=True)
        again = dr.read_zip(dr.export_zip(manager, checks)[1])
        assert [case["raw_replies"] for case in again.manifest["cases"]] == [{"status": "left_out", "reason": "text_only"}, {"status": "left_out", "reason": "no_record"}]


def test_sc03_a_mixed_pdf_carries_its_scanned_page_and_a_text_pdf_is_text_only(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        mx = dr.fx_mx(manager, local_model, name="mx.pdf", merchant="MX CAFE")
        txt = dr.fx_txt(manager, local_model, name="txt.pdf", merchant="TXT CAFE")
        checks = [dr.hand_check(manager, mx["record_id"], merchant="MX CAFE"), dr.hand_check(manager, txt["record_id"], merchant="TXT CAFE")]
        exported, path = dr.export_zip(manager, checks)
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 1
        mx["pdf"] = True
        raw = check_man(manager, bundle, 0, mx)
        assert [reply["page"] for reply in raw["replies"]] == [2] and raw["clockwise_rotation"] == 0  # G-6
        assert sorted(name for name in bundle.files(0) if name.startswith("raw-replies/")) == ["raw-replies/page-2-main.txt"]
        assert dr.leaks(bundle.files(0)["raw-replies/page-2-main.txt"]) == [dr.marker("MX")]
        left_out(bundle, 1, "text_only")


def test_sc03_v1_two_scanned_pages_carry_two_replies_in_page_order(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        sc2 = dr.fx_sc2(manager, local_model, name="sc2.pdf", merchant="SC2 CAFE")
        sc2["pdf"] = True
        bundle = dr.read_zip(dr.export_zip(manager, [dr.hand_check(manager, sc2["record_id"], merchant="SC2 CAFE")])[1])
        raw = check_man(manager, bundle, 0, sc2)
        assert [reply["page"] for reply in raw["replies"]] == [1, 2] and [reply["region"] for reply in raw["replies"]] == [None, None]
        names = [name for name in bundle.members if "raw-replies/" in name]
        assert names == [f"cases/{bundle.case()['case_id']}/raw-replies/page-1-main.txt", f"cases/{bundle.case()['case_id']}/raw-replies/page-2-main.txt"]  # the zip's own order


def test_sc04_the_rescue_attempt_is_the_one_carried(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_rs(manager, local_model, name="rs.png", merchant="RS CAFE")
        bundle = dr.read_zip(dr.export_zip(manager, [dr.built_check(manager, found["record_id"])])[1])
        raw = check_man(manager, bundle, 0, found)
        assert [(reply["file"].rsplit("/", 1)[1], reply["attempt"]) for reply in raw["replies"]] == [("page-1-rescue.txt", "rescue")]
        assert bundle.files()["raw-replies/page-1-rescue.txt"] == (found["folder"] / "raw-reply-page-1-rescue.txt").read_bytes()
        assert rsf.BAD_REPLY.encode("utf-8") not in b"".join(bundle.members.values())


def case_of(manager, local_model, number, **extra):
    """A fresh FX-PH reading with its own marker, name and merchant, and its finished check by hand: (reading, check id, merchant)."""
    merchant = f"FAULT CAFE {number}"
    found = dr.fx_ph(manager, local_model, case=f"F{number}", name=f"fault-{number}.png", merchant=merchant, **extra)
    return found, dr.hand_check(manager, found["record_id"], merchant=merchant), merchant


def test_sc05_each_fault_leaves_the_case_without_a_reading_and_the_rest_of_the_file_as_it_was(tmp_path, local_model, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    with dr.library(tmp_path, local_model) as manager:
        healthy, healthy_check, _ = case_of(manager, local_model, 0)
        dr.export_zip(manager, [healthy_check])  # warm: the health of the control is asserted in V11 and below
        variants = []

        def fault(name, reason, change, number):
            found, check, _ = case_of(manager, local_model, number)
            _, ref_path = dr.export_zip(manager, [check])
            ref = dr.read_zip(ref_path)
            check_man(manager, ref, 0, found)
            variants.append((name, reason, found, check, ref, change))

        reply_of = lambda found: found["folder"] / "raw-reply-page-1-main.txt"  # noqa: E731
        record_of = lambda found: found["folder"]  # noqa: E731
        fault("V1", "no_record", lambda found: (found["folder"] / reading_stages.RECORD_FILE).unlink(), 1)
        fault("V1b", "no_record", lambda found: (found["folder"] / reading_stages.RECORD_FILE).write_text("{not json"), 2)
        fault("V1b-run", "no_record", lambda found: edit_record(record_of(found), lambda value: value.update(run_id="0" * 32)), 3)
        fault("V2-record", "incomplete", lambda found: edit_record(record_of(found), lambda value: readers(value)[0]["raw_reply"].update(status="missing", reason="too_large", bytes=None)), 4)
        fault("V3", "incomplete", lambda found: reply_of(found).unlink(), 5)
        fault("V4", "incomplete", lambda found: reply_of(found).write_bytes(reply_of(found).read_bytes() + b" "), 6)
        fault("V4b", "incomplete", lambda found: reply_of(found).write_bytes(reply_of(found).read_bytes()[:-1]), 7)
        big = lambda found: reply_of(found).read_bytes() + b" " * reading_stages.RAW_REPLY_LIMIT  # noqa: E731
        fault("V6", "incomplete", lambda found: (reply_of(found).write_bytes(big(found)), edit_record(record_of(found), lambda value: readers(value)[0]["raw_reply"].update(bytes=len(big(found))))), 8)
        fault("V7", "incomplete", lambda found: edit_record(record_of(found), lambda value: readers(value)[0]["raw_reply"].update(file="page-1-main.txt")), 9)
        fault("V8", "incomplete", lambda found: reply_of(found).write_bytes(reply_of(found).read_bytes()[:-1] + b"\xff"), 10)  # G-1
        for name, reason, found, check, ref, change in variants:
            change(found)
            exported, path = dr.export_zip(manager, [check])
            bundle = dr.read_zip(path)
            assert exported["with_reading"] == 0 and exported["cases"] == 1, name
            left_out(bundle, 0, reason)
            assert dr.same_as(bundle, ref) == [], name
            assert dr.leaks(bundle.members) == [], name
        # V5: a read error for one reply file.
        found, check, _ = case_of(manager, local_model, 11)
        _, ref_path = dr.export_zip(manager, [check])
        real = reading_stages.read_reply_file

        def failing(path):
            if path.name == "raw-reply-page-1-main.txt" and path.parent == found["folder"]:
                raise PermissionError(13, "denied", str(path))
            return real(path)

        monkeypatch.setattr(reading_stages, "read_reply_file", failing)
        caplog.clear()
        exported, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 0
        left_out(bundle, 0, "unreadable")
        assert dr.same_as(bundle, dr.read_zip(ref_path)) == []
        assert [record.getMessage() for record in caplog.records if "not donated" in record.getMessage()] == [f"raw reply not donated run={found['parse_run_id']} error=PermissionError"]
        assert str(tmp_path) not in " ".join(record.getMessage() for record in caplog.records)
        monkeypatch.setattr(reading_stages, "read_reply_file", real)
        # Nothing of any reply is in a log record, a check folder or a database value.
        assert not dr.leaks(" ".join(record.getMessage() + str(record.exc_text) for record in caplog.records)) and dr.tree_leaks(manager.store.root / "Donations" / "checks") == {}
        assert dr.database_leaks(manager) == {}


@pytest.mark.parametrize("variant", ["v9", "v10"])
def test_sc05_v9_v10_a_two_page_reading_missing_one_reply_carries_neither(tmp_path, local_model, variant):
    with dr.library(tmp_path, local_model) as manager:
        found = dr.fx_sc2(manager, local_model, name="two.pdf", merchant="TWO CAFE")
        check = dr.hand_check(manager, found["record_id"], merchant="TWO CAFE")
        ref = dr.read_zip(dr.export_zip(manager, [check])[1])
        assert [reply["page"] for reply in ref.case()["raw_replies"]["replies"]] == [1, 2]
        if variant == "v9":
            (found["folder"] / "raw-reply-page-2-main.txt").unlink()
        else:
            edit_record(found["folder"], lambda value: value["pages"].pop(1))
        exported, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        left_out(bundle, 0, "incomplete")  # page 1's intact reply is not in the zip
        assert exported["with_reading"] == 0 and dr.same_as(bundle, ref) == [] and dr.leaks(bundle.members) == []


def test_sc05_v2_a_reply_over_the_limit_and_v2b_one_that_failed_to_write_leave_the_case_incomplete(tmp_path, local_model):
    with rsf.chunked_model() as model, dr.library(tmp_path / "huge", model) as manager:
        huge = dr.fx_huge(manager, model)
        bundle = dr.read_zip(dr.export_zip(manager, [dr.hand_check(manager, huge["record_id"])])[1])
        left_out(bundle, 0, "incomplete")
        assert dr.leaks(bundle.members) == []
    real = reading_stages.write_atomic

    def failing(path, *args, **kwargs):
        if path.name.startswith("raw-reply-"):
            raise OSError("disk full")
        return real(path, *args, **kwargs)

    with dr.library(tmp_path / "wf", local_model) as manager, mock.patch.object(reading_stages, "write_atomic", failing):
        found = dr.fx_ph(manager, local_model)
        bundle = dr.read_zip(dr.export_zip(manager, [dr.hand_check(manager, found["record_id"])])[1])
        left_out(bundle, 0, "incomplete")


def test_sc05_v11_a_faulty_case_does_not_hold_back_a_healthy_one_in_the_same_bundle(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        a, check_a, _ = case_of(manager, local_model, 1)
        b, check_b, _ = case_of(manager, local_model, 2)
        (a["folder"] / "raw-reply-page-1-main.txt").unlink()
        exported, path = dr.export_zip(manager, [check_a, check_b])
        bundle = dr.read_zip(path)
        assert exported["with_reading"] == 1 and exported["cases"] == 2
        left_out(bundle, 0, "incomplete")
        check_man(manager, bundle, 1, b)


def test_sc05_a_failure_looking_up_the_reading_leaves_it_out_and_logs_only_the_check_and_the_error(tmp_path, local_model, caplog):
    with dr.library(tmp_path, local_model) as manager:
        found, check, _ = case_of(manager, local_model, 1)
        _, ref_path = dr.export_zip(manager, [check])
        with manager.store.connection() as db:
            db.execute("UPDATE parse_runs SET options_json='{}' WHERE id=?", (found["parse_run_id"],))  # no rotation to carry
        caplog.set_level(logging.DEBUG)
        exported, path = dr.export_zip(manager, [check])
        bundle = dr.read_zip(path)
        left_out(bundle, 0, "unreadable")
        assert exported["with_reading"] == 0 and dr.same_as(bundle, dr.read_zip(ref_path)) == []
        [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
        text = record.getMessage()
        assert text.startswith("Looking up the reading to donate failed: KeyError") and f"check={check}" in text and not dr.leaks(text) and str(tmp_path) not in text.split("\n")[0]


def test_sc06_a_zip_write_that_fails_after_the_reply_leaves_nothing_behind_and_a_retry_works(tmp_path, local_model, monkeypatch, caplog):
    system_temp = tmp_path / "system-temp"
    system_temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(system_temp))
    with dr.library(tmp_path / "lib", local_model) as manager:
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
        caplog.set_level(logging.DEBUG)
        real = zipfile.ZipFile.writestr
        for member in ("manifest.json", "raw-replies/page-1-main.txt"):  # SC-06 (the member after the reply) and V1 (the reply itself)
            def failing(self, item, data, *args, _member=member, **kwargs):
                if str(getattr(item, "filename", item)).endswith(_member):
                    raise OSError("disk full")
                return real(self, item, data, *args, **kwargs)

            donations_before, run_before = dr.tree(manager.store.root / "Donations"), dr.tree(found["folder"])
            with manager.store.connection() as db:
                row_before = dict(db.execute("SELECT * FROM donation_checks WHERE id=?", (check,)).fetchone())
            caplog.clear()
            with monkeypatch.context() as patch:
                patch.setattr(zipfile.ZipFile, "writestr", failing)
                with pytest.raises(OSError):
                    manager.donations().export([check])
            assert exports_of(manager) == [] and dr.tree(manager.store.root / "Donations") == donations_before and dr.tree(found["folder"]) == run_before
            assert dr.tree_leaks(manager.store.root / "Donations") == {} and dr.tree_leaks(system_temp) == {} and list(system_temp.iterdir()) == []
            with manager.store.connection() as db:
                assert dict(db.execute("SELECT * FROM donation_checks WHERE id=?", (check,)).fetchone()) == row_before and row_before["exported_in"] is None
            assert dr.database_leaks(manager) == {} and not dr.leaks(" ".join(record.getMessage() + str(record.exc_text) for record in caplog.records))
        exported, path = dr.export_zip(manager, [check])
        check_man(manager, dr.read_zip(path), 0, found)
        assert exports_of(manager) == [exported["name"]]


def test_sc06_the_api_error_after_a_failed_write_holds_no_reply(app, monkeypatch):
    client, manager, model = app
    found = dr.fx_ph(manager, model, name="ph.png", merchant="PH CAFE")
    check = dr.hand_check(manager, found["record_id"], merchant="PH CAFE")
    real = zipfile.ZipFile.writestr

    def failing(self, item, data, *args, **kwargs):
        if str(getattr(item, "filename", item)).endswith("manifest.json"):
            raise OSError("disk full")
        return real(self, item, data, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "writestr", failing)
    client = TestClient(client.app, base_url=URL, headers={"Authorization": "Bearer t"}, raise_server_exceptions=False)
    response = client.post("/api/donations/bundles", json={"check_ids": [check], "donor": "d07"})
    assert response.status_code >= 400 and not dr.leaks(response.text) and exports_of(manager) == []


def test_sc06_v2_a_stale_check_in_a_bundle_with_a_healthy_one_refuses_the_whole_bundle_before_any_write(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        healthy, check_h, _ = case_of(manager, local_model, 1)
        stale = dr.fx_ph(manager, local_model, case="PHS", name="stale.png", merchant="STALE CAFE")
        check_s = dr.built_check(manager, stale["record_id"])
        extract_again(manager, local_model, stale)
        before = dr.tree(manager.store.root)
        with pytest.raises(ValueError, match="read again after you donated it"):
            manager.donations().export([check_h, check_s])
        assert exports_of(manager) == [] and dr.tree(manager.store.root) == before


def test_sc09_a_zip_saved_before_the_feature_is_never_rewritten_and_a_check_exports_after_it(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        exports = manager.store.root / "Donations" / "exports"
        exports.mkdir(parents=True)
        old = exports / "donation-0123456789ab.zip"
        old.write_bytes(dr.ch_path("pre-feature.zip").read_bytes())
        before = dr.tree(exports)
        found = dr.fx_ph(manager, local_model, name="ph.png", merchant="PH CAFE")
        _, path = dr.export_zip(manager, [dr.hand_check(manager, found["record_id"], merchant="PH CAFE")])
        check_man(manager, dr.read_zip(path), 0, found)
    assert [entry for entry in dr.tree(exports) if entry[0] == old.name] == [entry for entry in before if entry[0] == old.name]
    with dr.library(tmp_path, local_model) as manager:  # a reopened library
        assert [entry for entry in dr.tree(manager.store.root / "Donations" / "exports") if entry[0] == old.name] == [entry for entry in before if entry[0] == old.name]


def test_ck_static_the_donation_module_has_no_second_reader_of_the_run_folder_and_logs_no_reply():
    source = (dr.ROOT / "src" / "home_manager" / "documents" / "donations.py").read_text(encoding="utf-8")
    for word in ("raw-reply", "REPLY_FILE", "reply_name", "stage-record", "stage_record", "RECORD_FILE", '"extracted"', "'extracted'", ".read_reply", "raw_replies("):
        assert word not in source, word
    tree = ast.parse(source)
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    calls = [ast.unparse(call) for name in ("export", "donated_reading") for call in ast.walk(functions[name]) if isinstance(call, ast.Call)
             and ((isinstance(call.func, ast.Name) and call.func.id == "log_failure") or (isinstance(call.func, ast.Attribute) and ast.unparse(call.func.value) == "log"))]
    assert calls == ["log_failure(log, 'Looking up the reading to donate', exc, check=row['id'])"]
    # The reply bytes come from a reading_stages function, which is the only one that opens a reply file (the leak guard of SL-03).
    assert [ast.unparse(call.func) for call in ast.walk(functions["donated_reading"]) if isinstance(call, ast.Call) and ast.unparse(call.func).startswith("reading_stages")] == ["reading_stages.donation_replies"]
    assert not [call for call in ast.walk(functions["donated_reading"]) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ("read_bytes", "read_text", "open", "write_atomic")]
