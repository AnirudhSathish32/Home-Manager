"""specs/stage-replay-evals capture checks on synthetic data only. Tests: `encoding`, `writer`, `index`, `request_body` (the storage layer under capture), `sc01`, `sc02`."""

import json
import os
from pathlib import Path
import re
import shutil

from pydantic import ValidationError
import pytest

from evals import run as eval_run
from evals.corpus import Corpus
from evals.stages import index as stage_index
from evals.stages import paths
from home_manager.documents.layout_context import HANDOFF_VERSION, context_tables, evidence_lines
from home_manager.documents.pdf_reader import PDFPage, read_result
from home_manager.documents.shared_page import SHARED_PAGE_VERSION, SharedPage
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.models.model_client import recording
from model_server import vision_answer
import stage_replay_fixtures as fx
from test_sampling import ask

# --- FR-01 / SC-01-V5: the reversible variant folder name ---------------------------------------------------------------------------------------------------

CANDIDATES = ["synthetic", "synthetic@v7-lines", "synthetic@spans", "synthetic@no-schema", "synthetic@v6-text", "synthetic@layout-text",
              "synthetic@known-good", "Qwen3-VL-8B", "a+b", "gemma 3 (27b).gguf", "name/with\\slashes", "x" * 40 + "@spans", "é-ü-ß", "日本語", "a%41", "100%", "__", "-"]


@pytest.mark.parametrize("variant", CANDIDATES)
def test_encoding_round_trips_every_candidate_shape(variant):
    name = paths.enc(variant)
    assert paths.dec(name) == variant
    assert name.startswith("v-") and all(char in paths.SAFE | {"%", *"0123456789ABCDEF"} for char in name[2:])
    assert "/" not in name and "\\" not in name and "." not in name and ":" not in name


def test_encoding_has_a_fixed_form():
    assert paths.enc("synthetic@v7-lines") == "v-synthetic%40v7-lines"
    assert paths.enc("Qwen") == "v-%51wen" and paths.enc("a.b") == "v-a%2Eb" and paths.enc("é") == "v-%C3%A9" and paths.enc("") == "v-"


def test_encoding_names_that_differ_only_in_case_never_collide():
    # A case-insensitive disk (Windows, macOS) must not merge them.
    names = [paths.enc(variant) for variant in ("Model", "model", "MODEL", "mOdel")]
    assert len({name.lower() for name in names}) == 4


@pytest.mark.parametrize("variant", ["..", ".", "con", "CON", "nul", "aux.txt", "com1", "lpt1", "a/../b"])
def test_encoding_never_gives_dots_or_device_names(variant):
    name = paths.enc(variant)
    assert name not in (".", "..") and name.startswith("v-") and "." not in name and "/" not in name
    assert name.split(".")[0].lower() not in {"con", "prn", "aux", "nul", "com1", "lpt1"}  # the prefix keeps a reserved device name from being the folder
    assert paths.dec(name) == variant


@pytest.mark.parametrize("name", ["", "synthetic", "v-%", "v-%4", "v-%ZZ", "v-%61", "v-%2a", "v-A", "v-a.b", "v-a b", "v-%FF", "v-%C3", "v-a/b", "V-a"])
def test_encoding_refuses_names_it_did_not_make(name):
    with pytest.raises(ValueError):
        paths.dec(name)


def test_encoding_refuses_a_variant_too_long_for_a_folder_name():
    paths.check_variants(["x" * (paths.MAX_ENCODED - 2)])  # exactly 120 characters with the prefix: accepted
    assert len(paths.enc("x" * (paths.MAX_ENCODED - 2))) == paths.MAX_ENCODED
    with pytest.raises(ValueError, match="too long") as refused:
        paths.check_variants(["ok", "y" * paths.MAX_ENCODED + "SECRET-NAME"])
    assert "SECRET-NAME" not in str(refused.value)
    with pytest.raises(ValueError):
        paths.check_variants(["A" * 41])  # each capital is three characters: 2 + 123


def test_encoding_distinct_variants_never_share_a_folder():
    names = [paths.enc(variant) for variant in CANDIDATES]
    assert len(set(names)) == len(CANDIDATES)


def test_encoding_json_artifacts_are_deterministic_utf8():
    assert paths.artifact_json({"b": 1, "a": ["é", None]}) == '{"a":["é",null],"b":1}'.encode()


# --- FR-05 / FR-36: the artifact writer -----------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def run_folder(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    return folder


def files(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


def test_writer_writes_an_artifact_atomically_and_reports_it(run_folder):
    writer = paths.ArtifactWriter(run_folder)
    result = writer.write("stages/v-a/case/0/reader/page-1-main.txt", b"raw reply \xc3\xa9")
    assert result == paths.Written("ran", None, 12, "stages/v-a/case/0/reader/page-1-main.txt")
    assert (run_folder / result.file).read_bytes() == b"raw reply \xc3\xa9"
    assert files(run_folder) == [result.file]  # no temporary file is left
    again = writer.write(result.file, b"replaced")  # a rewrite replaces
    assert again.bytes == 8 and (run_folder / result.file).read_bytes() == b"replaced"
    assert files(run_folder) == [result.file]


def test_writer_scoped_results_name_files_relative_to_the_scope(run_folder):
    scoped = paths.ArtifactWriter(run_folder).scoped("stages/v-a/case/0")
    result = scoped.write_json("handoff/handoff.json", {"z": 1, "a": [2]})
    assert result == paths.Written("ran", None, len('{"a":[2],"z":1}'), "handoff/handoff.json")
    assert (run_folder / "stages/v-a/case/0/handoff/handoff.json").read_bytes() == b'{"a":[2],"z":1}'
    assert scoped.scoped("deeper").write("x.txt", b"x").file == "x.txt" and (run_folder / "stages/v-a/case/0/deeper/x.txt").is_file()


def test_writer_limit_is_16_mib_exactly(run_folder):
    writer = paths.ArtifactWriter(run_folder)
    limit = 16 * 1024**2
    assert paths.MAX_ARTIFACT_BYTES == limit
    over = writer.write("big/over.bin", b"x" * (limit + 1))
    assert (over.status, over.reason, over.bytes) == ("missing", "too_large", None)
    assert files(run_folder) == []  # no partial file and no temporary file
    exact = writer.write("big/exact.bin", b"x" * limit)
    assert (exact.status, exact.reason, exact.bytes) == ("ran", None, limit)
    assert (run_folder / "big/exact.bin").stat().st_size == limit and files(run_folder) == ["big/exact.bin"]
    assert writer.write("big/empty.bin", b"").status == "ran"


def test_writer_failure_leaves_no_partial_file_and_does_not_raise(run_folder, monkeypatch):
    writer = paths.ArtifactWriter(run_folder)
    assert writer.write("a/keep.txt", b"kept").status == "ran"
    real = os.replace

    def failing(source, destination):
        if "bad" in str(destination):
            raise OSError("disk full")
        return real(source, destination)

    monkeypatch.setattr(paths.os, "replace", failing)
    result = writer.write("a/bad.txt", b"never")
    assert (result.status, result.reason, result.bytes) == ("missing", "write_failed", None)
    assert files(run_folder) == ["a/keep.txt"]  # the temporary file was removed
    assert writer.write("a/good.txt", b"fine").status == "ran"  # other artifacts are unaffected


def test_writer_failure_to_write_the_temporary_file_is_write_failed(run_folder, monkeypatch):
    def refusing(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(paths, "open", refusing, raising=False)
    result = paths.ArtifactWriter(run_folder).write("a/x.txt", b"x")
    assert (result.status, result.reason) == ("missing", "write_failed") and files(run_folder) == []


def test_writer_unserialisable_json_is_write_failed(run_folder):
    result = paths.ArtifactWriter(run_folder).write_json("a.json", {"x": object()})
    assert (result.status, result.reason) == ("missing", "write_failed") and files(run_folder) == []


@pytest.mark.parametrize("rel", ["../escape.txt", "a/../../escape.txt", "/etc/escape.txt", "", "..", "C:/x.txt", "a\\b.txt"])
def test_writer_refuses_paths_that_leave_the_run_folder(tmp_path, run_folder, rel):
    result = paths.ArtifactWriter(run_folder).write(rel, b"x")
    assert (result.status, result.reason) == ("missing", "write_failed")
    assert files(tmp_path) == []


def test_writer_without_a_run_folder_writes_nothing(tmp_path):
    result = paths.ArtifactWriter(tmp_path / "absent").write("a.txt", b"x")
    assert (result.status, result.reason) == ("missing", "write_failed") and not (tmp_path / "absent").exists()


def test_writer_refuses_a_stages_symlink_that_leaves_the_run_folder(tmp_path, run_folder):
    outside = tmp_path / "outside"
    outside.mkdir()
    (run_folder / "stages").mkdir()
    try:
        (run_folder / "stages" / "v-a").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    result = paths.ArtifactWriter(run_folder).write("stages/v-a/case/0/reader/x.txt", b"x")
    assert (result.status, result.reason) == ("missing", "write_failed")
    assert list(outside.iterdir()) == []  # nothing was made through the link, not even a folder


def test_writer_refuses_a_dangling_symlink_folder_and_allows_one_that_stays_inside(tmp_path, run_folder):
    try:
        (run_folder / "dangling").symlink_to(tmp_path / "not-yet", target_is_directory=True)
        (run_folder / "real").mkdir()
        (run_folder / "alias").symlink_to(run_folder / "real", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    assert paths.ArtifactWriter(run_folder).write("dangling/x.txt", b"x").reason == "write_failed"
    assert not (tmp_path / "not-yet").exists()
    assert paths.ArtifactWriter(run_folder).write("alias/x.txt", b"x").status == "ran" and (run_folder / "real/x.txt").read_bytes() == b"x"


# --- FR-02: the stage index (schema home-manager-stage-index/1) ------------------------------------------------------------------------------------------------

CASE = "0123456789abcdef"


def good_index(**changes):
    unit = {"page": 1, "region": None, "path": "photo", "attempt": "main", "preprocessing": {"clockwise_rotation": 90, "scale": 1.0, "image_size": [640, 480]},
            "transform": [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]}
    data = {"schema": "home-manager-stage-index/1", "variant": "synthetic@v7-lines", "case_id": CASE, "run_index": 0, "split": "test", "used_for_tuning": False,
            "source_kind": "phone_photo", "document_type": "receipt", "identity": {"vision": {"model": "v"}, "reasoning": {"model": "r"}},
            "sampling": {"temperature": 0.1, "seed": None, "schema_enforced": True}, "mode": "capture",
            "versions": {"reader": "v7", "parser": "v7-lines", "shared_page": "1", "engine": "table-engines-1", "handoff": "handoff-1", "extraction": "x-1"},
            "units": [unit],
            "stages": {"reader": {"status": "ran", "reason": None, "units": [{"unit": 0, "status": "ran", "file": "reader/page-1-main.txt", "bytes": 5}]},
                       "parser": {"status": "ran", "reason": None, "units": [{"unit": 0, "status": "ran", "file": "parser/page-1.json", "bytes": 9}]},
                       "shared_page": {"status": "ran", "reason": None, "units": [{"unit": 0, "status": "ran", "file": "shared_page/page-1.json", "bytes": 9}]},
                       "engine": {"status": "not_run", "reason": "no_positions", "units": [{"unit": 0, "status": "not_run", "reason": "no_positions"}]},
                       "handoff": {"status": "ran", "reason": None, "units": [{"unit": None, "status": "ran", "file": "handoff/handoff.json", "bytes": 3}]},
                       "reasoning": {"status": "missing", "reason": "write_failed",
                                     "units": [{"unit": None, "status": "ran", "file": "reasoning/attempt-1.request.json", "bytes": 4},
                                               {"unit": None, "status": "missing", "reason": "write_failed"}]},
                       "final": {"status": "not_run", "reason": "vision_only"}}}
    return {**data, **changes}


def test_index_a_complete_index_validates_and_round_trips(tmp_path):
    index = stage_index.StageIndex.model_validate(good_index())
    assert list(index.stages) == list(stage_index.STAGES) == ["reader", "parser", "shared_page", "engine", "handoff", "reasoning", "final"]
    path = tmp_path / "stages.json"
    path.write_bytes(stage_index.dumps(index))
    assert stage_index.load(path) == index
    assert stage_index.dumps(stage_index.load(path)) == path.read_bytes()  # deterministic
    assert json.loads(path.read_bytes())["schema"] == "home-manager-stage-index/1"


def test_index_replay_units_name_the_run_that_holds_a_stage_by_the_key_from(tmp_path):
    data = good_index(mode="replay")
    data["stages"]["parser"]["units"][0] = {"unit": 0, "status": "ran", "file": None, "bytes": None, "from": "20260101T000000000000Z-abcdef"}
    index = stage_index.StageIndex.model_validate(data)
    assert index.stages["parser"].units[0].from_run == "20260101T000000000000Z-abcdef"
    assert json.loads(stage_index.dumps(index))["stages"]["parser"]["units"][0]["from"] == "20260101T000000000000Z-abcdef"


@pytest.mark.parametrize("change", [
    {"schema": "home-manager-stage-index/2"},
    {"extra": 1},
    {"case_id": "not-a-case"},
    {"split": "both"},
    {"source_kind": "fax"},
    {"document_type": "poem"},
    {"mode": "guess"},
    {"run_index": -1},
    {"versions": {"reader": "v7"}},
    {"units": [{"page": 0, "path": "photo"}]},
    {"units": [{"page": 1, "path": "photo", "attempt": "third"}]},
    {"units": [{"page": 1, "path": "photo", "transform": [1, 2, 3]}]},
    {"sampling": {"temperature": 0.1, "top_p": 1}},
])
def test_index_refuses_what_the_schema_does_not_allow(change):
    with pytest.raises(ValidationError):
        stage_index.StageIndex.model_validate(good_index(**change))


def test_index_every_stage_is_listed_once_and_kept_in_chain_order():
    data = good_index()
    del data["stages"]["engine"]
    with pytest.raises(ValidationError):
        stage_index.StageIndex.model_validate(data)
    reordered = good_index()
    reordered["stages"] = dict(sorted(reordered["stages"].items()))  # a key-sorted file (the artifacts are written sorted) lists them alphabetically
    assert list(stage_index.StageIndex.model_validate(reordered).stages) == list(stage_index.STAGES)
    unknown = good_index()
    unknown["stages"]["ocr"] = {"status": "ran"}
    with pytest.raises(ValidationError):
        stage_index.StageIndex.model_validate(unknown)


@pytest.mark.parametrize("entry", [
    {"status": "ran", "reason": "write_failed"},  # ran has no reason
    {"status": "not_run"},  # not_run has a reason
    {"status": "not_run", "reason": "write_failed"},  # a missing reason on a not_run stage
    {"status": "missing", "reason": "vision_only"},  # a not_run reason on a missing stage
    {"status": "missing"},
    {"status": "skipped", "reason": None},
    {"status": "missing", "reason": "because"},
])
def test_index_status_and_reason_must_agree(entry):
    data = good_index()
    data["stages"]["final"] = entry
    with pytest.raises(ValidationError):
        stage_index.StageIndex.model_validate(data)


def test_index_a_stage_takes_its_status_from_its_units_missing_first_then_ran():
    entry = stage_index.StageEntry.model_validate({"status": "missing", "reason": "too_large", "units": [
        {"status": "ran", "file": "a"}, {"status": "missing", "reason": "too_large"}, {"status": "missing", "reason": "not_produced"}]})
    assert (entry.status, entry.reason) == ("missing", "too_large")
    with pytest.raises(ValidationError):
        stage_index.StageEntry.model_validate({"status": "ran", "units": [{"status": "ran"}, {"status": "missing", "reason": "too_large"}]})
    with pytest.raises(ValidationError):
        stage_index.StageEntry.model_validate({"status": "not_run", "reason": "no_positions", "units": [{"status": "ran"}]})
    assert stage_index.combine(stage_index.StageEntry.model_validate({"status": "ran", "units": [{"status": "ran"}, {"status": "not_run", "reason": "no_positions"}]}).units) == ("ran", None)


def test_index_a_stage_names_only_units_that_exist():
    data = good_index()
    data["stages"]["parser"]["units"][0]["unit"] = 1
    with pytest.raises(ValidationError):
        stage_index.StageIndex.model_validate(data)


def test_index_reasons_are_the_plan_enums():
    assert set(stage_index.NOT_RUN_REASONS) == {"no_positions", "untrusted_positions", "model_tables_preferred", "engine_unsupported", "vision_only",
                                                "no_reasoning_candidates", "not_applicable"}
    assert set(stage_index.MISSING_REASONS) == {"write_failed", "too_large", "not_produced", "not_in_chain", "original_absent", "index_write_failed", "incompatible"}


def test_index_holds_no_document_text(tmp_path):
    # Free strings exist only in the variant name, the model identity and the file names; there is no field a line of text could go in.
    marked = good_index()
    marked["units"][0]["page"] = 1
    text = stage_index.dumps(stage_index.StageIndex.model_validate(marked)).decode()
    assert fx.MARKER.search(text) is None
    for model in (stage_index.Unit, stage_index.StageUnit, stage_index.StageEntry, stage_index.Sampling, stage_index.Versions, stage_index.Preprocessing):
        assert all(field.annotation is not str or name in ("file", "reader", "parser", "shared_page", "engine", "handoff", "extraction", "from_run")
                   for name, field in model.model_fields.items())


def test_index_statuses_reads_only_stage_statuses_reasons_and_version_labels(tmp_path):
    path = tmp_path / "stages.json"
    assert stage_index.statuses(path) is None  # no file
    data = good_index(sampling="bogus", identity=[1], units="not a list")  # nothing outside `stages` and `versions` is read
    path.write_text(json.dumps(data))
    found = stage_index.statuses(path)
    assert list(found) == list(stage_index.STAGES)
    assert found["reader"] == {"status": "ran", "reason": None, "version": "v7"}
    assert found["engine"] == {"status": "not_run", "reason": "no_positions", "version": "table-engines-1"}
    assert found["reasoning"] == {"status": "missing", "reason": "write_failed", "version": "x-1"}
    assert found["final"] == {"status": "not_run", "reason": "vision_only", "version": "x-1"}
    assert found["handoff"]["version"] == "handoff-1" and found["shared_page"]["version"] == "1"


@pytest.mark.parametrize("damage", [
    lambda data: data.update(schema="other"),
    lambda data: data.pop("stages"),
    lambda data: data["stages"].pop("engine"),
    lambda data: data["stages"]["engine"].update(status="skipped"),
    lambda data: data["stages"]["engine"].update(reason="write_failed"),
    lambda data: data["stages"]["engine"].update(reason=None),
])
def test_index_statuses_refuses_a_file_that_is_not_an_index(tmp_path, damage):
    data = good_index()
    damage(data)
    path = tmp_path / "stages.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Not a stage index"):
        stage_index.statuses(path)
    path.write_text("{not json")
    with pytest.raises(ValueError, match="Not a stage index"):
        stage_index.statuses(path)


def test_index_statuses_gives_none_for_an_unlabelled_version(tmp_path):
    data = good_index()
    data["versions"]["reader"] = 7
    del data["versions"]["engine"]
    path = tmp_path / "stages.json"
    path.write_text(json.dumps(data))
    found = stage_index.statuses(path)
    assert found["reader"]["version"] is None and found["engine"]["version"] is None


# --- H1: the exact request bytes reach an in-process recorder ---------------------------------------------------------------------------------------------------

def test_request_body_equals_the_bytes_the_server_received():
    with fx.recording_model() as server:
        attempts = []
        with recording(attempts.append):
            ask(server["config"])
            ask(server["config"], system="Read it again.")
        sent = [body for path, body in server["raw_requests"]]
    assert len(attempts) == len(sent) == 2 and sent[0] != sent[1]
    for attempt, body in zip(attempts, sent):
        assert isinstance(attempt["request_body"], bytes) and attempt["request_body"] == body
    assert json.loads(attempts[0]["request_body"])["messages"][0]["content"] == "Read it."


def test_request_body_is_kept_for_a_failed_request_and_for_unicode():
    with fx.recording_model() as server:
        attempts = []
        with recording(attempts.append):
            server["status"] = 500
            with pytest.raises(ValueError):
                ask(server["config"], system="Lire é ü 日本語")
        sent = [body for path, body in server["raw_requests"]]
    assert attempts[0]["status"] == "failed" and attempts[0]["text"] is None
    assert attempts[0]["request_body"] == sent[0] and b"\\u65e5\\u672c\\u8a9e" in sent[0]  # json.dumps escapes non-ASCII: the bytes are the app's, not a re-encoding


def test_request_body_leaves_the_other_attempt_keys_as_they_were(local_model):
    attempts = []
    with recording(attempts.append):
        ask(local_model["config"])
    assert set(attempts[0]) == {"work_id", "task", "owner_id", "prompt_version", "text", "follow_up", "finish_reason", "status", "error_category", "params",
                                "metrics", "request_body"}
    assert attempts[0]["params"] == {"temperature": 0.1, "seed": None, "max_tokens": 64, "schema_enforced": True}


# --- SC-01 / SC-02: a synthetic corpus captures every stage; a donated one only with the flag -------------------------------------------------------------------

STUDIES = ("reader", "parser", "shared_page", "engine", "handoff", "reasoning", "final")
TIMINGS = {"prompt_n": 321, "predicted_n": 12}
RUN_ID = fx.RUN_ID


def listing(folder):
    return sorted(path.name for path in folder.iterdir())


def case_folder(folder, variant, case_id, index=0):
    return folder / "stages" / paths.enc(variant) / case_id / str(index)


def index_of(folder, variant, case_id, index=0):
    return stage_index.load(case_folder(folder, variant, case_id, index) / "stages.json")


def results_of(folder):
    return [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def manifest_of(folder):
    return json.loads((folder / "run.json").read_text(encoding="utf-8"))


def silent(_):
    return None


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return fx.make_synthetic(tmp_path_factory.mktemp("syn") / "corpus")


@pytest.fixture(scope="module")
def cap(syn, tmp_path_factory):
    """FX-CAP: a capture run over FX-SUB, `repeat=2`, the scan receipt read by a stubbed vision reply and every extraction left to the stub's default (which no
    extraction accepts, so each PDF's extraction is two recorded attempts). Yields a record of what the run and the server saw."""
    root = tmp_path_factory.mktemp("cap")
    corpus = fx.make_sub(syn.root, root / "sub")
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus, repeat=2)}
        server["timings"] = TIMINGS
        said = []
        folder = eval_run.run(corpus, fx.config_for(server), split="all", repeat=2, network_guard=False, echo=said.append)
        yield {"corpus": corpus, "folder": folder, "said": said, "server": server, "replies": list(fx.stub_outputs(corpus, repeat=2))}


def test_sc01_1_a_synthetic_corpus_captures_without_a_flag(cap):
    folder, manifest = cap["folder"], manifest_of(cap["folder"])
    assert (folder / "stages").is_dir() and manifest["capture"] == {"stages": True, "mode": "capture"} and manifest["finished_at"]
    assert {path.name for path in folder.iterdir()} == {"run.json", "results.jsonl", "report.md", "summary.json", "stages", "stage-measures.jsonl"}
    assert cap["said"][-1].startswith("Stages captured: 10 variant/case/repeat folders, 0 missing")  # after every existing line
    assert all(line.startswith("[") for line in cap["said"][:-1])


def test_sc01_2_every_case_and_repeat_has_an_index_that_validates(cap):
    folder, manifest = cap["folder"], manifest_of(cap["folder"])
    cases = cap["corpus"].cases(("admitted",), "all")
    assert listing(folder / "stages") == ["v-synthetic"]
    assert listing(folder / "stages" / "v-synthetic") == sorted(case.id for case in cases)
    for case in cases:
        assert listing(folder / "stages" / "v-synthetic" / case.id) == ["0", "1"]
        for run_index in (0, 1):
            found = index_of(folder, "synthetic", case.id, run_index)
            assert (found.variant, found.case_id, found.run_index, found.split, found.used_for_tuning) == ("synthetic", case.id, run_index, case.info.split, False)
            assert found.mode == "capture" and list(found.stages) == list(STUDIES)
            assert found.identity.model_dump(exclude_none=True) == manifest["candidates"][0]["identity"]
            assert found.sampling.model_dump() == manifest["sampling"]
            assert (found.source_kind, found.document_type) == (case.info.source_kind, case.info.document_type)
            assert found.versions.handoff == HANDOFF_VERSION and found.versions.shared_page == str(SHARED_PAGE_VERSION) and found.versions.engine == ENGINES_VERSION
            for unit in found.units:
                assert (unit.preprocessing is not None and len(unit.transform) == 6) == (unit.path == "photo")
            for stage in found.stages.values():
                assert stage.status in ("ran", "not_run", "missing") and (stage.status == "ran") == (stage.reason is None)
            assert not [stage for stage, entry in found.stages.items() if entry.status == "missing"]


def test_sc01_3_the_reader_parser_and_shared_page_artifacts_of_each_unit(cap):
    folder = cap["folder"]
    scan = next(case for case in cap["corpus"].cases(("admitted",), "all") if case.info.source_kind == "scan")
    for run_index in (0, 1):
        where = case_folder(folder, "synthetic", scan.id, run_index)
        found = index_of(folder, "synthetic", scan.id, run_index)
        assert [(unit.page, unit.region, unit.path, unit.attempt) for unit in found.units] == [(1, None, "photo", "main")]
        assert found.units[0].preprocessing.image_size == (1000, 744) and found.units[0].transform == (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        assert (where / "reader" / "page-1-main.txt").read_bytes() == json.dumps(cap["replies"][run_index]).encode()  # the reply, exact bytes
        parsed = json.loads((where / "parser" / "page-1.json").read_text())
        assert [line[0] for line in parsed["lines"]] == [line["text"] for line in cap["replies"][run_index]["lines"]] and parsed["format"] == "v7-lines"
        page = json.loads((where / "shared_page" / "page-1.json").read_text())
        assert SharedPage.model_validate(page["app"]).version == SHARED_PAGE_VERSION and page["positioned"] is None
    for case in cap["corpus"].cases(("admitted",), "all"):
        if case.info.source_kind != "native_pdf":
            continue
        found = index_of(folder, "synthetic", case.id)
        where = case_folder(folder, "synthetic", case.id)
        assert {unit.path for unit in found.units} == {"pdf"} and len(found.units) == case.info.pages
        for unit in found.units:
            PDFPage.model_validate_json((where / "reader" / f"page-{unit.page}.json").read_bytes())
            assert SharedPage.model_validate_json((where / "parser" / f"page-{unit.page}.json").read_bytes()).number == unit.page
            shared = json.loads((where / "shared_page" / f"page-{unit.page}.json").read_text())
            assert SharedPage.model_validate(shared["app"]).version == SHARED_PAGE_VERSION and shared["positioned"] is None
        assert read_result(json.loads((where / "parser" / "reading.json").read_bytes())).parser_version  # the reading as the app saved it


def test_sc01_4_the_engine_artifacts_or_the_reason_they_did_not_run(cap):
    folder, ran = cap["folder"], 0
    for case in cap["corpus"].cases(("admitted",), "all"):
        found, where = index_of(folder, "synthetic", case.id), case_folder(folder, "synthetic", case.id)
        for unit in found.stages["engine"].units:
            if case.info.source_kind != "native_pdf":
                assert (unit.status, unit.reason) == ("not_run", "no_positions")  # a v7-lines photo page has no boxes
            elif unit.status == "ran":
                ran += 1
                artifact = json.loads((where / unit.file).read_text())
                assert artifact["engine"] == ENGINES_VERSION and set(artifact["rows"]) == {"table_engine", "item_tables"}
            else:
                assert unit.status == "not_run" and unit.reason in ("untrusted_positions", "model_tables_preferred", "engine_unsupported", "no_positions")
    assert ran >= 2


def test_sc01_5_the_handoff_is_what_the_app_gives_the_reasoning_model(cap):
    folder = cap["folder"]
    for case in cap["corpus"].cases(("admitted",), "all"):
        where = case_folder(folder, "synthetic", case.id, 1)
        handoff = json.loads((where / "handoff" / "handoff.json").read_text())
        reading = read_result(json.loads((where / "parser" / "reading.json").read_bytes()))
        assert handoff["version"] == HANDOFF_VERSION
        assert [(line["id"], line["text"]) for line in handoff["lines"]] == [(line.id, line.text) for line in evidence_lines(reading)]
        assert handoff["tables"] == [table.model_dump(mode="json") for table in context_tables(reading)]
        assert handoff["characters"] == len("\n".join(line["text"] for line in handoff["lines"])) and handoff["prompt_tokens"] == TIMINGS["prompt_n"]


def test_sc01_6_each_reasoning_attempt_holds_the_exact_request_bytes_and_the_reply(cap):
    folder, server = cap["folder"], cap["server"]
    sent = [body for _, body in server["raw_requests"] if b"image_url" not in body]  # chat requests, in order
    kept, replies = [], []
    for run_index in (0, 1):  # the run loops over repeats, then cases
        for case in cap["corpus"].cases(("admitted",), "all"):
            where = case_folder(folder, "synthetic", case.id, run_index) / "reasoning"
            numbers = sorted(int(name.split("-")[1].split(".")[0]) for name in listing(where) if name.endswith(".request.json"))
            assert numbers == list(range(1, len(numbers) + 1)) and numbers
            for number in numbers:
                kept.append((where / f"attempt-{number}.request.json").read_bytes())
                replies.append((where / f"attempt-{number}.reply.txt").read_bytes())
    assert kept == sent
    assert set(replies) == {json.dumps(server["output"]).encode()}


def test_sc01_9_every_repeat_is_a_result_line(cap):
    lines = results_of(cap["folder"])
    cases = cap["corpus"].cases(("admitted",), "all")
    assert sorted((line["case_id"], line["run_index"]) for line in lines) == sorted((case.id, index) for case in cases for index in (0, 1))
    assert "pass^2" in (cap["folder"] / "report.md").read_text(encoding="utf-8")
    measures = [json.loads(text) for text in (cap["folder"] / "stage-measures.jsonl").read_text().splitlines()]
    assert sorted((line["case_id"], line["run_index"]) for line in measures) == sorted((case.id, index) for case in cases for index in (0, 1))
    assert all(set(line) == {"run_id", "candidate", "run_index", "case_id", "measures"} and RUN_ID.fullmatch(line["run_id"]) for line in measures)


def test_sc01_a_full_synthetic_corpus_has_one_folder_per_case(syn, tmp_path):
    corpus = Corpus(shutil.copytree(syn.root, tmp_path / "all", symlinks=True))
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    cases = corpus.cases(("admitted",), "test")
    assert len(cases) == 68 and listing(folder / "stages" / "v-synthetic") == sorted(case.id for case in cases)
    for case in cases:
        found = index_of(folder, "synthetic", case.id)
        assert found.case_id == case.id and (found.split, found.used_for_tuning) == ("test", False) and all(entry.status != "missing" for entry in found.stages.values())


def single(syn, root, case_id=None):
    """A marked corpus holding the scan receipt of FX-SUB (or `case_id`)."""
    return fx.make_sub(syn.root, root, [case_id or fx.sub_ids(syn)[0]])


def test_sc01_7_final_holds_the_normalized_record_and_the_review_status(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    with fx.recording_model() as server:
        server["outputs"] = fx.donated_outputs()
        server["timings"] = TIMINGS
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    [line] = results_of(folder)
    assert line["status"] == "ok"
    final = json.loads((case_folder(folder, "synthetic", line["case_id"]) / "final" / "final.json").read_text())
    assert final["status"] == "ok" and len(final["records"]) == 1 and final["records"][0]["merchant"]
    assert final["review_status"] in ("verified", "needs_review") and isinstance(final["review_reasons"], list)
    found = index_of(folder, "synthetic", line["case_id"])
    assert [(name, entry.status) for name, entry in found.stages.items()] == [(name, "ran" if name != "engine" else "not_run") for name in STUDIES]


def test_sc01_v1_a_reasoning_rescue_keeps_both_attempts_in_order(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    outputs = fx.donated_outputs()
    outputs.insert(1, {"not": "a classification"})  # the first reasoning reply is invalid; the correction turn gets the valid one
    with fx.recording_model() as server:
        server["outputs"] = outputs
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
        sent = [body for _, body in server["raw_requests"] if b"image_url" not in body]
    [line] = results_of(folder)
    where = case_folder(folder, "synthetic", line["case_id"]) / "reasoning"
    assert line["status"] == "ok" and line["details"]["first_try_valid"] is False
    assert (where / "attempt-1.reply.txt").read_bytes() == json.dumps({"not": "a classification"}).encode()
    assert (where / "attempt-2.reply.txt").read_bytes() == json.dumps(fx.donated_outputs()[1]).encode()
    assert [(where / f"attempt-{number}.request.json").read_bytes() for number in (1, 2)] == sent[:2]
    assert b'"role":"assistant"' in sent[1].replace(b'": "', b'":"') or b'"assistant"' in sent[1]
    final = json.loads((case_folder(folder, "synthetic", line["case_id"]) / "final" / "final.json").read_text())
    assert final["status"] == "ok"


def test_sc01_v3_each_region_has_its_own_reader_parser_and_shared_page(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "reg", [fx.sub_ids(syn)[0]])
    case_id = fx.add_regions(corpus)
    replies = fx.rg1_replies()
    with fx.recording_model() as server:
        server["raw_outputs"] = list(replies)  # each reply is a ready-made JSON string, one per region, in call order
        folder = eval_run.run(corpus, fx.config_for(server), split="all", case_ids=[case_id], network_guard=False, echo=silent)
    found = index_of(folder, "synthetic", case_id)
    where = case_folder(folder, "synthetic", case_id)
    assert [(unit.page, unit.region, unit.attempt) for unit in found.units] == [(1, 1, "main"), (1, 2, "main")]
    for number, reply in enumerate(replies, 1):
        assert (where / "reader" / f"page-1-region-{number}-main.txt").read_bytes() == reply.encode()
        assert (where / "parser" / f"page-1-region-{number}.json").is_file() and (where / "shared_page" / f"page-1-region-{number}.json").is_file()
    assert not (where / "reader" / "page-1-main.txt").exists() and not (where / "shared_page" / "page-1.json").exists()
    assert found.units[0].transform != found.units[1].transform  # each region's frame starts at its own corner of the preview
    for number in (1, 2):
        page = json.loads((where / "shared_page" / f"page-1-region-{number}.json").read_text())["app"]
        assert SharedPage.model_validate(page).lines  # the region's slice of the saved reading's lines
    assert sum(len(json.loads((where / "shared_page" / f"page-1-region-{number}.json").read_text())["app"]["lines"]) for number in (1, 2)) == len(
        json.loads((where / "handoff" / "handoff.json").read_text())["lines"])


FORMAT_REPLIES = {"v7-lines": ("document_transcription", lambda lines: vision_answer(lines)),
                  "spans": ("document_text_spans", lambda lines: fx.spans_reply("", lines)),
                  "v6-text": ("document_transcription", lambda lines: {"full_text": "\n".join(lines)}),
                  "layout-text": ("document_layout_text", lambda lines: {"full_text": "\n".join(lines)})}


def test_sc01_v5_one_folder_per_variant_and_every_reader_format_keeps_its_bytes(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    lines = fx.truth_lines(case_id)
    replies = {name: make(lines) for name, (_, make) in FORMAT_REPLIES.items()}
    schemas = {}
    for name, (schema, _) in FORMAT_REPLIES.items():
        schemas.setdefault(schema, []).append(replies[name])  # v7-lines is asked before v6-text: the order of `formats`
    with fx.recording_model() as server:
        server["by_schema"] = schemas
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, formats=list(FORMAT_REPLIES))
    names = [f"synthetic@{name}" for name in FORMAT_REPLIES]
    assert listing(folder / "stages") == sorted(paths.enc(name) for name in names)
    for name, variant in zip(FORMAT_REPLIES, names):
        found = index_of(folder, variant, case_id)
        assert paths.dec(paths.enc(variant)) == found.variant == variant
        where = case_folder(folder, variant, case_id)
        assert (where / "reader" / "page-1-main.txt").read_bytes() == json.dumps(replies[name]).encode()  # the exact reply of every format
        assert json.loads((where / "parser" / "page-1.json").read_text())["format"] == name
        positioned = json.loads((where / "shared_page" / "page-1.json").read_text())["positioned"]
        assert (positioned is not None) == (name == "spans")
        assert found.stages["parser"].status == "ran"
    assert len({tuple(listing(folder / "stages" / paths.enc(variant))) for variant in names}) == 1  # each variant has its own folder of the same cases


def test_sc01_v5_compare_schema_gives_each_variant_its_own_folder(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [fx.vision_reply(case_id), fx.vision_reply(case_id)]}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, compare_schema=True)
    assert listing(folder / "stages") == sorted([paths.enc("synthetic"), paths.enc("synthetic@no-schema")])
    assert index_of(folder, "synthetic@no-schema", case_id).sampling.schema_enforced is False
    assert index_of(folder, "synthetic", case_id).sampling.schema_enforced is True


def test_sc01_a_variant_name_too_long_for_a_folder_is_refused_before_anything_is_written(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    before = fx.tree_of(corpus)
    with fx.recording_model() as server:
        config = fx.config_for(server, name="n" * 130)
        with pytest.raises(ValueError, match="too long"):
            eval_run.run(corpus, config, network_guard=False, echo=silent)
    assert fx.tree_of(corpus) == before


@pytest.fixture
def donated(tmp_path, local_model):
    return fx.make_donated(tmp_path / "don", tmp_path / "work", local_model)


def contents(folder):
    """The strip-and-mask view of a run folder that tests/stage_replay_data/ch/ch1.json holds."""
    seen = {}
    out = {"files": listing(folder), "results": fx.strip_lines(read(folder, "results.jsonl"), seen), "summary": fx.strip_summary(read(folder, "summary.json"), seen),
           "report": unlatency(fx.mask_report(read(folder, "report.md"), seen))}
    if (folder / "outputs.jsonl").exists():
        out["outputs"] = fx.strip_lines(read(folder, "outputs.jsonl"), seen)
    return out


def read(folder, name):
    return (folder / name).read_text(encoding="utf-8")


def unlatency(text):
    """CH-1's report.md keeps the "Time per document" figures the fixtures' mask does not cover (they differ run to run); both sides lose them here."""
    return re.sub(r"median \d+(?:\.\d+)? s, 95th percentile \d+(?:\.\d+)? s", "median <s>, 95th percentile <s>", text)


CH1 = json.loads((Path(__file__).parent / "stage_replay_data" / "ch" / "ch1.json").read_text(encoding="utf-8"))


def test_sc02_a_donated_corpus_without_the_flag_is_what_it_was(donated, local_model):
    config = fx.config_for(local_model)
    for label, keep in (("plain", False), ("keep_outputs", True)):
        local_model["outputs"] = fx.donated_outputs()
        folder = eval_run.run(donated, config, network_guard=False, echo=silent, keep_outputs=keep)
        assert not (folder / "stages").exists() and not (folder / "stage-measures.jsonl").exists() and "capture" not in manifest_of(folder)
        found = contents(folder)
        expected = {key: unlatency(CH1[label][key]) if key == "report" else CH1[label][key] for key in found}
        assert found == expected  # the file names, stripped results.jsonl and summary.json, masked report.md (CH-1)


def test_sc02_a_donated_corpus_with_the_flag_captures_and_changes_no_grade(donated, local_model):
    config = fx.config_for(local_model)
    local_model["outputs"] = fx.donated_outputs()
    plain = eval_run.run(donated, config, network_guard=False, echo=silent)
    local_model["outputs"] = fx.donated_outputs()
    said = []
    flagged = eval_run.run(donated, config, network_guard=False, echo=said.append, capture_stages=True)
    assert manifest_of(flagged)["capture"] == {"stages": True, "mode": "capture"}
    cases = donated.cases(("admitted",), "test")
    assert listing(flagged / "stages" / "v-synthetic") == sorted(case.id for case in cases)
    for case in cases:
        assert index_of(flagged, "synthetic", case.id).split == "test"
    seen = {}
    assert fx.strip_lines(read(flagged, "results.jsonl"), seen) == fx.strip_lines(read(plain, "results.jsonl"), dict(seen))
    assert said[-1] == "Stages captured: 1 variant/case/repeat folders, 0 missing." or said[-1].startswith("Stages captured: 1 ")
    assert all(not fx.CASE_ID.search(line) and "synthetic" not in line for line in said)  # counts only: no case id, no candidate


def test_sc02_the_command_line_flag_captures(donated, local_model, tmp_path, capsys, monkeypatch):
    config = tmp_path / "models.toml"
    config.write_text(f'[server]\nbase_url = "{local_model["config"].base_url}"\n\n[[candidate]]\nname = "synthetic"\nvision = "synthetic-vision"\n'
                      'reasoning = "synthetic-reasoning"\n', encoding="utf-8")
    monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
    local_model["outputs"] = fx.donated_outputs()
    assert eval_run.main(["--corpus", str(donated.root), "--config", str(config), "--capture-stages"]) == 0
    out = capsys.readouterr()
    [folder] = sorted((donated.root / "results").iterdir())
    assert (folder / "stages").is_dir() and index_of(folder, "synthetic", donated.cases(("admitted",), "test")[0].id).mode == "capture"
    assert str(donated.root) not in out.out + out.err and not fx.CASE_ID.search(out.out + out.err)
    assert f"Done. Run {folder.name};" in out.out and "Stages captured: 1 " in out.out


def test_sc02_5_an_unmarked_synthetic_corpus_does_not_capture_without_the_flag(syn, tmp_path):
    marked = single(syn, tmp_path / "one")
    case_id = marked.cases(("admitted",), "all")[0].id
    unmarked = fx.make_nomark(marked.root, tmp_path / "plain")
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [fx.vision_reply(case_id), fx.vision_reply(case_id)]}
        captured = eval_run.run(marked, fx.config_for(server), network_guard=False, echo=silent)
        plain = eval_run.run(unmarked, fx.config_for(server), network_guard=False, echo=silent)
    assert not (plain / "stages").exists() and (captured / "stages").is_dir()
    assert fx.strip_lines(read(captured, "results.jsonl")) == fx.strip_lines(read(plain, "results.jsonl"))  # capture changes no result line
    assert fx.strip_summary(read(captured, "summary.json")) == fx.strip_summary(read(plain, "summary.json"))


def sent(reply):
    """The bytes the stub server sends for a ready-made JSON reply."""
    return json.dumps(json.loads(reply)).encode()


def test_sc01_v3_a_pdf_with_a_text_page_and_a_scanned_page_and_an_all_scanned_pdf(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    mx, sc3 = fx.add_mx(corpus), fx.add_sc3(corpus)
    replies = {mx: [fx.mx1_reply()], sc3: fx.sc3_valid_replies()}
    with fx.recording_model() as server:
        # Keyed by schema so the extraction requests that follow take none of them; the stub sends `json.dumps` of each reply.
        server["by_schema"] = {"document_transcription": [json.loads(reply) for case_id in sorted(replies) for reply in replies[case_id]]}  # run order: cases sort by id
        folder = eval_run.run(corpus, fx.config_for(server), split="all", case_ids=[mx, sc3], network_guard=False, echo=silent)
    found = index_of(folder, "synthetic", mx)
    assert [(unit.page, unit.path, unit.attempt) for unit in found.units] == [(1, "pdf", None), (2, "photo", "main")]
    where = case_folder(folder, "synthetic", mx)
    assert (where / "reader" / "page-1.json").is_file() and (where / "reader" / "page-2-main.txt").read_bytes() == sent(fx.mx1_reply())
    assert [(unit.status, unit.reason) for unit in found.stages["engine"].units][1] == ("not_run", "no_positions")  # the scanned page has no boxes
    found = index_of(folder, "synthetic", sc3)
    where = case_folder(folder, "synthetic", sc3)
    assert [(unit.page, unit.path) for unit in found.units] == [(1, "photo"), (2, "photo"), (3, "photo")]
    for number, reply in enumerate(replies[sc3], 1):
        assert (where / "reader" / f"page-{number}-main.txt").read_bytes() == sent(reply)
        assert SharedPage.model_validate(json.loads((where / "shared_page" / f"page-{number}.json").read_text())["app"]).number == number
    assert all(entry.status != "missing" for entry in found.stages.values())


def test_sc01_a_spans_page_with_boxes_has_its_positioned_page_and_a_shadow_engine_artifact(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    with fx.recording_model() as server:
        server["by_schema"] = {"document_text_spans": [fx.spans_reply(case_id)]}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, formats=["spans"])
    found = index_of(folder, "synthetic@spans", case_id)
    where = case_folder(folder, "synthetic@spans", case_id)
    positioned = SharedPage.model_validate(json.loads((where / "shared_page" / "page-1.json").read_text())["positioned"])
    assert positioned.coordinate_system == "image_pixels" and positioned.to_preview == (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    assert [(unit.status, unit.reason) for unit in found.stages["engine"].units] == [("ran", None)]
    assert set(json.loads((where / "engine" / "page-1.json").read_text())["rows"]) == {"table_engine", "item_tables"}
