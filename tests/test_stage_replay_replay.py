"""specs/stage-replay-evals replay-side checks on synthetic data only. Tests: `identity` (P9.3's checkpoint, first: an unpatched replay reproduces the capture byte for
byte), `sc05` .. `sc08`, `sc17`, `sc18`, `sc20`, `sc21`, `sc25` (the dry-run disk estimate, capture and replay halves), `sc26`; the reasoning replay's tests (`reasoning`,
`sc22`) come with the reasoning stage."""

from collections import Counter
import dataclasses
from fractions import Fraction
import http.client
import json
import os
from pathlib import Path
import re
import shutil

import pytest

from evals import intake
from evals import replay as eval_replay
from evals import report as eval_report
from evals import run as eval_run
from evals.corpus import Corpus
from evals.guard import GuardError
from evals.stages import estimate
from evals.stages import index as stage_index
from evals.stages.recompute import RECOMPUTED
from home_manager.documents import format_parsers, layout_context
from home_manager.documents.page_converters import PDF_CONVERTER_VERSION
from home_manager.library.storage import Store
from model_server import vision_answer
import reading_stages_fixtures as rsf
import stage_replay_fixtures as fx
from test_extraction import RECEIPT, receipt_summary

STAGES = stage_index.STAGES
CODE_STAGES = ("parser", "pdf", "shared_page", "engine", "handoff")
FORMATS = ("v7-lines", "spans", "v6-text", "layout-text")


def run_capture(corpus, **options):
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus, repeat=options.get("repeat", 1))}
        return eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=lambda _: None, **options)


def dry_run(corpus, **options):
    said = []
    with fx.recording_model() as server:
        assert eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=said.append, dry_run=True, **options) is None
        assert server["raw_requests"] == []
    return said


def units_line(said):
    return next(line for line in said if line.startswith("  artifact units:"))


def sizes_of(folder, stage):
    return [path.stat().st_size for path in folder.glob(f"stages/*/*/*/{stage}/**/*") if path.is_file()]


def pages_of(corpus):
    return sum(case.info.pages for case in corpus.cases(("admitted",), "all"))


def silent(_):
    return None


def files_of(folder):
    """{relative path: bytes} of every artifact a run folder holds under `stages/`, the per-case `stages.json` indexes left out."""
    root = folder / "stages"
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file() and path.name != "stages.json"}


def summary_of(folder):
    return json.loads((folder / "summary.json").read_text(encoding="utf-8"))


def line_replies(case_id, lines, name):
    """The reply of reading format `name` holding `lines` for the case (boxes known for spans)."""
    return {"v7-lines": lambda: fx.vision_reply(case_id, lines), "spans": lambda: fx.spans_reply(case_id, lines),
            "v6-text": lambda: {"full_text": "\n".join(lines)}, "layout-text": lambda: {"full_text": "\n".join(lines)}}[name]()


SCHEMA_OF = {"v7-lines": "document_transcription", "v6-text": "document_transcription", "spans": "document_text_spans", "layout-text": "document_layout_text"}


def format_replies(photo, region_lines, formats):
    """`by_schema` replies for a run over `photo` (the scan receipt, read whole) and the two-region case: for each format in turn, each case in id order."""
    schemas = {}
    for name in formats:
        for case_id in sorted([photo, *region_lines]):
            for lines in (region_lines.get(case_id) or [fx.truth_lines(case_id)]):
                schemas.setdefault(SCHEMA_OF[name], []).append(line_replies(case_id, lines, name))
    return schemas


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return fx.make_synthetic(tmp_path_factory.mktemp("syn") / "corpus")


@pytest.fixture(scope="module")
def capf(syn, tmp_path_factory):
    """FX-CAP-F (plan P9.3): FX-SUB and FX-REG captured with all four reading formats, FX-MX and FX-SC3 (a PDF with a text page and a scanned page, and an all-scanned PDF
    whose three pages get valid stub replies) with the default format; one capture run each, in one corpus."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("capf") / "corpus")
    sub, reg, mx, sc3 = fx.cap_f_cases(corpus)
    regions = [[rsf.line_marker("RG1-A"), "Item A 1.00", "Total 1.00"], [rsf.line_marker("RG1-B"), "Item B 2.00", "Total 2.00"]]
    with fx.recording_model() as server:
        server["by_schema"] = format_replies(sub[0], {reg: regions}, FORMATS)
        first = eval_run.run(corpus, fx.config_for(server), split="all", case_ids=[*sub, reg], formats=list(FORMATS), network_guard=False, echo=silent)
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [json.loads(reply) for case_id in sorted([mx, sc3]) for reply in
                                                          ({mx: [fx.mx1_reply()], sc3: fx.sc3_valid_replies()}[case_id])]}
        second = eval_run.run(corpus, fx.config_for(server), split="all", case_ids=[mx, sc3], network_guard=False, echo=silent)
    return {"corpus": corpus, "runs": [first, second], "ids": {"sub": sub, "reg": reg, "mx": mx, "sc3": sc3}}


def run_replay(corpus, baseline, stage, **options):
    options.setdefault("network_guard", False)
    options.setdefault("echo", silent)
    return eval_replay.replay(corpus, baseline, stage, **options)


@pytest.mark.parametrize("stage", CODE_STAGES)
@pytest.mark.parametrize("which", [0, 1])
def test_identity_an_unpatched_replay_reproduces_the_captured_stages_byte_for_byte(capf, stage, which):
    """P9.3's checkpoint, the first test of the slice: every artifact a replay of the stage writes (parser, shared page, engine, handoff, and the `pdf` replay's
    reader) equals the capture's file byte for byte, for every case of FX-CAP-F, and its A/B reads the same for every measure it can compare."""
    corpus, baseline = capf["corpus"], capf["runs"][which]
    before = fx.tree_of(baseline)
    replayed = run_replay(corpus, baseline, stage, private=False)
    captured, rewritten = files_of(baseline), files_of(replayed)
    assert fx.tree_of(baseline) == before  # the baseline is never changed
    assert rewritten, "the replay wrote no artifact"
    assert {name for name in rewritten if rewritten[name] != captured.get(name)} == set()
    assert {name.split("/")[3] for name in rewritten} == set(RECOMPUTED[stage])  # only what it recomputed: an earlier stage is referred to, never rewritten
    assert all(captured[name] == rewritten[name] for name in rewritten)
    lines = [json.loads(text) for text in (replayed / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {line["status"] for line in lines} <= {"replayed", "not_scored"} and all(line["details"] == {} for line in lines)
    rows = eval_report.abtest.compare(corpus, replayed, json.loads((replayed / "run.json").read_text()), lines)
    assert rows and {row["verdict"] for row in rows} <= {"same", "not_comparable"}
    assert {row["reason"] for row in rows if row["verdict"] == "not_comparable"} <= {"not_applicable"}
    assert {check["status"] for check in lines} != {"not_scored"}, "every case was not scored"


# --- A baseline with planted parser defects (SC-05, SC-20, SC-21, SC-26) -----------------------------------------------------------------------------------------

SPLIT, MERGE = ("SPLITROW-A", "SPLITROW-B"), ("MERGEROW-A", "MERGEROW-B")
JOINED = {SPLIT[0]: SPLIT[1], MERGE[0]: MERGE[1]}


def planted_lines(case_id, kind):
    """The stub reply of a photo case: its printed lines, then a row the reader split over two lines (`split`: one entry holding a line break), or two rows (`merge`)."""
    lines = fx.truth_lines(case_id)
    if kind == "split":
        return fx.vision_reply(case_id, [*lines, "\n".join(SPLIT)])
    if kind == "merge":
        return fx.vision_reply(case_id, [*lines, *MERGE])
    return fx.vision_reply(case_id)


def parser_that_joins_rows(real):
    """A `parse_reply` that joins a pair of adjacent lines: it repairs the split row of `split` cases (better) and newly merges the two rows of a `merge` case (worse)."""
    def parse(name, attempt, text):
        parsed = real(name, attempt, text)
        lines = list(parsed.lines)
        for at, (line, indent) in enumerate(lines[:-1]):
            if JOINED.get(line) == lines[at + 1][0]:
                lines[at:at + 2] = [(f"{line} {lines[at + 1][0]}", indent)]
                break
        return dataclasses.replace(parsed, lines=lines)
    return parse


@pytest.fixture(scope="module")
def capp(syn, tmp_path_factory):
    """A capture over six photo cases (two with a split row, one with two rows a patched parser joins) and two text PDFs; the stub server stays up so a test can see that a
    replay sent nothing to it."""
    root = tmp_path_factory.mktemp("capp")
    photos = [case.id for case in fx.photo_cases(syn)][:6]
    sub = fx.sub_ids(syn)
    corpus = fx.make_sub(syn.root, root / "corpus", [*photos, sub[2], sub[4]])
    kinds = dict(zip(photos, ("split", "split", "merge", "", "", "")))
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [planted_lines(case.id, kinds[case.id]) for case in fx.photo_cases(corpus)]}
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
        yield {"corpus": corpus, "folder": folder, "server": server, "kinds": kinds, "pdfs": [sub[2], sub[4]], "photos": photos}


def copy_of(corpus, root):
    """A copy of a corpus with its results, so a test changes nothing another test reads."""
    return Corpus(shutil.copytree(corpus.root, root, symlinks=True))


def results_of(folder):
    return [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def manifest_of(folder):
    return json.loads((folder / "run.json").read_text(encoding="utf-8"))


def joined_parser(monkeypatch):
    monkeypatch.setattr(format_parsers, "parse_reply", parser_that_joins_rows(format_parsers.parse_reply))


def verdicts(rows, stage, measure):
    return Counter(row["verdict"] for row in rows if row["stage"] == stage and row["measure"] == measure)


def test_sc05_a_parser_replay_measures_a_parser_change_alone(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    before, sent = fx.tree_of(baseline), len(capp["server"]["raw_requests"])
    joined_parser(monkeypatch)
    said = []
    replayed = run_replay(corpus, baseline, "parser", echo=said.append)
    assert replayed != baseline and replayed.parent == baseline.parent
    manifest = manifest_of(replayed)
    assert manifest["replay_of"] == baseline.name and manifest["stage"] == "parser" and manifest["finished_at"] and manifest["git"]
    assert set(manifest["stage_versions"]) == {"parser", "shared_page", "engine", "handoff"} and set(manifest["baseline_stage_versions"]) == set(manifest["stage_versions"])
    cases = {line["case_id"] for line in results_of(replayed)}
    assert cases == {case.id for case in corpus.cases(("admitted",), "all")}
    stages = {path.parent.name for path in (replayed / "stages").glob("*/*/*/*/*") if path.is_file() and path.name != "stages.json"}
    assert stages == {"parser", "shared_page", "handoff"}  # no reader artifact is rewritten (a v7-lines page has no positions, so no engine artifact either)
    for line in results_of(replayed):
        found = stage_index.load(replayed / "stages" / "v-synthetic" / line["case_id"] / "0" / "stages.json")
        assert found.mode == "replay"
        if line["case_id"] in capp["pdfs"]:  # a text PDF has no parser to replay
            assert line["status"] == "not_scored"
            assert {(entry.status, entry.reason) for stage in ("parser", "shared_page", "engine", "handoff") for entry in found.stages[stage].units} == {("not_run", "not_applicable")}
        else:
            assert line["status"] == "replayed"
            assert [found.stages[stage].status for stage in ("reader", "reasoning", "final")] == ["ran", "ran", "ran"] and found.stages["reader"].units[0].file is None
            assert found.stages["reader"].units[0].from_run == baseline.name  # referred to, not rewritten
            assert [(unit.status, unit.reason) for unit in found.stages["engine"].units] == [("not_run", "no_positions")]
    assert len(capp["server"]["raw_requests"]) == sent  # FR-07: not one request of any kind
    lines = results_of(replayed)
    rows = eval_report.abtest.compare(corpus, replayed, manifest, lines)
    split = verdicts(rows, "parser", "rows_split")
    assert (split["better"], split["worse"], split["same"], split["not_comparable"]) == (2, 0, 4, 2)  # two repaired of the six photo cases; the two PDFs are not applicable
    merged = verdicts(rows, "parser", "rows_merged")
    assert (merged["better"], merged["worse"], merged["same"], merged["not_comparable"]) == (0, 1, 5, 2)
    assert {row["reason"] for row in rows if row["verdict"] == "not_comparable"} == {"not_applicable"}
    assert {row["case_id"] for row in rows if row["verdict"] == "not_comparable"} == set(capp["pdfs"])
    assert {row["verdict"] for row in rows if row["stage"] in ("shared_page", "handoff")} <= {"same", "not_comparable"}  # each later stage follows its own input
    text = (replayed / "report.md").read_text(encoding="utf-8")
    assert f"## One-stage A/B against {baseline.name}" in text and "One-stage replay: no model is ranked." in text
    assert "Rows split | 2 of 8 | 0 of 8 | 4 of 8 | 2 of 8 (not applicable 2)" in text
    worse = [case for case, kind in capp["kinds"].items() if kind == "merge"][0]
    assert f"`{worse}`: parser Rows merged" in text and "document_type" in text and "(few)" in text
    assert "parser" in text and "Stage versions, baseline then replay:" in text
    assert fx.tree_of(baseline) == before  # the baseline is never changed
    for name in ("results.jsonl", "report.md", "summary.json"):
        assert (replayed / name).is_file()
    summary = summary_of(replayed)
    assert eval_report.check_summary(summary) == summary
    assert summary["replay_of"] == baseline.name and summary["replay_stage"] == "parser"
    assert set(summary["stage_versions"]) == {"parser", "shared_page", "engine", "handoff"} and all(isinstance(value, str) for value in summary["stage_versions"].values())


def test_sc05_the_report_ranks_no_model_and_the_replay_is_never_the_previous_run_of_a_capture(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    replayed = run_replay(corpus, baseline, "parser")
    text = (replayed / "report.md").read_text(encoding="utf-8")
    assert "One-stage replay: no model is ranked." in text and "Leaderboard" not in text and "Compared with" not in text
    assert summary_of(replayed)["candidates"]["synthetic"]["regressions"] == {"newly_failing": [], "newly_passing": []}
    manifest = manifest_of(replayed)
    assert eval_report.previous_run(corpus, replayed, manifest) is None  # no run is diffed against a replay, and a replay has no earlier run to diff with
    later = {**manifest_of(baseline), "run_id": "9" * 8 + "T000000000000Z-ffffff"}
    folder = corpus.root / "results" / later["run_id"]
    folder.mkdir()
    (folder / "results.jsonl").write_text("")
    assert eval_report.previous_run(corpus, folder, later) == baseline  # the capture's own earlier run, not the replay between them
    assert replayed.name < folder.name and eval_report.stage_run(manifest) and not eval_report.stage_run(later)


def test_sc05_7_and_sc10_7_a_replay_report_holds_the_scorecard_of_the_stages_it_recomputed(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    replayed = run_replay(corpus, corpus.root / "results" / capp["folder"].name, "shared_page")
    text = (replayed / "report.md").read_text(encoding="utf-8")
    assert "## Per-stage scorecard" in text and "### Shared page" in text and "### Handoff" in text and "### Engine" in text
    assert "### Parser fidelity" not in text and "### Reader (photo)" not in text  # the stages before it are not recomputed, so no table repeats their capture
    candidate = summary_of(replayed)["candidates"]["synthetic"]
    assert set(candidate["stages"]) == {"shared_page", "engine", "handoff"} and set(candidate["scorecard"]) <= {"shared_page", "engine", "handoff", "shadow", "boundary"}
    assert candidate["status"] == {"replayed": 8}


def test_sc20_1_a_replay_twice_gives_two_distinct_equal_folders(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    joined_parser(monkeypatch)
    first, second = run_replay(corpus, baseline, "parser"), run_replay(corpus, baseline, "parser")
    assert first != second and files_of(first) == files_of(second)
    assert fx.strip_lines((first / "results.jsonl").read_text()) == fx.strip_lines((second / "results.jsonl").read_text())
    assert (first / "stage-measures.jsonl").read_text().replace(first.name, "") == (second / "stage-measures.jsonl").read_text().replace(second.name, "")


def test_sc20_2_an_interrupted_replay_is_skipped_and_never_a_baseline(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    real, seen = format_parsers.parse_reply, []

    def interrupt(name, attempt, text):
        seen.append(1)
        if len(seen) > 2:
            raise KeyboardInterrupt
        return real(name, attempt, text)
    monkeypatch.setattr(format_parsers, "parse_reply", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run_replay(corpus, baseline, "parser")
    monkeypatch.undo()
    [stopped] = [folder for folder in corpus.results() if folder != baseline]
    assert manifest_of(stopped)["finished_at"] is None
    after = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="did not finish"):
        run_replay(corpus, stopped, "parser")  # SC-20.6
    assert fx.tree_of(corpus) == after
    again = run_replay(corpus, baseline, "parser")  # a new replay makes a new folder and never appends
    assert again not in (stopped, baseline) and manifest_of(again)["finished_at"] and manifest_of(stopped)["finished_at"] is None
    assert {folder.name for folder in corpus.results()} == {baseline.name, stopped.name, again.name}


def test_sc20_3_a_replay_of_a_replay_uses_the_shared_pages_of_the_replay_before_it(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    with monkeypatch.context() as patch:
        patch.setattr(format_parsers, "parse_reply", parser_that_joins_rows(format_parsers.parse_reply))
        first = run_replay(corpus, baseline, "parser")
    before = (fx.tree_of(baseline), fx.tree_of(first))
    second = run_replay(corpus, first, "engine")  # the parser patch is off now: the joined rows can only come from the first replay's shared pages
    assert manifest_of(second)["replay_of"] == first.name and fx.tree_of(baseline) == before[0] and fx.tree_of(first) == before[1]
    shared = lambda folder, case: json.loads((folder / "stages" / "v-synthetic" / case / "0" / "shared_page" / "page-1.json").read_text())  # noqa: E731
    case = next(case for case, kind in capp["kinds"].items() if kind == "split")
    assert any(" ".join(SPLIT) in line["text"] for line in shared(first, case)["app"]["lines"])
    index = stage_index.load(second / "stages" / "v-synthetic" / case / "0" / "stages.json")
    assert index.stages["shared_page"].units[0].from_run == first.name and not (second / "stages" / "v-synthetic" / case / "0" / "shared_page").exists()
    assert [(unit.status, unit.reason) for unit in index.stages["engine"].units] == [("not_run", "no_positions")] and index.stages["reader"].units[0].from_run == baseline.name
    handoff = json.loads((second / "stages" / "v-synthetic" / case / "0" / "handoff" / "handoff.json").read_text())
    assert any(" ".join(SPLIT) in line["text"] for line in handoff["lines"])  # the handoff of the engine replay is made from the first replay's reading


def test_sc20_4_a_replay_of_a_replay_reads_the_raw_replies_from_the_capture_and_misses_one_the_chain_lacks(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    first = run_replay(corpus, baseline, "parser")
    assert not list((first / "stages").glob("*/*/*/reader/*"))  # the first replay holds no raw reply
    third = run_replay(corpus, first, "parser")
    assert {line["case_id"]: line["status"] for line in results_of(third)} == {line["case_id"]: line["status"] for line in results_of(first)}
    assert files_of(third) == files_of(first)  # same code, same artifacts
    other = copy_of(capp["corpus"], tmp_path / "other")
    first = run_replay(other, other.root / "results" / capp["folder"].name, "parser")
    lost = capp["photos"][0]
    (other.root / "results" / capp["folder"].name / "stages" / "v-synthetic" / lost / "0" / "reader" / "page-1-main.txt").unlink()
    again = run_replay(other, first, "parser")
    by_case = {line["case_id"]: line["status"] for line in results_of(again)}
    assert by_case[lost] == "not_scored" and sum(status == "replayed" for status in by_case.values()) == 5
    found = stage_index.load(again / "stages" / "v-synthetic" / lost / "0" / "stages.json")
    assert {(unit.status, unit.reason) for unit in found.stages["parser"].units} == {("missing", "not_in_chain")}


def test_sc20_5_a_replay_of_a_folder_without_stages_is_refused(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    first = run_replay(corpus, corpus.root / "results" / capp["folder"].name, "parser")
    shutil.rmtree(first / "stages")
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="saved no stages"):
        run_replay(corpus, first, "parser")
    assert fx.tree_of(corpus) == before


def test_sc21_a_recomputed_stage_that_raises_is_one_error_line_and_leaks_nothing(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][3]
    real = format_parsers.parse_reply

    def failing(name, attempt, text):
        parsed = real(name, attempt, text)
        if fx.truth_lines(victim)[0] in text:
            raise RuntimeError(fx.marker(victim, "parser"))
        return parsed
    monkeypatch.setattr(format_parsers, "parse_reply", failing)
    replayed = run_replay(corpus, baseline, "parser")
    lines = {line["case_id"]: line for line in results_of(replayed)}
    assert lines[victim]["status"] == "error" and lines[victim]["details"] == {"error": "RuntimeError"}
    assert sum(line["status"] == "replayed" for line in lines.values()) == 5
    for name in ("results.jsonl", "report.md", "summary.json", "stage-measures.jsonl"):
        assert fx.marker(victim, "parser") not in (replayed / name).read_text(encoding="utf-8")
    found = stage_index.load(replayed / "stages" / "v-synthetic" / victim / "0" / "stages.json")
    assert [(found.stages[stage].status, found.stages[stage].reason) for stage in ("parser", "shared_page", "engine", "handoff")] == [("missing", "not_produced")] * 4
    assert not list((replayed / "stages" / "v-synthetic" / victim / "0").glob("*/*"))


def test_sc26_a_replay_with_test_cases_says_so_and_changes_no_case(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", [case.id for case in fx.photo_cases(syn)][:3])
    for number, case in enumerate(corpus.cases(("admitted",), "all")):
        if number == 0:
            case.info.split = "dev"
            case.save()
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [fx.vision_reply(case.id) for case in fx.photo_cases(corpus)]}
        baseline = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
    cases = {case.id: (case.folder / "case.json").read_bytes() for case in corpus.cases(("admitted",), "all")}
    said = []
    replayed = run_replay(corpus, baseline, "parser", echo=said.append)
    assert "2 test cases included." in said
    assert "Test cases inspected here count as tuning if you change code from them." in (replayed / "report.md").read_text(encoding="utf-8")
    assert cases == {case.id: (case.folder / "case.json").read_bytes() for case in corpus.cases(("admitted",), "all")}  # no case is flagged
    dev = [case.id for case in corpus.cases(("admitted",), "dev")]
    said, only = [], run_replay(corpus, baseline, "parser", split="dev", echo=said.append)
    assert not any("test cases included" in line for line in said) and "count as tuning" not in (only / "report.md").read_text(encoding="utf-8")
    assert {line["case_id"] for line in results_of(only)} == set(dev) and manifest_of(only)["split"] == "dev"


# --- SC-07 missing and incompatible; SC-08 refusals; SC-17 held-out cases ---------------------------------------------------------------------------------------------

@pytest.fixture
def no_requests(monkeypatch):
    """Any connection to a model server during the test fails it: a code-stage replay sends not one request (FR-07)."""
    def refuse(*_args, **_kwargs):
        raise AssertionError("a replay opened a connection")
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)


def shared_file(folder, case_id, page="page-1"):
    return folder / "stages" / "v-synthetic" / case_id / "0" / "shared_page" / f"{page}.json"


def test_sc07_a_missing_and_an_incompatible_artifact_are_reported_and_never_scored(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    missing, unknown = capp["photos"][0], capp["photos"][1]
    shared_file(baseline, missing).unlink()
    page = json.loads(shared_file(baseline, unknown).read_text())
    page["app"]["version"] = 99
    shared_file(baseline, unknown).write_text(json.dumps(page))
    before = fx.tree_of(baseline)
    replayed = run_replay(corpus, baseline, "engine")
    assert fx.tree_of(baseline) == before
    status = {line["case_id"]: line["status"] for line in results_of(replayed)}
    assert status[missing] == status[unknown] == "not_scored" and sorted(status.values()).count("replayed") == 6
    assert not (replayed / "stages" / "v-synthetic" / unknown / "0" / "engine").exists()  # no conversion by guessing: nothing written for the incompatible case
    found = stage_index.load(replayed / "stages" / "v-synthetic" / unknown / "0" / "stages.json")
    assert {(entry.status, entry.reason) for entry in found.stages["engine"].units} == {("missing", "incompatible")} and found.stages["handoff"].status == "missing"
    found = stage_index.load(replayed / "stages" / "v-synthetic" / missing / "0" / "stages.json")
    assert {(entry.status, entry.reason) for entry in found.stages["engine"].units} == {("missing", "not_in_chain")}
    rows = eval_report.abtest.compare(corpus, replayed, manifest_of(replayed), results_of(replayed))
    for case_id, reason in ((missing, "missing"), (unknown, "incompatible")):
        mine = [row for row in rows if row["case_id"] == case_id]
        assert mine and {(row["verdict"], row["reason"]) for row in mine} == {("not_comparable", reason)}  # in no better, worse or same count
    text = (replayed / "report.md").read_text(encoding="utf-8")
    assert "Not scored in synthetic: incompatible 1 (engine 1), missing 1 (not in chain)" in text
    summary = summary_of(replayed)["candidates"]["synthetic"]
    assert summary["replay"] == {"suppressed": True}  # one each: below MIN_CELL, so the whole group is suppressed (FR-25, E3)
    assert eval_report.check_summary(summary_of(replayed))


def test_sc07_three_missing_artifacts_are_shown_and_two_are_suppressed(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    for case_id in capp["photos"][:3]:
        shared_file(baseline, case_id).unlink()
    assert summary_of(run_replay(corpus, baseline, "engine"))["candidates"]["synthetic"]["replay"] == {"missing": {"not_in_chain": 3}}


def test_sc07_v1_a_baseline_index_that_already_says_missing_gives_the_same_result_as_a_deleted_file(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][0]
    where = baseline / "stages" / "v-synthetic" / victim / "0" / "stages.json"
    data = json.loads(where.read_text())
    entry = data["stages"]["shared_page"]
    entry.update(status="missing", reason="not_produced", units=[{"unit": 0, "status": "missing", "reason": "not_produced", "file": None, "bytes": None}])
    where.write_text(json.dumps(data))
    shared_file(baseline, victim).unlink()
    replayed = run_replay(corpus, baseline, "engine")
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "not_scored"
    found = stage_index.load(replayed / "stages" / "v-synthetic" / victim / "0" / "stages.json")
    assert {(entry.status, entry.reason) for entry in found.stages["engine"].units} == {("missing", "not_in_chain")}


def test_sc04_v5_a_case_whose_capture_left_no_index_is_missing_for_every_stage_and_not_scored_in_a_replay(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", [case.id for case in fx.photo_cases(syn)][:3])
    victim = fx.photo_cases(corpus)[1].id
    real = os.replace

    def replace(source, target, *args, **kwargs):
        name = str(target).replace("\\", "/")
        if "/stages/" in name and f"/{victim}/" in name and name.endswith("/stages.json"):
            raise OSError("disk full")
        return real(source, target, *args, **kwargs)
    with fx.recording_model() as server, pytest.MonkeyPatch.context() as patch:
        server["by_schema"] = {"document_transcription": [fx.vision_reply(case.id) for case in fx.photo_cases(corpus)]}
        patch.setattr(os, "replace", replace)
        baseline = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
    assert not (baseline / "stages" / "v-synthetic" / victim / "0").exists()
    replayed = run_replay(corpus, baseline, "parser")
    status = {line["case_id"]: line["status"] for line in results_of(replayed)}
    assert status[victim] == "not_scored" and sorted(status.values()).count("replayed") == 2
    found = stage_index.load(replayed / "stages" / "v-synthetic" / victim / "0" / "stages.json")
    assert {(name, entry.status, entry.reason) for name, entry in found.stages.items()} == {(name, "missing", "index_write_failed") for name in STAGES}
    assert summary_of(replayed)["candidates"]["synthetic"]["replay"] == {"suppressed": True}  # one case: its cell is below MIN_CELL, so the whole group


def refused(corpus, baseline, stage="parser", match=None, ids=False, **options):
    """C-REFUSE: the replay raises ValueError, its message holds no case id (except where `ids`: a synthetic corpus's tuned cases), marker or path of the corpus, and nothing
    in the corpus changed."""
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match=match) as error:
        run_replay(corpus, baseline, stage, **options)
    message = str(error.value)
    assert (ids or not fx.CASE_ID.search(message)) and str(corpus.root) not in message and not fx.markers_in(message)
    assert fx.tree_of(corpus) == before
    return message


def test_sc08_replay_refuses_what_is_not_a_captured_run(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    outside = tmp_path / "outside" / baseline.name  # 1. a folder that is a copy of a run, but not under this corpus's results
    shutil.copytree(baseline, outside)
    refused(corpus, outside, match="results")
    refused(corpus, tmp_path / "managed", match="results")  # 2. an app-library-like folder
    (tmp_path / "managed").mkdir()
    Store(tmp_path / "managed")
    refused(corpus, tmp_path / "managed", match="results")
    bare = corpus.root / "results" / "20260101T000000000000Z-aaaaaa"  # 3. a run folder with no stages/
    shutil.copytree(baseline, bare, ignore=shutil.ignore_patterns("stages"))
    refused(corpus, bare, match="saved no stages")
    other = corpus.root / "results" / "20260101T000000000001Z-bbbbbb"  # 4. another format, or no run.json
    shutil.copytree(baseline, other)
    (other / "run.json").write_text(json.dumps({**manifest_of(other), "format": "something/else"}))
    refused(corpus, other, match="another format")
    (other / "run.json").unlink()
    refused(corpus, other, match="no readable run.json")
    unfinished = corpus.root / "results" / "20260101T000000000002Z-cccccc"  # 7. a capture that did not finish
    shutil.copytree(baseline, unfinished)
    (unfinished / "run.json").write_text(json.dumps({**manifest_of(unfinished), "finished_at": None}))
    refused(corpus, unfinished, match="did not finish")
    link = corpus.root / "results" / "20260101T000000000003Z-dddddd"  # 6. a link under results/ that resolves outside it
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    refused(corpus, link, match="results")
    refused(corpus, os.path.relpath(outside, Path.cwd()), match="results")  # a relative path that leaves results/


def test_sc08_5_a_case_that_is_gone_from_the_corpus_refuses_the_whole_run_and_names_no_case(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    shutil.rmtree(corpus.case(capp["photos"][2]).folder)  # its stage folders stay
    message = refused(corpus, baseline, match="withdraw")
    assert "python -m evals.intake withdraw" in message


def test_sc08_8_a_donor_with_a_pending_withdrawal_refuses_the_whole_run(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    manifest = corpus.manifest()
    corpus.save_manifest({**manifest, "pending_withdrawals": {"synthetic": {"case_ids": [capp["photos"][0]], "started_at": "2026-01-01T00:00:00Z"}}})
    assert "withdraw" in refused(corpus, baseline, match="withdraw")


def test_sc08_a_bare_run_id_names_a_run_of_this_corpus(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    assert manifest_of(run_replay(corpus, capp["folder"].name, "parser"))["replay_of"] == capp["folder"].name
    refused(corpus, "20260101T000000000009Z-eeeeee", match="no readable run.json")


def test_sc17_a_tuned_test_case_is_refused_with_the_message_of_evals_run(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    case = corpus.case(capp["photos"][0])
    case.info.used_for_tuning = True
    case.save()
    message = refused(corpus, baseline, match="Test cases were used to tune prompts, so they no longer measure anything", ids=True)
    assert message == (f"Test cases were used to tune prompts, so they no longer measure anything: {capp['photos'][0]}. "  # a synthetic corpus: the ids, as evals.run says them
                       "Move them to dev with `python -m evals.intake tuned`.")


def test_sc17_v1_a_case_tuned_after_the_capture_is_refused_though_it_is_a_dev_case_now(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    intake.tuned(corpus, capp["photos"][0])
    now = corpus.case(capp["photos"][0]).info
    assert (now.split, now.used_for_tuning) == ("dev", True)
    assert stage_index.load(baseline / "stages" / "v-synthetic" / capp["photos"][0] / "0" / "stages.json").split == "test"  # the capture says test
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="Test cases were used to tune prompts, so they no longer measure anything"):
        run_replay(corpus, baseline, "parser")
    assert fx.tree_of(corpus) == before
    replayed = run_replay(corpus, baseline, "parser", split="test")  # the tuned case is a dev case now, outside the test split asked for
    assert capp["photos"][0] not in {line["case_id"] for line in results_of(replayed)}


def test_sc17_3_a_test_case_moved_to_dev_without_tuning_is_replayed_and_shown_apart(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    case = corpus.case(capp["photos"][0])
    case.info.split = "dev"
    case.save()
    replayed = run_replay(corpus, baseline, "parser")
    splits = Counter(line["split"] for line in results_of(replayed))
    assert splits == {"test": 7, "dev": 1}
    text = (replayed / "report.md").read_text(encoding="utf-8")
    assert "### synthetic: test cases" in text and "### synthetic: dev cases" in text
    assert "7 test cases included." in said_of(corpus, baseline)


def said_of(corpus, baseline):
    said = []
    run_replay(corpus, baseline, "parser", echo=said.append, dry_run=True)
    return said


def test_sc25_1_capture_without_a_prior_run_counts_the_formula_and_reads_size_unknown(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    before = fx.tree_of(corpus)
    for repeat, formats in ((1, None), (2, ["v7-lines", "spans"])):
        variants = len(formats or [None])
        said = dry_run(corpus, repeat=repeat, capture_stages=True, formats=formats)
        expected = variants * repeat * pages_of(corpus) * len(STAGES)  # variants x cases x repeats x pages (summed over the cases) x stages written
        assert units_line(said).startswith(f"  artifact units: {expected} (") and "estimated size unknown" in units_line(said)
    assert fx.tree_of(corpus) == before  # C-TREE: nothing written, nothing pruned


def test_sc25_2_capture_after_an_earlier_run_sizes_each_stage_by_that_runs_mean_file_size(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    earlier = run_capture(corpus)
    before = fx.tree_of(corpus)
    for repeat in (1, 3):
        pages = pages_of(corpus)
        expected = sum(Fraction(sum(sizes_of(earlier, stage)), len(sizes_of(earlier, stage))) * (1 * repeat * pages) for stage in STAGES)
        said = dry_run(corpus, repeat=repeat, capture_stages=True)
        assert units_line(said).startswith(f"  artifact units: {repeat * pages * len(STAGES)} (")
        assert f"estimated size {round(expected)} bytes" in units_line(said)
    assert fx.tree_of(corpus) == before and earlier.is_dir()  # no file under any results/ removed


def test_sc25_capture_vision_only_sizes_only_the_five_stages_it_writes(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    earlier = run_capture(corpus)
    said = []
    with fx.recording_model() as server:
        eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=said.append, dry_run=True, vision_only=True)
    expected = sum(Fraction(sum(sizes_of(earlier, stage)), len(sizes_of(earlier, stage))) * pages_of(corpus) for stage in STAGES[:5])
    assert units_line(said).startswith(f"  artifact units: {5 * pages_of(corpus)} (") and f"estimated size {round(expected)} bytes" in units_line(said)


def test_sc25_capture_the_estimate_takes_each_stage_from_the_most_recent_finished_run_that_has_it(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    full = run_capture(corpus)  # has every stage
    with fx.recording_model() as server:  # a later vision-only run has files for five stages and none for reasoning and final
        later = eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=lambda _: None, vision_only=True)
    assert later.name > full.name and not sizes_of(later, "reasoning")
    counts = {stage: 7 for stage in STAGES}
    mean = lambda folder, stage: Fraction(sum(sizes_of(folder, stage)), len(sizes_of(folder, stage)))  # noqa: E731
    expected = sum((mean(later, stage) if stage in STAGES[:5] else mean(full, stage)) * 7 for stage in STAGES)
    assert estimate.estimate(corpus, counts) == (49, round(expected))
    # An unfinished run (finished_at not set) is never a source, however recent.
    unfinished = corpus.root / "results" / (later.name[:-6] + "ffffff")
    shutil.copytree(later, unfinished)
    manifest = json.loads((unfinished / "run.json").read_text())
    (unfinished / "run.json").write_text(json.dumps({**manifest, "finished_at": None}))
    for path in unfinished.glob("stages/*/*/*/reader/*"):
        path.write_bytes(b"x" * 100_000)
    assert estimate.estimate(corpus, counts) == (49, round(expected))


def test_sc25_capture_a_stage_with_no_earlier_file_makes_the_whole_size_unknown(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    with fx.recording_model() as server:
        eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=lambda _: None, vision_only=True)
    assert units_line(dry_run(corpus, capture_stages=True)).endswith("estimated size unknown (no earlier capture to measure)")  # no `reasoning`/`final` files yet
    said = []
    with fx.recording_model() as server:
        eval_run.run(corpus, fx.config_for(server, reasoning=""), split="all", network_guard=False, echo=said.append, dry_run=True, vision_only=True)
    assert "estimated size unknown" not in units_line(said)  # the five stages a vision-only capture writes all have files


# --- SC-18.3 and SC-25.3: the replay dry runs write nothing and call nothing -----------------------------------------------------------------------------------------

def damaged_copy(capp, root):
    """A copy of the capp capture with one photo case whose kept reply and saved reading are gone (missing), another whose saved reading is not one (incompatible)."""
    corpus = copy_of(capp["corpus"], root)
    baseline = corpus.root / "results" / capp["folder"].name
    gone, odd = capp["photos"][0], capp["photos"][1]

    def at(case_id, name):
        return baseline / "stages" / "v-synthetic" / case_id / "0" / name
    at(gone, "reader/page-1-main.txt").unlink()
    at(gone, "parser/reading.json").unlink()
    at(odd, "parser/reading.json").write_text('{"transcription_method": "unknown"}')
    return corpus, baseline


def counts_line(said):
    return next(line for line in said if line.startswith("  artifacts missing:"))


@pytest.mark.parametrize("stage", ("parser", "shared_page", "engine", "handoff"))
def test_sc18_3_a_dry_run_counts_missing_incompatible_and_not_applicable_and_calls_nothing(capp, tmp_path, no_requests, stage):
    corpus, baseline = damaged_copy(capp, tmp_path / "corpus")
    before = fx.tree_of(corpus)
    said = []
    assert run_replay(corpus, baseline, stage, dry_run=True, echo=said.append) is None
    assert fx.tree_of(corpus) == before  # C-TREE: nothing written, nothing removed
    pages = sum(corpus.case(case_id).info.pages for case_id in capp["pdfs"])
    assert counts_line(said) == f"  artifacts missing: 1, incompatible: 1, not applicable: {pages if stage == 'parser' else 0}"  # a text PDF has no parser to replay
    assert f"  stages to recompute: {', '.join(RECOMPUTED[stage])}" in said and any("8 cases x 1 variants x 1 repeats" in line for line in said)
    assert "  model calls: 0 vision calls, 0 reasoning calls (a code stage replay calls no model)" in said
    assert sum(1 for line in said if line.startswith("[")) == 0  # no case line: nothing was run


def test_sc18_3_a_pdf_dry_run_counts_the_photo_pages_as_not_applicable_a_gone_original_and_a_changed_page_structure(capp, tmp_path, no_requests, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    odd, gone = capp["pdfs"]  # the first has two pages, the second one
    corpus.case(gone).original.unlink()
    from evals.stages import recompute
    real = recompute.read_pdf

    def changed(original, replies, fmt):
        data = json.loads(real(original, replies, fmt))
        if odd in str(original):
            data["pages"] = data["pages"][:-1]  # the extractor now finds one page fewer than the baseline holds
        return json.dumps(data).encode("utf-8")
    monkeypatch.setattr(recompute, "read_pdf", changed)
    before = fx.tree_of(corpus)
    said = []
    assert run_replay(corpus, baseline, "pdf", dry_run=True, echo=said.append) is None
    assert fx.tree_of(corpus) == before
    assert counts_line(said) == "  artifacts missing: 1, incompatible: 1, not applicable: 6"  # the six photo cases' pages
    assert "  model calls: 0 vision calls, 0 reasoning calls (a code stage replay calls no model)" in said
    assert "  stages to recompute: reader, parser, shared_page, engine, handoff" in said


def test_sc18_3_a_dry_run_after_every_stage_leaves_the_corpus_and_the_server_untouched(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    before = fx.tree_of(corpus)
    for stage in CODE_STAGES:
        assert run_replay(corpus, baseline, stage, dry_run=True) is None
    assert fx.tree_of(corpus) == before and len(corpus.results()) == 1


def test_sc25_3_a_replay_dry_run_counts_only_the_recomputed_stages_and_sizes_them_from_the_baselines_means(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    pages = pages_of(corpus)
    before = fx.tree_of(corpus)
    for stage in CODE_STAGES:
        said = []
        run_replay(corpus, baseline, stage, dry_run=True, echo=said.append)
        recomputed = RECOMPUTED[stage]
        expected = sum(Fraction(sum(sizes_of(baseline, name)), len(sizes_of(baseline, name))) * pages for name in recomputed)
        assert units_line(said).startswith(f"  artifact units: {len(recomputed) * pages} (variants x cases x repeats x pages x {len(recomputed)} stages)")
        assert f"estimated size {round(expected)} bytes" in units_line(said)
    assert fx.tree_of(corpus) == before  # C-TREE, and no file under results/ removed


def test_sc25_3_a_stage_the_baseline_holds_no_file_for_makes_the_size_unknown(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    for path in baseline.glob("stages/*/*/*/handoff/*"):
        path.unlink()
    said = []
    run_replay(corpus, baseline, "handoff", dry_run=True, echo=said.append)
    assert units_line(said).endswith("estimated size unknown (no earlier run to measure)")


# --- FR-31: a corpus of donated documents needs the acknowledgement ---------------------------------------------------------------------------------------------------

@pytest.fixture
def unmarked(capp, tmp_path):
    """The capp capture with its marker removed (FX-NOMARK): a corpus that holds donated documents as far as the code can tell."""
    corpus = fx.make_nomark(capp["corpus"].root, tmp_path / "corpus")
    return corpus, corpus.root / "results" / capp["folder"].name


def test_fr31_a_replay_of_an_unmarked_corpus_is_refused_without_the_acknowledgement_and_writes_nothing(unmarked, no_requests):
    corpus, baseline = unmarked
    before = fx.tree_of(corpus)
    for options in ({}, {"dry_run": True}):
        with pytest.raises(ValueError, match="--private") as refused:
            run_replay(corpus, baseline, "parser", **options)
        assert str(corpus.root) not in str(refused.value)
    assert fx.tree_of(corpus) == before


def test_fr31_with_the_acknowledgement_an_unmarked_replay_runs_and_says_counts_only(unmarked, capp, no_requests):
    corpus, baseline = unmarked
    said = []
    replayed = run_replay(corpus, baseline, "parser", private=True, echo=said.append)
    assert replayed.is_dir() and replayed.name != baseline.name
    text = "\n".join(said)
    case_ids = [case.id for case in corpus.cases(("admitted",), "all")]
    assert not any(case_id in text for case_id in case_ids) and str(corpus.root) not in text and "synthetic" not in text and baseline.name in text
    assert "8 test cases included." in said
    assert re.fullmatch(r"\[\d+/\d+\] \w+", next(line for line in said if line.startswith("[")))
    dry = []
    run_replay(corpus, baseline, "parser", private=True, dry_run=True, echo=dry.append)
    assert not any(case_id in "\n".join(dry) for case_id in case_ids) and str(corpus.root) not in "\n".join(dry)


def test_fr31_the_command_line_needs_the_flag_and_prints_counts_only(unmarked, monkeypatch, capsys, no_requests):
    corpus, baseline = unmarked
    monkeypatch.setattr(eval_replay, "install_network_guard", lambda: None)
    arguments = ["--corpus", str(corpus.root), "--run", baseline.name, "--stage", "parser"]
    assert eval_replay.main(arguments) == 1
    heard = capsys.readouterr()
    assert "--private" in heard.err and heard.out == ""
    assert eval_replay.main([*arguments, "--private"]) == 0
    heard = capsys.readouterr()
    [made] = [path for path in corpus.results() if path.name != baseline.name]
    assert heard.out.splitlines()[-1] == f"Done. Replay run {made.name}."
    assert not any(case.id in heard.out for case in corpus.cases(("admitted",), "all")) and str(corpus.root) not in heard.out


def test_fr31_a_marked_corpus_needs_no_flag_and_the_command_line_names_the_report(capp, tmp_path, monkeypatch, capsys, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    monkeypatch.setattr(eval_replay, "install_network_guard", lambda: None)
    assert eval_replay.main(["--corpus", str(corpus.root), "--run", str(baseline), "--stage", "handoff", "--case", capp["photos"][0], "--dry-run"]) == 0
    assert "Dry run of a handoff replay" in capsys.readouterr().out
    assert eval_replay.main(["--corpus", str(corpus.root), "--run", baseline.name, "--stage", "handoff"]) == 0
    assert "Done. Report: " in capsys.readouterr().out


# --- Summary keys of a replay (FR-25, FR-35) -----------------------------------------------------------------------------------------------------------------------

def test_summary_a_replay_adds_counts_and_plain_labels_only_and_suppresses_small_cells(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    joined_parser(monkeypatch)
    replayed = run_replay(corpus, baseline, "parser")
    summary = summary_of(replayed)
    candidate = summary["candidates"]["synthetic"]
    assert eval_report.check_summary(summary) == summary
    cell = candidate["ab"]["parser"]["rows_split"]
    assert cell == {"suppressed": True}  # two repaired, two not applicable: below 3, so the measure's whole object (`same` 4 and `of` 8 too) is suppressed (FR-25, E3)
    assert candidate["ab"]["parser"]["rows_merged"] == {"suppressed": True} and candidate["replay"] == {"suppressed": True} and candidate["status"] == {"suppressed": True}
    text = json.dumps(summary)
    assert not any(case_id in text for case_id in capp["photos"]) and baseline.name in text and "stage_versions" in text  # a run id is a label; a case id is never in it
    manifest = manifest_of(replayed)
    manifest["stage_versions"] = {**manifest["stage_versions"], "engine": "C:\\PRIVATE-PATH\\model x"}  # a version that is not a plain label
    (replayed / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    eval_report.rebuild(corpus, replayed)
    rebuilt = summary_of(replayed)
    assert rebuilt["stage_versions"]["engine"] == "unlabelled" and "PRIVATE-PATH" not in json.dumps(rebuilt)
    assert eval_report.check_summary(rebuilt) == rebuilt
    assert rebuilt["stage_versions"]["parser"] == manifest["stage_versions"]["parser"]


# --- The reasoning stage (FR-06 - FR-08, FR-24; SC-06, SC-18.3, SC-22) ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def capr(syn, tmp_path_factory):
    """FX-CAP B: FX-SUB captured once with the stub's default replies (every extraction ends `extract_failed`, deterministically: the same stub replies reach the same
    request bodies when the extraction runs again from a saved reading)."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("capr") / "corpus")
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
        chat = [body for path, body in server["raw_requests"] if path.endswith("/chat/completions")]
    return {"corpus": corpus, "folder": folder, "ids": fx.sub_ids(corpus), "requests": chat}


NEGATED_RANKING = re.compile(r"no model is ranked|never ranked|does not rank them", re.IGNORECASE)  # the sentences that say nothing is ranked


def candidates_of(server, models=(("r-one", "synthetic-reasoning"), ("r-two", "test-reasoning"))):
    """A replay config naming reasoning candidates and no vision model at all."""
    config = fx.config_for(server)
    config["candidates"] = [{"name": name, "vision": "", "reasoning": model} for name, model in models]
    return config


def reasoning_replay(corpus, baseline, models=(("r-one", "synthetic-reasoning"), ("r-two", "test-reasoning")), outputs=None, **options):
    """A reasoning replay against a fresh stub: (the replay folder, the stub's state with its recorded chat bodies). `outputs` are the stub's ordered replies."""
    with fx.recording_model() as server:
        if outputs is not None:
            server["outputs"] = list(outputs)
        folder = run_replay(corpus, baseline, "reasoning", config=candidates_of(server, models), **options)
        return folder, {"requests": list(server["requests"]), "raw": [body for path, body in server["raw_requests"] if path.endswith("/chat/completions")]}


def stored(folder, variant, case_id, prefix, run_index=0):
    """{relative file name: bytes} of one stage's files of a variant x case x repeat."""
    from evals.stages.paths import enc
    root = folder / "stages" / enc(variant) / case_id / str(run_index)
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.glob(prefix + "/**/*")) if path.is_file()}


def assert_r1(capture, tmp_path, outputs=None):
    corpus = copy_of(capture["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capture["folder"].name
    before = fx.tree_of(baseline)
    folder, heard = reasoning_replay(corpus, baseline, (("r-one", "synthetic-reasoning"),), outputs=outputs)
    assert fx.tree_of(baseline) == before
    assert {line["case_id"] for line in results_of(folder)} == set(capture["ids"])
    for case_id in capture["ids"]:
        captured, replayed = stored(baseline, "synthetic", case_id, "reasoning"), stored(folder, "synthetic+r-one", case_id, "reasoning")
        assert captured and replayed == captured, case_id  # every attempt's request body and reply text, byte for byte
        assert stored(folder, "synthetic+r-one", case_id, "final") == stored(baseline, "synthetic", case_id, "final"), case_id
    assert heard["raw"] == [body for body in capture["requests"] if b"image_url" not in body]  # the same chat requests the capture sent, in the same order
    assert len(heard["raw"]) == sum(len(stored(baseline, "synthetic", case_id, "reasoning")) // 2 for case_id in capture["ids"])
    return baseline, folder


def test_reasoning_r1_a_seeded_extraction_gives_the_captures_final_and_request_bodies(capr, tmp_path):
    """R-1, the first checkpoint of the reasoning slice (plan P9.4): the app's own extraction run on the saved reading of each FX-SUB case, with the same stub replies,
    gives the capture's `final` and, byte for byte, the capture's request bodies and replies. If this fails the seeding is wrong: stop."""
    assert len(capr["ids"]) == 5
    assert_r1(capr, tmp_path)


@pytest.fixture(scope="module")
def capr_ok(syn, tmp_path_factory):
    """FX-CAP B captured for one photo case only, read as the app's own test receipt with the stub's scripted reasoning replies (tests/test_extraction.py), so its
    extraction ends `ok` and its `final` holds records."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("capr_ok") / "corpus")
    photo = fx.photo_cases(corpus)[0].id
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": [vision_answer("\n".join(RECEIPT))]}
        server["outputs"] = fx.reasoning_outputs(receipt_summary())
        folder = eval_run.run(corpus, fx.config_for(server), split="all", case_ids=[photo], network_guard=False, echo=silent)
        chat = [body for path, body in server["raw_requests"] if path.endswith("/chat/completions")]
    return {"corpus": corpus, "folder": folder, "ids": [photo], "requests": chat}


def test_reasoning_r1_holds_for_a_succeeded_extraction_whose_final_holds_records(capr_ok, tmp_path):
    """R-1 where the comparison is not vacuous: the case's capture ends `ok` with records in `final`, and the seeded extraction matches it byte for byte."""
    baseline, folder = assert_r1(capr_ok, tmp_path, outputs=fx.reasoning_outputs(receipt_summary()))
    finals = [stored(baseline, "synthetic", case_id, "final") for case_id in capr_ok["ids"]]
    assert len(finals) == 1 and all(json.loads(data)["status"] == "ok" and json.loads(data)["records"] for data in finals[0].values())
    assert all(stored(folder, "synthetic+r-one", case_id, "final") == final for case_id, final in zip(capr_ok["ids"], finals))


def test_sc06_1_to_5_two_reasoning_candidates_are_scored_on_the_same_handoffs_and_no_model_is_ranked(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    before = fx.tree_of(baseline)
    folder, heard = reasoning_replay(corpus, baseline)
    bodies = [json.loads(body) for body in heard["raw"]]
    assert heard["requests"] and len(heard["requests"]) == len(bodies)  # every request was a chat request
    assert {body["model"] for body in bodies} == {"synthetic-reasoning", "test-reasoning"} and "synthetic-vision" not in json.dumps(bodies)  # 1: only the named reasoning models
    assert not any("image_url" in json.dumps(body) for body in bodies)  # no image reached a model
    names = ["synthetic+r-one", "synthetic+r-two"]
    for case_id in capr["ids"]:  # 2: the same handoff in both candidates' requests, and the one the baseline saved
        handoff = json.loads(stored(baseline, "synthetic", case_id, "handoff")["handoff/handoff.json"])
        sent = [[json.loads(data)["messages"] for name, data in stored(folder, name, case_id, "reasoning").items() if name.endswith("attempt-1.request.json")][0] for name in names]
        assert sent[0] == sent[1]
        text = json.dumps(sent[0], ensure_ascii=False)
        assert all(line["text"].replace('"', "'") in text.replace('\\"', "'") or line["text"] in text for line in handoff["lines"][:3])
    lines = results_of(folder)  # 3: both candidates scored per case and repeat, named in every line
    assert sorted(Counter(line["candidate"] for line in lines).items()) == [(name, 5) for name in names] and {line["status"] for line in lines} <= {"extract_failed", "ok", "split"}
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Reasoning replay: no model is ranked." in report and "| synthetic+r-one |" in report and "| synthetic+r-two |" in report and "5 of 5" in report
    assert not re.search(r"winner|\bbest\b|\brank\b|\branks\b|\bleader|top-ranked|better than", NEGATED_RANKING.sub("", report), re.IGNORECASE)
    for name in names:  # 4: the stored request bodies are the ones the stub received
        for case_id in capr["ids"]:
            held = stored(folder, name, case_id, "reasoning")
            assert all(data in heard["raw"] for key, data in held.items() if key.endswith(".request.json"))
    assert sorted(data for name in names for case_id in capr["ids"] for key, data in stored(folder, name, case_id, "reasoning").items() if key.endswith(".request.json")) \
        == sorted(heard["raw"])
    assert fx.tree_of(baseline) == before  # 5: C-BASE
    manifest = manifest_of(folder)
    assert manifest["replay_of"] == baseline.name and manifest["stage"] == "reasoning" and [entry["baseline_variant"] for entry in manifest["candidates"]] == ["synthetic"] * 2
    assert {entry["reasoning"] for entry in manifest["candidates"]} == {"synthetic-reasoning", "test-reasoning"}
    found = stage_index.load(folder / "stages" / "v-synthetic%2Br-two" / capr["ids"][0] / "0" / "stages.json")
    assert found.mode == "replay" and found.identity.reasoning["model"] == "test-reasoning" and found.stages["reasoning"].status == "ran"
    assert {(unit.status, found.stages[stage].reason) for stage in ("reader", "parser", "handoff") for unit in found.stages[stage].units} <= {("ran", None)}
    summary = summary_of(folder)
    assert eval_report.check_summary(summary) == summary and summary["replay_stage"] == "reasoning"
    assert set(summary["candidates"]) == set(names) and baseline.name in json.dumps(summary)
    assert not any(case_id in json.dumps(summary) for case_id in capr["ids"])


def named_handoff_lines(baseline, case_ids):
    """One handoff line of each named case that no other FX-SUB case's handoff holds (the line a planted handoff change drops)."""
    held = {case_id: [line["text"] for line in json.loads(stored(baseline, "synthetic", case_id, "handoff")["handoff/handoff.json"])["lines"]] for case_id in capr_ids(baseline)}
    return {case_id: next(text for text in held[case_id] if text.strip() and not any(text in lines for other, lines in held.items() if other != case_id)) for case_id in case_ids}


def capr_ids(baseline):
    return sorted(path.name for path in (baseline / "stages" / "v-synthetic").iterdir())


def test_sc08_9_a_reasoning_replay_reads_each_original_read_only_and_a_gone_original_is_missing_original_absent(capr, tmp_path, monkeypatch):
    """FR-09's second exception (E3): the replay copies each case's original, read-only, into a temporary workspace; a case whose original is gone is `missing:
    original_absent`, with no request and no workspace, and the other cases are scored."""
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    gone = capr["ids"][1]
    private = named_handoff_lines(baseline, [gone])[gone]  # a handoff line only the gone case holds: no request body may carry it
    corpus.case(gone).original.unlink()
    originals = {case_id: (corpus.case(case_id).original, corpus.case(case_id).original.read_bytes(), corpus.case(case_id).original.stat().st_mtime_ns)
                 for case_id in capr["ids"] if case_id != gone}
    before = fx.tree_of(corpus)  # C-TREE, taken after the deletion
    worked, real = [], eval_replay.run_case

    def spy(case, *args, **kwargs):
        worked.append(case.id)  # run_case is where the temporary workspace is made
        return real(case, *args, **kwargs)
    monkeypatch.setattr(eval_replay, "run_case", spy)
    folder, heard = reasoning_replay(corpus, baseline, (("r-one", "synthetic-reasoning"),))
    status = {line["case_id"]: line["status"] for line in results_of(folder)}
    assert status[gone] == "not_scored" and all(state != "not_scored" for case_id, state in status.items() if case_id != gone)  # the other cases are scored
    assert gone not in worked and sorted(worked) == sorted(case_id for case_id in capr["ids"] if case_id != gone)  # no workspace was made for it
    found = stage_index.load(folder / "stages" / "v-synthetic%2Br-one" / gone / "0" / "stages.json")
    assert {(unit.status, unit.reason) for unit in found.stages["reasoning"].units} == {("missing", "original_absent")}
    assert not (folder / "stages" / "v-synthetic%2Br-one" / gone / "0" / "reasoning").exists()
    assert heard["raw"] and not any(private in json.dumps(json.loads(body), ensure_ascii=False) for body in heard["raw"])  # no request for it
    assert len(heard["raw"]) >= len(originals)  # one or more requests for each case that was sent
    assert "missing 1 (original absent)" in (folder / "report.md").read_text(encoding="utf-8")
    for path, data, mtime in originals.values():  # every remaining original is byte-identical, its mtime unchanged
        assert path.read_bytes() == data and path.stat().st_mtime_ns == mtime
    outside = lambda tree: [entry for entry in tree if not entry[0].startswith("results/")]  # noqa: E731 - nothing under donors/ (or anywhere but results/) was created or changed
    assert outside(fx.tree_of(corpus)) == outside(before)
    assert eval_report.check_summary(summary_of(folder))


def test_sc06_v1_reasoning_a_handoff_that_differs_for_two_cases_leaves_them_incompatible_unsent_and_unscored(capr, tmp_path, monkeypatch):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    named = capr["ids"][2:4]
    drop = set(named_handoff_lines(baseline, named).values())
    real = layout_context.project_page

    def project(page):  # the handoff of two named cases omits a line
        lines, tables = real(page)
        return [line for line in lines if line.text not in drop], tables
    monkeypatch.setattr(layout_context, "project_page", project)
    folder, heard = reasoning_replay(corpus, baseline)
    monkeypatch.undo()
    status = {(line["candidate"], line["case_id"]): line["status"] for line in results_of(folder)}
    for name in ("synthetic+r-one", "synthetic+r-two"):
        assert {case_id: status[(name, case_id)] for case_id in named} == {case_id: "not_scored" for case_id in named}
        assert all(status[(name, case_id)] != "not_scored" for case_id in capr["ids"] if case_id not in named)  # the rest are scored
        for case_id in named:
            assert not (folder / "stages" / f"v-synthetic%2B{name.split('+')[1]}" / case_id / "0" / "reasoning").exists()  # nothing sent, nothing written for it
            found = stage_index.load(folder / "stages" / f"v-synthetic%2B{name.split('+')[1]}" / case_id / "0" / "stages.json")
            assert {(unit.status, unit.reason) for unit in found.stages["reasoning"].units} == {("missing", "incompatible")}
    sent = [json.loads(body) for body in heard["raw"]]
    assert sent  # requests exist only for the three cases that were sent
    for body in sent:
        assert not any(text in json.dumps(body, ensure_ascii=False) for text in drop)  # a case with a changed handoff was never sent
    assert "| synthetic+r-one | `synthetic-reasoning` | 5 (3 extract_failed, 2 not_scored) | 3 of 5 | 2 of 5 (incompatible 2 (handoff 2)) |" in (folder / "report.md").read_text(encoding="utf-8")
    assert summary_of(folder)["candidates"]["synthetic+r-one"]["replay"] == {"suppressed": True}  # two each: below MIN_CELL, so the whole group


def test_sc06_v2_reasoning_a_new_handoff_version_leaves_every_case_incompatible_and_sends_nothing(capr, tmp_path, monkeypatch):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    monkeypatch.setattr(layout_context, "HANDOFF_VERSION", "handoff-99")
    folder, heard = reasoning_replay(corpus, baseline)
    monkeypatch.undo()
    assert heard["requests"] == [] and heard["raw"] == []
    lines = results_of(folder)
    assert len(lines) == 10 and {line["status"] for line in lines} == {"not_scored"}
    assert "| 0 of 5 | 5 of 5 (incompatible 5 (handoff 5)) |" in (folder / "report.md").read_text(encoding="utf-8")
    assert summary_of(folder)["candidates"]["synthetic+r-one"]["replay"] == {"incompatible": {"handoff": 5}}


def test_reasoning_a_missing_reading_is_not_in_the_chain_and_a_reading_that_is_not_one_is_incompatible(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    gone, odd = capr["ids"][0], capr["ids"][1]
    (baseline / "stages" / "v-synthetic" / gone / "0" / "parser" / "reading.json").unlink()
    (baseline / "stages" / "v-synthetic" / odd / "0" / "parser" / "reading.json").write_text('{"transcription_method": "unknown"}')
    folder, heard = reasoning_replay(corpus, baseline, (("r-one", "synthetic-reasoning"),))
    status = {line["case_id"]: line["status"] for line in results_of(folder)}
    assert status[gone] == status[odd] == "not_scored" and sum(value != "not_scored" for value in status.values()) == 3
    found = stage_index.load(folder / "stages" / "v-synthetic%2Br-one" / gone / "0" / "stages.json")
    assert {(unit.status, unit.reason) for unit in found.stages["final"].units} == {("missing", "not_in_chain")}
    found = stage_index.load(folder / "stages" / "v-synthetic%2Br-one" / odd / "0" / "stages.json")
    assert {(unit.status, unit.reason) for unit in found.stages["reasoning"].units} == {("missing", "incompatible")}
    assert "| 3 of 5 | 2 of 5 (incompatible 1 (handoff 1), missing 1 (not in chain)) |" in (folder / "report.md").read_text(encoding="utf-8")


def test_reasoning_a_reasoning_replay_of_a_parser_replay_seeds_the_reading_the_parser_replay_rebuilt(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    parsed = run_replay(corpus, baseline, "parser")
    folder, heard = reasoning_replay(corpus, parsed, (("r-one", "synthetic-reasoning"),))
    photo = capr["ids"][1]  # the scan receipt: the parser replay rebuilt its reading; the PDFs' readings come from the capture further along the chain
    assert manifest_of(folder)["replay_of"] == parsed.name and manifest_of(parsed)["replay_of"] == baseline.name
    assert stored(folder, "synthetic+r-one", photo, "reasoning") == stored(baseline, "synthetic", photo, "reasoning")
    assert {line["status"] for line in results_of(folder)} == {"extract_failed"} and len(heard["raw"]) == len(capr["requests"]) - 1


def test_reasoning_a_replay_variant_name_that_is_not_a_plain_label_is_refused_before_anything_is_written(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    before = fx.tree_of(corpus)
    with fx.recording_model() as server:
        config = candidates_of(server, (("x" * 75, "synthetic-reasoning"),))
        with pytest.raises(ValueError, match="plain label"):
            run_replay(corpus, baseline, "reasoning", config=config)
        assert server["requests"] == []
    assert fx.tree_of(corpus) == before


def test_reasoning_a_replay_needs_a_config_and_a_code_stage_takes_none(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="config"):
        run_replay(corpus, baseline, "reasoning")
    with fx.recording_model() as server:
        with pytest.raises(ValueError, match="takes no config"):
            run_replay(corpus, baseline, "handoff", config=candidates_of(server))
    assert fx.tree_of(corpus) == before


def test_reasoning_the_command_line_runs_a_config_of_reasoning_models_only(capr, tmp_path, monkeypatch, capsys):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    monkeypatch.setattr(eval_replay, "install_network_guard", lambda: None)
    with fx.recording_model() as server:
        config = tmp_path / "models.toml"
        config.write_text(f'[server]\nbase_url = "{server["config"].base_url}"\n\n[[candidate]]\nname = "r-one"\nreasoning = "synthetic-reasoning"\n', encoding="utf-8")
        arguments = ["--corpus", str(corpus.root), "--run", baseline.name, "--stage", "reasoning", "--config", str(config)]
        assert eval_replay.main([*arguments, "--dry-run"]) == 0
        assert "Dry run of a reasoning replay" in capsys.readouterr().out and server["requests"] == []
        assert eval_replay.main(arguments) == 0
        assert "Done. Report: " in capsys.readouterr().out and len(server["requests"]) > 0
    assert eval_replay.main(["--corpus", str(corpus.root), "--run", baseline.name, "--stage", "reasoning"]) == 1
    assert "config" in capsys.readouterr().err


def damaged_reasoning(capr, root):
    """A copy of the FX-SUB capture with one case whose saved reading is gone (missing) and one whose reading is not one (incompatible)."""
    corpus = copy_of(capr["corpus"], root)
    baseline = corpus.root / "results" / capr["folder"].name
    (baseline / "stages" / "v-synthetic" / capr["ids"][0] / "0" / "parser" / "reading.json").unlink()
    (baseline / "stages" / "v-synthetic" / capr["ids"][1] / "0" / "parser" / "reading.json").write_text('{"transcription_method": "unknown"}')
    return corpus, baseline


def test_sc18_3_a_reasoning_dry_run_counts_what_it_would_send_and_sends_nothing(capr, tmp_path):
    corpus, baseline = damaged_reasoning(capr, tmp_path / "corpus")
    before = fx.tree_of(corpus)
    said = []
    with fx.recording_model() as server:
        assert run_replay(corpus, baseline, "reasoning", config=candidates_of(server), dry_run=True, echo=said.append) is None
        assert server["requests"] == [] and server["raw_requests"] == []  # C-REQ: not one chat request
    assert fx.tree_of(corpus) == before  # C-TREE
    assert counts_line(said) == "  artifacts missing: 1, incompatible: 1, not applicable: 0"
    assert "  stages to recompute: reasoning, final" in said and any("5 cases x 1 variants x 1 repeats x 2 candidates" in line for line in said)
    assert any(line.startswith("  model calls: 0 vision calls, 6 reasoning calls") for line in said)  # (5 cases - 1 missing - 1 incompatible) x 1 repeat x 2 candidates
    assert not any(line.startswith("[") for line in said)


def test_sc18_3_reasoning_and_every_code_stage_has_a_dry_run_that_calls_no_vision_model(capr, tmp_path, monkeypatch):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    before = fx.tree_of(corpus)
    said = []
    with fx.recording_model() as server:
        for stage in (*CODE_STAGES, "reasoning"):
            run_replay(corpus, baseline, stage, config=candidates_of(server) if stage == "reasoning" else None, dry_run=True, echo=said.append)
        assert server["requests"] == []
    assert fx.tree_of(corpus) == before and sum("0 vision calls" in line for line in said) == 6


# --- SC-22: the same guard as evals.run -----------------------------------------------------------------------------------------------------------------------

def test_sc22_1_a_remote_server_the_relay_or_a_role_alias_is_refused_before_any_request_and_nothing_is_written(capr, tmp_path):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    before = fx.tree_of(corpus)
    with fx.recording_model() as server:
        for url in ("http://192.168.1.5:1234/v1", "http://100.64.1.2:1234/v1", "https://127.0.0.1:1234/v1", "http://127.0.0.1:8766/v1"):
            config = {**candidates_of(server), "base_url": url}
            with pytest.raises(GuardError):
                run_replay(corpus, baseline, "reasoning", config=config)
            with pytest.raises(GuardError):
                run_replay(corpus, baseline, "reasoning", config=config, dry_run=True)
        with pytest.raises(GuardError, match="not a model ID"):
            run_replay(corpus, baseline, "reasoning", config=candidates_of(server, (("alias", "home-manager/reasoning"),)))
        assert server["requests"] == [] and server["raw_requests"] == []
    assert fx.tree_of(corpus) == before


def test_sc22_2_a_replay_installs_the_network_guard_and_the_guard_blocks_a_non_loopback_socket(capr, tmp_path, monkeypatch):
    from evals import guard
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    installed = []
    monkeypatch.setattr(eval_replay, "install_network_guard", lambda: installed.append(1))
    with fx.recording_model() as server:
        eval_replay.replay(corpus, baseline, "reasoning", candidates_of(server, (("r-one", "synthetic-reasoning"),)), network_guard=True, echo=silent, case_ids=capr["ids"][:1])
        eval_replay.replay(corpus, baseline, "reasoning", candidates_of(server, (("r-one", "synthetic-reasoning"),)), network_guard=False, echo=silent, case_ids=capr["ids"][:1])
    assert installed == [1]  # on for the first replay, not for the second
    guard._hook("socket.connect", (None, ("127.0.0.1", 1234)))
    with pytest.raises(GuardError):
        guard._hook("socket.connect", (None, ("93.184.216.34", 443)))  # what the installed guard raises for a connection that leaves this computer


# --- SL-13 (code review round 1): containment of a replay's reads and cleanups (FR-09, FR-11, FR-36) ------------------------------------------------------------------

def outside_sentinel(root):
    """A folder outside every corpus holding a non-empty folder for each stage a replay's cleanup could name, and the tree of it."""
    sentinel = root / "outside" / "sentinel"
    for stage in ("reader", "parser", "shared_page", "engine", "handoff"):
        (sentinel / stage).mkdir(parents=True)
        (sentinel / stage / "keep.txt").write_text(f"outside {stage}", encoding="utf-8")
    return sentinel, fx.tree(root / "outside")


def plant_case_link(monkeypatch, victim, sentinel):
    """While the replay makes its own run, the case's `0` folder in it becomes a link to `sentinel` (the folder an output case dir could be swapped for)."""
    real = eval_replay.replay_case

    def planting(folder, chain, variant, entry, fmt, case, run_index, *rest):
        if case.id == victim and run_index == 0:
            holder = folder / "stages" / "v-synthetic" / case.id
            holder.mkdir(parents=True)
            try:
                (holder / "0").symlink_to(sentinel, target_is_directory=True)
            except OSError:
                pytest.skip("symlinks are not available")
        return real(folder, chain, variant, entry, fmt, case, run_index, *rest)
    monkeypatch.setattr(eval_replay, "replay_case", planting)


def test_sl13_f1_a_missing_baseline_index_never_cleans_up_through_a_link_out_of_the_run(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][0]
    (baseline / "stages" / "v-synthetic" / victim / "0" / "stages.json").unlink()  # the case's capture left no index: the replay cleans up every stage it would recompute
    sentinel, before = outside_sentinel(tmp_path)
    plant_case_link(monkeypatch, victim, sentinel)
    replayed = run_replay(corpus, baseline, "parser")
    assert fx.tree(tmp_path / "outside") == before and (sentinel / "parser" / "keep.txt").is_file()
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "not_scored"


def test_sl13_f1_a_stage_that_raises_never_cleans_up_through_a_link_out_of_the_run(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][3]
    real = format_parsers.parse_reply

    def failing(name, attempt, text):
        if fx.truth_lines(victim)[0] in text:
            raise RuntimeError("PRIVATE")
        return real(name, attempt, text)
    monkeypatch.setattr(format_parsers, "parse_reply", failing)
    sentinel, before = outside_sentinel(tmp_path)
    plant_case_link(monkeypatch, victim, sentinel)
    replayed = run_replay(corpus, baseline, "parser")
    assert fx.tree(tmp_path / "outside") == before
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "error"


def stage_folder(folder, case_id, stage):
    return folder / "stages" / "v-synthetic" / case_id / "0" / stage


def test_sl13_f1_a_stage_folder_that_is_a_link_is_unlinked_and_never_followed(capp, tmp_path, monkeypatch):
    from evals.stages.paths import remove_inside
    root = tmp_path / "run"
    (root / "inner").mkdir(parents=True)
    sentinel, before = outside_sentinel(tmp_path)
    try:
        (root / "inner" / "parser").symlink_to(sentinel / "parser", target_is_directory=True)
        (root / "escape").symlink_to(sentinel, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    assert remove_inside(root / "inner" / "parser", root) and not (root / "inner" / "parser").is_symlink()
    assert not remove_inside(root / "escape" / "shared_page", root) and not remove_inside(tmp_path / "outside" / "sentinel" / "engine", root)
    assert fx.tree(tmp_path / "outside") == before


def test_sl13_f3_a_unit_file_name_must_be_a_plain_relative_name(tmp_path):
    for name in ("../escape.txt", "reader/../../x", "/abs/x.txt", "C:\\x.txt", "a\\b.txt", "", ".", "..", "a//b", "reader/./x", "a/b/c/d.txt"):
        with pytest.raises(ValueError):
            stage_index.StageUnit.model_validate({"unit": None, "status": "ran", "file": name, "bytes": 1})
    for name in ("reader/page-1-main.txt", "parser/reading.json", "stages.json", "final/final.json"):
        assert stage_index.StageUnit.model_validate({"unit": None, "status": "ran", "file": name, "bytes": 1}).file == name


def rewrite_index(folder, case_id, edit):
    where = folder / "stages" / "v-synthetic" / case_id / "0" / "stages.json"
    data = json.loads(where.read_text(encoding="utf-8"))
    edit(data)
    where.write_text(json.dumps(data), encoding="utf-8")


def test_sl13_f3_an_index_naming_a_file_outside_its_folder_is_no_index_and_nothing_is_read_or_copied(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][0]
    secret = fx.marker(victim, "escape")
    (baseline / "stages" / "v-synthetic" / victim / "escape.txt").write_text(secret, encoding="utf-8")
    rewrite_index(baseline, victim, lambda data: data["stages"]["shared_page"]["units"][0].update(file="../escape.txt"))
    from evals.stages.chain import Chain
    chain = Chain(baseline)
    assert chain.first_index("synthetic", victim, 0) is None and chain.find("synthetic", victim, 0, "shared_page", (1, None)) is None
    assert chain.resolve("synthetic", victim, 0, tmp_path / "view") is None and not (tmp_path / "view").exists()
    replayed = run_replay(corpus, baseline, "engine")
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "not_scored"
    assert not any(secret.encode() in path.read_bytes() for path in replayed.rglob("*") if path.is_file())


def test_sl13_f3_a_leaf_symlink_artifact_is_missing_and_its_text_is_never_read(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][0]
    secret = fx.marker(victim, "leaf")
    (tmp_path / "elsewhere").mkdir()
    target = tmp_path / "elsewhere" / "page.json"
    target.write_bytes(shared_file(baseline, victim).read_bytes() + b" " + secret.encode())
    shared_file(baseline, victim).unlink()
    try:
        shared_file(baseline, victim).symlink_to(target)
    except OSError:
        pytest.skip("symlinks are not available")
    replayed = run_replay(corpus, baseline, "engine")
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "not_scored"
    found = stage_index.load(replayed / "stages" / "v-synthetic" / victim / "0" / "stages.json")
    assert {(entry.status, entry.reason) for entry in found.stages["engine"].units} == {("missing", "not_in_chain")}
    assert not any(secret.encode() in path.read_bytes() for path in replayed.rglob("*") if path.is_file())


def test_sl13_f3_an_ancestor_run_that_is_not_a_finished_run_of_this_corpus_refuses_the_replay_and_writes_nothing(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    first = run_replay(corpus, corpus.root / "results" / capp["folder"].name, "parser")
    results = corpus.root / "results"

    def tamper(replay_of, edit=None):
        manifest = manifest_of(first)
        manifest["replay_of"] = replay_of
        (first / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
        if edit:
            edit()

    def refuse():
        before = fx.tree_of(corpus)
        with pytest.raises(ValueError) as refused:
            run_replay(corpus, first, "engine")
        assert str(corpus.root) not in str(refused.value) and not fx.CASE_ID.search(str(refused.value)) and fx.tree_of(corpus) == before

    other = results / "20200101T000000000000Z-aaaaaa"
    shutil.copytree(results / capp["folder"].name, other)  # an ancestor named by id that is a copy of a run, then spoiled one way at a time
    manifest = json.loads((other / "run.json").read_text(encoding="utf-8"))
    for edit in ({"format": "something-else"}, {"finished_at": None}):
        (other / "run.json").write_text(json.dumps({**manifest, **edit}), encoding="utf-8")
        tamper(other.name)
        refuse()
    (other / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    shutil.rmtree(other / "stages")
    tamper(other.name)
    refuse()
    shutil.rmtree(other)
    outside = tmp_path / "outside-run"  # an ancestor whose id is a link to a run folder out of this corpus's results
    shutil.copytree(results / capp["folder"].name, outside)
    try:
        other.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    tamper(other.name)
    refuse()
    other.unlink()
    (results / "alias").symlink_to(results / capp["folder"].name, target_is_directory=True)  # a link to another run of the same results folder is refused too
    tamper("alias")
    refuse()


def opened_paths(monkeypatch):
    """Every path read through Path.read_text / Path.open / Path.read_bytes while a test runs, by its string."""
    seen = []
    for name in ("read_text", "open", "read_bytes"):
        original = getattr(Path, name)

        def spy(self, *args, _original=original, **kwargs):
            seen.append(str(self))
            return _original(self, *args, **kwargs)
        monkeypatch.setattr(Path, name, spy)
    return seen


def test_sl16_r2_1_an_ancestor_linked_outside_results_is_refused_before_its_run_json_is_opened(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    results = corpus.root / "results"
    first = run_replay(corpus, results / capp["folder"].name, "parser")
    outside = tmp_path / "outside-run"
    shutil.copytree(results / capp["folder"].name, outside)  # a whole, finished run out of the corpus: only the order of the checks refuses it
    ancestor = results / "20200101T000000000000Z-aaaaaa"
    try:
        ancestor.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    manifest = manifest_of(first)
    manifest["replay_of"] = ancestor.name
    (first / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    from evals.stages.chain import Chain
    seen = opened_paths(monkeypatch)
    with pytest.raises(ValueError) as refused:
        Chain(first)
    assert "not a finished capture or replay run" in str(refused.value) and str(tmp_path) not in str(refused.value)
    assert not any("outside-run" in path or ancestor.name in path for path in seen)
    assert any(path.endswith("run.json") for path in seen)  # (the spy sees the first run's own run.json)


def test_sl16_r2_1_an_ancestor_whose_run_json_is_a_link_to_a_file_outside_is_refused_and_never_opened(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    results = corpus.root / "results"
    first = run_replay(corpus, results / capp["folder"].name, "parser")
    ancestor = results / "20200101T000000000000Z-bbbbbb"
    shutil.copytree(results / capp["folder"].name, ancestor)
    (tmp_path / "elsewhere").mkdir()
    external = tmp_path / "elsewhere" / "run.json"
    external.write_bytes((ancestor / "run.json").read_bytes())
    (ancestor / "run.json").unlink()
    try:
        (ancestor / "run.json").symlink_to(external)
    except OSError:
        pytest.skip("symlinks are not available")
    manifest = manifest_of(first)
    manifest["replay_of"] = ancestor.name
    (first / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    from evals.stages.chain import Chain
    seen = opened_paths(monkeypatch)
    with pytest.raises(ValueError) as refused:
        Chain(first)
    assert "not a finished capture or replay run" in str(refused.value) and str(tmp_path) not in str(refused.value)
    assert not any(path.startswith(str(ancestor)) or path.startswith(str(external.parent)) for path in seen)


def test_sl16_r2_1_a_baseline_whose_run_json_is_a_link_is_refused_and_never_opened(capp, tmp_path, monkeypatch):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    (tmp_path / "elsewhere").mkdir()
    external = tmp_path / "elsewhere" / "run.json"
    external.write_bytes((baseline / "run.json").read_bytes())
    (baseline / "run.json").unlink()
    try:
        (baseline / "run.json").symlink_to(external)
    except OSError:
        pytest.skip("symlinks are not available")
    before = fx.tree_of(corpus)
    seen = opened_paths(monkeypatch)
    with pytest.raises(ValueError) as refused:
        run_replay(corpus, baseline, "engine")
    opened = list(seen)  # (before the tree is read below)
    assert str(tmp_path) not in str(refused.value) and not fx.CASE_ID.search(str(refused.value)) and fx.tree_of(corpus) == before
    assert not any(path.startswith(str(external.parent)) or path.endswith(f"{baseline.name}/run.json") for path in opened)


def test_sl13_f3_a_copy_destination_that_would_leave_the_view_folder_is_never_written(capp, tmp_path):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["photos"][0]
    sentinel, before = outside_sentinel(tmp_path)
    view = tmp_path / "view"
    view.mkdir()
    try:
        (view / "reader").symlink_to(sentinel / "reader", target_is_directory=True)
        (view / "shared_page").symlink_to(tmp_path / "does-not-exist", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    from evals.stages.chain import Chain
    assert Chain(baseline).resolve("synthetic", victim, 0, view) == view
    assert fx.tree(tmp_path / "outside") == before and not (tmp_path / "does-not-exist").exists()
    held = json.loads((view / "stages.json").read_text(encoding="utf-8"))
    assert {(unit["status"], unit["reason"]) for unit in held["stages"]["reader"]["units"]} == {("missing", "not_in_chain")}


def test_sl13_f3_a_pdf_original_that_is_a_link_out_of_the_case_folder_is_never_read(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    victim = capp["pdfs"][0]
    original = corpus.case(victim).original
    (tmp_path / "elsewhere").mkdir()
    shutil.copyfile(original, tmp_path / "elsewhere" / "original.pdf")
    original.unlink()
    try:
        original.symlink_to(tmp_path / "elsewhere" / "original.pdf")
    except OSError:
        pytest.skip("symlinks are not available")
    replayed = run_replay(corpus, baseline, "pdf")
    assert {line["case_id"]: line["status"] for line in results_of(replayed)}[victim] == "not_scored"
    found = stage_index.load(replayed / "stages" / "v-synthetic" / victim / "0" / "stages.json")
    assert {(entry.status, entry.reason) for entry in found.stages["reader"].units} == {("missing", "original_absent")}


def test_sl13_f5_a_one_case_replay_suppresses_its_replay_status_cells_and_the_summary_still_passes(capp, tmp_path, no_requests):
    corpus = copy_of(capp["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capp["folder"].name
    replayed = run_replay(corpus, baseline, "parser", case_ids=[capp["photos"][3]])
    summary = summary_of(replayed)
    candidate = summary["candidates"]["synthetic"]
    assert candidate["status"] == {"suppressed": True} and candidate["runs"] == 1 and candidate["replay"] == {"suppressed": True}  # the status and the replay are one group (FR-25, E3)
    assert eval_report.check_summary(summary) == summary
    victim = capp["photos"][0]
    shared_file(baseline, victim).unlink()
    summary = summary_of(run_replay(corpus, baseline, "engine", case_ids=[victim]))
    assert summary["candidates"]["synthetic"]["status"] == {"suppressed": True} == summary["candidates"]["synthetic"]["replay"] and eval_report.check_summary(summary) == summary
    full = summary_of(run_replay(corpus, baseline, "parser"))["candidates"]["synthetic"]
    assert full["status"] == {"suppressed": True} == full["replay"]  # a cell of fewer than three suppresses its whole group; the same replay with no such cell shows both:
    shown = summary_of(run_replay(corpus, baseline, "parser", case_ids=capp["photos"][:3]))["candidates"]["synthetic"]
    assert shown["status"] == {"replayed": 3} and shown["replay"] == {}
    plain = summary_of(capp["folder"])["candidates"]["synthetic"]["status"]
    assert plain and all(isinstance(count, int) for count in plain.values()) and set(plain) <= set(eval_report.STATUSES) - set(eval_report.REPLAY_STATUSES)  # a plain run keeps plain counts


# --- SL-14: fixes for code review round 1, part B (handoff fidelity, versions) --------------------------------------------------------------------------------------

def test_sl14_r1_7_the_captured_handoff_holds_the_indent_the_request_sends(capr):
    """The handoff saved by capture holds each line as `extraction.line_payload` sends it: a line whose reading knows its indent saves it (a stub reply gives every line
    indent 0), so the equality check of FR-08 sees an indent-only change."""
    baseline = capr["corpus"].root / "results" / capr["folder"].name
    saved = 0
    for case_id in capr["ids"]:
        handoff = json.loads(stored(baseline, "synthetic", case_id, "handoff")["handoff/handoff.json"])
        saved += sum("indent" in line for line in handoff["lines"])
        assert all(set(line) <= {"id", "text", "page", "indent"} for line in handoff["lines"])
    assert saved > 0  # the photo cases' lines carry the indent their reading knows


def test_sl14_r1_7_a_handoff_that_differs_only_in_indent_is_incompatible_and_nothing_is_sent(capr, tmp_path, monkeypatch):
    corpus = copy_of(capr["corpus"], tmp_path / "corpus")
    baseline = corpus.root / "results" / capr["folder"].name
    real = layout_context.evidence_lines
    monkeypatch.setattr(layout_context, "evidence_lines", lambda reading: [line.model_copy(update={"indent": 2}) for line in real(reading)])  # the same lines, deeper
    folder, heard = reasoning_replay(corpus, baseline)
    monkeypatch.undo()
    assert heard["requests"] == [] and heard["raw"] == []  # no reasoning request: the model would have been given other input
    lines = results_of(folder)
    assert len(lines) == 10 and {line["status"] for line in lines} == {"not_scored"}
    assert "5 of 5 (incompatible 5 (handoff 5))" in (folder / "report.md").read_text(encoding="utf-8")


def two_formats(syn, tmp_path):
    """A capture of one photo case and one text-PDF case read as `v7-lines` and as `spans`: four variants (the PDF case is read by both)."""
    sub = fx.sub_ids(syn)
    photo = fx.photo_cases(syn)[0].id
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", [sub[2], photo])  # the PDF first in the order
    config = {"timeout_seconds": 60, "candidates": [{"name": "one", "vision": "vision-one", "reasoning": "synthetic-reasoning"}]}
    with fx.recording_model() as server:
        config["base_url"] = server["config"].base_url
        server["models"] = ["vision-one", "synthetic-reasoning"]
        server["by_schema"] = {"document_transcription": [fx.vision_reply(photo) for _ in range(3)], "document_text_spans": [fx.spans_reply(photo) for _ in range(3)]}
        folder = eval_run.run(corpus, config, split="all", network_guard=False, echo=silent, formats=["v7-lines", "spans"])
    return corpus, folder


def test_sl14_r1_9_a_parser_bump_in_one_reading_format_is_not_hidden_by_another(syn, tmp_path, monkeypatch):
    corpus, baseline = two_formats(syn, tmp_path)
    old = {name: format_parsers.FORMAT_PARSERS[name].VERSION for name in ("v7-lines", "spans")}
    assert old["v7-lines"] != old["spans"]
    monkeypatch.setattr(format_parsers.FORMAT_PARSERS["spans"], "VERSION", "spans-bumped")
    folder = run_replay(corpus, baseline, "parser")
    manifest = manifest_of(folder)
    assert manifest["stage_versions"]["parser"] == sorted([old["v7-lines"], "spans-bumped"])  # each version the replay ran, none first-come
    assert PDF_CONVERTER_VERSION not in manifest["stage_versions"]["parser"] + manifest["baseline_stage_versions"]["parser"]  # the text PDF has no parser to replay
    assert manifest["baseline_stage_versions"]["parser"] == sorted(old.values())
    assert manifest["stage_versions"]["shared_page"] == manifest["baseline_stage_versions"]["shared_page"] and isinstance(manifest["stage_versions"]["shared_page"], str)
    text = (folder / "report.md").read_text(encoding="utf-8")
    assert f"parser {' and '.join(sorted(old.values()))} then {' and '.join(sorted([old['v7-lines'], 'spans-bumped']))}" in text
    summary = summary_of(folder)
    assert eval_report.check_summary(summary) == summary
    assert summary["stage_versions"]["parser"] == sorted([old["v7-lines"], eval_report.UNLABELLED])  # a version the summary has no label for stays `unlabelled`, one entry each
