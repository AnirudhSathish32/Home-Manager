"""specs/stage-replay-evals capture checks on synthetic data only. This slice: `encoding`, `writer`, `index` and `request_body` (the storage layer under capture)."""

import json
import os

from pydantic import ValidationError
import pytest

from evals.stages import index as stage_index
from evals.stages import paths
from home_manager.models.model_client import recording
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
