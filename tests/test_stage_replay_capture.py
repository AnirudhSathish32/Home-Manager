"""specs/stage-replay-evals capture checks on synthetic data only. Tests: `encoding`, `writer`, `index`, `request_body` (the storage layer under capture), `sc01`, `sc02`,
`sc04` (a capture failure changes no grade), `case_error`, `vision_only` (FR-30), `sc18`/`dry_run` (the capture half of the dry runs)."""

import json
import os
from pathlib import Path
import re
import shutil

from pydantic import ValidationError
import pytest

from evals import report as eval_report
from evals import run as eval_run
from evals.corpus import Corpus
from evals.stages import capture as stage_capture
from evals.stages import index as stage_index
from evals.stages import paths
from home_manager.documents.layout_context import HANDOFF_VERSION, context_tables, evidence_lines
from home_manager.documents.pdf_reader import PDFPage, read_result
from home_manager.documents.shared_page import SHARED_PAGE_VERSION, SharedPage
from home_manager.documents.table_engine import ENGINES_VERSION
from home_manager.models.model_client import recording
from model_server import vision_answer
import reading_stages_fixtures as rsf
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
    assert without_stages(read(captured, "summary.json")) == without_stages(read(plain, "summary.json"))  # but for the stage counts only a capture has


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


# --- SC-04: a capture failure changes no grade ----------------------------------------------------------------------------------------------------------------

def run_on(corpus, config=None, replies=None, **options):
    """One capture run over `corpus` (FX-SUB) against a fresh stub: the photo cases' vision replies, every extraction left to the stub's default. Returns (folder, said)."""
    said = []
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": replies if replies is not None else fx.stub_outputs(corpus)}
        server["timings"] = TIMINGS
        folder = eval_run.run(corpus, config or fx.config_for(server), split="all", network_guard=False, echo=said.append, **options)
    return folder, said


def copy_of(corpus, root):
    """A copy of the corpus without its earlier runs, so each run's report has no "Compared with" line of another test's."""
    return Corpus(shutil.copytree(corpus.root, root, symlinks=True, ignore=shutil.ignore_patterns("results")))


def scan_case(corpus):
    return next(case.id for case in corpus.cases(("admitted",), "all") if case.info.source_kind == "scan")


def failing_replace(case_id, *, index):
    """`os.replace` that fails for the stage files of one case (`index=False`) or only for its `stages.json` (`index=True`): the write-failure double of SC-04."""
    real = os.replace

    def replace(source, target, *args, **kwargs):
        name = str(target).replace("\\", "/")
        if "/stages/" in name and f"/{case_id}/" in name and name.endswith("/stages.json") == index:
            raise OSError("disk full")
        return real(source, target, *args, **kwargs)
    return replace


def without_stages(text):
    """summary.json without the capture-only blocks: `stages` and `scorecard` (SL-06, built from stage-measures.jsonl, which an un-captured run does not
    have, and whose counts follow the stages a failed write left missing). A failed write legitimately changes those counts, nothing else."""
    found = fx.strip_summary(text)
    for candidate in found["candidates"].values():
        candidate.pop("stages", None)
        candidate.pop("scorecard", None)
    return found


def without_stage_block(text):
    """report.md (masked) without the capture-only blocks (the stage-capture block, and the `## Per-stage scorecard` and `## Vision candidates` sections of SL-06,
    which are built from stage-measures.jsonl and follow the stages a failed write left missing), blank runs collapsed."""
    out, skipping, section = [], False, False
    for line in unlatency(fx.mask_report(text)).splitlines():
        if line.startswith("## "):  # A scorecard section runs to the next level-2 heading; its `###` tables belong to it.
            section = line.startswith(("## Per-stage scorecard", "## Vision candidates"))
        if section:
            continue
        if line.startswith("**Stage capture**"):
            skipping = True
        elif skipping and (line.startswith("|") or not line.strip()):
            continue
        else:
            skipping = False
            if line.strip() or (out and out[-1].strip()):
                out.append(line)
    return out


def grades_agree(folder, other):
    assert fx.strip_lines(read(folder, "results.jsonl")) == fx.strip_lines(read(other, "results.jsonl"))
    assert without_stages(read(folder, "summary.json")) == without_stages(read(other, "summary.json"))
    assert without_stage_block(read(folder, "report.md")) == without_stage_block(read(other, "report.md"))


@pytest.fixture(scope="module")
def sc04(syn, tmp_path_factory):
    """FX-SUB with its capture run L0 (the baseline of every SC-04 step)."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("sc04") / "sub")
    folder, said = run_on(corpus)
    return {"corpus": corpus, "folder": folder, "said": said, "case": scan_case(corpus)}


def test_sc04_1_baseline_captures_every_stage_of_every_case(sc04):
    assert sc04["said"][-1].startswith("Stages captured: 5 variant/case/repeat folders, 0 missing")
    summary = json.loads(read(sc04["folder"], "summary.json"))
    assert {stage: entry.get("ran") for stage, entry in summary["candidates"]["synthetic"]["stages"].items()}["reader"] == 5  # 5 cases, each counted once


def test_sc04_2_artifact_writes_failing_for_one_case_change_no_grade_and_leave_no_partial_file(sc04, tmp_path, monkeypatch):
    corpus, case_id = copy_of(sc04["corpus"], tmp_path / "sub"), sc04["case"]
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", failing_replace(case_id, index=False))
        folder, said = run_on(corpus)
    grades_agree(folder, sc04["folder"])  # every result line, summary count and masked report score equals L0's
    found = index_of(folder, "synthetic", case_id)
    assert [(entry.status, entry.reason) for entry in found.stages.values()] == [  # every stage that has an artifact; a v7-lines page has no positions for the engine
        ("missing", "write_failed")] * 3 + [("not_run", "no_positions")] + [("missing", "write_failed")] * 3
    where = case_folder(folder, "synthetic", case_id)
    assert [path.name for path in where.rglob("*") if path.is_file()] == ["stages.json"]  # no artifact, no .tmp-* leftover
    for case in corpus.cases(("admitted",), "all"):
        if case.id != case_id:
            assert not [name for name, entry in index_of(folder, "synthetic", case.id).stages.items() if entry.status == "missing"]
    stages = json.loads(read(folder, "summary.json"))["candidates"]["synthetic"]["stages"]
    assert stages["reader"] == {"suppressed": True}  # the one case's cell is below 3, so the whole stage (its `ran` 4 too) is suppressed (FR-25, E3)
    assert all(entry == {"suppressed": True} for entry in stages.values())  # every stage holds the one case's cell below 3, so each is suppressed whole
    assert re.search(r"\| reader \| 4 \| — \| write_failed 1 \|", read(folder, "report.md"))
    assert said[-1].startswith("Stages captured: 5 variant/case/repeat folders, 6 missing (write_failed: 6)")


def test_sc04_v5_an_index_write_failure_removes_the_folder_and_counts_index_write_failed(sc04, tmp_path, monkeypatch):
    corpus, case_id = copy_of(sc04["corpus"], tmp_path / "sub"), sc04["case"]
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", failing_replace(case_id, index=True))
        folder, said = run_on(corpus)
    grades_agree(folder, sc04["folder"])
    assert not case_folder(folder, "synthetic", case_id).exists()  # no stages/<enc(v)>/X/<run_index>/ folder remains
    assert not [path for path in (folder / "stages").rglob("*") if ".tmp-" in path.name]
    assert len([name for name in listing(folder / "stages" / "v-synthetic") if (folder / "stages" / "v-synthetic" / name / "0").is_dir()]) == 4  # the other four cases
    stages = json.loads(read(folder, "summary.json"))["candidates"]["synthetic"]["stages"]
    assert all(entry == {"suppressed": True} for entry in stages.values())  # every stage: the one case's cell is below 3, so the stage is suppressed whole
    assert len(re.findall(r"index_write_failed 1 \|", read(folder, "report.md"))) == 7
    assert said[-1].startswith("Stages captured: 5 variant/case/repeat folders, 7 missing (index_write_failed: 7)")


def test_sc04_v1_a_stage_that_did_not_run_because_an_earlier_one_failed_is_not_produced(syn, tmp_path, monkeypatch):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    plain, _ = run_on(corpus, replies=[fx.vision_reply(case_id)])
    with monkeypatch.context() as patch:  # the capture of the engine stage fails: it and the stages computed after it in the library were never produced
        patch.setattr(stage_capture.CaseCapture, "engines", lambda *_: (_ for _ in ()).throw(RuntimeError("engine capture failed")))
        folder, _ = run_on(copy_of(corpus, tmp_path / "two"), replies=[fx.vision_reply(case_id)])
    found = index_of(folder, "synthetic", case_id)
    assert [(name, entry.status, entry.reason) for name, entry in found.stages.items()] == [
        ("reader", "ran", None), ("parser", "ran", None), ("shared_page", "ran", None), ("engine", "missing", "not_produced"),
        ("handoff", "missing", "not_produced"), ("reasoning", "missing", "not_produced"), ("final", "ran", None)]
    assert fx.strip_lines(read(folder, "results.jsonl")) == fx.strip_lines(read(plain, "results.jsonl"))


def test_sc04_v1_a_reading_that_failed_leaves_every_stage_not_produced(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    with fx.recording_model() as server:
        server["output"] = {"unusable": True}  # no reply is a reading, so the document is not read
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    [line] = results_of(folder)
    assert line["status"] in ("read_failed", "not_read") and line["grades"] is None
    found = index_of(folder, "synthetic", case_id)
    assert {(entry.status, entry.reason) for name, entry in found.stages.items() if name != "final"} == {("missing", "not_produced")}
    assert found.stages["final"].status in ("missing", "ran")


def with_handoff_filler(monkeypatch, length):
    """A patched handoff stage whose `tables` hold `length` characters, so its artifact has a size the test picks."""
    monkeypatch.setattr(stage_capture, "context_tables", lambda reading: ["x" * length])


def test_sc04_v2_v3_an_artifact_of_exactly_16_mib_is_saved_and_one_byte_more_is_too_large(syn, tmp_path, monkeypatch):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    def replies():  # the server pops the list it is given, so each run needs its own
        return [fx.vision_reply(case_id)]
    with monkeypatch.context() as patch:
        with_handoff_filler(patch, 0)
        small, _ = run_on(copy_of(corpus, tmp_path / "a"), replies=replies())
    base = (case_folder(small, "synthetic", case_id) / "handoff" / "handoff.json").stat().st_size
    limit = 16 * 1024**2
    with monkeypatch.context() as patch:
        with_handoff_filler(patch, limit - base)
        edge, _ = run_on(copy_of(corpus, tmp_path / "b"), replies=replies())
    with monkeypatch.context() as patch:
        with_handoff_filler(patch, limit - base + 1)
        over, _ = run_on(copy_of(corpus, tmp_path / "c"), replies=replies())
    saved = index_of(edge, "synthetic", case_id).stages["handoff"]
    assert (saved.status, saved.units[0].bytes) == ("ran", limit) and (case_folder(edge, "synthetic", case_id) / "handoff" / "handoff.json").stat().st_size == limit
    refused = index_of(over, "synthetic", case_id)
    assert (refused.stages["handoff"].status, refused.stages["handoff"].reason) == ("missing", "too_large")
    assert not (case_folder(over, "synthetic", case_id) / "handoff").exists()  # no partial file, not even an empty folder's file
    assert not [path for path in (over / "stages").rglob("*") if ".tmp-" in path.name]
    for folder in (edge, over):
        assert fx.strip_lines(read(folder, "results.jsonl")) == fx.strip_lines(read(small, "results.jsonl"))  # grade unchanged


def test_sc04_v4_a_raw_reply_of_1_mib_is_saved_and_one_byte_more_is_too_large(syn, tmp_path):
    corpus = single(syn, tmp_path / "one")
    case_id = corpus.cases(("admitted",), "all")[0].id
    folders, replies = {}, rsf.replies()
    for name in ("R-EDGE", "R-HUGE"):
        with rsf.chunked_model() as server:  # `local_model` cannot deliver a reply over 64 KiB: this double streams it in chunks
            server["raw_outputs"] = [replies[name]]
            folders[name] = eval_run.run(copy_of(corpus, tmp_path / name), fx.config_for(server), network_guard=False, echo=silent)
    edge, huge = index_of(folders["R-EDGE"], "synthetic", case_id), index_of(folders["R-HUGE"], "synthetic", case_id)
    assert len(replies["R-EDGE"].encode()) == stage_capture.RAW_REPLY_LIMIT and len(replies["R-HUGE"].encode()) == stage_capture.RAW_REPLY_LIMIT + 1
    assert (edge.stages["reader"].status, edge.stages["reader"].units[0].bytes) == ("ran", stage_capture.RAW_REPLY_LIMIT)
    assert (case_folder(folders["R-EDGE"], "synthetic", case_id) / "reader" / "page-1-main.txt").read_bytes() == replies["R-EDGE"].encode()
    assert (huge.stages["reader"].status, huge.stages["reader"].reason) == ("missing", "too_large")
    assert not (case_folder(folders["R-HUGE"], "synthetic", case_id) / "reader").exists()
    assert fx.strip_lines(read(folders["R-HUGE"], "results.jsonl")) == fx.strip_lines(read(folders["R-EDGE"], "results.jsonl"))  # the same reading, the same grade


# --- SC-01-V2: a case that raises --------------------------------------------------------------------------------------------------------------------------

def test_case_error_a_stage_that_raises_leaves_its_index_and_the_other_cases_complete(sc04, tmp_path, monkeypatch):
    corpus, case_id = copy_of(sc04["corpus"], tmp_path / "sub"), sc04["case"]
    real = eval_run.table_readers

    def broken(case, answers, evidence):
        if case.id == case_id:
            raise RuntimeError("PRIVATE reader failure")
        return real(case, answers, evidence)
    monkeypatch.setattr(eval_run, "table_readers", broken)
    folder, _ = run_on(corpus)
    lines = {line["case_id"]: line for line in results_of(folder)}
    assert lines[case_id]["status"] == "error" and lines[case_id]["details"] == {"error": "RuntimeError"}  # the class only, as without capture
    assert all(line["status"] != "error" for other, line in lines.items() if other != case_id) and len(lines) == 5
    found = index_of(folder, "synthetic", case_id)
    # The reading and its extraction were already in the library when the case raised, so they are captured; the record `pipeline` never returned is not.
    assert [(name, entry.status, entry.reason) for name, entry in found.stages.items() if name != "engine"] == [
        ("reader", "ran", None), ("parser", "ran", None), ("shared_page", "ran", None), ("handoff", "ran", None), ("reasoning", "ran", None),
        ("final", "missing", "not_produced")]
    for other in lines:
        if other != case_id:
            assert index_of(folder, "synthetic", other).stages["final"].status == "ran"
    assert "PRIVATE" not in read(folder, "summary.json") and "PRIVATE" not in "".join(path.read_text(errors="replace") for path in (folder / "stages").rglob("stages.json"))


def test_case_error_a_model_that_cannot_load_leaves_an_index_with_every_stage_not_produced(sc04, tmp_path, monkeypatch):
    corpus = copy_of(sc04["corpus"], tmp_path / "sub")
    monkeypatch.setattr(eval_run, "load_models", lambda candidate, base_url: "OSError: out of memory")
    folder, said = run_on(corpus)
    assert {line["status"] for line in results_of(folder)} == {"load_fail"}
    for case in corpus.cases(("admitted",), "all"):
        found = index_of(folder, "synthetic", case.id)
        assert {(entry.status, entry.reason) for entry in found.stages.values()} == {("missing", "not_produced")}  # never index_write_failed
    stages = json.loads(read(folder, "summary.json"))["candidates"]["synthetic"]["stages"]
    assert all(entry == {"missing": {"not_produced": 5}} for entry in stages.values())
    assert "index_write_failed" not in read(folder, "report.md") + read(folder, "summary.json")
    assert said[-1].startswith("Stages captured: 5 variant/case/repeat folders, 35 missing (not_produced: 35)")


# --- SC-01-V4 / SC-18.2: vision-only capture (FR-30) ---------------------------------------------------------------------------------------------------------

def vision_only_run(corpus, **options):
    """A vision-only run over `corpus`: the candidate names a vision model and no reasoning model. Returns (folder, server's request log, said)."""
    said = []
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=said.append, vision_only=True, **options)
        return folder, list(server["raw_requests"]), said


def test_vision_only_stops_every_case_after_the_handoff_and_calls_no_reasoning_model(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    folder, requests, said = vision_only_run(corpus)
    chat = [body for _, body in requests if b"image_url" not in body]
    assert chat == [] and any(b"image_url" in body for _, body in requests)  # zero chat requests (C-REQ); the vision model was asked
    assert {json.loads(body)["model"] for _, body in requests} == {"synthetic-vision"}
    manifest = manifest_of(folder)
    assert manifest["capture"] == {"stages": True, "mode": "vision_only"} and manifest["finished_at"]
    assert manifest["candidates"][0]["reasoning"] == "" and manifest["candidates"][0]["identity"]["reasoning"] == {}
    for line in results_of(folder):
        assert line["status"] == "not_extracted" and line["grades"] is None and line["details"]["vision_only"] is True
    for case in corpus.cases(("admitted",), "all"):
        found = index_of(folder, "synthetic", case.id)
        assert found.mode == "vision_only" and found.identity.reasoning == {}
        assert [(name, entry.status) for name, entry in found.stages.items() if name in ("reader", "parser", "shared_page", "handoff")] == [
            (name, "ran") for name in ("reader", "parser", "shared_page", "handoff")]
        assert found.stages["engine"].status in ("ran", "not_run")
        for name in ("reasoning", "final"):
            assert (found.stages[name].status, found.stages[name].reason) == ("not_run", "vision_only")
            assert not (case_folder(folder, "synthetic", case.id) / name).exists()
    assert said[-1] == "Stages captured: 5 variant/case/repeat folders, 0 missing."


def test_vision_only_summary_and_report_name_no_reasoning_model_and_rank_nothing(syn, tmp_path):
    folder, _, _ = vision_only_run(fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]]))
    summary = json.loads(read(folder, "summary.json"))
    candidate = summary["candidates"]["synthetic"]
    assert candidate["reasoning"] is None and candidate["vision"] == "synthetic-vision" and candidate["status"] == {"not_extracted": 1}
    assert candidate["stages"]["reasoning"] == {"suppressed": True} == candidate["stages"]["final"]  # a stage whose one cell is below 3 is suppressed whole (FR-25)
    assert candidate["stages"]["reader"] == {"suppressed": True}
    eval_report.check_summary(summary)
    report = read(folder, "report.md")
    assert "no reasoning model (vision only)" in report and "Vision-only capture: no model is ranked." in report and "## Decision" in report


def test_vision_only_load_config_accepts_a_candidate_without_a_reasoning_model_only_when_asked(tmp_path):
    toml = tmp_path / "models.toml"
    toml.write_text('[[candidate]]\nname = "reader-a"\nvision = "vision-a"\n\n[[candidate]]\nvision = "vision-b"\nreasoning = "reasoning-b"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="reasoning"):
        eval_run.load_config(toml)
    found = eval_run.load_config(toml, vision_only=True)["candidates"]
    assert [(candidate["name"], candidate["vision"], candidate["reasoning"]) for candidate in found] == [
        ("reader-a", "vision-a", ""), ("reasoning-b", "vision-b", "reasoning-b")]
    toml.write_text('[[candidate]]\nname = "x"\nvision = ""\n', encoding="utf-8")
    with pytest.raises(ValueError, match="vision"):
        eval_run.load_config(toml, vision_only=True)  # a vision model is still needed


def test_vision_only_ignores_a_reasoning_model_the_config_names(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]])
    said = []
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=said.append, vision_only=True)
        assert [body for _, body in server["raw_requests"] if b"image_url" not in body] == []
    assert manifest_of(folder)["candidates"][0]["reasoning"] == "" and results_of(folder)[0]["status"] == "not_extracted"


def test_vision_only_on_a_corpus_that_is_not_synthetic_needs_the_capture_flag(donated, local_model):
    before, asked = fx.tree_of(donated), len(local_model["requests"])  # building FX-DON already asked the stub
    with pytest.raises(ValueError, match="capture-stages"):
        eval_run.run(donated, fx.config_for(local_model, reasoning=""), network_guard=False, echo=silent, vision_only=True)
    assert fx.tree_of(donated) == before and len(local_model["requests"]) == asked  # refused before anything was written or asked
    said = []
    local_model["outputs"] = [vision_answer("\n".join(["LOCAL TEST CAFE", "Total 1.00"]))]
    folder = eval_run.run(donated, fx.config_for(local_model, reasoning=""), network_guard=False, echo=said.append, vision_only=True, capture_stages=True)
    assert manifest_of(folder)["capture"]["mode"] == "vision_only" and results_of(folder)[0]["status"] == "not_extracted"
    assert all(not fx.CASE_ID.search(line) and "synthetic" not in line for line in said) and said[-1] == "Stages captured: 1 variant/case/repeat folders, 0 missing."


def test_vision_only_command_line_flag(syn, tmp_path, capsys, monkeypatch):
    corpus = fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]])
    with fx.recording_model() as server:
        config = tmp_path / "models.toml"
        config.write_text(f'[server]\nbase_url = "{server["config"].base_url}"\n\n[[candidate]]\nname = "synthetic"\nvision = "synthetic-vision"\n', encoding="utf-8")
        monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config), "--split", "all"]) == 1  # no reasoning model: refused without the flag
        assert "reasoning" in capsys.readouterr().err
        assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config), "--split", "all", "--vision-only"]) == 0
        assert [body for _, body in server["raw_requests"] if b"image_url" not in body] == []
    [folder] = sorted((corpus.root / "results").iterdir())
    assert manifest_of(folder)["capture"]["mode"] == "vision_only"


def test_vision_only_run_is_never_diffed_against_a_normal_run_and_a_normal_run_skips_it(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]])
    case_id = corpus.cases(("admitted",), "all")[0].id

    def normal():
        folder, _ = run_on(corpus, replies=[fx.vision_reply(case_id)])
        return folder

    first = normal()
    vision = vision_only_run(corpus)[0]
    last = normal()
    assert "Compared with" not in read(vision, "report.md")  # nothing to diff an all-not_extracted run against
    assert f"Compared with {first.name}:" in read(last, "report.md")  # the vision-only run in between is skipped
    assert json.loads(read(vision, "summary.json"))["candidates"]["synthetic"]["regressions"] == {"newly_failing": [], "newly_passing": []}


# --- SC-18 / SC-25: dry runs write nothing (the capture half) ----------------------------------------------------------------------------------------------

CH3 = json.loads((Path(__file__).parent / "stage_replay_data" / "ch" / "ch3.json").read_text(encoding="utf-8"))


def dry(corpus, server, **options):
    said = []
    assert eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=said.append, dry_run=True, **options) is None
    return said


def posts(server):
    return server.get("raw_requests", []) + server["requests"]


def test_sc18_1a_an_unflagged_synthetic_dry_run_prints_exactly_the_lines_it_always_did(syn):
    before = fx.tree_of(syn)
    with fx.recording_model() as server:
        for key, formats in (("plain", None), ("formats", ["v7-lines", "spans"])):
            said = dry(syn, server, formats=formats)  # a synthetic corpus captures when it runs, but its dry run says nothing about capture
            assert [fx.mask_ids(line) for line in said] == CH3[key]
        assert posts(server) == []
    assert fx.tree_of(syn) == before


def test_sc18_1_a_flagged_capture_dry_run_reports_stages_units_and_model_calls_after_the_existing_lines(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    cases = corpus.cases(("admitted",), "all")
    pages = sum(case.info.pages for case in cases)
    photo = sum(case.info.pages for case in cases if case.info.source_kind != "native_pdf")
    before = fx.tree_of(corpus)
    with fx.recording_model() as server:
        plain = dry(corpus, server, split="all", repeat=2)
        flagged = dry(corpus, server, split="all", repeat=2, capture_stages=True)
        assert posts(server) == []
    assert flagged[:len(plain)] == plain and len(flagged) == len(plain) + 3  # CH-3's lines unchanged, the capture lines after them
    stages, units, calls = flagged[len(plain):]
    assert "5 cases x 1 variants x 2 repeats" in stages and "stages to capture: reader, parser, shared_page, engine, handoff, reasoning, final" in stages
    assert units.startswith(f"  artifact units: {7 * 1 * 2 * pages} (variants x cases x repeats x pages x 7 stages)") and "size unknown" in units  # no earlier capture
    assert calls == f"  model calls: about {photo * 2} vision calls, about {5 * 2} reasoning calls"
    assert fx.tree_of(corpus) == before and not (corpus.root / "results").exists()


def test_sc18_1_the_variants_count_in_the_unit_total(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]])
    with fx.recording_model() as server:
        said = dry(corpus, server, split="all", capture_stages=True, formats=["v7-lines", "spans"], compare_schema=True)
    assert "1 cases x 4 variants x 1 repeat;" in said[-3] and said[-2].startswith("  artifact units: 28 (")  # 7 stages x 4 variants x 1 case x 1 page


def test_sc18_2_a_vision_only_dry_run_prints_the_capture_lines_and_no_reasoning_calls(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    cases = corpus.cases(("admitted",), "all")
    before = fx.tree_of(corpus)
    said = []
    with fx.recording_model() as server:
        assert eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=said.append, dry_run=True, vision_only=True) is None
        assert posts(server) == []
    assert said[1].endswith("reasoning none (vision only)")
    stages, units, calls = said[-3:]
    assert "stages to capture: reader, parser, shared_page, engine, handoff" in stages and "reasoning" not in stages
    assert units.startswith(f"  artifact units: {5 * sum(case.info.pages for case in cases)} (") and "5 stages" in units
    assert calls.startswith("  model calls: about 1 vision calls, 0 reasoning calls") and fx.tree_of(corpus) == before


def test_sc18_a_dry_run_on_a_donated_corpus_prints_capture_lines_only_when_capture_is_requested(donated, local_model):
    before, asked = fx.tree_of(donated), len(posts(local_model))
    plain = dry(donated, local_model)
    flagged = dry(donated, local_model, capture_stages=True)
    assert flagged[:len(plain)] == plain and len(flagged) == len(plain) + 3
    assert all(not fx.CASE_ID.search(line) for line in flagged) and len(posts(local_model)) == asked and fx.tree_of(donated) == before


def test_dry_run_a_flagged_capture_is_refused_on_the_same_terms_as_a_real_one(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    with fx.recording_model() as server:
        with pytest.raises(ValueError, match="Repeat each case"):
            dry(corpus, server, split="all", repeat=0, capture_stages=True)
        with pytest.raises(ValueError, match="too long"):
            eval_run.run(corpus, fx.config_for(server, name="n" * 130), split="all", network_guard=False, echo=silent, dry_run=True, capture_stages=True)
