"""specs/stage-replay-evals replay-side checks on synthetic data only. Tests so far: `sc25` (the dry-run disk estimate; the capture half here, the replay half with the replay itself)."""

from fractions import Fraction
import json
import re
import shutil

import pytest

from evals import run as eval_run
from evals.stages import estimate
from evals.stages import index as stage_index
import stage_replay_fixtures as fx

STAGES = stage_index.STAGES


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return fx.make_synthetic(tmp_path_factory.mktemp("syn") / "corpus")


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
