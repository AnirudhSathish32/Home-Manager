"""Donate raw replies, intake half (specs/donate-raw-replies: SC-09.3 – .4, SC-10, SC-11, SC-12.1; plan SL-07).

Every bundle is a real export of a synthetic library (the SC-01 zip: an FX-PH case, an FX-PH-ROT case and a case with a box saved) changed by one thing with FX-BUNDLE,
and every corpus is a temporary one. Nothing here reads a live library or a donated corpus.
"""

import contextlib
import io
import json
import re
import shutil
import zipfile

import pytest

import donate_raw_replies_fixtures as dr
from evals import intake
from evals.corpus import Case, CaseInfo, Corpus
from model_server import start_model_server

ONE_MIB = 1024**2
CASE_ID = re.compile(r"[0-9a-f]{16}")


# --- bundles --------------------------------------------------------------------------------------------------------------------------------------------------

class Source:
    """The real exports the variants start from. Cases of `main`: 0 = FX-PH (marker PH), 1 = FX-PH-ROT (PHR, rotation 90), 2 = an FX-PH with a box (redacted)."""

    def __init__(self, folder):
        state, stop = start_model_server()
        try:
            with dr.library(folder / "lib", state) as manager:
                first = dr.fx_ph(manager, state, case="PH", name="ph.png", merchant="PH CAFE")
                second = dr.fx_ph_rot(manager, state, name="rot.png", merchant="ROT CAFE")
                third = dr.fx_ph(manager, state, case="PHX", name="box.png", merchant="BOX CAFE")
                checks = [dr.hand_check(manager, first["record_id"], merchant="PH CAFE"), dr.hand_check(manager, second["record_id"], merchant="ROT CAFE"),
                          dr.hand_check(manager, third["record_id"], redactions=dr.BOX, merchant="BOX CAFE")]
                _, self.main = dr.export_zip(manager, checks, donor="d07")
                self.folders = [first["folder"], second["folder"], third["folder"]]
                mixed = dr.fx_mx(manager, state, name="mx.pdf", merchant="MX CAFE")
                text = dr.fx_txt(manager, state, name="txt.pdf", merchant="TXT CAFE")
                _, self.mixed = dr.export_zip(manager, [dr.hand_check(manager, mixed["record_id"], merchant="MX CAFE"), dr.hand_check(manager, text["record_id"], merchant="TXT CAFE")], donor="d08")
                # The zips live in the library's Donations folder, which goes with the temporary folder: keep copies.
                for name in ("main", "mixed"):
                    copy = folder / f"{name}.zip"
                    copy.write_bytes(getattr(self, name).read_bytes())
                    setattr(self, name, copy)
        finally:
            stop()
        self.bundle = dr.read_zip(self.main)
        self.ids = [case["case_id"] for case in self.bundle.manifest["cases"]]
        self.out = folder / "variants"
        self.out.mkdir()

    def member(self, index, name="page-1-main.txt"):
        return f"cases/{self.ids[index]}/raw-replies/{name}"

    def reply(self, index=0):
        return self.bundle.members[self.member(index)]

    def make(self, name, **changes):
        return dr.rewrite_bundle(self.main, self.out / f"{name}.zip", **changes)


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    return Source(tmp_path_factory.mktemp("donate-raw-intake"))


@pytest.fixture
def corpus(tmp_path):
    """A non-synthetic corpus holding one admitted case of another donor, so that "unchanged" is not vacuous."""
    made, _ = dr.make_corpus(tmp_path / "corpus", [(dr.ch_path("pre-feature.zip"), "other")])
    return made


def entry(manifest, index, n=0):
    return manifest["cases"][index]["raw_replies"]["replies"][n]


def run_cli(*argv, capsys):
    capsys.readouterr()
    code = intake.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def assert_refused(corpus, path, rule, case_id, capsys, retry=None):
    """C-REFUSE through intake.add and through the CLI, then the corrected bundle (`retry`, same bundle_id) is taken in."""
    before, manifest = dr.tree(corpus.root), corpus.manifest()
    bundle_id = json.loads(zipfile.ZipFile(path).read("manifest.json"))["bundle_id"]
    with pytest.raises(ValueError) as caught:
        intake.add(corpus, path, rng=dr.AlwaysTest())
    message = str(caught.value)
    assert f"Case {case_id}: {rule};" in message and not dr.leaks(message), message
    assert dr.tree(corpus.root) == before and bundle_id not in corpus.manifest()["bundles"] and corpus.manifest() == manifest
    code, out, err = run_cli("add", str(corpus.root), str(path), capsys=capsys)
    assert code != 0 and out == "" and f"Case {case_id}: {rule};" in err and not dr.leaks(err + out)
    assert dr.tree(corpus.root) == before
    if retry is not None:
        created = intake.add(corpus, retry, rng=dr.AlwaysTest())
        assert created and bundle_id in corpus.manifest()["bundles"]


# --- SC-10: refusals ------------------------------------------------------------------------------------------------------------------------------------------

def v1(src):
    """A redacted case that says `included` and lists a member."""
    def change(manifest):
        manifest["cases"][2]["raw_replies"] = {"status": "included", "clockwise_rotation": 0, "replies": [{**entry(manifest, 0), "file": src.member(2)}]}
    return src.make("v1", manifest=change, add={src.member(2): src.reply(0)}), "redacted case with replies", 2


def v1b(src):
    """The unredacted case flagged redacted: its replies are in a case whose original is redacted."""
    return src.make("v1b", manifest=lambda manifest: manifest["cases"][0].update(redacted=True)), "redacted case with replies", 0


def v2(src):
    return src.make("v2", add={src.member(2): src.reply(0)}), "redacted case with replies", 2


def v3(src):
    return src.make("v3", add={src.member(0, "page-2-main.txt"): b"x"}), "unlisted reply", 0


def v4(src):
    def change(manifest):
        manifest["cases"][1]["raw_replies"] = {"status": "left_out", "reason": "no_record"}
    return src.make("v4", manifest=change), "unlisted reply", 1


def v5(src):
    big = b"a" * (ONE_MIB + 1)
    return src.make("v5", change={src.member(0): big}, manifest=lambda manifest: entry(manifest, 0).update(bytes=len(big))), "too large", 0


def v6(src):
    return src.make("v6", manifest=lambda manifest: entry(manifest, 0).update(bytes=entry(manifest, 0)["bytes"] + 1)), "size mismatch", 0


def renamed(src, name, new, case=0):
    def change(manifest):
        entry(manifest, case).update(file=src.member(case, new) if "/" not in new else f"cases/{src.ids[case]}/raw-replies/{new}")
    return src.make(name, manifest=change, rename={src.member(case): f"cases/{src.ids[case]}/raw-replies/{new}"})


def v7a(src):
    return renamed(src, "v7a", "page-1-other.txt"), "name", 0


def v7b(src):
    return renamed(src, "v7b", "sub/page-1-main.txt"), "name", 0


def v7c(src):
    """Case A's entry lists case B's member, which exists under B's own folder."""
    return src.make("v7c", manifest=lambda manifest: entry(manifest, 0).update(file=src.member(1))), "name", 0


def v7d(src):
    return renamed(src, "v7d", "page-x-main.txt"), "name", 0


def v8a(src):
    """The file says page 2, the entry says page 1."""
    return renamed(src, "v8a", "page-2-main.txt"), "name / entry mismatch", 0


def v8b(src):
    return src.make("v8b", manifest=lambda manifest: entry(manifest, 0).update(attempt="rescue")), "name / entry mismatch", 0


def v9a(src):
    return src.make("v9a", manifest=lambda manifest: entry(manifest, 0).update(page=0)), "page out of range", 0


def v9b(src):
    return src.make("v9b", manifest=lambda manifest: entry(manifest, 0).update(page=manifest["cases"][0]["pages"] + 1)), "page out of range", 0


def v10(src):
    def change(manifest):
        first = entry(manifest, 0)
        manifest["cases"][0]["raw_replies"]["replies"].append({**first, "attempt": "rescue", "file": src.member(0, "page-1-rescue.txt")})
    return src.make("v10", manifest=change, add={src.member(0, "page-1-rescue.txt"): src.reply(0)}), "duplicate page", 0


def v11(src):
    bad = b"\xff\xfe not text \xc3\x28"
    return src.make("v11", change={src.member(0): bad}, manifest=lambda manifest: entry(manifest, 0).update(bytes=len(bad))), "not UTF-8", 0


def v12(src):
    return src.make("v12", drop=[src.member(0)]), "listed file absent", 0


def v13(src):
    stranger = "cases/" + "ab" * 8 + "/raw-replies/page-1-main.txt"
    return src.make("v13", add={stranger: b"x"}), "unlisted reply", "ab" * 8


def v14(src):
    """Case A is healthy; case B breaks the size rule: nothing of A is written either."""
    return src.make("v14", manifest=lambda manifest: entry(manifest, 1).update(bytes=entry(manifest, 1)["bytes"] + 5)), "size mismatch", 1


def malformed(src, name, edit, case=0):
    def change(manifest):
        edit(manifest["cases"][case])  # an edit may return a value (pop); the manifest is changed in place
    return src.make(name, manifest=change), "malformed reply list", case


def v15(src, which):
    edits = {
        "unknown-status": lambda case: case["raw_replies"].update(status="maybe"),
        "not-a-dict": lambda case: case.update(raw_replies="included"),
        "null": lambda case: case.update(raw_replies=None),
        "replies-not-a-list": lambda case: case["raw_replies"].update(replies={"file": "x"}),
        "missing-bytes": lambda case: case["raw_replies"]["replies"][0].pop("bytes"),
        "item-not-a-dict": lambda case: case["raw_replies"].update(replies=["page-1-main.txt"]),
        "extra-key": lambda case: case["raw_replies"]["replies"][0].update(model_id="x"),
        "bool-page": lambda case: case["raw_replies"]["replies"][0].update(page=True),
        "string-bytes": lambda case: case["raw_replies"]["replies"][0].update(bytes="10"),
        "bad-attempt": lambda case: case["raw_replies"]["replies"][0].update(attempt="other"),
        "region-zero": lambda case: case["raw_replies"]["replies"][0].update(region=0),
        "bad-prompt-version": lambda case: case["raw_replies"]["replies"][0].update(prompt_version="v7 lines!"),
        "bad-rotation": lambda case: case["raw_replies"].update(clockwise_rotation=45),
        "no-rotation": lambda case: case["raw_replies"].pop("clockwise_rotation"),
        "bool-rotation": lambda case: case["raw_replies"].update(clockwise_rotation=False),
        "included-empty": lambda case: case["raw_replies"].update(replies=[]),  # G-5
        "left-out-extra-key": lambda case: case.update(raw_replies={"status": "left_out", "reason": "no_record", "replies": []}),
        "left-out-unknown-reason": lambda case: case.update(raw_replies={"status": "left_out", "reason": "because"}),
        "left-out-no-reason": lambda case: case.update(raw_replies={"status": "left_out"}),
    }
    return malformed(src, f"v15-{which}", edits[which])


V15 = ["unknown-status", "not-a-dict", "null", "replies-not-a-list", "missing-bytes", "item-not-a-dict", "extra-key", "bool-page", "string-bytes", "bad-attempt", "region-zero",
       "bad-prompt-version", "bad-rotation", "no-rotation", "bool-rotation", "included-empty", "left-out-extra-key", "left-out-unknown-reason", "left-out-no-reason"]
VARIANTS = [v1, v1b, v2, v3, v4, v5, v6, v7a, v7b, v7c, v7d, v8a, v8b, v9a, v9b, v10, v11, v12, v13, v14]


@pytest.mark.parametrize("variant", VARIANTS, ids=[variant.__name__ for variant in VARIANTS])
def test_sc10_each_violation_refuses_the_whole_bundle_before_anything_is_written(src, corpus, capsys, variant):
    path, rule, which = variant(src)
    case_id = which if isinstance(which, str) else src.ids[which]
    assert_refused(corpus, path, rule, case_id, capsys, retry=src.main)
    assert set(src.ids) <= {case.id for case in corpus.cases(("pending", "admitted"))}  # the corrected bundle was taken in


@pytest.mark.parametrize("which", V15)
def test_sc10_v15_a_malformed_raw_replies_entry_refuses_the_bundle(src, corpus, capsys, which):
    path, rule, index = v15(src, which)
    assert_refused(corpus, path, rule, src.ids[index], capsys, retry=src.main)


def test_sc10_a_case_id_listed_twice_refuses_the_bundle_even_when_only_the_first_listing_is_wrong(src, corpus, capsys):
    """Review round 1: the second entry of a case id used to replace the first before the replies were checked, so the first (page 99 of a one-page document) went
    unvalidated and the bundle failed only while writing, after the earlier cases were already on disk."""
    def change(manifest):
        bad = json.loads(json.dumps(manifest["cases"][0]))
        bad["raw_replies"]["replies"][0]["page"] = 99
        manifest["cases"].insert(0, bad)
    path = src.make("duplicate-id", manifest=change)
    assert_refused(corpus, path, "duplicate case", src.ids[0], capsys, retry=src.main)
    assert set(src.ids) <= {case.id for case in corpus.cases(("pending", "admitted"))}


def test_sc10_a_collision_with_a_case_already_in_the_corpus_refuses_the_whole_bundle_before_the_first_write(src, tmp_path):
    """Only the last case of the bundle is already in the corpus: the earlier ones must not be written before it is found."""
    corpus = intake.Corpus.create(tmp_path / "collide")
    intake.add(corpus, src.main, rng=dr.AlwaysTest())
    for case_id in src.ids[:2]:
        shutil.rmtree(corpus.case_folder("d07", case_id))
    manifest = corpus.manifest()
    manifest["bundles"] = []
    corpus.save_manifest(manifest)
    before, saved = dr.tree(corpus.root), corpus.manifest()
    with pytest.raises(ValueError) as caught:
        intake.add(corpus, src.main, rng=dr.AlwaysTest())
    assert f"Case {src.ids[2]} is already in the corpus." in str(caught.value) and not dr.leaks(str(caught.value))
    assert dr.tree(corpus.root) == before and corpus.manifest() == saved
    assert not any(corpus.case_folder("d07", case_id).exists() for case_id in src.ids[:2])
    shutil.rmtree(corpus.case_folder("d07", src.ids[2]))  # the corrected state: the retry is taken in whole
    assert intake.add(corpus, src.main, rng=dr.AlwaysTest()) == src.ids


def test_sc10_a_dangling_symlink_at_a_later_cases_destination_refuses_the_whole_bundle_before_the_first_write(src, tmp_path):
    """Review round 2: `exists()` follows a link, so a dangling symlink at the second case's folder passed the preflight; the first case was written and `mkdir` then
    failed on the second, leaving a partial import with the bundle not recorded."""
    corpus = intake.Corpus.create(tmp_path / "dangling")
    link = corpus.case_folder("d07", src.ids[1])
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / "nowhere")  # the target does not exist
    before, saved = dr.tree(corpus.root), corpus.manifest()
    with pytest.raises(ValueError) as caught:
        intake.add(corpus, src.main, rng=dr.AlwaysTest())
    assert f"Case {src.ids[1]} is already in the corpus." in str(caught.value) and not dr.leaks(str(caught.value))
    assert dr.tree(corpus.root) == before and corpus.manifest() == saved
    assert link.is_symlink() and not any(corpus.case_folder("d07", case_id).exists() for case_id in (src.ids[0], src.ids[2]))
    link.unlink()  # the corrected state: the retry is taken in whole
    assert intake.add(corpus, src.main, rng=dr.AlwaysTest()) == src.ids


def test_sc10_a_refusal_message_holds_no_reply_text_even_when_the_reply_is_the_fault(src, corpus):
    marked = src.reply(0)
    assert dr.leaks(marked) == ["ZQX-RAW-DON-PH-1"]
    for variant in (v5, v6, v11):
        path, _, _ = variant(src)
        with pytest.raises(ValueError) as caught:
            intake.add(corpus, path, rng=dr.AlwaysTest())
        assert not dr.leaks(str(caught.value)) and "ZQX" not in str(caught.value)


def test_sc10_a_reply_member_outside_any_case_with_a_bad_name_is_a_name_refusal(src, corpus):
    path = src.make("loose", add={"raw-replies/page-1-main.txt": b"x"})
    before = dr.tree(corpus.root)
    with pytest.raises(ValueError, match="name"):
        intake.add(corpus, path, rng=dr.AlwaysTest())
    assert dr.tree(corpus.root) == before


def test_sc10_a_directory_entry_for_raw_replies_is_not_a_reply(src, corpus):
    path = src.make("dir", add={f"cases/{src.ids[0]}/raw-replies/": b""})
    assert len(intake.add(corpus, path, rng=dr.AlwaysTest())) == 3


def test_sc10_boundary_a_reply_of_exactly_one_mebibyte_is_taken_in(src, corpus):
    big = ("é" * (ONE_MIB // 2)).encode("utf-8")
    assert len(big) == ONE_MIB
    path = src.make("boundary", change={src.member(0): big}, manifest=lambda manifest: entry(manifest, 0).update(bytes=len(big)))
    [first, *_] = intake.add(corpus, path, rng=dr.AlwaysTest())
    assert (corpus.case_folder("d07", first) / "raw-replies" / "page-1-main.txt").read_bytes() == big
    assert corpus.case(first).info.raw_replies.replies[0].bytes == ONE_MIB


def test_sc10_boundary_a_region_reply_with_a_matching_region_is_taken_in(src, corpus):
    name = "page-1-region-2-main.txt"
    path = src.make("region", rename={src.member(0): src.member(0, name)}, manifest=lambda manifest: entry(manifest, 0).update(region=2, file=src.member(0, name)))
    [first, *_] = intake.add(corpus, path, rng=dr.AlwaysTest())
    case = corpus.case(first)
    assert case.info.raw_replies.replies[0].file == name and case.info.raw_replies.replies[0].region == 2
    assert case.donated_replies() == {(1, 2): ("main", src.reply(0).decode("utf-8"))}


def test_sc10_a_region_in_the_entry_that_the_file_name_lacks_is_a_mismatch(src, corpus, capsys):
    path = src.make("region-mismatch", manifest=lambda manifest: entry(manifest, 0).update(region=2))
    assert_refused(corpus, path, "name / entry mismatch", src.ids[0], capsys, retry=src.main)


# --- SC-11: intake keeps replies with the case ----------------------------------------------------------------------------------------------------------------

def test_sc11_replies_are_kept_byte_equal_in_the_case_folder_and_case_json_records_them_without_text(src, tmp_path, capsys):
    corpus = Corpus.create(tmp_path / "corpus")
    ids = intake.add(corpus, src.main, rng=dr.AlwaysTest())
    assert ids == src.ids
    for index in (0, 1):
        folder = corpus.case_folder("d07", src.ids[index])
        assert (folder / "raw-replies" / "page-1-main.txt").read_bytes() == src.reply(index)
        assert sorted(path.name for path in (folder / "raw-replies").iterdir()) == ["page-1-main.txt"]
        text = (folder / "case.json").read_text(encoding="utf-8")
        assert not dr.leaks(text)
        info = CaseInfo.model_validate_json(text)
        listed = src.bundle.manifest["cases"][index]["raw_replies"]
        assert info.raw_replies.status == "included" and info.raw_replies.clockwise_rotation == listed["clockwise_rotation"] == (0, 90)[index]
        [reply] = info.raw_replies.replies
        expected = listed["replies"][0]
        assert reply.model_dump() == {**expected, "file": "page-1-main.txt"} and reply.bytes == len(src.reply(index)) and reply.region is None and reply.attempt == "main"
        assert corpus.case(src.ids[index]).donated_replies() == {(1, None): ("main", src.reply(index).decode("utf-8"))}
    redacted = corpus.case(src.ids[2])  # G-3: no replies, and the reason the file gave survives
    assert redacted.info.raw_replies.model_dump() == {"status": "none", "clockwise_rotation": None, "replies": [], "reason": "redacted"}
    assert not (redacted.folder / "raw-replies").exists() and redacted.donated_replies() is None
    assert not dr.leaks(redacted.folder.joinpath("case.json").read_bytes())
    code, out, err = run_cli("list", str(corpus.root), capsys=capsys)
    lines = {line.split()[0]: line for line in out.splitlines()}
    assert code == 0 and err == ""
    assert lines[src.ids[0]].endswith("  reading") and lines[src.ids[1]].endswith("  reading") and "reading" not in lines[src.ids[2]]
    today = f"{src.ids[0]}  d07      pending   test  receipt                scan         check  "
    assert lines[src.ids[0]] == today + "  reading" and lines[src.ids[2]].startswith(f"{src.ids[2]}  d07      pending   test  receipt")
    before = dr.tree(corpus.root)  # the same file again: refused by bundle_id, nothing written
    with pytest.raises(ValueError, match="already taken in"):
        intake.add(corpus, src.main, rng=dr.AlwaysTest())
    assert dr.tree(corpus.root) == before


def test_sc11_a_mixed_pdf_keeps_its_scanned_page_reply_and_a_text_pdf_records_why_it_has_none(src, tmp_path, capsys):
    corpus = Corpus.create(tmp_path / "corpus")
    mixed, text = intake.add(corpus, src.mixed, rng=dr.AlwaysTest())
    kept = corpus.case(mixed)
    [reply] = kept.info.raw_replies.replies
    assert (reply.page, reply.region, reply.attempt, reply.file) == (2, None, "main", "page-2-main.txt") and kept.info.raw_replies.clockwise_rotation == 0
    assert dr.leaks((kept.folder / "raw-replies" / "page-2-main.txt").read_bytes()) == ["ZQX-RAW-DON-MX-1"]
    assert not dr.leaks((kept.folder / "case.json").read_bytes())
    plain = corpus.case(text)
    assert plain.info.raw_replies.model_dump() == {"status": "none", "clockwise_rotation": None, "replies": [], "reason": "text_only"}
    assert not (plain.folder / "raw-replies").exists()
    _, out, _ = run_cli("list", str(corpus.root), capsys=capsys)
    lines = {line.split()[0]: line for line in out.splitlines()}
    assert lines[mixed].endswith("  reading") and "reading" not in lines[text]


def test_sc11_a_tuned_case_lists_tuned_before_reading(src, tmp_path, capsys):
    corpus = Corpus.create(tmp_path / "corpus")
    [first, *_] = intake.add(corpus, src.main, rng=dr.AlwaysTest())
    intake.tuned(corpus, first)
    _, out, _ = run_cli("list", str(corpus.root), capsys=capsys)
    assert next(line for line in out.splitlines() if line.startswith(first)).endswith("  tuned  reading")
    assert corpus.case(first).info.raw_replies.status == "included"  # saving the case keeps the key


# --- SC-09.3 – .4: bundles and cases from before the feature -------------------------------------------------------------------------------------------------

def test_sc09_3_a_pre_feature_bundle_is_taken_in_with_no_replies_and_no_reading_mark(tmp_path, capsys):
    saved = dr.ch_json("ch5-case.json")
    corpus, cases = dr.make_corpus(tmp_path / "corpus", [(dr.ch_path("pre-feature.zip"), "d07")], admit=False)
    [case_id] = cases["d07"]
    case = corpus.case(case_id)
    assert not (case.folder / "raw-replies").exists() and sorted(path.name for path in case.folder.iterdir()) == ["answers.json", "case.json", "original.jpg", "proposal.json"]
    assert case.info.raw_replies.model_dump() == {"status": "none", "clockwise_rotation": None, "replies": [], "reason": None} and case.donated_replies() is None
    on_disk = json.loads((case.folder / "case.json").read_text(encoding="utf-8"))
    assert on_disk["raw_replies"] == {"status": "none", "clockwise_rotation": None, "replies": [], "reason": None}
    assert {key: value for key, value in on_disk.items() if key != "raw_replies"} == {**saved["case_json"], "split": "test", "added_at": on_disk["added_at"]}
    _, out, _ = run_cli("list", str(corpus.root), capsys=capsys)
    assert out.splitlines() == [saved["list_line"]]


def test_sc09_4_a_case_json_without_the_key_still_loads_and_reads_as_none(tmp_path, capsys):
    saved = dr.ch_json("ch5-case.json")
    corpus = Corpus.create(tmp_path / "corpus")
    folder = corpus.case_folder("d07", saved["case_json"]["case_id"])
    folder.mkdir(parents=True)
    old = {**saved["case_json"], "split": "test", "added_at": "2026-12-16T00:00:00Z"}
    assert "raw_replies" not in old
    (folder / "case.json").write_text(json.dumps(old), encoding="utf-8")
    case = corpus.case(old["case_id"])
    assert isinstance(case, Case) and case.info.raw_replies is None and case.donated_replies() is None
    _, out, _ = run_cli("list", str(corpus.root), capsys=capsys)
    assert out.splitlines() == [saved["list_line"]]
    case.save()  # saving writes the key as null, which still reads as none
    assert json.loads((folder / "case.json").read_text(encoding="utf-8"))["raw_replies"] is None
    assert corpus.case(old["case_id"]).donated_replies() is None


def test_sc11_case_json_of_the_corpus_refuses_a_hand_edited_reply_path_or_a_bad_split(src):
    base = {key: value for key, value in CaseInfo(case_id="0" * 16, donor="d", bundle_id="b", document_type="receipt", source_kind="scan", pages=1, redacted=False,
                                                    split="dev", added_at="x").model_dump().items()}
    reply = {"file": "page-1-main.txt", "page": 1, "region": None, "attempt": "main", "prompt_version": "v7-lines", "bytes": 3}
    ok = CaseInfo.model_validate({**base, "raw_replies": {"status": "included", "clockwise_rotation": 0, "replies": [reply]}})
    assert ok.raw_replies.replies[0].file == "page-1-main.txt"
    for bad in ({"status": "included", "clockwise_rotation": 0, "replies": [{**reply, "file": "../page-1-main.txt"}]},
                {"status": "included", "clockwise_rotation": 0, "replies": [{**reply, "file": "sub/page-1-main.txt"}]},
                {"status": "included", "clockwise_rotation": 0, "replies": []},
                {"status": "included", "replies": [reply]},
                {"status": "included", "clockwise_rotation": 0, "replies": [reply, reply]},
                {"status": "none", "clockwise_rotation": 0},
                {"status": "none", "replies": [reply]},
                {"status": "none", "reason": "because"},
                {"status": "included", "clockwise_rotation": 0, "replies": [reply], "reason": "redacted"},
                {"status": "included", "clockwise_rotation": 0, "replies": [{**reply, "extra": 1}]}):
        with pytest.raises(ValueError):
            CaseInfo.model_validate({**base, "raw_replies": bad})
    assert CaseInfo.model_validate({**base, "raw_replies": {"status": "none", "reason": "no_record"}}).raw_replies.reason == "no_record"


# --- SC-12.1 and FR-13: drop keeps them, withdraw takes them away ----------------------------------------------------------------------------------------------

def test_sc12_1_drop_keeps_the_replies_as_it_keeps_the_original(src, tmp_path):
    corpus = Corpus.create(tmp_path / "corpus")
    [first, *_] = intake.add(corpus, src.main, rng=dr.AlwaysTest())
    folder = corpus.case_folder("d07", first)
    before = dr.tree(folder / "raw-replies"), (folder / "original.jpg").read_bytes()
    intake.drop(corpus, first, "not wanted")
    case = corpus.case(first)
    assert case.info.status == "dropped" and case.info.raw_replies.status == "included"
    assert (dr.tree(folder / "raw-replies"), (folder / "original.jpg").read_bytes()) == before
    assert case.donated_replies() == {(1, None): ("main", src.reply(0).decode("utf-8"))}


def second_donor_bundle(src, destination):
    """The same export under other case ids and another bundle id: a second donor's file with the same replies."""
    renumbered = {old: f"{index:016x}" for index, old in enumerate(src.ids, start=1)}
    rename = {name: name.replace(name.split("/")[1], renumbered[name.split("/")[1]], 1) for name in src.bundle.members if name.startswith("cases/")}

    def change(manifest):
        manifest["bundle_id"] = "e" * 32
        for index, case in enumerate(manifest["cases"]):
            text = json.dumps(case)
            for old, new in renumbered.items():
                text = text.replace(old, new)
            manifest["cases"][index] = json.loads(text)
    return dr.rewrite_bundle(src.main, destination, manifest=change, rename=rename)


def test_sc12_withdraw_deletes_the_donors_replies_with_the_donor_and_leaves_another_donors(src, tmp_path):
    corpus = Corpus.create(tmp_path / "corpus")
    intake.add(corpus, src.main, rng=dr.AlwaysTest())
    intake.add(corpus, second_donor_bundle(src, tmp_path / "second.zip"), "donor-b", rng=dr.AlwaysTest())
    assert sorted(path.relative_to(corpus.root).parts[1] for path in corpus.root.rglob("page-1-main.txt")) == ["d07", "d07", "donor-b", "donor-b"]
    assert intake.withdraw(corpus, "d07") == 3
    assert not (corpus.root / "donors" / "d07").exists() and "d07" in corpus.manifest()["withdrawn"]
    left = dr.tree_leaks(corpus.root)
    assert left and all(name.startswith("donors/donor-b/") for name in left)
    assert sorted(path.relative_to(corpus.root).parts[1] for path in corpus.root.rglob("page-1-main.txt")) == ["donor-b", "donor-b"]


def test_intake_main_prints_the_refusal_and_exits_non_zero_without_a_traceback(src, corpus, capsys):
    path, _, _ = v6(src)
    stream = io.StringIO()
    with contextlib.redirect_stderr(stream):
        code = intake.main(["add", str(corpus.root), str(path)])
    assert code == 1 and stream.getvalue().startswith("error: Case ") and "Traceback" not in stream.getvalue()
