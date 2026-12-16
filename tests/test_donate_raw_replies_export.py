"""Donate raw replies, export half (specs/donate-raw-replies: SC-01 – SC-06, CK-STATIC, CK-NOSTORE; plan SL-01 holds the `test_ch_*` tests only).

The characterization (CH-1 – CH-7) is today's behaviour, captured once on HEAD before any `src/` or `evals/` change of the feature
(tests/donate_raw_replies_fixtures.py `capture_ch`) and committed under tests/donate_raw_replies_data/. It is never regenerated. The tests here prove the files load, say
what the contract says they say, and that the fixtures build the readings the later slices export, on synthetic libraries and the model doubles only.
"""

import json
import zipfile

import pytest

import donate_raw_replies_fixtures as dr
from evals import report
from evals.corpus import CaseInfo
from home_manager.documents import reading_stages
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
