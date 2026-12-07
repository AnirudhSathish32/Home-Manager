"""specs/stage-replay-evals measures against truth, on synthetic data only (test-contract.md SC-10, CK-TRUTH). This slice: `truth`."""

import hashlib
import json
from pathlib import Path

import pytest

from evals import synthetic
from evals.corpus import Corpus
from evals.stages import truth as truth_module
import stage_replay_fixtures as fx

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "tests" / "stage_replay_data" / "truth" / "text_pdf_mismatches.json"


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    root = tmp_path_factory.mktemp("syn") / "corpus"
    synthetic.create(root)
    return Corpus(root)


@pytest.fixture(scope="module")
def documents():
    return fx.documents_by_case()


def expected_pages(document):
    if document["layout"]:
        return [truth_module.printed_lines(page) for page in document["layout"]]
    return synthetic.pages(document) if document["source"] != "png" else [document["lines"]]


# --- SC-10.1: every case has a truth file, nothing else changed -----------------------------------------------------------------------------------------------

def test_truth_every_case_has_a_truth_file_and_the_ids_are_the_documents(syn, documents):
    cases = syn.cases(("admitted",), "all")
    assert len(cases) == 68 and {case.id for case in cases} == set(documents)
    for case in cases:
        assert (case.folder / "truth.json").is_file()
        assert truth_module.read_truth(case)["schema"] == "home-manager-truth/1"


def test_truth_files_change_no_other_byte_of_the_corpus(syn):
    """CK-TRUTH.1: the case ids, answers and PDF originals equal what the pins of CH-4 record (the pins themselves are tests/stage_replay_data/ch/ch4.json)."""
    ch4 = json.loads((ROOT / "tests" / "stage_replay_data" / "ch" / "ch4.json").read_text(encoding="utf-8"))
    assert sorted(case.id for case in syn.cases(("admitted",), "all")) == sorted(ch4["case_ids"])
    for case_id, files in ch4["files"].items():
        folder = syn.case(case_id).folder
        for name, digest in files.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest, (case_id, name)


# --- SC-10.2: truth content -----------------------------------------------------------------------------------------------------------------------------------

def test_truth_lines_are_the_printed_lines_in_order_per_page(syn, documents):
    for case in syn.cases(("admitted",), "all"):
        document = documents[case.id]
        truth = truth_module.read_truth(case)
        assert [[line["text"] for line in page["lines"]] for page in truth["pages"]] == expected_pages(document), case.id


def test_truth_a_layout_pdf_prints_its_items_grouped_by_baseline():
    page = {"items": [(300, 708, "Withdrawals/"), (72, 708, "Deposits/"), (72, 696, "Date"), (300, 696, "Transaction")]}
    assert truth_module.printed_lines(page) == ["Deposits/ Withdrawals/", "Date Transaction"]


def test_truth_amounts_cells_and_boxes_are_present_only_where_the_generator_knows_them(syn, documents):
    seen = {"known": 0, "unknown": 0}
    for case in syn.cases(("admitted",), "all"):
        truth = truth_module.read_truth(case)
        document = documents[case.id]
        assert truth["boxes"] == ("known" if document["source"] == "png" and not document["faded"] else "unknown"), case.id
        seen[truth["boxes"]] += 1
        for page in truth["pages"]:
            rows = truth_module.expected_rows(page)
            assert len(rows) == len(page["lines"])
            for line, row in zip(page["lines"], rows):
                assert row["cells"] == [{"text": line["text"]}] and row["amounts"] == line["amounts"] and row["align"] is None
                if truth["boxes"] == "unknown":
                    assert line["box"] is None
                else:
                    x0, y0, x1, y1 = line["box"]
                    assert 0 <= x0 < x1 and 0 <= y0 < y1 and truth_module.known_boxes(page) is not None
    assert seen["known"] > 0 and seen["unknown"] > 0


def test_truth_amounts_are_signed_minor_units_with_two_decimals(syn):
    case = next(case for case in syn.cases(("admitted",), "all") if case.info.document_type == "receipt" and case.original.suffix == ".png")
    amounts = [amount for page in truth_module.read_truth(case)["pages"] for line in page["lines"] for amount in line["amounts"]]
    assert amounts and all(isinstance(amount, int) for amount in amounts)
    page = truth_module.truth_page(1, ["MILK 4.50", "REFUND -1.25", "JPY 1200"])
    assert [line["amounts"] for line in page["lines"]] == [[450], [-125], []]


def test_truth_read_refuses_an_unknown_format(tmp_path):
    (tmp_path / "truth.json").write_text(json.dumps({"schema": "other/1", "boxes": "unknown", "pages": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="Unknown truth file format"):
        truth_module.read_truth(tmp_path)
    (tmp_path / "truth.json").write_text(json.dumps({"schema": "home-manager-truth/1", "boxes": "unknown", "pages": [{"page": 2, "lines": []}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="out of order"):
        truth_module.read_truth(tmp_path)


def test_truth_is_deterministic_and_leaves_the_generators_random_draws_alone(tmp_path, syn):
    again = tmp_path / "again"
    synthetic.create(again)
    for case in syn.cases(("admitted",), "all"):
        mine = Corpus(again).case(case.id)
        for name in ("truth.json", "answers.json", case.original.name):
            if name == "original.png":  # a picture's bytes depend on the platform's font, not on the run
                continue
            assert (case.folder / name).read_bytes() == (mine.folder / name).read_bytes(), (case.id, name)


# --- CK-TRUTH.2 -----------------------------------------------------------------------------------------------------------------------------------------------

def test_truth_receipt_layout_task_cases_are_not_in_the_documents_corpus(syn):
    assert not list(syn.root.rglob("receipt_layout*"))
    assert all(truth_file.parent.parent.name == "cases" for truth_file in syn.root.rglob("truth.json"))


# --- P6: where the text layer differs from truth (a report, pinned) -------------------------------------------------------------------------------------------

def test_truth_text_layer_mismatches_equal_the_pinned_set(syn):
    pinned = json.loads(PIN.read_text(encoding="utf-8"))
    assert pinned == {"f2ecd79187d36774": {"1": {"missing": 2, "extra": 7, "out_of_order": 0, "split": 0, "merged": 0}}}
    assert truth_module.text_layer_mismatches(syn) == pinned


def test_truth_text_layer_mismatches_lists_a_page_even_when_its_counts_are_zero(syn, tmp_path):
    corpus = Corpus.create(tmp_path / "one")
    case = next(case for case in syn.cases(("admitted",), "all") if case.original.suffix == ".pdf" and case.id != "f2ecd79187d36774")
    fx.copy_case(syn, case.id, corpus)
    fx.mark_synthetic(corpus)
    assert truth_module.text_layer_mismatches(corpus) == {}
    truth_path = corpus.case(case.id).folder / "truth.json"
    value = json.loads(truth_path.read_text(encoding="utf-8"))
    value["pages"][0]["lines"][0]["text"] += " "  # whitespace only: the lines differ, the graders count nothing
    truth_path.write_text(json.dumps(value), encoding="utf-8")
    assert truth_module.text_layer_mismatches(corpus) == {case.id: {"1": dict.fromkeys(truth_module.MISMATCH_COUNTS, 0)}}
