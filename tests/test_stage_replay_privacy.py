"""specs/stage-replay-evals privacy and refusal checks on synthetic data only (test-contract.md SC-03, CK-MARK, SC-23, SC-28). Tests: `marker`, `intake`, `boundary`, `sc28`, `sc23`."""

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
from evals import run as eval_run
from evals.corpus import Corpus
from evals.stages import paths
from model_server import vision_answer
import stage_replay_fixtures as fx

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
