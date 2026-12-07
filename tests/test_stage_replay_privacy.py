"""specs/stage-replay-evals privacy and refusal checks on synthetic data only (test-contract.md SC-03, CK-MARK). This slice: `marker` and `intake`."""

import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

import pytest

from evals import intake, synthetic
from evals.corpus import Corpus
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
