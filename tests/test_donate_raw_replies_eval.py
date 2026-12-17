"""Donate raw replies, eval half (specs/donate-raw-replies: FR-14 seeding, G-8, G-9; plan SL-08a, P6).

Function level: a case taken in by `intake.add` from a real export of a synthetic library is rebuilt into a reading by `seed.DonatedReading` in a throwaway library.
No vision model is configured or named anywhere, no server is contacted, and every library and corpus is a temporary one. Nothing here reads a live library or a
donated corpus.
"""

import contextlib
import json
from pathlib import Path
import shutil

import pytest

import donate_raw_replies_fixtures as dr
from evals.stages import seed
from evals.stages import truth as stage_truth
from home_manager.app.manager import Manager
from home_manager.documents.reading_stages import RECORD_FILE
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.finance.ledger import HouseholdConfig
from home_manager.library.scanner import ScanLimits
from home_manager.models import vision
from model_server import start_model_server

BASE_URL = "http://127.0.0.1:9/v1"  # Nothing listens here, and nothing is sent: the seed's stand-in answers every reading.


# --- the throwaway library a seed publishes into ---------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def throwaway(case, root):
    """As `evals.run.pipeline` makes it for a seed: no vision or reasoning model, the case's original captured by the inbox (nothing read). Yields (manager, document)."""
    manager = Manager(Path(root) / "control", ScanLimits(stability_seconds=0))
    try:
        manager.configure(str(Path(root) / "library"))
        manager.configure_vision(vision.VisionConfig(base_url=BASE_URL, model="", organize_after_scan=False))
        manager.configure_reasoning(ReasoningConfig(base_url=BASE_URL, model=""))
        manager.configure_household(HouseholdConfig(home_currency="USD", auto_identify_items=False, fetch_exchange_rates=False, fetch_crypto_prices=False))
        shutil.copyfile(case.original, manager.store.library.inbox / ("document" + case.original.suffix))
        manager.start_inbox()
        manager.future.result(timeout=60)
        yield manager, manager.store.documents()["items"][0]
    finally:
        manager.close()


def seeded(case, root):
    """Seed `case` and read back what the throwaway library holds: (run id, the run folder's result.json parsed, its kept replies {name: bytes}, the stage record or None)."""
    with throwaway(case, root) as (manager, document):
        run_id = seed.DonatedReading(case).publish(manager, document, BASE_URL)
        folder = manager.receipts.folder(run_id)
        replies = {path.name: path.read_bytes() for path in folder.glob("raw-reply-*.txt")}
        record = folder / RECORD_FILE
        return run_id, json.loads((folder / "result.json").read_text(encoding="utf-8")), replies, json.loads(record.read_text(encoding="utf-8")) if record.is_file() else None


def texts(result):
    """The lines of a reading, whole-document or per page: [(text, indent)]."""
    lines = result["lines"] if "lines" in result else [line for page in result["pages"] for line in page["lines"]]
    return [(line["text"], line.get("indent")) for line in lines]


# --- the sources: real exports of a synthetic library ------------------------------------------------------------------------------------------------------------

class Source:
    """One export of FX-PH, FX-PH-ROT, FX-RS, FX-MX and FX-TXT, taken in by `intake.add`; `sources[name]` is the run folder's `result.json` of the donor's own reading."""
    NAMES = ("ph", "rot", "rs", "mx", "txt")

    def __init__(self, folder):
        state, stop = start_model_server()
        try:
            with dr.library(folder / "lib", state) as manager:
                made = {"ph": dr.fx_ph(manager, state, name="ph.png", merchant="PH CAFE"), "rot": dr.fx_ph_rot(manager, state, name="rot.png", merchant="ROT CAFE"),
                        "rs": dr.fx_rs(manager, state, name="rs.png", merchant="RS CAFE"), "mx": dr.fx_mx(manager, state, name="mx.pdf", merchant="MX CAFE"),
                        "txt": dr.fx_txt(manager, state, name="txt.pdf", merchant="TXT CAFE")}
                checks = [dr.hand_check(manager, made[name]["record_id"], merchant=f"{name.upper()} CAFE") for name in self.NAMES]
                _, path = dr.export_zip(manager, checks, donor="d09")
                self.zip = folder / "main.zip"
                self.zip.write_bytes(path.read_bytes())
                self.donor = {name: json.loads((made[name]["folder"] / "result.json").read_text(encoding="utf-8")) for name in self.NAMES}
        finally:
            stop()
        self.bundle = dr.read_zip(self.zip)
        self.ids = dict(zip(self.NAMES, (case["case_id"] for case in self.bundle.manifest["cases"])))
        self.out = folder / "variants"
        self.out.mkdir()
        self.corpus, _ = dr.make_corpus(folder / "corpus", [(self.zip, "d09")])

    def case(self, name):
        return self.corpus.case(self.ids[name])

    def member(self, name, file="page-1-main.txt"):
        return f"cases/{self.ids[name]}/raw-replies/{file}"

    def variant(self, label, name, *, manifest=None, change=None, drop=(), rename=None):
        """A one-case change of the export, taken in as its own corpus: the changed case. `manifest` is given the case's own `raw_replies` entry."""
        def edit(parsed):
            for case in parsed["cases"]:
                if case["case_id"] == self.ids[name] and manifest:
                    manifest(case["raw_replies"])
            parsed["cases"] = [case for case in parsed["cases"] if case["case_id"] == self.ids[name]]
        others = [member for member in self.bundle.members if member.startswith("cases/") and not member.startswith(f"cases/{self.ids[name]}/")]
        path = dr.rewrite_bundle(self.zip, self.out / f"{label}.zip", manifest=edit, change=change, drop=[*drop, *others], rename=rename)
        corpus, ids = dr.make_corpus(self.out / label, [(path, "d10")])
        return corpus.case(ids["d10"][0])


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    return Source(tmp_path_factory.mktemp("donate-raw-eval"))


@pytest.fixture
def forbid_truth(monkeypatch):
    """A donated case has no truth file: the known-good path's three truth functions raise if anything calls them."""
    def refuse(*args, **kwargs):
        raise AssertionError("stage_truth must never be called when seeding a donated reading")
    for name in ("read_truth", "truth_replies", "substitute_text"):
        monkeypatch.setattr(stage_truth, name, refuse)


# --- seeding a photo ------------------------------------------------------------------------------------------------------------------------------------------

def test_seed_a_photo_publishes_a_reading_whose_reply_is_the_donated_bytes_and_whose_lines_are_the_donors(src, tmp_path, forbid_truth):
    case = src.case("ph")
    run_id, result, replies, record = seeded(case, tmp_path)
    donated = (case.folder / "raw-replies" / "page-1-main.txt").read_bytes()
    assert replies == {"raw-reply-page-1-main.txt": donated} and dr.marker("PH") in donated.decode("utf-8")
    assert texts(result) == texts(src.donor["ph"]) and result["clockwise_rotation"] == 0
    assert result["engine"]["model_id"] == seed.DONATED and record is not None


def test_seed_a_reading_is_published_to_the_throwaway_library_with_no_vision_model(src, tmp_path):
    with throwaway(src.case("ph"), tmp_path) as (manager, document):
        run_id = seed.DonatedReading(src.case("ph")).publish(manager, document, BASE_URL)
        readings = manager.receipts.history(document["id"])
        assert [reading["id"] for reading in readings] == [run_id]


def test_seed_the_rescue_attempt_is_kept_as_the_rescue_reply(src, tmp_path):
    case = src.case("rs")
    assert case.donated_replies()[(1, None)][0] == "rescue"
    _, result, replies, _ = seeded(case, tmp_path)
    assert list(replies) == ["raw-reply-page-1-rescue.txt"] and replies["raw-reply-page-1-rescue.txt"] == (case.folder / "raw-replies" / "page-1-rescue.txt").read_bytes()
    assert texts(result) == texts(src.donor["rs"])


def test_seed_the_recorded_rotation_90_is_the_rotation_of_the_reading(src, tmp_path):
    case = src.case("rot")
    assert case.info.raw_replies.clockwise_rotation == 90
    _, result, replies, _ = seeded(case, tmp_path)
    assert result["clockwise_rotation"] == 90 and texts(result) == texts(src.donor["rot"])
    assert replies == {"raw-reply-page-1-main.txt": (case.folder / "raw-replies" / "page-1-main.txt").read_bytes()}


# --- seeding a PDF (G-9) --------------------------------------------------------------------------------------------------------------------------------------

def test_seed_a_mixed_pdf_reads_its_text_page_as_the_app_does_and_its_scanned_page_from_the_donated_reply(src, tmp_path, forbid_truth):
    case = src.case("mx")
    assert set(case.donated_replies()) == {(2, None)}
    _, result, replies, _ = seeded(case, tmp_path)
    assert replies == {"raw-reply-page-2-main.txt": (case.folder / "raw-replies" / "page-2-main.txt").read_bytes()}
    assert texts(result) == texts(src.donor["mx"])


def test_seed_a_text_pdf_without_replies_publishes_and_never_asks_for_a_reading(src, tmp_path, forbid_truth):
    case = src.case("txt")
    assert case.donated_replies() is None and case.info.raw_replies.reason == "text_only"
    _, result, replies, _ = seeded(case, tmp_path)
    assert replies == {} and texts(result) == texts(src.donor["txt"])


# --- the cases that are not seeded ------------------------------------------------------------------------------------------------------------------------------

def left_out(entry):
    entry.clear()
    entry.update(status="left_out", reason="no_record")


def test_seed_a_photo_with_no_replies_is_no_donated_reading(src, tmp_path):
    case = src.variant("none", "ph", manifest=left_out, drop=[src.member("ph")])
    assert case.donated_replies() is None
    with pytest.raises(seed.NoDonatedReading):
        seeded(case, tmp_path)


def test_seed_a_pre_feature_photo_case_with_no_raw_replies_key_is_no_donated_reading(src, tmp_path):
    case = src.variant("prefeature", "ph", manifest=left_out, drop=[src.member("ph")])
    case.info.raw_replies = None
    assert case.donated_replies() is None
    with pytest.raises(seed.NoDonatedReading):
        seeded(case, tmp_path)


def test_seed_replies_made_with_another_prompt_are_refused(src, tmp_path):
    case = src.variant("prompt", "ph", manifest=lambda entry: entry["replies"][0].update(prompt_version="receipt-vision-v6-tables"))
    with pytest.raises(seed.SeedRefused, match="another prompt"):
        seeded(case, tmp_path)


def test_seed_an_unparsable_reply_is_refused_and_its_text_is_not_in_the_message(src, tmp_path):
    bad = b"ZQX-RAW-DON-BAD this is not a reading"
    case = src.variant("bad", "ph", change={src.member("ph"): bad}, manifest=lambda entry: entry["replies"][0].update(bytes=len(bad)))
    with pytest.raises(seed.SeedRefused, match="not one the app reads") as caught:
        seeded(case, tmp_path)
    assert "ZQX" not in str(caught.value) and "not a reading" not in str(caught.value)


def test_seed_region_replies_of_a_photo_the_app_reads_whole_are_refused_and_never_read_as_a_whole_page(src, tmp_path):
    name = "page-1-region-2-main.txt"
    case = src.variant("regions", "ph", manifest=lambda entry: entry["replies"][0].update(region=2, file=src.member("ph", name)), rename={src.member("ph"): src.member("ph", name)})
    assert set(case.donated_replies()) == {(1, 2)}
    with pytest.raises(seed.SeedRefused, match="holds no reply"):
        seeded(case, tmp_path)


def test_seed_a_donated_reply_file_that_is_gone_is_refused(src, tmp_path):
    case = src.variant("gone", "ph")
    (case.folder / "raw-replies" / "page-1-main.txt").unlink()
    with pytest.raises(seed.SeedRefused, match="not there to read"):
        seeded(case, tmp_path)


def test_seed_a_reply_for_a_page_the_app_reads_from_its_text_layer_is_refused(src, tmp_path):
    """Page 1 of the mixed PDF has a text layer: a reply listed for it is never asked for, so it would not be used."""
    first = src.member("mx", "page-1-main.txt")
    case = src.variant("mx-extra", "mx", manifest=lambda entry: entry["replies"].append({**entry["replies"][0], "page": 1, "file": first}),
                       change={first: (src.bundle.members[src.member("mx", "page-2-main.txt")])})
    assert set(case.donated_replies()) == {(1, None), (2, None)}
    with pytest.raises(seed.SeedRefused, match="units the app does not read"):
        seeded(case, tmp_path)


# --- the stand-in -----------------------------------------------------------------------------------------------------------------------------------------------

MAIN = json.dumps({"lines": [{"text": "CAFE", "indent": 0}, {"text": "Total 1.00", "indent": 0}], "tables": []})
OTHER = json.dumps({"lines": [{"text": "SECOND", "indent": 0}], "tables": []})
RESCUE = json.dumps({"lines": [{"text": "RESCUED", "indent": 2}]})


def ask(name):
    return vision.transcribe(vision.VisionConfig(base_url=BASE_URL, model=seed.DONATED), Path("/nowhere") / name)


def test_seed_the_stand_in_answers_each_image_name_from_the_reply_of_its_unit_and_reports_what_was_asked():
    replies = {(1, None): ("main", MAIN), (1, 3): ("main", OTHER), (4, None): ("rescue", RESCUE), (2, 5): ("main", OTHER)}
    real = vision.transcribe
    with seed.donated_vision(replies) as asked:
        assert vision.transcribe is not real
        assert ask("preview.png").lines[0][0] == "CAFE" and ask("region-3.png").lines[0][0] == "SECOND"
        assert ask("page-4.png").lines == [("RESCUED", 2)] and ask("page-4.png").attempt == "rescue"
        assert ask("page-2-region-5.png").lines[0][0] == "SECOND" and ask("page-1.png").lines[0][0] == "CAFE"
        assert asked == {(1, None), (1, 3), (4, None), (2, 5)}
    assert vision.transcribe is real


def test_seed_the_stand_in_refuses_a_unit_with_no_reply_and_an_image_it_does_not_know():
    with seed.donated_vision({(1, None): ("main", MAIN)}) as asked:
        for name in ("region-1.png", "page-2.png", "page-1-region-1.png", "preview.jpg", "other.png"):
            with pytest.raises(seed.SeedRefused):
                ask(name)
        assert asked == set()


def test_seed_the_stand_in_wraps_a_reply_the_reader_cannot_parse_in_seed_refused():
    with seed.donated_vision({(1, None): ("main", "not json")}):
        with pytest.raises(seed.SeedRefused):
            ask("preview.png")


def test_seed_the_stand_in_of_a_case_with_no_replies_is_no_donated_reading_and_the_function_restores_the_model_call_on_error():
    real = vision.transcribe
    with pytest.raises(seed.NoDonatedReading):
        with seed.donated_vision(None):
            ask("page-1.png")
    assert vision.transcribe is real
    assert issubclass(seed.NoDonatedReading, ValueError) and issubclass(seed.SeedRefused, ValueError) and not issubclass(seed.NoDonatedReading, seed.SeedRefused)
