"""specs/stage-replay-evals privacy and refusal checks on synthetic data only (test-contract.md SC-03, CK-MARK, SC-28). Tests: `marker`, `intake`, `boundary`."""

import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

import pytest

from evals import intake, synthetic
from evals.corpus import Corpus
from evals.stages import paths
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
