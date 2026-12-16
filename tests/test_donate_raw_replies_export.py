"""Donate raw replies, export half (specs/donate-raw-replies: SC-01 – SC-06, CK-STATIC, CK-NOSTORE; plan SL-01 holds the `test_ch_*` tests only).

The characterization (CH-1 – CH-7) is today's behaviour, captured once on HEAD before any `src/` or `evals/` change of the feature
(tests/donate_raw_replies_fixtures.py `capture_ch`) and committed under tests/donate_raw_replies_data/. It is never regenerated. The tests here prove the files load, say
what the contract says they say, and that the fixtures build the readings the later slices export, on synthetic libraries and the model doubles only.
"""

import contextlib
import json
import logging
import os
from types import SimpleNamespace
from unittest import mock
import zipfile

import pytest

import donate_raw_replies_fixtures as dr
from evals import report
from evals.corpus import CaseInfo
from home_manager.documents import reading_stages
from home_manager.documents.pdf_reader import PDFPage, PDFResult
from home_manager.documents.receipt_schema import Region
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
    assert {**again, "split": dr.MASK, "added_at": dr.MASK} == case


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


def test_ch_a_built_check_and_a_check_by_hand_export_today_without_a_reading(tmp_path, local_model):
    with dr.library(tmp_path, local_model) as manager:
        built = dr.fx_ph(manager, local_model, name="built.png", merchant="BUILT CAFE")
        by_hand = dr.fx_ph(manager, local_model, case="PHH", name="hand.png", merchant="HAND CAFE")
        boxed = dr.fx_ph(manager, local_model, case="PHB", name="boxed.png", merchant="BOXED CAFE")
        ids = [dr.built_check(manager, built["record_id"]), dr.hand_check(manager, by_hand["record_id"], merchant="HAND CAFE"),
               dr.hand_check(manager, boxed["record_id"], redactions=dr.BOX, merchant="BOXED CAFE")]
        before = dr.tree(manager.store.root / "extracted")
        exported, path = dr.export_zip(manager, ids)
        bundle = dr.read_zip(path)
        assert exported["cases"] == 3 and set(exported) == {"bundle_id", "name", "cases", "bytes"}
        assert dr.tree(manager.store.root / "extracted") == before  # an export writes nothing into a run folder
        for index in range(3):
            assert sorted(bundle.files(index)) in (["answers.json", "original.jpg", "proposal.json"], ["answers.json", "original.png", "proposal.json"])
            assert sorted(bundle.case(index)) == CASE_KEYS
        assert [case["redacted"] for case in bundle.manifest["cases"]] == [False, False, True]
        assert [case["answers_from"] for case in bundle.manifest["cases"]] == ["review", "check", "check"]
        assert dr.leaks(bundle.members) == [] and dr.tree_leaks(manager.store.root / "Donations") == {}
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
