"""Donate raw replies, eval half (specs/donate-raw-replies: FR-14, FR-13, G-7, G-8, G-9, HD-3; plans SL-08a and SL-08b, P6).

Function level (`-k seed`, SL-08a): a case taken in by `intake.add` from a real export of a synthetic library is rebuilt into a reading by `seed.DonatedReading` in a
throwaway library. No vision model is configured or named anywhere, no server is contacted, and every library and corpus is a temporary one.

Run level (SL-08b): `evals.run.run(..., donated_readings=True)` over a corpus of such cases under the loopback `recording_model`, then a parser replay, the report, the
refusals and the withdrawal of a donor. Nothing here reads a live library or a donated corpus.
"""

from collections import Counter
import contextlib
import json
from pathlib import Path
import re
import shutil

import pytest

import donate_raw_replies_fixtures as dr
from evals import intake
from evals import replay as eval_replay
from evals import report as eval_report
from evals import run as eval_run
from evals.corpus import Corpus
from evals.stages import index as stage_index
from evals.stages import seed
from evals.stages import truth as stage_truth
from home_manager.app.manager import Manager
from home_manager.documents.reading_stages import RECORD_FILE
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.finance.ledger import HouseholdConfig
from home_manager.library.scanner import ScanLimits
from home_manager.models import vision
from model_server import start_model_server
import reading_stages_fixtures as rsf
import stage_replay_fixtures as fx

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
                        "txt": dr.fx_txt(manager, state, name="txt.pdf", merchant="TXT CAFE"),
                        "phb": dr.fx_ph(manager, state, case="PHB", name="phb.png", merchant="PHB CAFE")}  # PHB: a second donor's photo, with a marker of its own
                checks = [dr.hand_check(manager, made[name]["record_id"], merchant=f"{name.upper()} CAFE") for name in (*self.NAMES, "phb")]
                _, path = dr.export_zip(manager, checks[:-1], donor="d09")
                self.zip = folder / "main.zip"
                self.zip.write_bytes(path.read_bytes())
                _, other = dr.export_zip(manager, checks[-1:], donor="d08")
                self.other_zip = folder / "other.zip"
                self.other_zip.write_bytes(other.read_bytes())
                self.donor = {name: json.loads((made[name]["folder"] / "result.json").read_text(encoding="utf-8")) for name in (*self.NAMES, "phb")}
                self.outputs = {name: made[name]["outputs"] for name in (*self.NAMES, "phb")}  # the reasoning replies that made each source record
                self.record = {name: self.normalized(manager, made[name]["record_id"]) for name in (*self.NAMES, "phb")}
        finally:
            stop()
        self.bundle = dr.read_zip(self.zip)
        self.ids = dict(zip(self.NAMES, (case["case_id"] for case in self.bundle.manifest["cases"])))
        self.other = dr.read_zip(self.other_zip)
        self.ids["phb"] = self.other.manifest["cases"][0]["case_id"]
        self.out = folder / "variants"
        self.out.mkdir()
        self.corpus, _ = dr.make_corpus(folder / "corpus", [(self.zip, "d09")])

    @staticmethod
    def normalized(manager, record_id):
        """The normalized record the source library made: record -> extraction run -> its result."""
        with manager.store.connection() as db:
            [run] = db.execute("SELECT extraction_run_id FROM receipts WHERE id=?", (record_id,)).fetchone()
        return manager.extractions.get(run)["result"]["normalized"]

    def case(self, name):
        return self.corpus.case(self.ids[name])

    def derived(self, label, name, number, *, manifest=None, change=None, rename=None):
        """The one-case bundle of `name` (from the second donor's export for `phb`) as another donation: a new `bundle_id` and `case_id` (`number` makes them), so it can be taken
        in beside the original. `manifest` is given its `raw_replies` entry; `change` and `rename` name members as they are relative to the new case's folder (`raw-replies/page-1-main.txt`)."""
        bundle = self.other if name == "phb" else self.bundle
        old, new = self.ids[name], f"{number:016x}"

        def edit(parsed):
            parsed["cases"] = [case for case in parsed["cases"] if case["case_id"] == old]
            parsed["bundle_id"] = f"{number:032x}"
            [case] = parsed["cases"]
            if manifest:
                manifest(case["raw_replies"])
            text = json.dumps(case).replace(old, new)
            case.clear()
            case.update(json.loads(text))

        moved = {member.replace(old, new): data for member, data in bundle.members.items() if member.startswith(f"cases/{old}/")}
        for member, data in (change or {}).items():
            moved[f"cases/{new}/{member}"] = data
        for before, after in (rename or {}).items():
            moved[f"cases/{new}/{after}"] = moved.pop(f"cases/{new}/{before}")
        path = self.out / f"{label}.zip"
        dr.rewrite_bundle(self.other_zip if name == "phb" else self.zip, path, manifest=edit, drop=[member for member in bundle.members if member.startswith("cases/")], add=moved)
        return path, new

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


def outside_copy(case, tmp_path):
    """A file outside the case folder that holds a reply the app would read, so a seed that follows a link to it succeeds and carries its marker text."""
    outside = tmp_path / "outside" / "reply.txt"
    outside.parent.mkdir()
    outside.write_bytes((case.folder / "raw-replies" / "page-1-main.txt").read_bytes())
    return outside


def test_seed_a_reply_file_that_is_a_link_to_a_file_outside_the_case_is_refused_and_never_read(src, tmp_path):
    """Review round 1: `donated_replies` read `raw-replies/<file>` through any link, so a planted link pulled a file from outside the case into the reading."""
    case = src.variant("linked-file", "ph")
    outside = outside_copy(case, tmp_path)
    reply = case.folder / "raw-replies" / "page-1-main.txt"
    reply.unlink()
    reply.symlink_to(outside)
    with pytest.raises(ValueError, match="link"):
        case.donated_replies()
    with pytest.raises(seed.SeedRefused, match="not there to read") as caught:
        seeded(case, tmp_path / "work")
    assert not dr.leaks(str(caught.value)) and dr.tree_leaks(tmp_path / "work") == {}


def test_seed_a_raw_replies_folder_that_is_a_link_to_a_folder_outside_the_case_is_refused_and_never_read(src, tmp_path):
    case = src.variant("linked-folder", "ph")
    outside = outside_copy(case, tmp_path)
    shutil.rmtree(case.folder / "raw-replies")
    (case.folder / "raw-replies").symlink_to(outside.parent, target_is_directory=True)
    (outside.parent / "page-1-main.txt").write_bytes(outside.read_bytes())
    with pytest.raises(ValueError, match="link"):
        case.donated_replies()
    with pytest.raises(seed.SeedRefused, match="not there to read") as caught:
        seeded(case, tmp_path / "work")
    assert not dr.leaks(str(caught.value)) and dr.tree_leaks(tmp_path / "work") == {}


def test_seed_a_reply_that_is_not_a_regular_file_is_refused(src, tmp_path):
    case = src.variant("not-a-file", "ph")
    reply = case.folder / "raw-replies" / "page-1-main.txt"
    reply.unlink()
    reply.mkdir()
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


# ================================================================================================================================================================
# Run level (SL-08b): `evals.run --donated-readings`
# ================================================================================================================================================================

VISION = "synthetic-vision"  # named in the config and never sent anywhere: the donated variant has no vision model
REASONING = "synthetic-reasoning"
CANDIDATE = "cand"
VARIANT = CANDIDATE + "@donated-reading"


def silent_echo(_):
    return None


def config_of(server):
    return fx.config_for(server, name=CANDIDATE, vision=VISION, reasoning=REASONING)


def vision_requests(server):
    """C-REQ: the requests that are vision requests, an `image_url` part or the configured vision model id."""
    return [body for body in server["requests"] if "image_url" in json.dumps(body) or VISION in json.dumps(body)]


def stage_outputs(src, corpus, names, extra=8):
    """The reasoning replies by schema name, in the order the run's cases take them: each case in `names` (those that reach extraction) gets the replies that made its source record."""
    by_schema = {schema: [] for schema in dr.REASONING_SCHEMAS}
    order = {src.ids[name]: name for name in names}
    for case in corpus.cases(("admitted",), "test"):
        if case.id in order:
            for schema, reply in zip(dr.REASONING_SCHEMAS, src.outputs[order[case.id]]):
                by_schema[schema].append(reply)
    by_schema["ReceiptStarts"] = [{"starts": []}] * extra
    return by_schema


class Journey:
    """FX-CORPUS under the `recording_model`: `evals.run` with `donated_readings` and `capture_stages`, with the files it wrote and what it asked of the server."""
    READS = ("ph", "rot", "rs", "mx", "txt", "phb")  # the cases that are read and extracted

    def __init__(self, src, folder):
        self.src = src
        folder.mkdir()
        prompt, self.prompt_id = src.derived("prompt", "phb", 0xA1, manifest=lambda entry: entry["replies"][0].update(prompt_version="receipt-vision-v6-tables"))
        bad_bytes = b"ZQX-RAW-DON-BAD this is not a reading"
        bad, self.bad_id = src.derived("bad", "phb", 0xA2, change={"raw-replies/page-1-main.txt": bad_bytes}, manifest=lambda entry: entry["replies"][0].update(bytes=len(bad_bytes)))
        name = "page-1-region-2-main.txt"
        old = src.ids["phb"]
        region, self.region_id = src.derived("region", "phb", 0xA3, rename={"raw-replies/page-1-main.txt": f"raw-replies/{name}"},
                                             manifest=lambda entry: entry["replies"][0].update(region=2, file=f"cases/{old}/raw-replies/{name}"))
        self.corpus, found = dr.make_corpus(folder / "corpus", [(src.zip, "d09"), (src.other_zip, "d08"), (dr.DATA / "pre-feature.zip", "d10"), (prompt, "d11"), (bad, "d12"), (region, "d13")])
        [self.none_id] = found["d10"]
        self.names = {**{case_id: name for name, case_id in src.ids.items()}, self.none_id: "none", self.prompt_id: "prompt", self.bad_id: "bad", self.region_id: "region"}
        self.ids = {name: case_id for case_id, name in self.names.items()}
        self.said = []
        with fx.recording_model() as server:
            self.server = server
            server["by_schema"] = stage_outputs(src, self.corpus, self.READS)
            self.folder = eval_run.run(self.corpus, config_of(server), network_guard=False, echo=self.said.append, capture_stages=True, donated_readings=True, keep_outputs=True)
            self.requests = list(server["requests"])
            self.vision = vision_requests(server)
            self.raw = list(server["raw_requests"])
            self.after_run = len(server["requests"])
            self.parsed = {}
            eval_replay.replay(self.corpus, self.folder, "parser", private=True, network_guard=False, echo=self.said.append)
            self.replay_requests = len(server["requests"]) - self.after_run
            [self.replay_folder] = [path for path in self.corpus.results() if path.name != self.folder.name]
            self.replay_said = list(self.said)

    def lines(self):
        return {json.loads(line)["case_id"]: json.loads(line) for line in (self.folder / "results.jsonl").read_text(encoding="utf-8").splitlines()}

    def index(self, name):
        return stage_index.load(self.folder / "stages" / eval_name(VARIANT) / self.ids[name] / "0" / "stages.json")

    def case_folder(self, name):
        return self.folder / "stages" / eval_name(VARIANT) / self.ids[name] / "0"

    def manifest(self):
        return json.loads((self.folder / "run.json").read_text(encoding="utf-8"))


def eval_name(variant):
    from evals.stages.paths import enc
    return enc(variant)


@pytest.fixture(scope="module")
def journey(src, tmp_path_factory):
    return Journey(src, tmp_path_factory.mktemp("donate-raw-journey") / "run")



# --- SC-13 ------------------------------------------------------------------------------------------------------------------------------------------------------

def final_of(journey, name):
    return json.loads((journey.case_folder(name) / "final" / "final.json").read_text(encoding="utf-8"))


def test_run_sc13_1_no_vision_request_is_made_and_only_reasoning_requests_are(journey):
    assert journey.vision == [] and journey.requests, "the reasoning model was asked, the vision model never"
    assert all(VISION not in json.dumps(body) and "image_url" not in json.dumps(body) for body in journey.requests)
    assert all(path.endswith("/chat/completions") for path, _ in journey.raw)


def test_run_sc13_2_the_variant_is_named_for_the_candidate_and_the_run_names_no_vision_model(journey):
    manifest = journey.manifest()
    assert [candidate["name"] for candidate in manifest["candidates"]] == [VARIANT] and manifest["candidates"][0]["vision"] == ""
    assert manifest["capture"] == {"stages": True, "mode": "donated_reading"} and "known_good" not in manifest
    assert VISION not in (journey.folder / "run.json").read_text(encoding="utf-8") and VISION not in (journey.folder / "summary.json").read_text(encoding="utf-8")
    assert list((journey.folder / "stages").iterdir()) == [journey.folder / "stages" / eval_name(VARIANT)]
    assert journey.index("ph").mode == "donated_reading" and journey.index("ph").identity.vision == {}


MARKS = {"ph": "PH", "rot": "PHR", "rs": "RS", "mx": "MX", "phb": "PHB"}  # the marker case of each source reply


@pytest.mark.parametrize(("name", "reply", "attempt"), [("ph", "page-1-main.txt", "main"), ("rot", "page-1-main.txt", "main"), ("phb", "page-1-main.txt", "main"),
                                                         ("rs", "page-1-rescue.txt", "rescue"), ("mx", "page-2-main.txt", "main")])
def test_run_sc13_3_the_reader_artifacts_are_the_donated_replies_byte_for_byte(journey, name, reply, attempt):
    donated = (journey.corpus.case(journey.ids[name]).folder / "raw-replies" / reply).read_bytes()
    assert (journey.case_folder(name) / "reader" / reply).read_bytes() == donated and dr.marker(MARKS[name]) in donated.decode("utf-8")
    assert {unit.attempt for unit in journey.index(name).units if unit.attempt} == {attempt}
    assert [path.name for path in (journey.case_folder(name) / "reader").glob("*.txt")] == [reply]


def test_run_sc13_3_a_text_pdf_keeps_no_reply_and_runs_normally_g9(journey):
    assert not list((journey.case_folder("txt") / "reader").glob("*.txt"))
    assert journey.lines()[journey.ids["txt"]]["status"] == "ok"
    assert {entry.status for entry in journey.index("txt").stages.values()} == {"ran"}


@pytest.mark.parametrize("name", ["ph", "rot", "rs", "phb", "mx", "txt"])
def test_run_sc13_4_the_final_record_is_the_source_librarys_with_the_same_reasoning_replies(journey, src, name):
    final = final_of(journey, name)
    assert final["status"] == "ok" and len(final["records"]) == 1
    assert rsf.stripped(final["records"][0]) == rsf.stripped(src.record[name])


def test_run_sc13_4_the_mixed_pdf_reads_page_1_from_its_text_layer_and_page_2_from_the_donated_reply(journey):
    index = journey.index("mx")
    assert {(unit.page, unit.path) for unit in index.units} == {(1, "pdf"), (2, "photo")}
    assert [path.name for path in (journey.case_folder("mx") / "reader").iterdir() if path.suffix == ".txt"] == ["page-2-main.txt"]


def test_run_sc13_5_a_case_with_no_replies_is_not_run_and_one_with_an_altered_prompt_is_missing_and_neither_is_scored(journey):
    lines = journey.lines()
    for name, state, reason in (("none", "not_run", "no_donated_reading"), ("prompt", "missing", "incompatible")):
        line = lines[journey.ids[name]]
        assert line["status"] == "not_scored" and line["grades"] is None and line["details"] == {"not_scored": reason}
        index = journey.index(name)
        assert {(entry.status, entry.reason) for entry in index.stages.values()} == {(state, reason)} and index.units == []
        assert sorted(path.relative_to(journey.case_folder(name)).as_posix() for path in journey.case_folder(name).rglob("*") if path.is_file()) == ["stages.json"]


def test_run_sc13_5_not_scored_lines_count_in_neither_passed_nor_the_mean_score_nor_any_field_cell(journey):
    summary = eval_report.check_summary(json.loads((journey.folder / "summary.json").read_text(encoding="utf-8")))
    candidate = summary["candidates"][VARIANT]
    assert candidate["runs"] == 10 and candidate["status"] == {"ok": 6, "not_scored": 4}
    assert candidate["consistency"]["cases"] == 6 and candidate["mean_score"] == 1.0 and candidate["type"] == {"correct": 6}
    assert candidate["fields"]["receipt"]["merchant"]["of"] == 6 and candidate["failures"] == {}
    assert candidate["strata"]["document_type"]["receipt"]["cases"] == 6
    report = (journey.folder / "report.md").read_text(encoding="utf-8")
    assert re.search(rf"\| {re.escape(VARIANT)} \| 6 of 6 \| 100.0% \|", report) and "| 0 of 6 |" in report


def test_run_sc13_5_the_stage_counts_say_why_each_case_was_not_run(journey):
    counts = eval_report.stage_counts(journey.folder, list(journey.lines().values()))[VARIANT]
    assert counts["reader"]["not_run"]["no_donated_reading"] == 1 and counts["reader"]["missing"]["incompatible"] == 3 and counts["final"]["ran"] == 6


def test_run_sc13_6_the_variant_is_never_ranked_and_never_the_previous_run_of_a_regression_diff(journey):
    manifest = journey.manifest()
    results = {VARIANT: eval_report.aggregate(list(journey.lines().values()))}
    assert eval_report.decision_rows(manifest, results) == []
    report = (journey.folder / "report.md").read_text(encoding="utf-8")
    assert "Donated readings (not ranked): no vision model; each case read from its donor's saved replies." in report
    assert "## Leaderboard" not in report and "## Results" in report and "Known-good" not in report and "recommend" not in report.lower()
    assert eval_report.previous_run(journey.corpus, journey.folder, manifest) is None
    later = journey.folder.parent / "99999999T999999999999Z-ffffff"  # a plain run that came after it has no previous run: this one is skipped
    shutil.copytree(journey.folder, later)
    after = {**json.loads((later / "run.json").read_text(encoding="utf-8")), "capture": {"stages": True, "mode": "capture"}}
    try:
        assert eval_report.previous_run(journey.corpus, later, after) is None
    finally:
        shutil.rmtree(later)


def test_run_sc13_7_the_summary_passes_its_allowlist_with_no_new_key_and_the_reason_is_a_key_once_three_cases_share_it(journey):
    summary = json.loads((journey.folder / "summary.json").read_text(encoding="utf-8"))
    assert eval_report.check_summary(summary) == summary
    assert summary["candidates"][VARIANT]["stages"]["reader"] == {"suppressed": True}  # one case with that reason: below the smallest count that may be shown
    counts = {stage: {"ran": 0, "not_run": Counter({"no_donated_reading": 3}), "missing": Counter()} for stage in stage_index.STAGES}
    shown = {**summary, "candidates": {VARIANT: {**summary["candidates"][VARIANT], "stages": eval_report.stage_summary(counts)}}}
    assert shown["candidates"][VARIANT]["stages"]["reader"] == {"not_run": {"no_donated_reading": 3}}
    assert eval_report.check_summary(shown) == shown


def test_hd3_the_allowlist_gains_exactly_one_key_no_donated_reading():
    head = set(dr.ch_json("ch7-allowed-keys.json")["keys"])
    assert head <= eval_report.allowed_keys() and eval_report.allowed_keys() - head == {"no_donated_reading"}


def test_run_sc13_8_a_parser_replay_makes_no_model_request_and_prints_the_test_case_line(journey):
    assert journey.replay_requests == 0
    assert "10 test cases included." in journey.replay_said
    replay = json.loads((journey.replay_folder / "run.json").read_text(encoding="utf-8"))
    assert replay["replay_of"] == journey.folder.name and replay["stage"] == "parser"
    statuses = {json.loads(line)["case_id"]: json.loads(line)["status"] for line in (journey.replay_folder / "results.jsonl").read_text(encoding="utf-8").splitlines()}
    assert all(statuses[journey.ids[name]] == "replayed" for name in ("ph", "rot", "rs", "phb", "mx"))
    assert all(statuses[journey.ids[name]] == "not_scored" for name in ("none", "prompt", "bad", "region"))
    eval_report.check_summary(json.loads((journey.replay_folder / "summary.json").read_text(encoding="utf-8")))


def test_run_sc13_v1_a_rotated_photo_is_read_with_its_recorded_rotation(journey):
    [unit] = journey.index("rot").units
    assert unit.preprocessing.clockwise_rotation == 90
    assert journey.index("ph").units[0].preprocessing.clockwise_rotation == 0


@pytest.mark.parametrize("name", ["region", "bad"])
def test_run_sc13_v2_and_v3_region_replies_and_an_unparsable_reply_are_missing_incompatible_and_never_read_as_a_whole_page(journey, name):
    line = journey.lines()[journey.ids[name]]
    assert line["status"] == "not_scored" and line["details"] == {"not_scored": "incompatible"}
    assert {(entry.status, entry.reason) for entry in journey.index(name).stages.values()} == {("missing", "incompatible")}
    assert [path.name for path in journey.case_folder(name).rglob("*") if path.is_file()] == ["stages.json"]
    assert all(journey.lines()[journey.ids[other]]["status"] == "ok" for other in ("ph", "rot", "rs", "mx", "txt", "phb"))


def test_run_sc09_5_a_pre_feature_case_is_not_run_with_no_donated_reading(journey):
    case = journey.corpus.case(journey.ids["none"])
    assert case.info.raw_replies.status == "none" and case.donated_replies() is None
    assert journey.index("none").stages["reader"].reason == "no_donated_reading"


def test_run_the_progress_lines_and_the_final_line_name_no_case_candidate_or_marker(journey):
    said = "\n".join(journey.said)
    assert "Stages captured: 10 variant/case/repeat folders, 21 missing (incompatible: 21)." in journey.said
    assert not dr.leaks(said) and VARIANT not in said and CANDIDATE not in said and not any(case_id in said for case_id in journey.names)


# --- SC-14: the forbidden combinations -------------------------------------------------------------------------------------------------------------------------

FORBIDDEN = {"known_good": {"known_good": True}, "vision_only": {"vision_only": True}, "formats": {"formats": ["v7-lines"]}, "compare_schema": {"compare_schema": True},
             "no_capture": {"capture_stages": False}}


@pytest.mark.parametrize("flag", sorted(FORBIDDEN))
def test_run_sc14_each_forbidden_combination_is_refused_before_anything_is_written(src, flag):
    before = dr.tree(src.corpus.root)
    with fx.recording_model() as server:
        options = {"capture_stages": True, "donated_readings": True, **FORBIDDEN[flag]}
        with pytest.raises(ValueError):
            eval_run.run(src.corpus, config_of(server), network_guard=False, echo=silent_echo, **options)
        assert server["requests"] == []
    assert dr.tree(src.corpus.root) == before and not (src.corpus.root / "results").exists()


def test_run_sc14_the_synthetic_corpus_is_refused_before_anything_is_written(tmp_path):
    synthetic = fx.make_synthetic(tmp_path / "synthetic")
    before = dr.tree(synthetic.root)
    with fx.recording_model() as server:
        with pytest.raises(ValueError, match="synthetic corpus has none"):
            eval_run.run(synthetic, config_of(server), network_guard=False, echo=silent_echo, capture_stages=True, donated_readings=True)
        assert server["requests"] == []
    assert dr.tree(synthetic.root) == before and not (synthetic.root / "results").exists()


def test_run_sc14_the_command_line_refuses_each_combination_with_a_message_and_no_traceback(src, tmp_path, capsys, monkeypatch):
    config = tmp_path / "models.toml"
    config.write_text(f'[server]\nbase_url = "http://127.0.0.1:9/v1"\n\n[[candidate]]\nname = "{CANDIDATE}"\nvision = "{VISION}"\nreasoning = "{REASONING}"\n', encoding="utf-8")
    monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
    before = dr.tree(src.corpus.root)
    base = ["--corpus", str(src.corpus.root), "--config", str(config), "--donated-readings"]
    for extra in (["--capture-stages", "--known-good"], ["--capture-stages", "--vision-only"], ["--capture-stages", "--formats", "v7-lines"], ["--capture-stages", "--compare-schema"], []):
        assert eval_run.main([*base, *extra]) == 1
        heard = capsys.readouterr()
        # With --capture-stages on a donated corpus a refusal's reason is withheld (FR-31); without it the corpus is not private yet and the message says why.
        assert heard.err.startswith("error: The command was refused." if extra else "error: Donated readings are a capture option")
        assert "Traceback" not in heard.err and not any(case_id in heard.err + heard.out for case_id in src.ids.values()) and heard.out == ""
    assert dr.tree(src.corpus.root) == before


def test_run_the_dry_run_names_no_vision_model_and_writes_nothing(src):
    said = []
    before = dr.tree(src.corpus.root)
    with fx.recording_model() as server:
        assert eval_run.run(src.corpus, config_of(server), network_guard=False, echo=said.append, capture_stages=True, donated_readings=True, dry_run=True) is None
        assert vision_requests(server) == []
    assert f"  {VARIANT}: vision none (donated reading), reasoning {REASONING}" in said
    assert dr.tree(src.corpus.root) == before


def model_calls_line(said):
    return next(line for line in said if line.startswith("  model calls:"))


def test_run_the_dry_run_estimate_counts_no_vision_calls_for_donated_readings_and_still_counts_them_for_a_normal_run(src):
    """E2: the dry-run estimate's vision calls are 0 for `--donated-readings` (no vision model is called) and unchanged for a normal capture of the same corpus."""
    donated, normal = [], []
    with fx.recording_model() as server:
        assert eval_run.run(src.corpus, config_of(server), network_guard=False, echo=donated.append, capture_stages=True, donated_readings=True, dry_run=True) is None
        assert eval_run.run(src.corpus, config_of(server), network_guard=False, echo=normal.append, capture_stages=True, dry_run=True) is None
    assert any(case.info.source_kind != "native_pdf" for case in src.corpus.cases())  # The corpus has photo cases, so a normal run has vision calls to count.
    assert model_calls_line(donated).startswith("  model calls: about 0 vision calls, ")
    vision_calls = int(re.search(r"about (\d+) vision calls", model_calls_line(normal)).group(1))
    assert vision_calls > 0
    assert [line for line in donated if not line.startswith("  model calls:")] != [] and model_calls_line(donated).split(", ", 1)[1] == model_calls_line(normal).split(", ", 1)[1]


def test_run_the_command_line_runs_one_donated_case_and_prints_counts_only(src, tmp_path, capsys, monkeypatch):
    corpus, found = dr.make_corpus(tmp_path / "corpus", [(src.zip, "d09")])
    case_id = {name: case.id for name in ("ph",) for case in corpus.cases(("admitted",), "test") if case.id == src.ids[name]}["ph"]
    with fx.recording_model() as server:
        server["by_schema"] = stage_outputs(src, corpus, ("ph",))
        config = tmp_path / "models.toml"
        config.write_text(f'[server]\nbase_url = "{server["config"].base_url}"\n\n[[candidate]]\nname = "{CANDIDATE}"\nvision = "{VISION}"\nreasoning = "{REASONING}"\n', encoding="utf-8")
        monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
        assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config), "--donated-readings", "--capture-stages", "--case", case_id]) == 0
        assert vision_requests(server) == []
    heard = capsys.readouterr()
    assert heard.out.splitlines()[0] == "[1/1] ok" and heard.out.splitlines()[-1].startswith("Done. Run ") and heard.err == ""
    assert case_id not in heard.out and VARIANT not in heard.out and str(corpus.root) not in heard.out and not dr.leaks(heard.out)
    [folder] = list((corpus.root / "results").iterdir())
    assert json.loads((folder / "run.json").read_text(encoding="utf-8"))["candidates"][0]["name"] == VARIANT


# --- SC-12: withdrawal --------------------------------------------------------------------------------------------------------------------------------------------

DONOR_A = ("PH", "PHR", "RS", "MX")  # the markers of d09's replies; d08's is PHB (it and the d11 - d13 variants made from it are another donor's)


def withdraw_copy(journey, root):
    return Corpus(shutil.copytree(journey.corpus.root, root, symlinks=True))


class DeleteFails:
    """A `shutil.rmtree` that raises OSError once for the first path holding `fragment`, then deletes as usual (tests/test_stage_replay_privacy.py `DeleteFails`)."""

    def __init__(self, patch, fragment):
        self.real, self.fragment, self.failed = shutil.rmtree, fragment, False
        patch.setattr(shutil, "rmtree", self)

    def __call__(self, path, *arguments, **options):
        if not self.failed and self.fragment in Path(path).as_posix():
            self.failed = True
            raise OSError("simulated deletion failure")
        return self.real(path, *arguments, **options)


def marks(root, cases):
    return dr.tree_leaks(root, [dr.marker(case) for case in cases])


def test_sc12_the_corpus_holds_the_replies_in_the_cases_the_results_and_the_replay_before_the_withdrawal(journey):
    held = marks(journey.corpus.root, DONOR_A)
    assert any(path.startswith("donors/d09/") for path in held)
    assert any(path.startswith(f"results/{journey.folder.name}/stages/") for path in held)
    assert any(journey.ids["ph"] in path.as_posix() for path in (journey.replay_folder / "stages").rglob("*"))  # the replay holds the case (its reading, not the reply bytes)


def test_sc12_2_and_3_withdrawing_the_donor_leaves_no_byte_of_the_replies_in_the_corpus_and_keeps_the_other_donors(journey, tmp_path):
    corpus = withdraw_copy(journey, tmp_path / "corpus")
    other = marks(corpus.root, ["PHB"])
    assert intake.withdraw(corpus, "d09") == 5
    assert marks(corpus.root, DONOR_A) == {} and not dr.tree_leaks(corpus.root, [dr.marker(case) for case in DONOR_A])
    manifest = corpus.manifest()
    assert manifest["withdrawn"] == ["d09"] and not manifest.get("pending_withdrawals") and not (corpus.root / "donors" / "d09").exists()
    ours = {path: found for path, found in marks(corpus.root, ["PHB"]).items()}
    assert ours and all(path in other for path in ours)  # d08's case, its captures and every variant made from its bytes are still there
    assert any(path.startswith("donors/d08/") for path in ours) and any("/stages/" in path and journey.ids["phb"] in path for path in ours)
    for run in corpus.results():
        for case_id in (journey.ids[name] for name in ("ph", "rot", "rs", "mx", "txt")):
            assert not any(case_id in path.as_posix() for path in run.rglob("*")) and case_id not in "".join(path.read_text(encoding="utf-8") for path in run.glob("*.json*"))
        eval_report.check_summary(json.loads((run / "summary.json").read_text(encoding="utf-8")))


def test_sc12_v1_a_stage_folder_that_cannot_be_deleted_leaves_the_donor_pending_and_a_retry_finishes_as_an_uninterrupted_withdrawal(journey, tmp_path, monkeypatch):
    reference = withdraw_copy(journey, tmp_path / "reference")
    assert intake.withdraw(reference, "d09") == 5
    corpus = withdraw_copy(journey, tmp_path / "corpus")
    failing = DeleteFails(monkeypatch, f"results/{journey.folder.name}/stages/")
    with pytest.raises(OSError):
        intake.withdraw(corpus, "d09")
    assert failing.failed
    manifest = corpus.manifest()
    assert "d09" not in manifest.get("withdrawn", []) and sorted(manifest["pending_withdrawals"]["d09"]["case_ids"]) == sorted(journey.ids[name] for name in ("ph", "rot", "rs", "mx", "txt"))
    assert marks(corpus.root, DONOR_A), "the donor's folder goes last, so the replies are still there"
    monkeypatch.undo()
    assert intake.withdraw(corpus, "d09") == 5
    assert marks(corpus.root, DONOR_A) == {} and corpus.manifest()["withdrawn"] == ["d09"] and not corpus.manifest().get("pending_withdrawals")
    assert fx.tree_of(corpus) == fx.tree_of(reference)
