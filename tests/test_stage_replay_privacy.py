"""specs/stage-replay-evals privacy and refusal checks on synthetic data only (test-contract.md SC-03, CK-MARK, SC-15, SC-16, SC-23, SC-24, SC-27, SC-28, CK-PRIV). Tests: `marker`, `intake`, `boundary`, `sc28`, `sc23`, `sc15`, `sc27`, `ck_priv`, `sc16`, `sc24`."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

from evals import intake, synthetic
from evals import replay as eval_replay
from evals import report as eval_report
from evals import run as eval_run
from evals.corpus import Corpus
from evals.stages import index as stage_index
from evals.stages import paths
from evals.stages import report as stage_report
from model_server import vision_answer
import stage_replay_fixtures as fx
from test_extraction import receipt_summary

ROOT = Path(__file__).resolve().parents[1]


def bundle_of(path, donor=None, bundle_id="b-synth-1"):
    """A donation bundle with no cases (the refusals come before any case is read); `donor` is its own `donor` field."""
    manifest = {"format": intake.BUNDLE_FORMAT, "bundle_id": bundle_id, "cases": []}
    if donor:
        manifest["donor"] = donor
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest))
    return path


def cli(module, *args):
    return subprocess.run([sys.executable, "-m", module, *map(str, args)], capture_output=True, text=True, cwd=ROOT, timeout=300)


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    """FX-SYN, made by `evals.synthetic.create` alone (no fixture help with the marker)."""
    root = tmp_path_factory.mktemp("syn") / "corpus"
    synthetic.create(root)
    return Corpus(root)


@pytest.fixture
def donated(tmp_path, local_model):
    """FX-DON: an unmarked donated-style corpus."""
    return fx.make_donated(tmp_path / "don", tmp_path / "work", local_model)


# --- SC-03: intake refuses to mix donated and synthetic documents ---------------------------------------------------------------------------------------------

def test_intake_refuses_the_synthetic_corpus_and_the_synthetic_donor(syn, donated, tmp_path):
    bundle = bundle_of(tmp_path / "plain.zip")
    before = fx.tree_of(syn)
    with pytest.raises(ValueError, match="synthetic corpus"):
        intake.add(syn, bundle)
    assert fx.tree_of(syn) == before
    result = cli("evals.intake", "add", syn.root, bundle)  # SC-03.2: the CLI, non-zero exit, nothing written
    assert result.returncode != 0 and "synthetic corpus" in result.stderr
    assert fx.tree_of(syn) == before

    donated_before, manifest = fx.tree_of(donated), donated.manifest()
    with pytest.raises(ValueError, match="donor ID synthetic"):  # SC-03.3: the --donor argument
        intake.add(donated, bundle, donor="synthetic")
    with pytest.raises(ValueError, match="donor ID synthetic"):  # and the bundle's own donor field
        intake.add(donated, bundle_of(tmp_path / "own.zip", donor="synthetic", bundle_id="b-synth-2"))
    assert fx.tree_of(donated) == donated_before
    assert donated.manifest()["bundles"] == manifest["bundles"]


def test_intake_synthetic_create_refuses_a_donated_corpus_and_marks_a_new_one(donated, tmp_path):  # SC-03-V1 and V2
    before = fx.tree_of(donated)
    with pytest.raises(ValueError, match="not a synthetic corpus"):
        synthetic.create(donated.root)
    result = cli("evals.synthetic", donated.root)
    assert result.returncode != 0 and "not a synthetic corpus" in result.stderr
    assert fx.tree_of(donated) == before
    assert "synthetic" not in donated.manifest() and not donated.synthetic

    empty = tmp_path / "empty"
    empty.mkdir()
    synthetic.create(empty)  # V2, the control: an empty folder becomes a marked corpus
    assert Corpus(empty).synthetic and Corpus(empty).manifest()["synthetic"] is True


def test_marker_synthetic_create_twice_is_allowed_on_its_own_corpus(tmp_path):
    synthetic.create(tmp_path / "again")
    synthetic.create(tmp_path / "again")
    assert Corpus(tmp_path / "again").synthetic


# --- CK-MARK: the synthetic marker ----------------------------------------------------------------------------------------------------------------------

def test_marker_is_written_by_synthetic_create_and_not_by_intake_init(syn, tmp_path):
    assert syn.synthetic and syn.manifest()["synthetic"] is True
    assert len(syn.cases(("admitted",), "all")) == 68
    result = cli("evals.intake", "init", tmp_path / "plain")
    assert result.returncode == 0
    assert "synthetic" not in Corpus(tmp_path / "plain").manifest() and not Corpus(tmp_path / "plain").synthetic
    Corpus.create(tmp_path / "other")
    assert not Corpus(tmp_path / "other").synthetic


def test_marker_given_path_is_absolute_and_not_resolved(tmp_path):
    (tmp_path / "real").mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "real")
    corpus = Corpus(link)
    assert corpus.given == link and corpus.root == (tmp_path / "real").resolve()


def test_marker_no_other_code_writes_the_marker_key():
    writers = []
    for path in sorted((ROOT / "evals").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#")[0]
            if re.search(r"[\"']synthetic[\"']\s*:\s*True", code) or re.search(r"""\[["']synthetic["']\]\s*=""", code):
                writers.append(f"{path.relative_to(ROOT).as_posix()}:{number}")
    assert [site.split(":")[0] for site in writers] == ["evals/synthetic.py"]


def test_marker_a_corpus_without_it_is_not_synthetic_even_with_donor_synthetic_cases(syn, tmp_path):  # CK-MARK.3 (= SC-02.5 precondition)
    copy = fx.make_nomark(syn.root, tmp_path / "nomark")
    assert not copy.synthetic and "synthetic" not in copy.manifest()
    assert {case.info.donor for case in copy.cases(("admitted",), "all")} == {"synthetic"}
    with pytest.raises(ValueError, match="not a synthetic corpus"):
        synthetic.create(copy.root)


# --- SC-28 unit level: the placement rule and the artifact writer (FR-36, plan P10) -------------------------------------------------------------------------------

RUN_ID = "20260101T000000000000Z-abcdef"


@pytest.fixture
def repo(tmp_path):
    """A fake checkout with `tests/` and the git-ignored `.runtime/` folders; nothing here touches the real checkout."""
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / ".runtime").mkdir()
    return root


def corpus_at(path, marked):
    corpus = Corpus.create(path)
    return fx.mark_synthetic(corpus) if marked else corpus


def link(path, target):
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")


def judged(corpus, repo_root):
    """(allowed, message): the placement rule on the corpus's own `results/<run id>` folder."""
    try:
        paths.check_placement(corpus, corpus.root / "results" / RUN_ID, repo_root=repo_root)
    except ValueError as exc:
        return False, str(exc)
    return True, ""


def assert_refused(corpus, repo_root, *watched):
    before = [fx.tree(path) for path in watched]
    allowed, message = judged(corpus, repo_root)
    assert not allowed and "inside the repository checkout" in message and ".runtime/" in message
    assert str(repo_root) not in message and str(corpus.root) not in message  # no path in the message
    assert [fx.tree(path) for path in watched] == before  # the check itself writes nothing


@pytest.mark.parametrize("marked", [True, False])
def test_boundary_placement_a_corpus_outside_the_checkout_is_allowed(tmp_path, repo, marked):
    corpus = corpus_at(tmp_path / "corpus", marked)
    assert judged(corpus, repo) == (True, "")
    assert judged(corpus_at(tmp_path / "repo-sibling", marked), repo) == (True, "")  # a sibling whose name starts like the checkout's is not inside it
    assert judged(corpus_at(tmp_path / "repo2", marked), repo) == (True, "")


@pytest.mark.parametrize("marked", [True, False])
def test_boundary_placement_a_checkout_inside_the_corpus_is_not_refused(tmp_path, marked):
    host = corpus_at(tmp_path / "host", marked)
    checkout = host.root / "repo"
    (checkout / ".runtime").mkdir(parents=True)
    assert judged(host, checkout) == (True, "")


def test_boundary_placement_a_marked_corpus_under_runtime_is_allowed(repo):
    corpus = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    assert judged(corpus, repo) == (True, "")
    assert judged(corpus_at(repo / ".runtime" / "deeper" / "still", True), repo) == (True, "")
    paths.check_placement(corpus, corpus.root / "results" / RUN_ID, repo_root=str(repo))  # a string works as well as a Path


def test_boundary_placement_an_unmarked_corpus_under_runtime_is_refused(repo):
    assert_refused(corpus_at(repo / ".runtime" / "donated-corpus", False), repo, repo)


@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize("where", ["tests/corpus", "corpus", "tests/deeper/corpus", ".runtime-not/corpus", ".runtimes"])
def test_boundary_placement_any_other_place_in_the_checkout_is_refused(repo, marked, where):
    assert_refused(corpus_at(repo / where, marked), repo, repo)


def test_boundary_placement_the_checkout_itself_is_refused(repo):
    assert_refused(corpus_at(repo, True), repo, repo)


@pytest.mark.parametrize("marked", [True, False])
def test_boundary_placement_a_symlink_inside_the_checkout_to_an_outside_corpus_is_refused(tmp_path, repo, marked):
    outside = corpus_at(tmp_path / "outside-corpus", marked)
    link(repo / "link-corpus", outside.root)
    for place in (repo / "link-corpus", repo / ".runtime" / "link-corpus"):
        if place.parent != repo:
            link(place, outside.root)
        assert_refused(Corpus(place), repo, repo, outside.root)


def test_boundary_placement_a_symlink_elsewhere_in_the_checkout_to_a_runtime_corpus_is_refused(repo):
    real = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    link(repo / "tests" / "shortcut", real.root)
    assert judged(real, repo) == (True, "")  # reached directly it is fine
    assert_refused(Corpus(repo / "tests" / "shortcut"), repo, repo)  # reached through a link outside `.runtime/` it is not
    link(repo / "top-link", real.root)
    assert_refused(Corpus(repo / "top-link"), repo, repo)


def test_boundary_placement_an_outside_link_to_a_runtime_corpus_is_judged_by_where_it_really_is(tmp_path, repo):
    marked = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    unmarked = corpus_at(repo / ".runtime" / "donated-corpus", False)
    link(tmp_path / "marked-link", marked.root)
    link(tmp_path / "unmarked-link", unmarked.root)
    assert judged(Corpus(tmp_path / "marked-link"), repo) == (True, "")
    assert_refused(Corpus(tmp_path / "unmarked-link"), repo, repo)


def test_boundary_placement_a_runtime_that_is_itself_a_symlink_refuses_every_corpus_below_it(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link(repo / ".runtime", elsewhere)
    corpus = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    assert corpus.root == elsewhere / "synthetic-corpus"
    assert_refused(corpus, repo, repo, elsewhere)
    (repo / "tests").mkdir()
    (repo / ".runtime").unlink()
    link(repo / ".runtime", repo / "tests")  # a link that stays inside the checkout, to somewhere that is not `.runtime/`
    assert_refused(corpus_at(repo / ".runtime" / "synthetic-corpus", True), repo, repo)


def test_boundary_placement_the_run_folder_is_judged_after_its_links_are_resolved(tmp_path, repo):
    corpus = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    (repo / "tests" / "out").mkdir()
    link(corpus.root / "results", repo / "tests" / "out")
    assert_refused(corpus, repo, repo)
    (corpus.root / "results").unlink()
    link(corpus.root / "results", repo / ".runtime" / "elsewhere")  # a marked corpus's results may go to another place under `.runtime/`
    (repo / ".runtime" / "elsewhere").mkdir()
    assert judged(corpus, repo) == (True, "")
    (corpus.root / "results").unlink()
    outside = tmp_path / "outside-results"
    outside.mkdir()
    link(corpus.root / "results", outside)  # and out of the checkout altogether
    assert judged(corpus, repo) == (True, "")


def test_boundary_placement_results_linked_into_the_checkout_from_an_outside_corpus_are_refused(tmp_path, repo):
    for marked in (True, False):
        corpus = corpus_at(tmp_path / f"corpus-{marked}", marked)
        (repo / "tests" / f"out-{marked}").mkdir()
        link(corpus.root / "results", repo / "tests" / f"out-{marked}")
        assert_refused(corpus, repo, repo)
    unmarked = corpus_at(tmp_path / "corpus-runtime", False)
    link(unmarked.root / "results", repo / ".runtime")
    assert_refused(unmarked, repo, repo)  # an unmarked corpus's artifacts never go under `.runtime/` either


def test_boundary_placement_judges_the_default_checkout_when_none_is_given(tmp_path):
    assert paths.repository_root() == str(ROOT) and Path(paths.repository_root()).is_absolute()
    corpus = corpus_at(tmp_path / "corpus", False)
    paths.check_placement(corpus, corpus.root / "results" / RUN_ID)  # outside the real checkout: allowed
    here = Corpus.__new__(Corpus)
    here.given, here.root = ROOT / "tests" / "unmarked", tmp_path
    with pytest.raises(ValueError, match="inside the repository checkout"):
        paths.check_placement(here, tmp_path / "results" / RUN_ID)  # given inside the real checkout: refused on the path alone, before any marker is read


def test_boundary_placement_compares_whole_path_parts():
    assert paths.under("/a/b", "/a/b") and paths.under("/a/b/c/d", "/a/b")
    assert not paths.under("/a/bc", "/a/b") and not paths.under("/a", "/a/b") and not paths.under("a/b", "/a/b")


def test_boundary_writer_refuses_a_stages_symlink_that_leaves_the_run_folder(tmp_path, repo):
    corpus = corpus_at(repo / ".runtime" / "synthetic-corpus", True)
    run_folder = corpus.root / "results" / RUN_ID
    (run_folder / "stages").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link(run_folder / "stages" / paths.enc("synthetic"), outside)
    paths.check_placement(corpus, run_folder, repo_root=repo)  # the run folder is placed fine; the writer is what keeps each write inside it
    result = paths.ArtifactWriter(run_folder).write(f"stages/{paths.enc('synthetic')}/{'0123456789abcdef'}/0/reader/page-1-main.txt", b"private")
    assert (result.status, result.reason) == ("missing", "write_failed")
    assert list(outside.iterdir()) == []
    assert paths.ArtifactWriter(run_folder).write("stages/v-other/x.txt", b"fine").status == "ran"  # another folder in the same run is unaffected


# --- SC-28, capture half: nothing is written outside the run folder (FR-36) --------------------------------------------------------------------------------------

PLACEMENT = "inside the repository checkout"


def silent(_):
    return None


def sub_of(syn, path):
    """FX-SUB as a marked corpus of its own at `path` (outside any fake checkout unless `path` says otherwise)."""
    return fx.make_sub(syn.root, path)


def vision_stubs(server, corpus):
    server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}


def refused_run(corpus, server, repo, *watched, **options):
    """C-REFUSE: the capture run raises the placement ValueError, with no marker or path in its message and no file written under `watched` or the checkout."""
    before = [fx.tree(path) for path in (repo, *watched)]
    with pytest.raises(ValueError, match=PLACEMENT) as refused:
        eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, repo_root=repo, **options)
    assert str(repo) not in str(refused.value) and str(corpus.root) not in str(refused.value) and not fx.markers_in(str(refused.value))
    assert [fx.tree(path) for path in (repo, *watched)] == before


def test_sc28_1_capture_refuses_a_corpus_reached_through_a_link_inside_the_checkout(syn, repo, tmp_path, local_model):
    corpus = sub_of(syn, tmp_path / "outside-corpus")
    link(repo / "link-corpus", corpus.root)
    vision_stubs(local_model, corpus)
    refused_run(Corpus(repo / "link-corpus"), local_model, repo, corpus.root)
    assert not (corpus.root / "results").exists()


def test_sc28_2_capture_writes_nothing_through_a_stage_folder_linked_out_of_the_run_folder(syn, repo, tmp_path, local_model, monkeypatch):
    corpus = sub_of(syn, tmp_path / "corpus")
    case_id = corpus.cases(("admitted",), "all")[0].id  # the scan receipt: one photo case, with a stubbed vision reply
    only = [case_id]
    outside = tmp_path / "outside"
    outside.mkdir()
    local_model["by_schema"] = {"document_transcription": [fx.vision_reply(case_id), fx.vision_reply(case_id)]}
    config = fx.config_for(local_model)
    plain = eval_run.run(fx.make_nomark(corpus.root, tmp_path / "plain"), config, split="all", case_ids=only, network_guard=False, echo=silent)

    def plant():  # called once the run folder exists, before the first case: the case's stage folder becomes a link to `outside`
        [folder] = (corpus.root / "results").iterdir()
        (folder / "stages" / paths.enc("synthetic")).mkdir(parents=True)
        link(folder / "stages" / paths.enc("synthetic") / case_id, outside)
        return "planted"

    monkeypatch.setattr(eval_run, "git_revision", plant)
    said = []
    folder = eval_run.run(corpus, config, split="all", case_ids=only, network_guard=False, echo=said.append, repo_root=repo)
    assert list(outside.iterdir()) == []  # nothing was written through the link
    assert said[-1] == "Stages captured: 1 variant/case/repeat folders, 7 missing (index_write_failed: 7)."  # no index could be written: counted, not hidden
    assert fx.strip_lines((folder / "results.jsonl").read_text()) == fx.strip_lines((plain / "results.jsonl").read_text())  # the grade is as without capture
    assert (folder / "stages" / paths.enc("synthetic") / case_id).is_symlink()


def test_sc28_4_capture_into_a_marked_corpus_under_runtime_succeeds_and_stays_in_its_run_folder(syn, repo, tmp_path, local_model):
    corpus = Corpus(shutil.copytree(syn.root, repo / ".runtime" / "synthetic-corpus", symlinks=True))
    ids = fx.sub_ids(corpus)
    vision_stubs(local_model, fx.make_sub(syn.root, tmp_path / "scratch"))
    before = dict(fx.tree(repo))
    folder = eval_run.run(corpus, fx.config_for(local_model), split="all", case_ids=ids, network_guard=False, echo=silent, repo_root=repo)
    after = dict(fx.tree(repo))
    prefix = f".runtime/synthetic-corpus/results/{folder.name}/"
    assert {path for path in after if path not in before} and all(path.startswith(prefix) for path in after if path not in before)
    assert all(after[path] == digest for path, digest in before.items())  # nothing existing changed
    assert (folder / "stages").is_dir() and len(list((folder / "stages" / "v-synthetic").iterdir())) == len(ids)


def test_sc28_5_capture_refuses_a_marked_corpus_outside_runtime(syn, repo, tmp_path, local_model):
    corpus = Corpus(shutil.copytree(sub_of(syn, tmp_path / "scratch").root, repo / "tests" / "synthetic-corpus", symlinks=True))
    vision_stubs(local_model, corpus)
    refused_run(corpus, local_model, repo)


@pytest.mark.parametrize("where", ["tests/donated-corpus", ".runtime/donated-corpus"])
def test_sc28_6_capture_refuses_a_donated_corpus_anywhere_in_the_checkout(donated, repo, local_model, where):
    corpus = Corpus(shutil.copytree(donated.root, repo / where, symlinks=True))
    local_model["outputs"] = fx.donated_outputs()
    refused_run(corpus, local_model, repo, capture_stages=True)
    assert not (corpus.root / "results").exists()


def test_sc28_7_capture_refuses_a_results_folder_linked_into_the_checkout(syn, repo, tmp_path, local_model):
    corpus = Corpus(shutil.copytree(sub_of(syn, tmp_path / "scratch").root, repo / ".runtime" / "synthetic-corpus", symlinks=True))
    (repo / "tests" / "out").mkdir()
    link(corpus.root / "results", repo / "tests" / "out")
    vision_stubs(local_model, corpus)
    refused_run(corpus, local_model, repo)
    assert list((repo / "tests" / "out").iterdir()) == []


def test_sc28_8_runtime_ignored():
    """The documented location of a synthetic corpus is git-ignored, so step 4's artifacts can never be committed. It reads .gitignore only."""
    try:
        found = subprocess.run(["git", "check-ignore", "-q", ".runtime/synthetic-corpus"], cwd=ROOT, capture_output=True, timeout=60)
    except OSError:
        pytest.skip("git is not available")
    if found.returncode == 128:
        pytest.skip("not a git work tree")
    assert found.returncode == 0


# --- SC-23.1: what a capture run prints on a donated corpus is counts only (FR-31) --------------------------------------------------------------------------------

def test_sc23_1_capture_output_on_a_donated_corpus_is_counts_only(tmp_path, local_model, capsys, monkeypatch):
    corpus = fx.make_donated(tmp_path / fx.MARK_DIRECTORY, tmp_path / "work", local_model)
    marked, markers = fx.seed_marked("donor-a", ["PRIVATE LINE ONE 1.00", "PRIVATE LINE TWO 2.00"])
    config = tmp_path / "models.toml"
    config.write_text(f'[server]\nbase_url = "{local_model["config"].base_url}"\n\n[[candidate]]\nname = "synthetic"\nvision = "synthetic-vision"\n'
                      'reasoning = "synthetic-reasoning"\n', encoding="utf-8")
    monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
    local_model["outputs"] = [vision_answer(marked), *fx.donated_outputs()[1:]]
    said = []
    folder = eval_run.run(corpus, fx.config_for(local_model), network_guard=False, echo=said.append, capture_stages=True)
    case_ids = [case.id for case in corpus.cases(("admitted",), "all")]
    stages = [path for path in (folder / "stages").rglob("*") if path.is_file()]
    assert any(markers[0].encode() in path.read_bytes() for path in stages)  # the control: the marker is in the saved reader artifact
    local_model["outputs"] = [vision_answer(marked), *fx.donated_outputs()[1:]]
    assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config), "--capture-stages"]) == 0
    heard = capsys.readouterr()
    for text in ("\n".join(said), heard.out, heard.err):
        assert not fx.markers_in(text) and "PRIVATE" not in text and fx.MARK_DIRECTORY not in text and str(tmp_path) not in text
        assert not any(case_id in text for case_id in case_ids) and not fx.CASE_ID.search(text)
    assert said[-1].startswith("Stages captured:") and re.fullmatch(r"\[\d+/\d+\] \w+", said[0])
    assert "Stages captured: 1 variant/case/repeat folders" in heard.out and heard.out.splitlines()[-1].startswith("Done. Run ")


def test_sc23_1_capture_output_hides_an_exception_message_from_a_patched_stage(tmp_path, local_model, monkeypatch):
    corpus = fx.make_donated(tmp_path / fx.MARK_DIRECTORY, tmp_path / "work", local_model)
    local_model["outputs"] = fx.donated_outputs()

    def broken(*_):
        raise RuntimeError("PRIVATE-case-patched-1 in " + str(tmp_path))

    monkeypatch.setattr(eval_run, "table_readers", broken)
    said = []
    folder = eval_run.run(corpus, fx.config_for(local_model), network_guard=False, echo=said.append, capture_stages=True)
    assert "\n".join(said).startswith("[1/") and not fx.markers_in("\n".join(said)) and str(tmp_path) not in "\n".join(said)
    [line] = [json.loads(text) for text in (folder / "results.jsonl").read_text().splitlines()]
    assert line["status"] == "error" and line["details"] == {"error": "RuntimeError"}
    [index] = list((folder / "stages").rglob("stages.json"))
    assert not fx.markers_in(index.read_bytes())


# --- SC-28, replay half: a replay writes nothing outside its own run folder (FR-36) -------------------------------------------------------------------------------
# The baseline is captured outside the fake checkout and copied to where each step puts the corpus; a replay calls no model, so none of these needs a server.

@pytest.fixture(scope="module")
def captured(syn, tmp_path_factory, request):
    """A marked corpus of two photo cases with its unpatched capture, outside any fake checkout."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("captured") / "corpus", [case.id for case in fx.photo_cases(syn)][:2])
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
    return corpus, folder.name


def placed_copy(captured, destination):
    corpus = Corpus(shutil.copytree(captured[0].root, destination, symlinks=True))
    return corpus, captured[1]


def replay_of(corpus, baseline, repo, **options):
    return eval_replay.replay(corpus, baseline, "parser", network_guard=False, echo=silent, repo_root=repo, **options)


def refused_replay(corpus, baseline, repo, *watched, **options):
    """C-REFUSE: the replay raises the placement ValueError, with no path in its message, and writes nothing under `watched` or the checkout."""
    before = [fx.tree(path) for path in (repo, *watched)]
    with pytest.raises(ValueError, match=PLACEMENT) as refused:
        replay_of(corpus, baseline, repo, **options)
    assert str(repo) not in str(refused.value) and str(corpus.root) not in str(refused.value) and not fx.markers_in(str(refused.value))
    assert [fx.tree(path) for path in (repo, *watched)] == before


def test_replay_sc28_1_refuses_a_corpus_reached_through_a_link_inside_the_checkout(captured, repo, tmp_path):
    corpus, baseline = placed_copy(captured, tmp_path / "outside-corpus")
    link(repo / "link-corpus", corpus.root)
    refused_replay(Corpus(repo / "link-corpus"), baseline, repo, corpus.root)
    assert len(list((corpus.root / "results").iterdir())) == 1  # only the baseline


def test_replay_sc28_2_writes_nothing_through_a_stage_folder_linked_out_of_the_run_folder(captured, repo, tmp_path, monkeypatch):
    corpus, baseline = placed_copy(captured, tmp_path / "corpus")
    outside = tmp_path / "outside"
    outside.mkdir()
    case_id = fx.photo_cases(corpus)[0].id
    plain = replay_of(corpus, baseline, repo)
    fixed = "20990101T000000000000Z-abcdef"
    monkeypatch.setattr(eval_replay, "new_run_id", lambda: fixed)

    def plant():  # called once the run folder exists, before the first case: the case's stage folder becomes a link to `outside`
        folder = corpus.root / "results" / fixed
        (folder / "stages" / paths.enc("synthetic")).mkdir(parents=True)
        link(folder / "stages" / paths.enc("synthetic") / case_id, outside)
        return "planted"

    monkeypatch.setattr(eval_replay, "git_revision", plant)
    folder = replay_of(corpus, baseline, repo)
    assert list(outside.iterdir()) == []  # nothing was written through the link
    lines = {json.loads(text)["case_id"]: json.loads(text) for text in (folder / "results.jsonl").read_text().splitlines()}
    measured = {json.loads(text)["case_id"]: json.loads(text)["measures"] for text in (folder / "stage-measures.jsonl").read_text().splitlines()}
    assert lines[case_id]["status"] == "not_scored" and measured[case_id] == {"not_comparable": "write_failed"}  # the artifact is missing: write_failed, and no count follows
    other = next(case.id for case in fx.photo_cases(corpus) if case.id != case_id)
    kept = {json.loads(text)["case_id"]: json.loads(text) for text in (plain / "results.jsonl").read_text().splitlines()}
    strip = lambda line: {key: value for key, value in line.items() if key != "run_id"}  # noqa: E731
    assert strip(lines[other]) == strip(kept[other]) and lines[other]["grades"] == kept[other]["grades"]  # the other case is as without the link
    assert (folder / "stages" / paths.enc("synthetic") / case_id).is_symlink()


def test_replay_sc28_4_a_marked_corpus_under_runtime_is_replayed_and_stays_in_its_run_folder(captured, repo):
    corpus, baseline = placed_copy(captured, repo / ".runtime" / "synthetic-corpus")
    before = dict(fx.tree(repo))
    folder = replay_of(corpus, baseline, repo)
    after = dict(fx.tree(repo))
    prefix = f".runtime/synthetic-corpus/results/{folder.name}/"
    assert {path for path in after if path not in before} and all(path.startswith(prefix) for path in after if path not in before)
    assert all(after[path] == digest for path, digest in before.items())  # nothing existing changed, the baseline included
    assert len(list((folder / "stages" / "v-synthetic").iterdir())) == 2


def test_replay_sc28_5_refuses_a_marked_corpus_outside_runtime(captured, repo):
    corpus, baseline = placed_copy(captured, repo / "tests" / "synthetic-corpus")
    refused_replay(corpus, baseline, repo)
    assert len(list((corpus.root / "results").iterdir())) == 1


@pytest.mark.parametrize("where", ["tests/donated-corpus", ".runtime/donated-corpus"])
def test_replay_sc28_6_refuses_a_donated_corpus_anywhere_in_the_checkout(captured, repo, where):
    corpus, baseline = fx.make_nomark(captured[0].root, repo / where), captured[1]  # the same documents, no marker: what a donated corpus looks like to the code
    before = fx.tree(corpus.root)
    refused_replay(corpus, baseline, repo, private=True)
    refused_replay(corpus, baseline, repo, private=True, dry_run=True)
    assert fx.tree(corpus.root) == before and len(list((corpus.root / "results").iterdir())) == 1


def test_replay_sc28_7_refuses_a_results_folder_linked_into_the_checkout(captured, repo, tmp_path):
    corpus, baseline = placed_copy(captured, repo / ".runtime" / "synthetic-corpus")
    (repo / "tests" / "out").mkdir()
    shutil.move(str(corpus.root / "results" / baseline), str(repo / "tests" / "out" / baseline))
    (corpus.root / "results").rmdir()
    link(corpus.root / "results", repo / "tests" / "out")
    before = fx.tree(repo / "tests" / "out")
    refused_replay(corpus, baseline, repo)
    assert fx.tree(repo / "tests" / "out") == before  # nothing new in tests/out


def test_replay_sc28_a_dry_run_in_the_checkout_is_refused_as_well(captured, repo):
    corpus, baseline = placed_copy(captured, repo / "tests" / "synthetic-corpus")
    refused_replay(corpus, baseline, repo, dry_run=True)


# --- SC-23.2 .. .4: the private-run acknowledgement of a replay (FR-31) --------------------------------------------------------------------------------------------

def test_replay_sc23_2_to_4_a_corpus_without_the_marker_needs_the_flag_and_a_marked_one_does_not(captured, tmp_path, capsys, monkeypatch):
    corpus, baseline = placed_copy(captured, tmp_path / "marked")
    plain = fx.make_nomark(corpus.root, tmp_path / "unmarked")
    arguments = ["--corpus", str(corpus.root), "--run", baseline, "--stage", "parser"]
    monkeypatch.setattr(eval_replay, "install_network_guard", lambda: None)
    assert eval_replay.main(arguments) == 0  # (4) the control: a replay on a synthetic corpus needs no flag
    capsys.readouterr()
    before = fx.tree(plain.root)
    arguments = ["--corpus", str(plain.root), "--run", baseline, "--stage", "parser"]
    assert eval_replay.main(arguments) == 1  # (2) refused, and the message names the flag
    heard = capsys.readouterr()
    assert "--private" in heard.err and heard.out == "" and fx.tree(plain.root) == before
    assert eval_replay.main([*arguments, "--private"]) == 0  # (3) with the flag it runs, and says counts only
    heard = capsys.readouterr()
    [made] = [path for path in plain.results() if path.name != baseline]
    assert made.is_dir() and heard.out.splitlines()[-1] == f"Done. Replay run {made.name}."
    for text in (heard.out, heard.err):
        assert not any(case.id in text for case in plain.cases(("admitted",), "all")) and str(tmp_path) not in text and "synthetic" not in text.replace("Done.", "")


# --- SC-15, SC-27, CK-PRIV: what summary.json may hold (FR-25, FR-31, FR-35) ---------------------------------------------------------------------------------------
# One marked FX-SUB corpus (private markers in every reply, the corpus folder name and an exception message raised from a patched stage), captured once, then replayed at
# `parser` and at `reasoning`. Tests that rebuild or edit a run work on a copy.

def silent_echo(_):
    return None


def summary_text(folder):
    return (folder / "summary.json").read_text(encoding="utf-8")


def summary_of(folder):
    return json.loads(summary_text(folder))


def results_of(folder):
    return [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def strings_of(value):
    """Every string of a JSON value, keys and values alike."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings_of(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_of(item)
    elif isinstance(value, str):
        yield value


@pytest.fixture(scope="module")
def marked(syn, tmp_path_factory, monkeypatch_module):
    """FX-SUB under a folder whose name is a private marker: its capture (a replies' marker on every photo line, one text PDF whose table reader raises a marked message), its
    parser replay and its reasoning replay, with what each printed."""
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("sc15") / fx.MARK_DIRECTORY)
    seeded = []
    replies = []
    for case in fx.photo_cases(corpus):
        lines, found = fx.seed_marked(case.id, fx.truth_lines(case.id))
        seeded += found
        replies.append(fx.vision_reply(case.id, lines))
    real = eval_run.table_readers
    raised = fx.marker("raised", "stage", 1)
    calls = []

    def broken(*arguments, **options):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(f"{raised} in {corpus.root}")
        return real(*arguments, **options)

    monkeypatch_module.setattr(eval_run, "table_readers", broken)
    said = {"capture": [], "parser": [], "reasoning": []}
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": replies}
        capture = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=said["capture"].append, capture_stages=True)
    monkeypatch_module.undo()
    parser = eval_replay.replay(corpus, capture, "parser", network_guard=False, echo=said["parser"].append)
    with fx.recording_model() as server:
        config = fx.config_for(server)
        config["candidates"] = [{"name": "r-one", "vision": "", "reasoning": "synthetic-reasoning"}]
        reasoning = eval_replay.replay(corpus, capture, "reasoning", config=config, network_guard=False, echo=said["reasoning"].append)
    return {"corpus": corpus, "capture": capture, "parser": parser, "reasoning": reasoning, "said": said, "seeded": seeded, "raised": raised}


@pytest.fixture(scope="module")
def monkeypatch_module():
    with pytest.MonkeyPatch.context() as patch:
        yield patch


def copy_of(marked_run, root):
    """A copy of the marked corpus (with every run), so a test that edits or rebuilds a run changes nothing another test reads."""
    return Corpus(shutil.copytree(marked_run["corpus"].root, root, symlinks=True))


def counted(value, path=()):
    """(path, int) of every number under `value`, booleans left out."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from counted(item, (*path, key))
    elif isinstance(value, int) and not isinstance(value, bool):
        yield path, value


RUNS = ("capture", "parser", "reasoning")


def test_sc15_fixture_the_markers_are_in_the_artifacts_and_the_patched_stage_raised(marked):
    """The control: the private values are really in the run folders, so their absence from every summary means something."""
    capture = marked["capture"]
    saved = b"".join(path.read_bytes() for path in (capture / "stages").rglob("*") if path.is_file())
    assert any(found.encode() in saved for found in marked["seeded"])
    assert [line["details"] for line in results_of(capture) if line["status"] == "error"] == [{"error": "RuntimeError"}]
    assert {path.name for path in marked["corpus"].results()} == {marked[run].name for run in RUNS}


@pytest.mark.parametrize("run", RUNS)
def test_sc15_1_to_3_a_rebuilt_summary_passes_the_allowlist_and_holds_labels_counts_and_enums_only(marked, tmp_path, run):
    corpus = copy_of(marked, tmp_path / "corpus")
    folder = corpus.root / "results" / marked[run].name
    eval_report.rebuild(corpus, folder)
    data = summary_of(folder)
    assert eval_report.check_summary(data) == data and eval_report.allowed_keys() >= {"stages", "replay", "ab", "stage_versions", "replay_of", "replay_stage", "scorecard"}
    text = summary_text(folder)
    assert not fx.markers_in(text) and not fx.markers_in(text, marked["seeded"] + [marked["raised"]])  # 2: no marker, in UTF-8 or JSON-escaped form
    assert fx.MARK_DIRECTORY not in text and str(tmp_path) not in text and not any(case.id in text for case in corpus.cases(("admitted",), "all"))
    assert not any(line in text for case in corpus.cases(("admitted",), "all") for line in fx.truth_lines(case.id))  # no reply, line or amount of a document
    assert all(not value for candidate in data["candidates"].values() for value in candidate["regressions"].values())  # no case id listed
    hex_text = json.dumps({key: value for key, value in data.items() if key != "git"})
    assert not re.search(r"(?<![0-9a-f])[0-9a-f]{16,}(?![0-9a-f])", fx.RUN_ID.sub("", hex_text))  # no hash-like id but a run id (and the commit label)
    labels = {*eval_report.allowed_keys(), "unlabelled"}
    for found in strings_of({key: value for key, value in data.items() if key != "candidates"}):  # 3: every string is a plain label or an allowlisted key
        assert found in labels or (eval_report.LABEL.fullmatch(found) and not eval_report.PATHLIKE.search(found)), found
    for name, candidate in data["candidates"].items():
        assert eval_report.LABEL.fullmatch(name) and not eval_report.PATHLIKE.search(name)
        for key in ("stages", "replay", "ab", "scorecard"):
            assert all(found in labels for found in strings_of(candidate.get(key, {}))), (key, name)


def test_sc15_3_the_new_keys_of_a_capture_and_of_each_replay(marked, tmp_path):
    corpus = copy_of(marked, tmp_path / "corpus")
    for run in RUNS:
        eval_report.rebuild(corpus, corpus.root / "results" / marked[run].name)
    capture, parser, reasoning = (summary_of(corpus.root / "results" / marked[run].name) for run in RUNS)
    assert "replay_of" not in capture and "replay_stage" not in capture and "stages" in capture["candidates"]["synthetic"]
    assert parser["replay_of"] == marked["capture"].name == reasoning["replay_of"] and (parser["replay_stage"], reasoning["replay_stage"]) == ("parser", "reasoning")
    versions = eval_report.STAGE_VERSION_LABELS | {"unlabelled"}
    assert set(parser["stage_versions"].values()) <= versions and set(reasoning["stage_versions"].values()) <= versions
    assert set(parser["stage_versions"]) <= set(stage_index.STAGES)
    assert set(parser["candidates"]["synthetic"]["ab"]) <= set(stage_index.STAGES) and parser["candidates"]["synthetic"]["ab"]
    for data in (capture, parser, reasoning):
        for candidate in data["candidates"].values():
            for key in ("stages", "replay", "ab", "scorecard"):
                for path, number in counted(candidate.get(key, {})):  # 4: a count cell is 3 or more, or `{"suppressed": true}`; a zero is left out
                    assert number >= eval_report.MIN_CELL, (key, path, number)
            for stage, entry in candidate.get("stages", {}).items():
                assert stage in stage_index.STAGES and set(entry) <= {"ran", "not_run", "missing", "suppressed"}  # a stage with a suppressed cell is `{"suppressed": true}` whole
                assert set(entry.get("not_run", {})) <= set(stage_index.NOT_RUN_REASONS) and set(entry.get("missing", {})) <= set(stage_index.MISSING_REASONS)
            for measures in candidate.get("ab", {}).values():
                for cell in measures.values():
                    assert set(cell) <= {"better", "worse", "same", "not_comparable", "of", "suppressed"}


SUPPRESSED = {"suppressed": True}


def summary_built(marked, status, counts, replayed=True):
    """`eval_report.summary` of the marked parser replay's run with its one candidate's `status` and not-scored `counts` replaced (synthetic values; nothing is read from a corpus
    beyond the marked fixture's own run folder)."""
    folder = marked["parser"]
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    if not replayed:
        manifest.pop("replay_of")  # a plain run's summary: no replay metadata at all (a replay run's summary is known by it, SL-16 R2-2)
    lines = eval_report.read_lines(folder)
    results = {candidate["name"]: eval_report.aggregate([line for line in lines if line["candidate"] == candidate["name"]]) for candidate in manifest["candidates"]}
    name = manifest["candidates"][0]["name"]
    results[name]["status"] = Counter(status)
    unscored = {name: {"incompatible": Counter(counts.get("incompatible", {})), "not_applicable": counts.get("not_applicable", 0), "missing": Counter(counts.get("missing", {}))}}
    data = eval_report.summary(manifest, results, {}, ab=[] if replayed else None, unscored=unscored)
    return eval_report.check_summary(data)["candidates"][next(iter(data["candidates"]))]


def test_sc15_4_a_cell_of_two_is_suppressed_and_its_whole_group_with_it(marked):
    held = {"incompatible": Counter({"parser": 3, "engine": 2}), "not_applicable": 2, "missing": Counter({"original_absent": 2, "not_in_chain": 3})}
    assert stage_report.replay_summary(held, eval_report.count_cell) == SUPPRESSED
    # A replay with a cell of two among its cells: the group is suppressed whole (the 3 beside the 2 is not shown).
    counts = {"incompatible": {"engine": 3}, "missing": {"not_in_chain": 2}}
    candidate = summary_built(marked, {"replayed": 5, "not_scored": 7}, counts)
    assert candidate["replay"] == SUPPRESSED and candidate["status"] == SUPPRESSED  # the replay breaks down `not_scored`: the two are one group
    counts = {"incompatible": {"engine": 4}, "missing": {"not_in_chain": 3}}
    candidate = summary_built(marked, {"replayed": 5, "not_scored": 7}, counts)
    assert candidate["replay"] == {"incompatible": {"engine": 4}, "missing": {"not_in_chain": 3}} and candidate["status"] == {"replayed": 5, "not_scored": 7}
    held = {stage: {"ran": 3, "not_run": Counter({"not_applicable": 2}), "missing": Counter({"original_absent": 3})} for stage in ("parser",)}
    assert eval_report.stage_summary(held) == {"parser": SUPPRESSED}
    held = {"parser": {"ran": 3, "not_run": Counter({"not_applicable": 3}), "missing": Counter({"original_absent": 4})}}
    assert eval_report.stage_summary(held) == {"parser": {"ran": 3, "not_run": {"not_applicable": 3}, "missing": {"original_absent": 4}}}
    rows = [{"stage": "parser", "measure": "rows_split", "verdict": "better", "reason": None}] * 2 + [{"stage": "parser", "measure": "rows_split", "verdict": "same", "reason": None}] * 3
    assert stage_report.ab_summary([{**row, "candidate": "synthetic"} for row in rows], eval_report.count_cell)["parser"]["rows_split"] == SUPPRESSED


def test_sc15_6_complementary_suppression_in_every_new_group_kind(marked):
    shown = lambda kind, better: [{"stage": "parser", "measure": "rows_split", "verdict": kind, "reason": None, "candidate": "synthetic"}] * better  # noqa: E731
    ab = stage_report.ab_summary(shown("better", 1) + shown("same", 3), eval_report.count_cell)  # an A/B measure: better 1, same 3, of 4
    assert ab == {"parser": {"rows_split": SUPPRESSED}}  # no `same`, no `of`
    ab = stage_report.ab_summary(shown("better", 3) + shown("same", 3), eval_report.count_cell)
    assert ab == {"parser": {"rows_split": {"better": 3, "same": 3, "of": 6}}}  # a group with no cell below 3 is shown unchanged
    stage = {"reader": {"ran": 5, "not_run": Counter(), "missing": Counter({"write_failed": 2})}}  # a stage: ran 5 and missing write_failed 2
    assert eval_report.stage_summary(stage) == {"reader": SUPPRESSED}

    def card(measures):
        """The scorecard of one candidate whose lines make exactly `measures` ({(stage, group): {measure: (n, of)}}), one case."""
        line = {"candidate": "synthetic", "case_id": None, "run_index": 0, "measures": {key: {name: {"n": n, "of": total} for name, (n, total) in found.items()} for key, found in measures.items()}}
        return stage_report.scorecard_summary([line], eval_report.count_cell)["synthetic"]
    assert card({("parser", None): {"rows_split": (2, 7), "rows_merged": (4, 9)}}) == {"parser": {"rows_split": SUPPRESSED, "rows_merged": {"n": 4, "of": 9}}}  # a scorecard measure: n 2, of 7
    assert card({("reader", "photo"): {"lines_missing": (2, 7)}}) == {"reader": {"photo": {"lines_missing": SUPPRESSED}}}
    assert card({("shadow", None): {"shadow_wrong": (2, 20), "shadow_right": (15, 20), "not_placed": (3, 20)}}) == {"shadow": SUPPRESSED}  # the whole shadow object
    assert card({("shadow", None): {"shadow_wrong": (3, 20), "shadow_right": (15, 20), "not_placed": (3, 20)}}) == {
        "shadow": {"shadow_wrong": {"n": 3, "of": 20}, "shadow_right": {"n": 15, "of": 20}, "not_placed": {"n": 3, "of": 20}}}
    # In a replay run, the candidate's status and replay are one group.
    candidate = summary_built(marked, {"replayed": 2, "not_scored": 5}, {"missing": {"not_in_chain": 5}})
    assert candidate["status"] == SUPPRESSED and candidate["replay"] == SUPPRESSED
    candidate = summary_built(marked, {"ok": 6, "error": 1}, {})  # a reasoning replay's status: every cell there is a count cell
    assert candidate["status"] == SUPPRESSED and candidate["replay"] == SUPPRESSED
    candidate = summary_built(marked, {"replayed": 4, "not_scored": 3}, {"missing": {"not_in_chain": 3}})
    assert candidate["status"] == {"replayed": 4, "not_scored": 3} and candidate["replay"] == {"missing": {"not_in_chain": 3}}
    # Outside a replay run `replay` alone is the group (via replay_summary), and the pre-existing groups keep the per-cell rule.
    assert stage_report.replay_summary({"incompatible": Counter({"engine": 3}), "not_applicable": 0, "missing": Counter({"not_in_chain": 2})}, eval_report.count_cell) == SUPPRESSED
    plain = summary_built(marked, {"ok": 6, "error": 1}, {}, replayed=False)
    assert plain["status"] == {"ok": 6, "error": 1} and "replay" not in plain
    # `check_summary` rejects a shown new-group object that still holds a suppressed cell.
    base = summary_built(marked, {"replayed": 4, "not_scored": 3}, {"missing": {"not_in_chain": 3}})
    data = {"format": eval_report.SUMMARY_FORMAT, "candidates": {"synthetic": base}}
    for change in ({"stages": {"reader": {"ran": 5, "missing": {"write_failed": SUPPRESSED}}}},
                   {"ab": {"parser": {"rows_split": {"better": SUPPRESSED, "same": 3, "of": 4}}}},
                   {"scorecard": {"parser": {"rows_split": {"n": SUPPRESSED, "of": 7}}}},
                   {"scorecard": {"reader": {"photo": {"lines_missing": {"n": SUPPRESSED, "of": 7}}}}},
                   {"scorecard": {"shadow": {"shadow_wrong": {"n": SUPPRESSED, "of": 20}}}},
                   {"replay": {"missing": {"not_in_chain": SUPPRESSED}}},
                   {"status": {"replayed": SUPPRESSED, "not_scored": 5}}):
        changed = json.loads(json.dumps(data))
        changed["candidates"]["synthetic"].update(change)
        with pytest.raises(ValueError):
            eval_report.check_summary(changed)
    whole = json.loads(json.dumps(data))
    whole["candidates"]["synthetic"].update({"stages": {"reader": SUPPRESSED}, "ab": {"parser": {"rows_split": SUPPRESSED}}, "scorecard": {"shadow": SUPPRESSED}})
    assert eval_report.check_summary(whole) == whole


def test_sl16_r2_2_a_replay_summary_is_known_by_its_own_metadata_and_every_candidate_holds_a_whole_status_replay_group(marked):
    good = summary_of(marked["parser"])
    assert good["replay_of"] and good["replay_stage"] == "parser" and eval_report.check_summary(good) == good
    name = next(iter(good["candidates"]))
    assert "replay" in good["candidates"][name]
    broken = json.loads(json.dumps(good))
    candidate = broken["candidates"][name]
    candidate.pop("replay")
    candidate["status"] = {"replayed": SUPPRESSED, "not_scored": 5}
    with pytest.raises(ValueError):
        eval_report.check_summary(broken)  # the exact leak: the status holds a suppressed cell, `replay` is left out
    candidate["status"] = {"replayed": 4, "not_scored": 3}
    with pytest.raises(ValueError):
        eval_report.check_summary(broken)  # a replay run's candidate always holds `replay`
    candidate["replay"] = {"missing": {"not_in_chain": SUPPRESSED}}
    with pytest.raises(ValueError):
        eval_report.check_summary(broken)  # present, but the group is not suppressed together
    candidate["status"] = candidate["replay"] = SUPPRESSED
    assert eval_report.check_summary(broken) == broken
    plain = json.loads(json.dumps(good))
    for key in ("replay_of", "replay_stage", "stage_versions"):
        plain.pop(key, None)
    plain["candidates"][name].pop("replay")
    plain["candidates"][name]["status"] = {"ok": SUPPRESSED, "error": 4}
    assert eval_report.check_summary(plain) == plain  # outside a replay run nothing of this rule applies


def test_sc15_5_a_summary_with_a_key_or_text_outside_the_allowlist_fails_the_check(marked, tmp_path):
    data = summary_of(marked["parser"])
    assert eval_report.check_summary(data) == data
    name = next(iter(data["candidates"]))
    for change in (lambda found: found.update({"case_text": "x"}),
                   lambda found: found["candidates"][name].update({"ab_extra": {}}),
                   lambda found: found["candidates"][name]["replay"].update({"missing": {"a note": 3}}),
                   lambda found: found["candidates"][name].update({"stages": {"parser": {"ran": "PRIVATE-text"}}}),
                   lambda found: found.update({"replay_of": "C:\\private\\run"}),
                   lambda found: found["stage_versions"].update({"engine": "some free text"}),
                   lambda found: found.update({"replay_stage": "not-a-stage"})):
        changed = json.loads(json.dumps(data))
        change(changed)
        with pytest.raises(ValueError):
            eval_report.check_summary(changed)


# --- SC-27: only plain labels reach the summary (FR-35) -----------------------------------------------------------------------------------------------------------

PATH_ID = "C:\\PRIVATE-PATH\\model x"


def stage_indexes(folder):
    return sorted((folder / "stages").rglob("stages.json"))


def edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_sc27_1_a_path_like_model_id_and_transform_values_never_reach_the_summary_and_unlabelled_stands_in(marked, tmp_path):
    corpus = copy_of(marked, tmp_path / "corpus")
    folder = corpus.root / "results" / marked["capture"].name
    eval_report.rebuild(corpus, folder)
    plain = summary_of(folder)
    assert "unlabelled" not in json.dumps(plain)  # the control: nothing is odd yet

    def odd_index(data):
        data["identity"]["reasoning"] = {"model": PATH_ID, "quantization": "model x"}
        data["versions"]["engine"] = PATH_ID
        data["sampling"]["temperature"] = 123.456
        data["transform"] = [[0.5, 0, 123.456]]

    for path in stage_indexes(folder):
        edit_json(path, odd_index)

    def odd_manifest(data):
        data["candidates"][0]["vision"] = "model x"  # a candidate model id with a space
        data["candidates"][0]["reasoning"] = PATH_ID
        data["candidates"][0]["identity"] = {"vision": {"quantization": "q 4"}, "reasoning": {"quantization": PATH_ID}}

    edit_json(folder / "run.json", odd_manifest)
    eval_report.rebuild(corpus, folder)
    odd = summary_of(folder)
    text = summary_text(folder)
    assert eval_report.check_summary(odd) == odd
    for private in ("PRIVATE-PATH", "model x", "q 4", "123.456", "C:\\\\", PATH_ID):
        assert private not in text
    candidate = odd["candidates"]["synthetic"]
    assert candidate["vision"] == candidate["reasoning"] == "unlabelled" and candidate["quantization"] == {"vision": "unlabelled", "reasoning": "unlabelled"}
    assert {key: value for key, value in candidate.items() if key not in ("vision", "reasoning", "quantization")} == \
        {key: value for key, value in plain["candidates"]["synthetic"].items() if key not in ("vision", "reasoning", "quantization")}  # every count is as before


def test_sc27_1_a_candidate_name_and_a_run_label_that_are_not_plain_become_unlabelled(marked, tmp_path):
    corpus = copy_of(marked, tmp_path / "corpus")
    folder = corpus.root / "results" / marked["capture"].name
    lines = results_of(folder)
    (folder / "results.jsonl").write_text("".join(json.dumps({**line, "candidate": "model x"}) + "\n" for line in lines), encoding="utf-8")

    def odd_manifest(data):
        data["candidates"][0]["name"] = "model x"
        data["git"] = "C:\\PRIVATE-PATH"

    edit_json(folder / "run.json", odd_manifest)
    eval_report.rebuild(corpus, folder)
    data = summary_of(folder)
    assert eval_report.check_summary(data) == data and list(data["candidates"]) == ["unlabelled"] and data["git"] == "unlabelled"
    assert "model x" not in summary_text(folder) and "PRIVATE-PATH" not in summary_text(folder)


def test_sc27_2_sampling_preprocessing_and_transform_values_in_stages_json_change_no_byte_of_the_summary(marked, tmp_path):
    corpus = copy_of(marked, tmp_path / "corpus")
    folder = corpus.root / "results" / marked["capture"].name
    for path in stage_indexes(folder):
        edit_json(path, lambda data: data.update({"transform": [[0.5, 0, 123.456]], "sampling": {"temperature": 123.456, "seed": 7, "schema_enforced": True}}))
    eval_report.rebuild(corpus, folder)
    first = (folder / "summary.json").read_bytes()
    for path in stage_indexes(folder):
        edit_json(path, lambda data: data.update({"transform": "PRIVATE-PATH", "sampling": {"temperature": -1, "seed": "x y", "schema_enforced": "no"}, "preprocessing": [9.9, "q"]}))
    eval_report.rebuild(corpus, folder)
    assert (folder / "summary.json").read_bytes() == first and b"PRIVATE-PATH" not in first and b"123.456" not in first


def test_sc27_a_plain_run_summary_is_unchanged_by_the_label_rule(marked, tmp_path):
    """A run whose labels are plain keeps its summary byte for byte (the rule only replaces what was not a label)."""
    corpus = copy_of(marked, tmp_path / "corpus")
    for run in RUNS:
        folder = corpus.root / "results" / marked[run].name
        before = (folder / "summary.json").read_bytes()
        eval_report.rebuild(corpus, folder)
        assert (folder / "summary.json").read_bytes() == before


# --- CK-PRIV: artifacts stay in the run folder, terminal output holds no marker ---------------------------------------------------------------------------------

def git_status():
    try:
        found = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    except OSError:
        pytest.skip("git is not available")
    if found.returncode != 0:
        pytest.skip("not a git work tree")
    return found.stdout


def test_ck_priv_1_every_new_file_of_a_capture_and_two_replays_is_under_results_and_the_checkout_is_untouched(syn, tmp_path, local_model):
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", [case.id for case in fx.photo_cases(syn)][:2])
    before_tree, before_status = fx.tree_of(corpus), git_status()
    local_model["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
    capture = eval_run.run(corpus, fx.config_for(local_model), split="all", network_guard=False, echo=silent_echo, capture_stages=True)
    parser = eval_replay.replay(corpus, capture, "parser", network_guard=False, echo=silent_echo)
    config = fx.config_for(local_model)
    config["candidates"] = [{"name": "r-one", "vision": "", "reasoning": "synthetic-reasoning"}]
    reasoning = eval_replay.replay(corpus, capture, "reasoning", config=config, network_guard=False, echo=silent_echo)
    new = [path for path, _ in fx.tree_of(corpus) if path not in dict(before_tree)]
    assert new and all(path.startswith("results/") for path in new)
    assert {path.split("/")[1] for path in new} == {capture.name, parser.name, reasoning.name}  # each under its own run folder
    assert [(path, found) for path, found in before_tree if (path, found) not in fx.tree_of(corpus)] == []  # nothing that was there changed
    assert git_status() == before_status


def test_ck_priv_3_the_terminal_output_of_a_capture_and_two_replays_holds_no_marker_path_or_message(marked):
    heard = {run: "\n".join(lines) for run, lines in marked["said"].items()}
    assert all(heard.values())
    for run, text in heard.items():
        assert not fx.markers_in(text) and not fx.markers_in(text, marked["seeded"] + [marked["raised"]]), run
        assert fx.MARK_DIRECTORY not in text and str(marked["corpus"].root) not in text and "PRIVATE" not in text, run
        assert not any(line in text for case in marked["corpus"].cases(("admitted",), "all") for line in fx.truth_lines(case.id)), run


# --- SC-16, SC-24: withdrawal (FR-26, FR-32) -------------------------------------------------------------------------------------------------------------------
# FX-DON (donor-a and donor-b) with a capture (outputs kept), a parser replay and a reasoning replay, all over both donors' cases. Every test works on a copy.

@pytest.fixture(scope="module")
def withdrawing(tmp_path_factory):
    root = tmp_path_factory.mktemp("sc16")
    with fx.recording_model() as server:
        corpus = fx.make_donated(root / "corpus", root / "work", server)
        server["outputs"] = [*fx.donated_outputs(), *fx.donated_outputs()]
        capture = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent_echo, capture_stages=True, keep_outputs=True)
        parser = eval_replay.replay(corpus, capture, "parser", private=True, network_guard=False, echo=silent_echo)
        config = fx.config_for(server)
        config["candidates"] = [{"name": "r-one", "vision": "", "reasoning": "synthetic-reasoning"}]
        server["outputs"] = [*fx.reasoning_outputs(receipt_summary()), *fx.reasoning_outputs(receipt_summary())]
        reasoning = eval_replay.replay(corpus, capture, "reasoning", config=config, private=True, network_guard=False, echo=silent_echo)
    cases = {case.info.donor: case.id for case in corpus.cases(("admitted",), "all")}
    assert set(cases) == {"donor-a", "donor-b"}
    return {"corpus": corpus, "runs": [capture.name, parser.name, reasoning.name], "capture": capture.name, "parser": parser.name, "reasoning": reasoning.name, "cases": cases}


def withdraw_copy(withdrawing, root):
    return Corpus(shutil.copytree(withdrawing["corpus"].root, root, symlinks=True))


def donor_lines(corpus, case_id):
    """{(run, file): the lines of that file about `case_id`} for the three JSON-lines files of every run."""
    found = {}
    for run in corpus.results():
        for name in ("results.jsonl", "outputs.jsonl", "stage-measures.jsonl"):
            if (run / name).is_file():
                found[(run.name, name)] = [text for text in (run / name).read_text(encoding="utf-8").splitlines() if json.loads(text)["case_id"] == case_id]
    return found


def stage_files(corpus, case_id):
    return [(path, found) for path, found in fx.tree_of(corpus) if path.startswith("results/") and case_id in path]


def nothing_of(corpus, case_id):
    """No path under the corpus and no byte of any file under results/ holds the case id."""
    assert not [path for path in corpus.root.rglob("*") if case_id in path.relative_to(corpus.root).as_posix() and "donors" not in path.relative_to(corpus.root).parts[:1]]
    assert not [path for path in (corpus.root / "results").rglob("*") if path.is_file() and case_id.encode() in path.read_bytes()]


class DeleteFails:
    """A `shutil.rmtree` that raises OSError once for the first path holding `fragment`, then deletes as usual."""

    def __init__(self, patch, fragment):
        self.real, self.fragment, self.failed = shutil.rmtree, fragment, False
        patch.setattr(shutil, "rmtree", self)

    def __call__(self, path, *arguments, **options):
        if not self.failed and self.fragment in Path(path).as_posix():
            self.failed = True
            raise OSError("simulated deletion failure")
        return self.real(path, *arguments, **options)


def withdrawn_state(withdrawing, tmp_path, name="reference"):
    corpus = withdraw_copy(withdrawing, tmp_path / name)
    assert intake.withdraw(corpus, "donor-a") == 1
    return corpus


def test_sc16_fixture_both_donors_are_in_every_run_and_the_outputs_were_kept(withdrawing):
    corpus = withdrawing["corpus"]
    for donor, case_id in withdrawing["cases"].items():
        assert stage_files(corpus, case_id)
        lines = donor_lines(corpus, case_id)
        assert all(lines[(run, "results.jsonl")] for run in withdrawing["runs"]), donor
        assert lines[(withdrawing["capture"], "outputs.jsonl")] and lines[(withdrawing["capture"], "stage-measures.jsonl")]
        assert any((corpus.root / "results" / run / "stages").glob(f"*/{case_id}") for run in withdrawing["runs"])


def test_sc16_1_to_3_withdraw_removes_every_artifact_and_line_of_the_donor_and_nothing_of_the_other(withdrawing, tmp_path):
    a, b = withdrawing["cases"]["donor-a"], withdrawing["cases"]["donor-b"]
    before = withdrawing["corpus"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    assert intake.withdraw(corpus, "donor-a") == 1
    nothing_of(corpus, a)  # 1
    assert all(not lines for lines in donor_lines(corpus, a).values())
    assert stage_files(corpus, b) == stage_files(before, b) and donor_lines(corpus, b) == donor_lines(before, b)  # 2
    for run in corpus.results():
        old = json.loads((before.root / "results" / run.name / "summary.json").read_text(encoding="utf-8"))
        new = eval_report.check_summary(json.loads((run / "summary.json").read_text(encoding="utf-8")))
        assert new != old  # the denominators dropped
        again = Corpus(shutil.copytree(corpus.root, tmp_path / f"again-{run.name}", symlinks=True))
        eval_report.rebuild(again, again.root / "results" / run.name)  # the rebuilt reports are what a fresh rebuild writes from the remaining lines
        assert fx.tree(again.root / "results" / run.name) == fx.tree(run)
    manifest = corpus.manifest()  # 3
    assert manifest["withdrawn"] == ["donor-a"] and not manifest.get("pending_withdrawals") and not (corpus.root / "donors" / "donor-a").exists()
    assert (corpus.root / "donors" / "donor-b").is_dir() and [case.id for case in corpus.cases(("admitted",), "all")] == [b]


def test_sc16_v1_a_deletion_that_fails_in_a_replay_run_leaves_the_donor_pending_and_a_retry_ends_as_an_uninterrupted_withdrawal(withdrawing, tmp_path, monkeypatch):
    reference = withdrawn_state(withdrawing, tmp_path)
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    failing = DeleteFails(monkeypatch, f"results/{withdrawing['reasoning']}/stages/")
    with pytest.raises(OSError):
        intake.withdraw(corpus, "donor-a")
    assert failing.failed
    manifest = corpus.manifest()
    assert "donor-a" not in manifest.get("withdrawn", []) and manifest["pending_withdrawals"]["donor-a"]["case_ids"] == [a]
    assert (corpus.root / "donors" / "donor-a").is_dir() and list(corpus.root.glob(f"donors/donor-a/cases/{a}"))  # the donor folder goes last
    monkeypatch.undo()
    assert intake.withdraw(corpus, "donor-a") == 1
    assert fx.tree_of(corpus) == fx.tree_of(reference)


def test_sc16_v1_the_command_exits_non_zero_when_a_deletion_fails_and_zero_on_the_retry(withdrawing, tmp_path, monkeypatch, capsys):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    DeleteFails(monkeypatch, f"results/{withdrawing['reasoning']}/stages/")
    assert intake.main(["withdraw", str(corpus.root), "donor-a"]) == 1
    heard = capsys.readouterr()
    assert heard.err.startswith("error:") and withdrawing["cases"]["donor-a"] not in heard.out + heard.err and str(tmp_path) not in heard.out + heard.err.replace("simulated", "")
    assert "donor-a" in corpus.manifest()["pending_withdrawals"]
    assert intake.main(["withdraw", str(corpus.root), "donor-a"]) == 0
    assert capsys.readouterr().out.startswith("Deleted 1 case(s) of donor-a")


def test_sc16_v2_a_second_withdraw_after_success_changes_nothing(withdrawing, tmp_path):
    corpus = withdrawn_state(withdrawing, tmp_path)
    before = fx.tree_of(corpus)
    assert intake.withdraw(corpus, "donor-a") == 0
    assert fx.tree_of(corpus) == before and corpus.manifest()["withdrawn"] == ["donor-a"]


def test_sc16_v3_a_failure_deleting_the_donor_folder_leaves_every_stage_artifact_gone_and_the_donor_pending(withdrawing, tmp_path, monkeypatch):
    reference = withdrawn_state(withdrawing, tmp_path)
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    failing = DeleteFails(monkeypatch, "donors/donor-a")
    with pytest.raises(OSError):
        intake.withdraw(corpus, "donor-a")
    assert failing.failed
    nothing_of(corpus, a)
    assert all(not lines for lines in donor_lines(corpus, a).values())
    manifest = corpus.manifest()
    assert "donor-a" not in manifest.get("withdrawn", []) and manifest["pending_withdrawals"]["donor-a"]["case_ids"] == [a]
    assert (corpus.root / "donors" / "donor-a").is_dir()
    monkeypatch.undo()
    assert intake.withdraw(corpus, "donor-a") == 1
    assert fx.tree_of(corpus) == fx.tree_of(reference)


def test_sc16_a_retry_uses_the_recorded_case_ids_even_when_the_donors_folders_are_gone(withdrawing, tmp_path):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    manifest = corpus.manifest()
    corpus.save_manifest({**manifest, "pending_withdrawals": {"donor-a": {"case_ids": [a], "started_at": "2026-01-01T00:00:00Z"}}})
    shutil.rmtree(corpus.root / "donors" / "donor-a")
    assert intake.withdraw(corpus, "donor-a") == 1
    nothing_of(corpus, a)
    assert corpus.manifest()["withdrawn"] == ["donor-a"] and not corpus.manifest().get("pending_withdrawals")


def test_sc16_withdrawal_touches_nothing_outside_the_corpus_through_a_link(withdrawing, tmp_path):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    outside = tmp_path / "outside" / "keep"
    outside.mkdir(parents=True)
    (outside / "note.txt").write_text("outside", encoding="utf-8")
    stage = next((corpus.root / "results" / withdrawing["capture"] / "stages").glob(f"*/{a}"))
    shutil.rmtree(stage)
    try:
        stage.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    before = fx.tree(tmp_path / "outside")
    assert intake.withdraw(corpus, "donor-a") == 1
    assert fx.tree(tmp_path / "outside") == before and not stage.is_symlink() and not stage.exists()


def test_sc08_5_and_8_end_to_end_a_replay_is_refused_while_a_withdrawal_is_pending_and_after_it_leaves_stages_of_a_gone_case(withdrawing, tmp_path, monkeypatch):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    baseline = corpus.root / "results" / withdrawing["capture"]
    DeleteFails(monkeypatch, f"results/{withdrawing['capture']}/stages/")  # the baseline's own stage folders of the donor are still there
    with pytest.raises(OSError):
        intake.withdraw(corpus, "donor-a")
    monkeypatch.undo()
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="withdraw") as refused:  # .8: a withdrawal is pending
        eval_replay.replay(corpus, baseline, "parser", private=True, network_guard=False, echo=silent_echo)
    assert withdrawing["cases"]["donor-a"] not in str(refused.value) and str(corpus.root) not in str(refused.value) and fx.tree_of(corpus) == before
    assert intake.withdraw(corpus, "donor-a") == 1  # the retry completes; the baseline holds only the other donor now
    made = eval_replay.replay(corpus, baseline, "parser", private=True, network_guard=False, echo=silent_echo)
    assert [json.loads(text)["donor"] for text in (made / "results.jsonl").read_text(encoding="utf-8").splitlines()] == ["donor-b"]
    nothing_of(corpus, withdrawing["cases"]["donor-a"])
    reference = withdraw_copy(withdrawing, tmp_path / "left-over")  # .5: stage folders of a case that is no longer in the corpus (built by hand)
    shutil.rmtree(reference.root / "donors" / "donor-a")
    reference.save_manifest({**reference.manifest(), "withdrawn": ["donor-a"]})
    before = fx.tree_of(reference)
    with pytest.raises(ValueError, match="withdraw") as refused:
        eval_replay.replay(reference, reference.root / "results" / withdrawing["capture"], "parser", private=True, network_guard=False, echo=silent_echo)
    assert withdrawing["cases"]["donor-a"] not in str(refused.value) and fx.tree_of(reference) == before


# SC-24: the clock. `started_at` is written relative to now; the exact hour patches `intake.now`.

STAMP = "%Y-%m-%dT%H:%M:%SZ"


def unfinished(corpus, run, minutes, finished=False):
    path = corpus.root / "results" / run / "run.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["started_at"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(STAMP)
    manifest["finished_at"] = manifest["started_at"] if finished else None
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def test_sc24_1_a_run_unfinished_for_59_minutes_makes_withdraw_refuse_and_change_nothing(withdrawing, tmp_path, capsys):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    unfinished(corpus, withdrawing["capture"], 59)
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="not finished") as refused:
        intake.withdraw(corpus, "donor-a")
    assert not fx.markers_in(str(refused.value)) and not fx.CASE_ID.search(str(refused.value)) and str(tmp_path) not in str(refused.value)
    assert fx.tree_of(corpus) == before and "pending_withdrawals" not in corpus.manifest() and "donor-a" not in corpus.manifest()["withdrawn"]
    assert intake.main(["withdraw", str(corpus.root), "donor-a"]) == 1
    assert capsys.readouterr().err.startswith("error:") and fx.tree_of(corpus) == before


def test_sc24_1_an_unfinished_replay_run_blocks_withdrawal_too(withdrawing, tmp_path):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    unfinished(corpus, withdrawing["parser"], 5)
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="not finished"):
        intake.withdraw(corpus, "donor-a")
    assert fx.tree_of(corpus) == before


def test_sc24_2_exactly_60_minutes_proceeds_and_covers_that_runs_folders_and_lines(withdrawing, tmp_path, monkeypatch):
    reference = withdrawn_state(withdrawing, tmp_path)
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    path = unfinished(corpus, withdrawing["capture"], 60)
    began = datetime.strptime(json.loads(path.read_text(encoding="utf-8"))["started_at"], STAMP).replace(tzinfo=timezone.utc)
    monkeypatch.setattr(intake, "now", lambda: began + timedelta(hours=1))
    before = fx.tree_of(corpus)
    assert intake.withdraw(corpus, "donor-a") == 1
    a = withdrawing["cases"]["donor-a"]
    nothing_of(corpus, a)
    assert fx.tree_of(corpus) != before and corpus.manifest()["withdrawn"] == ["donor-a"]
    assert stage_files(corpus, withdrawing["cases"]["donor-b"]) == stage_files(reference, withdrawing["cases"]["donor-b"])


def test_sc24_2_one_second_short_of_the_hour_still_refuses(withdrawing, tmp_path, monkeypatch):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    path = unfinished(corpus, withdrawing["capture"], 60)
    began = datetime.strptime(json.loads(path.read_text(encoding="utf-8"))["started_at"], STAMP).replace(tzinfo=timezone.utc)
    monkeypatch.setattr(intake, "now", lambda: began + timedelta(hours=1) - timedelta(seconds=1))
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="not finished"):
        intake.withdraw(corpus, "donor-a")
    assert fx.tree_of(corpus) == before


def test_sc24_3_an_unfinished_run_61_minutes_old_is_abandoned_and_withdrawal_proceeds(withdrawing, tmp_path):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    unfinished(corpus, withdrawing["capture"], 61)
    assert intake.withdraw(corpus, "donor-a") == 1
    nothing_of(corpus, withdrawing["cases"]["donor-a"])
    assert corpus.manifest()["withdrawn"] == ["donor-a"]


def test_sc24_4_a_finished_run_that_began_a_minute_ago_does_not_block(withdrawing, tmp_path):
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    unfinished(corpus, withdrawing["capture"], 1, finished=True)
    assert intake.withdraw(corpus, "donor-a") == 1
    nothing_of(corpus, withdrawing["cases"]["donor-a"])


# --- SL-13 (code review round 1): withdrawal through links, a donor added while pending, errors on a donated corpus (FR-26, FR-31, FR-36) ---------------------------------

def link_to(path, target):
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")


def refused_withdrawal(corpus, tmp_path, outside_before, a):
    """The withdrawal fails with a message holding no case id and no path, leaves the donor pending and not withdrawn, and touches nothing outside the corpus."""
    with pytest.raises(ValueError) as refused:
        intake.withdraw(corpus, "donor-a")
    text = str(refused.value)
    assert a not in text and str(tmp_path) not in text and not fx.CASE_ID.search(text)
    manifest = corpus.manifest()
    assert "donor-a" not in manifest.get("withdrawn", []) and manifest["pending_withdrawals"]["donor-a"]["case_ids"] == [a]
    assert (corpus.root / "donors" / "donor-a").is_dir()
    assert fx.tree(tmp_path / "outside") == outside_before


def test_sl13_f2_a_results_folder_that_is_a_link_is_resolved_once_and_withdrawn_from(withdrawing, tmp_path):
    a, b = withdrawing["cases"]["donor-a"], withdrawing["cases"]["donor-b"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    (tmp_path / "outside" / "neighbour").mkdir(parents=True)
    (tmp_path / "outside" / "neighbour" / "note.txt").write_text(a, encoding="utf-8")  # holds the case id, but is no run: never touched
    shutil.move(str(corpus.root / "results"), str(tmp_path / "outside" / "results"))
    link_to(corpus.root / "results", tmp_path / "outside" / "results")
    before = fx.tree(tmp_path / "outside" / "neighbour")
    assert intake.withdraw(corpus, "donor-a") == 1
    assert fx.tree(tmp_path / "outside" / "neighbour") == before
    external = tmp_path / "outside" / "results"
    assert not [path for path in external.rglob("*") if a in path.relative_to(external).as_posix()]
    assert not [path for path in external.rglob("*") if path.is_file() and a.encode() in path.read_bytes()]
    assert any(b in path.relative_to(external).as_posix() for path in external.rglob("*"))  # the other donor's artifacts stay
    manifest = corpus.manifest()
    assert manifest["withdrawn"] == ["donor-a"] and not manifest.get("pending_withdrawals") and not (corpus.root / "donors" / "donor-a").exists()


def test_sl13_f2_a_results_link_that_placement_refuses_fails_with_the_donor_pending(withdrawing, tmp_path, monkeypatch):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    (tmp_path / "outside").mkdir()
    shutil.move(str(corpus.root / "results"), str(tmp_path / "outside" / "results"))
    link_to(corpus.root / "results", tmp_path / "outside" / "results")

    def refuse(*_):
        raise ValueError("inside the checkout")
    monkeypatch.setattr(intake, "check_placement", refuse)
    refused_withdrawal(corpus, tmp_path, fx.tree(tmp_path / "outside"), a)


@pytest.mark.parametrize("where", ["run", "stages", "variant"])
def test_sl13_f2_a_linked_run_stages_or_variant_folder_fails_with_the_donor_pending_and_a_retry_completes(withdrawing, tmp_path, where):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    run = corpus.root / "results" / withdrawing["capture"]
    path = {"run": run, "stages": run / "stages", "variant": next((run / "stages").glob("v-*"))}[where]
    (tmp_path / "outside").mkdir()
    moved = tmp_path / "outside" / "moved"
    shutil.move(str(path), str(moved))
    link_to(path, moved)
    refused_withdrawal(corpus, tmp_path, fx.tree(tmp_path / "outside"), a)
    path.unlink()  # the link is replaced by the folder itself
    shutil.move(str(moved), str(path))
    assert intake.withdraw(corpus, "donor-a") == 1
    nothing_of(corpus, a)
    assert corpus.manifest()["withdrawn"] == ["donor-a"] and not corpus.manifest().get("pending_withdrawals")


def test_sl13_f4_a_donor_with_a_pending_withdrawal_is_not_added_to(withdrawing, tmp_path, monkeypatch):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    DeleteFails(monkeypatch, "donors/donor-a")
    with pytest.raises(OSError):
        intake.withdraw(corpus, "donor-a")
    monkeypatch.undo()
    bundle = bundle_of(tmp_path / "again.zip", donor="donor-a", bundle_id="b-again")
    before = fx.tree_of(corpus)
    with pytest.raises(ValueError, match="withdraw") as refused:
        intake.add(corpus, bundle)
    assert a not in str(refused.value) and fx.tree_of(corpus) == before and "b-again" not in corpus.manifest()["bundles"]
    assert intake.withdraw(corpus, "donor-a") == 1


def test_sl13_f4_a_case_created_while_the_withdrawal_is_pending_is_removed_by_the_retry(withdrawing, tmp_path, monkeypatch):
    a = withdrawing["cases"]["donor-a"]
    corpus = withdraw_copy(withdrawing, tmp_path / "corpus")
    DeleteFails(monkeypatch, "donors/donor-a")
    with pytest.raises(OSError):
        intake.withdraw(corpus, "donor-a")
    monkeypatch.undo()
    late = "0123456789abcdef"  # what an `add` that raced the pending withdrawal would have left: a case folder, stage folders and result lines
    folder = corpus.root / "donors" / "donor-a" / "cases"
    shutil.copytree(folder / a, folder / late)
    info = json.loads((folder / late / "case.json").read_text(encoding="utf-8"))
    (folder / late / "case.json").write_text(json.dumps({**info, "case_id": late}), encoding="utf-8")
    run = corpus.root / "results" / withdrawing["capture"]
    variant = next((run / "stages").glob("v-*"))
    (variant / late / "0").mkdir(parents=True)
    (variant / late / "0" / "kept.txt").write_text("late", encoding="utf-8")
    with open(run / "results.jsonl", "a", encoding="utf-8") as lines:
        lines.write(json.dumps({"run_id": run.name, "candidate": "synthetic", "run_index": 0, "case_id": late, "donor": "donor-a"}) + "\n")
    assert corpus.manifest()["pending_withdrawals"]["donor-a"]["case_ids"] == [a]
    assert intake.withdraw(corpus, "donor-a") == 2
    nothing_of(corpus, late)
    nothing_of(corpus, a)
    assert not any(json.loads(text)["case_id"] == late for text in (run / "results.jsonl").read_text(encoding="utf-8").splitlines())
    manifest = corpus.manifest()
    assert manifest["withdrawn"] == ["donor-a"] and not manifest.get("pending_withdrawals")


def donated_with_tuned_test_case(tmp_path, local_model):
    corpus = fx.make_donated(tmp_path / fx.MARK_DIRECTORY, tmp_path / "work", local_model)
    [case] = [case for case in corpus.cases(("admitted",), "test")]
    case.info.used_for_tuning = True
    case.save()
    config = tmp_path / "models.toml"
    config.write_text(f'[server]\nbase_url = "{local_model["config"].base_url}"\n\n[[candidate]]\nname = "synthetic"\nvision = "synthetic-vision"\n'
                      'reasoning = "synthetic-reasoning"\n', encoding="utf-8")
    return corpus, case, config


def test_sl13_f6_a_tuned_refusal_on_a_donated_corpus_with_capture_stages_gives_a_count_and_no_case_id(tmp_path, local_model, capsys, monkeypatch):
    monkeypatch.setattr(eval_run, "install_network_guard", lambda: None)
    corpus, case, config = donated_with_tuned_test_case(tmp_path, local_model)
    before = fx.tree_of(corpus)
    assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config), "--capture-stages"]) == 1
    heard = capsys.readouterr()
    assert "1 of them" in heard.err and heard.out == ""
    for text in (heard.out, heard.err):
        assert case.id not in text and not fx.CASE_ID.search(text) and fx.MARK_DIRECTORY not in text and str(tmp_path) not in text
    assert fx.tree_of(corpus) == before
    assert eval_run.main(["--corpus", str(corpus.root), "--config", str(config)]) == 1  # a plain run keeps today's output (SC-19)
    assert case.id in capsys.readouterr().err


@pytest.mark.parametrize("error", [ValueError, OSError])
def test_sl13_f6_an_error_of_a_run_on_a_donated_corpus_prints_a_fixed_message_and_a_plain_run_prints_the_exception(tmp_path, local_model, capsys, monkeypatch, error):
    corpus, case, config = donated_with_tuned_test_case(tmp_path, local_model)
    secret = f"{fx.marker(case.id, 'error')} at {corpus.root}"

    def broken(*_args, **_kwargs):
        raise error(secret)
    monkeypatch.setattr(eval_run, "run", broken)
    arguments = ["--corpus", str(corpus.root), "--config", str(config)]
    assert eval_run.main([*arguments, "--capture-stages"]) == 1
    heard = capsys.readouterr()
    assert heard.err.startswith("error: ") and heard.out == ""
    for text in (heard.out, heard.err):
        assert not fx.markers_in(text) and case.id not in text and str(tmp_path) not in text and fx.MARK_DIRECTORY not in text
    assert eval_run.main(arguments) == 1
    assert secret in capsys.readouterr().err


@pytest.mark.parametrize("error", [ValueError, OSError, eval_replay.GuardError])
def test_sl13_f6_an_error_of_a_replay_on_a_donated_corpus_prints_a_fixed_message_and_a_marked_corpus_prints_the_exception(tmp_path, local_model, capsys, monkeypatch, error, syn):
    corpus, case, _config = donated_with_tuned_test_case(tmp_path, local_model)
    secret = f"{fx.marker(case.id, 'error')} at {corpus.root}"

    def broken(*_args, **_kwargs):
        raise error(secret)
    monkeypatch.setattr(eval_replay, "replay", broken)
    assert eval_replay.main(["--corpus", str(corpus.root), "--run", "x", "--stage", "parser", "--private"]) == 1
    heard = capsys.readouterr()
    assert heard.err.startswith("error: ") and heard.out == ""
    for text in (heard.out, heard.err):
        assert not fx.markers_in(text) and case.id not in text and str(tmp_path) not in text and fx.MARK_DIRECTORY not in text
    assert eval_replay.main(["--corpus", str(syn.root), "--run", "x", "--stage", "parser"]) == 1
    assert secret in capsys.readouterr().err


def test_sl13_f6_a_replay_refusal_that_holds_only_fixed_words_is_still_printed_on_a_donated_corpus(tmp_path, local_model, capsys):
    corpus, case, _config = donated_with_tuned_test_case(tmp_path, local_model)
    assert eval_replay.main(["--corpus", str(corpus.root), "--run", "x", "--stage", "parser"]) == 1
    heard = capsys.readouterr()
    assert "That folder is not an evals run: it has no readable run.json." in heard.err and str(tmp_path) not in heard.err and case.id not in heard.err
