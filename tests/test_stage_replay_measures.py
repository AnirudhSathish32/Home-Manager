"""specs/stage-replay-evals measures against truth, on synthetic data only (test-contract.md SC-09, SC-10, CK-TRUTH). Tests: `truth`, `sc09` (parser fidelity on committed
fixtures), `sc10` (the per-stage scorecard of a capture run), `vision_candidates` (SC-06-V3), `sc11_capture` .. `sc14`, `sc11_replay` and `sc13` (known-good
inputs, FR-20)."""

import copy
import hashlib
import http.client
import json
from pathlib import Path
import re
import shutil

from PIL import Image, ImageDraw
import pytest

from evals import replay as eval_replay
from evals import report as eval_report
from evals import run as eval_run
from evals import synthetic
from evals.corpus import Corpus, write_json
from evals.layout_grading import grade_reading
from evals.stages import capture as capture_module
from evals.stages import measures as measures_module
from evals.stages import report as stage_report
from evals.stages import seed as seed_module
from evals.stages import truth as truth_module
from evals.stages.measures import Artifacts, case_measures, norm
from evals.stages.paths import enc
from home_manager.core.answers import Answers
from home_manager.documents import layout_context, page_converters, pdf_reader, table_engine
from home_manager.documents.format_parsers import FORMAT_PARSERS, ImageFrame, parse_reply
from home_manager.documents.format_parsers import FORMAT_PARSERS as REAL_PARSERS
from home_manager.documents.receipt_schema import TextLine
from home_manager.library.storage import digest_file
from model_server import vision_answer
import reading_stages_fixtures as rsf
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


# --- SC-09: parser fidelity on committed raw-reply fixtures ---------------------------------------------------------------------------------------------------

FIDELITY = ROOT / "tests" / "stage_replay_data" / "fidelity"
FIXTURES = sorted(FIDELITY.rglob("*.json"))
CAUSAL = re.compile(r"caused|cause|root cause|because of|due to|attributed", re.IGNORECASE)


def load_fixture(path):
    return json.loads(path.read_text(encoding="utf-8"))


def score(fixture):
    """The fidelity measures of a fixture: its stated parse when it has one (a planted defect), else what the current parser makes of the reply."""
    parsed = fixture.get("parsed") or parse_reply(fixture["format"], fixture["attempt"], fixture["reply"])
    frame = fixture["frame"]
    used = ImageFrame.of(frame["size"], frame["clockwise_rotation"], frame["scale"], tuple(frame["offset"])) if frame else None
    wanted = tuple(fixture["expected_to_preview"]) if fixture["expected_to_preview"] else None
    return measures_module.fidelity(fixture["reply"], fixture["attempt"], fixture["format"], parsed, used, wanted)


def counts_of(found):
    return {name: value["n"] if isinstance(value, dict) else value for name, value in found.items()}


def test_sc09_every_parser_has_a_good_fixture_and_a_defect_fixture():
    for parser in FORMAT_PARSERS:
        names = [path.stem for path in (FIDELITY / parser).glob("*.json")]
        assert any(name.startswith("good") for name in names), parser
        assert any(name.startswith("planted") or name == "newline_in_a_line" for name in names), parser
    spans = {path.stem for path in (FIDELITY / "spans").glob("*.json")}
    assert {"good_rotation_90", "good_rotation_180", "good_scale_and_offset"} <= spans


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: f"{path.parent.name}-{path.stem}")
def test_sc09_each_fixture_scores_the_counts_it_states(path):
    """SC-09.1 and .2: a known-good fixture scores zero in every measure; a defect fixture the exact count its file states, written from the planted defect."""
    fixture = load_fixture(path)
    found = score(fixture)
    assert set(found) == set(measures_module.FIDELITY_MEASURES)
    assert counts_of(found) == fixture["expected"]
    if path.stem.startswith("good"):
        assert all(value in (0, "unsupported") for value in fixture["expected"].values())


@pytest.mark.parametrize("path", [path for path in FIXTURES if path.parent.name == "spans" and path.stem.startswith("good")], ids=lambda path: path.stem)
def test_sc09_the_stated_frames_are_the_ones_the_app_builds(path):
    """The fixture's hand-computed frame equals `ImageFrame.of` for its rotation, scale and offset, so a box transform error is the parser's, not the fixture's."""
    fixture = load_fixture(path)
    frame = fixture["frame"]
    built = ImageFrame.of(frame["size"], frame["clockwise_rotation"], frame["scale"], tuple(frame["offset"]))
    assert built.to_preview == pytest.approx(tuple(fixture["expected_to_preview"]))


def test_sc09_3_a_planted_box_transform_error_is_counted_under_boxes_transformed_not_text():
    found = score(load_fixture(FIDELITY / "spans" / "planted_wrong_rotation.json"))
    assert found["boxes_transformed"] == {"n": 5, "of": 5}
    assert all(found[name]["n"] == 0 for name in ("text_missing", "text_added", "order", "rows_split", "rows_merged", "boxes_unusable"))


def test_sc09_4_fidelity_is_measured_against_the_reply_not_the_source():
    """A reply that misreads the printed text is parsed faithfully: no fidelity error. Its accuracy against the source is the reader measure's."""
    printed = ["CAFE ALPHA", "Coffee 3.50", "Total 3.50"]
    reply = json.dumps(fx.vision_reply("x", ["CAFE ALPHA", "Coffe 3.5O", "Tota1 3.50"]))  # three misreadings
    parsed = parse_reply("v7-lines", "main", reply)
    found = measures_module.fidelity(reply, "main", "v7-lines", parsed)
    assert counts_of(found) == {"text_missing": 0, "text_added": 0, "order": 0, "rows_split": 0, "rows_merged": 0, "boxes_unusable": "unsupported", "boxes_transformed": "unsupported"}
    page = {"lines": [{"text": text, "indent": 0, "amounts": [], "box": None} for text in printed]}
    graded = grade_reading({"rows": truth_module.expected_rows(page)}, {"format": "v7-lines", "lines": [[line, 0] for line in ["CAFE ALPHA", "Coffe 3.5O", "Tota1 3.50"]]})
    assert graded["distance"] > 0  # the source accuracy sees the misreading


def test_sc09_a_reply_that_is_not_json_is_refused_not_scored():
    with pytest.raises(ValueError):
        measures_module.fidelity("not json", "main", "v7-lines", {"lines": [["a", 0]]})


# --- SC-10: the per-stage scorecard of a capture run against truth --------------------------------------------------------------------------------------------

AMOUNT = re.compile(r"\d[\d,]*\.\d{2}")


def silent(_):
    return None


def results_of(folder):
    return [json.loads(text) for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def measure_lines(folder):
    return [json.loads(text) for text in (folder / "stage-measures.jsonl").read_text(encoding="utf-8").splitlines()]


def planted_replies(corpus):
    """Stub replies for every photo case of `corpus`: the truth lines, with three named photo cases deviating: one line missing (A), one extra line (B), and one
    money value on a line of its own (C). Returns (replies in call order, {"missing": id, "extra": id, "own_row": id})."""
    photo = fx.photo_cases(corpus)
    named = {}
    for case in photo:
        lines = fx.truth_lines(case.id)
        with_amount = [at for at, line in enumerate(lines) if len(AMOUNT.findall(line)) == 1 and AMOUNT.sub("", line).strip() and at > 0]
        without = [at for at, line in enumerate(lines) if not AMOUNT.search(line) and line.strip() and at > 0]
        if "missing" not in named and without and len(lines) > 3:
            named["missing"] = case.id
        elif "extra" not in named and len(lines) > 3:
            named["extra"] = case.id
        elif "own_row" not in named and with_amount and lines[with_amount[0]].rstrip().endswith(AMOUNT.findall(lines[with_amount[0]])[0]):
            named["own_row"] = case.id
        if len(named) == 3:
            break
    assert len(named) == 3
    replies = []
    for case in photo:
        lines = list(fx.truth_lines(case.id))
        if case.id == named["missing"]:
            lines.pop(next(at for at, line in enumerate(lines) if not AMOUNT.search(line) and line.strip() and at > 0))
        elif case.id == named["extra"]:
            lines.append("STRAY MARK ON THE PAPER")
        elif case.id == named["own_row"]:
            at = next(at for at, line in enumerate(lines) if len(AMOUNT.findall(line)) == 1 and AMOUNT.sub("", line).strip() and at > 0
                      and line.rstrip().endswith(AMOUNT.findall(line)[0]))
            amount = AMOUNT.findall(lines[at])[0]
            lines[at:at + 1] = [lines[at].rstrip()[:-len(amount)].rstrip(), amount]
        replies.append(fx.vision_reply(case.id, lines))
    return replies, named


@pytest.fixture(scope="module")
def scored(syn, tmp_path_factory):
    """FX-SYN captured once with the planted replies (FX-STUB deviating on three named photo cases): (corpus, run folder, named cases, the replies by case id)."""
    root = tmp_path_factory.mktemp("scored")
    corpus = Corpus(shutil.copytree(syn.root, root / "all", symlinks=True, ignore=shutil.ignore_patterns("results")))
    replies, named = planted_replies(corpus)
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": list(replies)}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    by_case = {case.id: reply for case, reply in zip(fx.photo_cases(corpus), replies)}
    return corpus, folder, named, by_case


def measures_by_case(folder):
    return {line["case_id"]: line["measures"] for line in measure_lines(folder)}


def counted(value):
    return (value["n"], value["of"])


def test_sc10_3_the_report_has_one_scorecard_table_per_stage_with_denominators(scored):
    _, folder, _, _ = scored
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert f"## {stage_report.SCORECARD}" in report
    for heading in ("Reader (photo)", "Reader (text-PDF extraction)", "Parser fidelity", "Shared page", "Engine", "Handoff", "Reasoning and final result"):
        assert f"### {heading}" in report, heading
    section = report.split(f"## {stage_report.SCORECARD}")[1]
    assert re.search(r"\d+ of \d+", section) and not CAUSAL.search(section)
    assert len(measure_lines(folder)) == len(results_of(folder)) == 68


def test_sc10_4_reader_counts_equal_the_graders_counts_and_show_the_planted_defects(scored):
    corpus, folder, named, replies = scored
    found = measures_by_case(folder)
    for kind, case_id in named.items():
        case = corpus.case(case_id)
        page = truth_module.read_truth(case)["pages"][0]
        lines = [[line["text"], line["indent"]] for line in replies[case_id]["lines"]]
        graded = grade_reading({"rows": truth_module.expected_rows(page)}, {"format": "v7-lines", "lines": lines})
        photo = found[case_id]["reader"]["photo"]
        assert counted(photo["lines_missing"]) == (graded["missing"], graded["rows"])
        assert counted(photo["lines_extra"]) == (graded["extra"], graded["lines"])
        assert counted(photo["rows_split"]) == (graded["split"], graded["rows"])
        assert counted(photo["money_off_row"]) == (graded["amounts_read"] - graded["amounts_on_row"], graded["amounts"])
        assert counted(photo["text_characters_wrong"]) == (graded["distance"], graded["characters"])
        planted = {"missing": "lines_missing", "extra": "lines_extra", "own_row": "money_off_row"}[kind]
        assert photo[planted]["n"] == 1, kind
    untouched = [case.id for case in fx.photo_cases(corpus) if case.id not in named.values()]
    assert untouched
    for case_id in untouched:
        photo = found[case_id]["reader"]["photo"]
        assert all(photo[name]["n"] == 0 for name in ("lines_missing", "lines_extra", "out_of_order", "rows_split", "rows_merged", "money_off_row", "money_wrong", "money_missing",
                                                       "text_characters_wrong", "key_lines_wrong")), case_id


def test_sc10_4_the_text_pdf_reader_adds_the_pinned_mismatch_and_nothing_else(scored):
    """FX-SYN: every text-PDF page reads as truth except the pinned ones (plan P6), and the photo and text-PDF rows are kept apart."""
    corpus, folder, named, _ = scored
    pinned = json.loads(PIN.read_text(encoding="utf-8"))
    found = measures_by_case(folder)
    totals = {name: 0 for name in measures_module.TEXT_PDF_MEASURES[:5]}
    pdf_cases = [case for case in corpus.cases(("admitted",), "all") if case.original.suffix == ".pdf"]
    assert pdf_cases
    for case in pdf_cases:
        group = found[case.id]["reader"]
        assert "photo" not in group or case.info.source_kind != "native_pdf"
        for name in totals:
            totals[name] += group["text_pdf"][name]["n"]
        if case.id not in pinned:
            assert all(group["text_pdf"][name]["n"] == 0 for name in measures_module.TEXT_PDF_MEASURES), case.id
    pin = {name: sum(page[name] for pages in pinned.values() for page in pages.values()) for name in ("missing", "extra", "out_of_order", "split", "merged")}
    assert totals == {"lines_missing": pin["missing"], "lines_extra": pin["extra"], "out_of_order": pin["out_of_order"], "rows_split": pin["split"],
                      "rows_merged": pin["merged"]}
    assert pin["missing"] > 0 and all("text_pdf" not in found[case_id]["reader"] for case_id in named.values())


def test_sc10_5_a_measure_without_truth_or_support_is_not_a_zero(scored, syn, tmp_path):
    _, folder, _, _ = scored
    photo = next(line["measures"]["reader"]["photo"] for line in measure_lines(folder) if "photo" in line["measures"]["reader"])
    # v7-lines reports no cells or boxes: unsupported, never 0 and never wrong.
    assert photo["cells_wrong"] == "unsupported" and photo["boxes_unusable"] == "unsupported" and photo["box_overlap"] == "unsupported"
    # A case with no truth file: every reader measure is not checked.
    corpus = fx.make_sub(syn.root, tmp_path / "notruth", [fx.sub_ids(syn)[0]])
    case = corpus.cases(("admitted",), "all")[0]
    (case.folder / "truth.json").unlink()
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        run_folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    [line] = measure_lines(run_folder)
    assert set(line["measures"]["reader"]["photo"].values()) == {"not_checked"}
    assert set(line["measures"]["reader"]["photo"]) == set(measures_module.READER_MEASURES)
    assert "not checked" in (run_folder / "report.md").read_text(encoding="utf-8")


def test_sc10_5_boxes_are_checked_only_where_the_generator_knows_them(syn, tmp_path):
    """spans reports boxes: where truth boxes are drawn the overlap is a measure, on a faded picture (no known boxes) it is not checked."""
    cases = syn.cases(("admitted",), "all")
    known = next(case.id for case in cases if case.info.source_kind != "native_pdf" and truth_module.read_truth(case)["boxes"] == "known")
    unknown = next(case.id for case in cases if case.info.source_kind != "native_pdf" and truth_module.read_truth(case)["boxes"] == "unknown")
    corpus = fx.make_sub(syn.root, tmp_path / "boxes", [known, unknown])
    photo = fx.photo_cases(corpus)
    with fx.recording_model() as server:
        server["by_schema"] = {"document_text_spans": [fx.spans_reply(case.id) for case in photo]}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, formats=["spans"])
    found = {line["case_id"]: line["measures"] for line in measure_lines(folder)}
    assert found[known]["reader"]["photo"]["box_overlap"]["of"] == 100 and 0 <= found[known]["reader"]["photo"]["box_overlap"]["n"] <= 100
    assert found[unknown]["reader"]["photo"]["box_overlap"] == "not_checked"
    assert found[known]["reader"]["photo"]["boxes_unusable"]["n"] == 0
    assert found[known]["parser"]["boxes_transformed"]["n"] == 0 and found[known]["parser"]["boxes_transformed"]["of"] > 0


def test_sc10_6_the_final_measures_are_present_for_a_read_and_extracted_document(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "one", [fx.sub_ids(syn)[0]])
    with fx.recording_model() as server:
        server["outputs"] = fx.donated_outputs()
        server["timings"] = {"prompt_n": 321, "predicted_n": 12}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    [line] = measure_lines(folder)
    final = line["measures"]["final"]
    assert set(final) == set(measures_module.FINAL_MEASURES)
    assert final["processing_failures"] == {"n": 0, "of": 1} and final["latency"]["seconds"] >= 0
    assert final["review_flags"]["of"] == 1 and final["citation_failures"] == {"n": 0, "of": 1}
    assert isinstance(final["fields_wrong"], dict) and final["fields_wrong"]["of"] >= 1
    report = (folder / "report.md").read_text(encoding="utf-8")
    for measure in measures_module.FINAL_MEASURES:
        assert stage_report.LABELS[measure] in report, measure


def test_sc10_6_a_document_that_was_not_extracted_is_a_processing_failure_not_wrong_fields(scored):
    corpus, folder, _, _ = scored
    failed = [line for line in results_of(folder) if line["status"] != "ok"]
    assert failed
    found = measures_by_case(folder)
    for line in failed:
        final = found[line["case_id"]]["final"]
        assert final["processing_failures"] == {"n": 1, "of": 1}
        assert final["fields_wrong"] == "not_checked" and final["rows_missing"] == "not_checked"


def test_sc10_summary_holds_only_counts_and_words_and_suppresses_small_cells(scored):
    _, folder, _, _ = scored
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    eval_report.check_summary(summary)
    card = summary["candidates"]["synthetic"]["scorecard"]
    assert set(card) <= {"reader", "parser", "shared_page", "engine", "handoff", "shadow", "boundary", "final", "outcome"} and set(card["reader"]) == {"photo", "text_pdf"}
    # The planted defects are single counts, so they are suppressed rather than printed; a measure with no error has no `n`.
    assert card["reader"]["photo"]["lines_missing"] == {"suppressed": True}  # its `n` is below 3, so the measure's whole object is (`of` included; FR-25)
    assert "n" not in card["reader"]["photo"]["money_wrong"] and card["reader"]["photo"]["money_wrong"]["of"] >= 3
    assert not re.search(r"[0-9a-f]{16,}", json.dumps(summary).replace(summary["run_id"], ""))


def test_sc10_the_measures_file_holds_counts_and_words_only(scored):
    _, folder, _, _ = scored
    allowed = set(measures_module.MEASURE_NAMES)

    def walk(value, key=None):
        if isinstance(value, dict):
            for name, item in value.items():
                assert name in allowed | {"reader", "parser", "shared_page", "engine", "handoff", "shadow", "boundary", "final", "outcome", "photo", "text_pdf", "n", "of",
                                          "seconds", "size"}, name
                walk(item, name)
        else:
            assert isinstance(value, (int, float)) or value in measures_module.WORDS, (key, value)

    for line in measure_lines(folder):
        assert set(line) == {"run_id", "candidate", "run_index", "case_id", "measures"}
        walk(line["measures"])


def test_sc10_results_lines_are_unchanged_by_measuring(scored):
    """FR-05 / SC-02.4: the result lines carry no measures."""
    _, folder, _, _ = scored
    assert all("measures" not in line and "stages" not in line for line in results_of(folder))


# --- SC-06-V3: vision candidates at the reading boundary -------------------------------------------------------------------------------------------------------

def test_vision_candidates_two_candidates_two_formats_give_per_variant_tables_and_name_no_winner(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub")
    config = {"timeout_seconds": 60, "candidates": [{"name": "one", "vision": "vision-one", "reasoning": "synthetic-reasoning"},
                                                     {"name": "two", "vision": "vision-two", "reasoning": "synthetic-reasoning"}]}
    with fx.recording_model() as server:
        config["base_url"] = server["config"].base_url
        server["models"] = ["vision-one", "vision-two", "synthetic-reasoning"]
        photo = fx.photo_cases(corpus)
        server["by_schema"] = {"document_transcription": [fx.vision_reply(case.id) for case in photo for _ in range(2)],
                               "document_text_spans": [fx.spans_reply(case.id) for case in photo for _ in range(2)]}
        folder = eval_run.run(corpus, config, split="all", network_guard=False, echo=silent, formats=["v7-lines", "spans"])
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert f"## {stage_report.VISION_CANDIDATES}" in report and stage_report.NO_RANKING in report
    section = report.split(f"## {stage_report.VISION_CANDIDATES}")[1].split("\n## ")[0]
    variants = [candidate["name"] for candidate in json.loads((folder / "run.json").read_text())["candidates"]]
    assert len(variants) == 4
    for variant in variants:
        assert section.count(f"| {variant} |") >= 2  # a row in the reader table and one in the parser table
    assert "### Reader (photo)" in section and "### Parser fidelity" in section
    assert not CAUSAL.search(section) and not re.search(r"\b(best|winner|rank 1)\b", section, re.IGNORECASE)
    by_variant = {}
    for line in measure_lines(folder):
        by_variant.setdefault(line["candidate"], set()).add(line["case_id"])
    assert len({frozenset(cases) for cases in by_variant.values()}) == 1  # the same cases
    spans = [line for line in measure_lines(folder) if line["candidate"].endswith("@spans") and "photo" in line["measures"]["reader"]]
    assert spans and all(isinstance(line["measures"]["parser"]["boxes_transformed"], dict) for line in spans)
    v7 = [line for line in measure_lines(folder) if line["candidate"].endswith("@v7-lines") and "photo" in line["measures"]["reader"]]
    assert v7 and all(line["measures"]["parser"]["boxes_transformed"] == "unsupported" for line in v7)


def test_vision_candidates_one_variant_has_no_candidate_section(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "sub", [fx.sub_ids(syn)[0]])
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    assert f"## {stage_report.VISION_CANDIDATES}" not in (folder / "report.md").read_text(encoding="utf-8")


def test_sc10_a_vision_only_capture_has_reader_and_parser_counts_and_no_final_result(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "one", [fx.sub_ids(syn)[0]])
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, vision_only=True)
    [line] = measure_lines(folder)
    assert line["measures"]["reader"]["photo"]["lines_missing"] == {"n": 0, "of": line["measures"]["reader"]["photo"]["lines_missing"]["of"]}
    assert set(line["measures"]["final"].values()) == {"not_applicable"}
    assert line["measures"]["parser"]["text_missing"]["n"] == 0
    eval_report.check_summary(json.loads((folder / "summary.json").read_text(encoding="utf-8")))


def test_sc10_a_measures_file_edited_by_hand_adds_no_text_to_the_report(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    good = {"candidate": "c", "measures": {"reader": {"photo": {"lines_missing": {"n": 1, "of": 4}, "money_wrong": "PRIVATE-TEXT-1", "invented": {"n": 1, "of": 1},
                                                              "lines_extra": {"n": 1, "of": 4, "text": "PRIVATE-TEXT-2"}}}, "final": {"latency": {"seconds": 1.5}}}}
    (folder / "stage-measures.jsonl").write_text("not json\n" + json.dumps(good) + "\n" + json.dumps({"candidate": 3}) + "\n", encoding="utf-8")
    [line] = stage_report.read_measures(folder)
    assert line["measures"][("reader", "photo")] == {"lines_missing": {"n": 1, "of": 4}}
    assert line["measures"][("final", None)] == {"latency": {"seconds": 1.5}}
    assert "PRIVATE" not in json.dumps({str(key): value for key, value in line["measures"].items()})


def test_sc10_a_donated_style_capture_without_truth_checks_nothing_it_cannot(syn, tmp_path):
    """FX-NOMARK with its truth files removed and the capture flag: the reader measures read `not_checked`, the parser (against the reply) still counts."""
    corpus = fx.make_nomark(syn.root, tmp_path / "nomark")
    keep = fx.sub_ids(syn)[0]
    for case in corpus.cases(("admitted",), "all"):
        if case.id != keep:
            shutil.rmtree(case.folder)
        else:
            (case.folder / "truth.json").unlink()
    corpus = Corpus(corpus.root)
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent, capture_stages=True, repo_root=tmp_path / "elsewhere")
    [line] = measure_lines(folder)
    assert set(line["measures"]["reader"]["photo"].values()) == {"not_checked"}
    assert line["measures"]["parser"]["text_missing"]["n"] == 0
    assert "PRIVATE" not in (folder / "report.md").read_text(encoding="utf-8")


# --- SC-11 (capture half), SC-12, SC-14: the shared page, engine, shadow engine, boundary and where-to-look measures ------------------------------------------------------
# Synthetic data and the loopback model double only. Text-PDF captures here are vision-only (FR-30): no reasoning model, so a final result never adds a count of its own.

MONEY = re.compile(r"\d[\d,]*\.\d{2}")
BOUNDARIES = measures_module.BOUNDARY_MEASURES


def aligned_pdf(corpus, document_type, skip=()):
    """The first aligned text-PDF case of `document_type` that is not one of `skip` and not the pinned text-layer mismatch (P6)."""
    pinned = set(json.loads(PIN.read_text(encoding="utf-8")))
    return next(case.id for case in corpus.cases(("admitted",), "all") if case.info.source_kind == "native_pdf" and "aligned" in case.info.tags
                and case.info.document_type == document_type and case.id not in skip and case.id not in pinned)


def drop_amount_copy(corpus, source_id, name, text):
    """A copy of an aligned text-PDF case whose PDF is rewritten without the amount item of the page-1 line printed as `text`, its truth untouched: that truth line is then absent
    from the extraction (the extraction defect E, plan P-E). Returns the new case id."""
    source = corpus.case(source_id)
    pages = copy.deepcopy(fx.documents_by_case()[source_id]["layout"])
    rows = {}
    for item in pages[0]["items"]:
        rows.setdefault(item[1], []).append(item)
    items = next(items for items in rows.values() if truth_module.printed_lines({"items": items}) == [text])
    victim = max((item for item in items if MONEY.search(item[2])), key=lambda item: item[0])
    pages[0]["items"] = [item for item in pages[0]["items"] if tuple(item) != tuple(victim)]
    case_id = hashlib.sha256(f"stage-replay-fixture:{name}:{source_id}".encode()).hexdigest()[:16]
    folder = corpus.case_folder(source.info.donor, case_id)
    shutil.copytree(source.folder, folder, symlinks=True)
    synthetic.write_layout_pdf(pages, folder / "original.pdf")
    write_json(folder / "case.json", source.info.model_copy(update={"case_id": case_id}).model_dump())
    return case_id


def vision_only_run(corpus, **options):
    """A vision-only capture run of `corpus` (every case, split all), with the stub server answering nothing a text PDF needs."""
    with fx.recording_model() as server:
        server["by_schema"] = options.pop("by_schema", {})
        return eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, vision_only=True, **options)


def stage_folder(folder, case_id, variant="synthetic", index=0):
    return folder / "stages" / enc(variant) / case_id / str(index)


def amount_lines(case):
    return [line["text"] for page in truth_module.read_truth(case)["pages"] for line in page["lines"] if line["amounts"]]


def placed_lines(folder, case_id):
    """The texts of the page-1 amount lines the engine placed in a case's capture, in order: a line it read as a row, not a balance or a total."""
    artifacts = Artifacts(stage_folder(folder, case_id))
    found = []
    for at in sorted(artifacts.units_of("engine")):
        if artifacts.index.units[at].page != 1:
            continue
        page = artifacts.json(artifacts.units_of("shared_page")[at])["app"]
        texts = {line["id"]: line["text"] for line in page["layout_lines"]}
        for row in measures_module.engine_rows(artifacts, at):
            if row["line_ids"] and MONEY.search(texts.get(row["line_ids"][0], "")) and texts[row["line_ids"][0]] not in found:
                found.append(texts[row["line_ids"][0]])
    return found


@pytest.fixture(scope="module")
def planted_corpus(syn, tmp_path_factory):
    """The corpus of the four planted defects: G (an aligned bank statement), H (another), C (an aligned card statement), E (a copy of C's statement without the amount of the line C
    changes, so the converter patch does not fire on it) and V1 (a copy of G's statement without its last placed amount, so E and G both apply to it)."""
    root = tmp_path_factory.mktemp("planted")
    g = aligned_pdf(syn, "bank_statement")
    h = aligned_pdf(syn, "bank_statement", skip=(g,))
    c = aligned_pdf(syn, "credit_card_statement")
    corpus = fx.make_sub(syn.root, root / "corpus", [g, h, c])
    first = vision_only_run(corpus)  # the sources alone: which amount lines the engine places (a balance or a total is not one)
    e = drop_amount_copy(corpus, c, "e", placed_lines(first, c)[0])
    v1 = drop_amount_copy(corpus, g, "v1", placed_lines(first, g)[-1])
    corpus = Corpus(corpus.root)
    return {"corpus": corpus, "g": g, "h": h, "c": c, "e": e, "v1": v1, "baseline": vision_only_run(corpus)}


def boundary_counts(folder, case_id):
    return {name: value for name, value in measures_by_case(folder)[case_id]["boundary"].items()}


def delta(patched, base, group, name, case, source):
    """n of `name` in the patched run's case minus the baseline run's `source` case (the same document without the planted defect)."""
    after = measures_by_case(patched)[case][group][name]
    before = measures_by_case(base)[source][group][name]
    assert after["of"] == before["of"], (group, name)
    return after["n"] - before["n"]


def one_target(corpus, case_id, text, others):
    """`text` is on no other case of `others`: a planted defect keyed by it hits one case only."""
    assert not any(text in amount_lines(corpus.case(other)) + [line["text"] for page in truth_module.read_truth(corpus.case(other))["pages"] for line in page["lines"]]
                   for other in others if other != case_id)


def test_sc11_capture_1_each_planted_defect_is_counted_at_its_own_boundary_with_denominators(planted_corpus, monkeypatch):
    p = planted_corpus
    corpus, base = p["corpus"], p["baseline"]
    targets = {"g": placed_lines(base, p["g"])[0], "h": placed_lines(base, p["h"])[0], "c": placed_lines(base, p["c"])[0]}
    named = [p["g"], p["h"], p["c"]]
    for key, text in targets.items():
        one_target(corpus, p[key], text, [p["g"], p["h"], p["c"]])  # G's text also sits on V1 (its copy) on purpose; C's line is the one E's copy lacks
    real_convert, real_engine, real_project = page_converters.convert_layout, table_engine.read_pages, layout_context.project_page

    def convert(page, saved_version=None):  # (C) the converter changes the text of one amount line
        shared = real_convert(page, saved_version)
        if any(line.text == targets["c"] for line in shared.lines):
            shared = shared.model_copy(update={"lines": [line.model_copy(update={"text": line.text + " x"}) if line.text == targets["c"] else line for line in shared.lines]})
        return shared

    def read(pages, *args, **kwargs):  # (G) the engine leaves one present line unplaced: the row of the target line is dropped
        reading = real_engine(pages, *args, **kwargs)
        ids = {line.id for page in pages for line in (page.layout_lines or page.lines) if line.text == targets["g"]}
        for table in reading.tables:
            table.rows = [row for row in table.rows if not ids.intersection(row.line_ids)]
        return reading

    def project(page):  # (H) the handoff omits one line of the shared page
        lines, tables = real_project(page)
        return [line for line in lines if norm(line.text.replace(" | ", " ")) != norm(targets["h"])], tables

    monkeypatch.setattr(page_converters, "convert_layout", convert)
    monkeypatch.setattr(table_engine, "read_pages", read)
    monkeypatch.setattr(layout_context, "project_page", project)
    patched = vision_only_run(corpus)
    monkeypatch.undo()
    for key, boundary in (("g", "at_engine"), ("h", "at_handoff_reasoning"), ("c", "at_converter"), ("e", "at_pdf_extraction")):
        source = p["c"] if key == "e" else p[key]
        for name in BOUNDARIES:
            expected = 1 if name == boundary else 0
            assert delta(patched, base, "boundary", name, p[key], source) == expected, (key, name)
        truth_lines = len(amount_lines(corpus.case(p[key])))
        assert all(value["of"] == truth_lines for value in measures_by_case(patched)[p[key]]["boundary"].values())  # amount lines only, the same denominator
    assert measures_by_case(patched)[p["h"]]["handoff"]["lines_omitted"]["n"] == 1  # SC-11.2: H is also the FR-16 handoff measure, `omitted: 1`
    assert measures_by_case(base)[p["h"]]["handoff"]["lines_omitted"]["n"] == 0
    assert delta(patched, base, "shared_page", "lines_changed", p["c"], p["c"]) == 1
    assert measures_by_case(patched)[p["g"]]["engine"]["lines_unplaced"]["n"] == measures_by_case(base)[p["g"]]["engine"]["lines_unplaced"]["n"] + 1
    for case_id in named:  # the three defects of the parent process leave the other measures of a case they are not planted on alone
        assert case_id in measures_by_case(patched)
    report = (patched / "report.md").read_text(encoding="utf-8")
    assert "### Amount lines of text PDFs, counted at each boundary" in report and "Counted at the converter and shared page" in report
    eval_report.check_summary(json.loads((patched / "summary.json").read_text(encoding="utf-8")))
    # SC-11-V1: a case with E and G both counts at both boundaries and where-to-look lists both stages
    assert delta(patched, base, "boundary", "at_pdf_extraction", p["v1"], p["g"]) == 1 and delta(patched, base, "boundary", "at_engine", p["v1"], p["g"]) == 1
    entry = next(line for line in report.split(f"## {stage_report.WHERE_TO_LOOK}")[1].split("\n## ")[0].splitlines() if p["v1"] in line)
    assert "Reader (text-PDF extraction):" in entry and "Engine:" in entry
    assert not CAUSAL.search(report.split(f"## {stage_report.SCORECARD}")[1].split("\n## ")[0] + report.split(f"## {stage_report.WHERE_TO_LOOK}")[1].split("\n## ")[0])


def test_sc11_capture_3_a_handoff_citation_that_resolves_to_no_shared_page_line_is_counted_with_the_citations_offered(syn, tmp_path, monkeypatch):
    case_id = aligned_pdf(syn, "bank_statement")
    corpus = fx.make_sub(syn.root, tmp_path / "one", [case_id])
    real = capture_module.evidence_lines
    monkeypatch.setattr(capture_module, "evidence_lines", lambda reading: [*real(reading), TextLine(id="page-9-line-99", text="Planted citation", block_ids=[])])
    folder = vision_only_run(corpus)
    handoff = json.loads((stage_folder(folder, case_id) / "handoff" / "handoff.json").read_text(encoding="utf-8"))
    offered = len(handoff["lines"]) + sum(len(row["cells"]) for table in handoff["tables"] for row in [*table["header_rows"], *table["rows"]])
    measures = measures_by_case(folder)[case_id]["handoff"]
    assert measures["citations_unresolved"] == {"n": 1, "of": offered} and measures["lines_added"]["n"] == 1
    assert "Citations that resolve to no shared-page line | 1 of " + str(offered) in (folder / "report.md").read_text(encoding="utf-8")


def test_sc11_capture_7_sizes_are_reported_for_the_shared_page_and_the_handoff_and_tokens_only_when_known(syn, tmp_path):
    case_id = fx.sub_ids(syn)[0]
    corpus = fx.make_sub(syn.root, tmp_path / "one", [case_id])
    with fx.recording_model() as server:
        server["outputs"] = fx.donated_outputs()
        server["timings"] = {"prompt_n": 321, "predicted_n": 12}
        known = eval_run.run(corpus, fx.config_for(server), network_guard=False, echo=silent)
    found = measures_by_case(known)[case_id]
    handoff = json.loads((stage_folder(known, case_id) / "handoff" / "handoff.json").read_text(encoding="utf-8"))
    assert found["handoff"]["characters"] == {"size": handoff["characters"]} and handoff["characters"] == len("\n".join(line["text"] for line in handoff["lines"]))
    assert found["handoff"]["tokens"] == {"size": 321}
    page = json.loads((stage_folder(known, case_id) / "shared_page" / "page-1.json").read_text(encoding="utf-8"))["app"]
    assert found["shared_page"]["characters"] == {"size": len("\n".join(line["text"] for line in page["lines"]))}
    unknown = vision_only_run(corpus, by_schema={"document_transcription": fx.stub_outputs(corpus)})
    assert measures_by_case(unknown)[case_id]["handoff"]["tokens"] == "not_checked" and isinstance(measures_by_case(unknown)[case_id]["handoff"]["characters"], dict)
    assert "Size in prompt tokens | median 321" in (known / "report.md").read_text(encoding="utf-8")
    summary = (known / "summary.json").read_text(encoding="utf-8")
    assert '"characters"' not in summary and '"tokens"' not in summary  # sizes describe a run; the shareable summary keeps counts of errors only


def test_sc11_capture_shared_page_and_handoff_measure_their_input_not_the_truth(syn, tmp_path):
    """FR-16: a photo reads zero changes through an unchanged chain, and a planted shared-page change counts as changed (a line, not the truth)."""
    corpus = fx.make_sub(syn.root, tmp_path / "one", [fx.sub_ids(syn)[0]])
    folder = vision_only_run(corpus, by_schema={"document_transcription": fx.stub_outputs(corpus)})
    [line] = measure_lines(folder)
    for group in ("shared_page", "handoff"):
        for name in ("lines_omitted", "lines_changed", "lines_added"):
            assert line["measures"][group][name]["n"] == 0 and line["measures"][group][name]["of"] > 0, (group, name)
    assert line["measures"]["shared_page"]["cells_changed"] == "unsupported"


# --- SC-12: the engines on PDFs and the shadow engine on a spans photo -----------------------------------------------------------------------------------------------------

def test_sc12_1_aligned_pdfs_keep_every_reader_count_and_the_statement_comparison_of_ch2(syn, tmp_path):
    import stage_replay_baseline as baseline
    ch2 = json.loads((ROOT / "tests" / "stage_replay_data" / "ch" / "ch2.json").read_text(encoding="utf-8"))
    corpus = Corpus(shutil.copytree(syn.root, tmp_path / "all", symlinks=True, ignore=shutil.ignore_patterns("results")))
    aligned = [case.id for case in corpus.cases() if "aligned" in case.info.tags and case.info.source_kind == "native_pdf"]
    with fx.recording_model() as server:
        folder = eval_run.run(corpus, fx.config_for(server), case_ids=aligned, network_guard=False, echo=silent, formats=["v7-lines", "spans"])
    lines = results_of(folder)
    assert {line["candidate"] for line in lines} == {"synthetic@v7-lines", "synthetic@spans"}
    for line in lines:
        assert {key: line["details"][key] for key in baseline.READER_KEYS if key in line["details"]} == ch2["details"][line["case_id"]]
    assert fx.mask_report(baseline.statement_section((folder / "report.md").read_text(encoding="utf-8"))) == ch2["statement_section"]


def add_sp1(corpus, rows):
    """A photo case of SP-1's pieces (evals/receipt_layouts.py) drawn on one plain white page (SP-1's own picture is a photograph the reader splits into two pieces of
    paper, which this test does not need), with `rows` [(description, minor units)] as its answers' rows."""
    sp1 = rsf.sp1()
    template = fx.first_receipt(corpus)

    def write(path):
        page = Image.new("RGB", sp1["image"].size, "white")
        draw = ImageDraw.Draw(page)
        for span in sp1["answer"]["spans"]:
            draw.text(tuple(span["bbox_2d"][:2]), span["text_content"], fill="black")
        page.save(path)

    case_id = fx.add_case(corpus, "sp1", write, template, suffix="png", source_kind="scan", pages=1)
    folder = Corpus(corpus.root).case(case_id).folder
    answers = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    answers["rows"] = [{"description": description, "line_total_minor": amount} for description, amount in rows]
    write_json(folder / "answers.json", Answers.model_validate(answers).model_dump(mode="json"))
    return case_id, sp1


PLANTED = [("Bottled Water", 395), ("Coffee", 1495), ("Georgia Peach Stack", 1870), ("Better Than No Y'all Biscuits (3)", 760), ("Bottled Water", 400), ("Pancake Special", 999)]


def spans_capture(syn, tmp_path, name="shadow", rows=PLANTED, **options):
    corpus = fx.make_sub(syn.root, tmp_path / name, [fx.sub_ids(syn)[0]])
    case_id, sp1 = add_sp1(corpus, rows)
    corpus = Corpus(corpus.root)
    with fx.recording_model() as server:
        server["by_schema"] = {"document_text_spans": [sp1["answer"]]}
        server["outputs"] = options.pop("outputs", [])
        folder = eval_run.run(corpus, fx.config_for(server), case_ids=[case_id], network_guard=False, echo=silent, formats=["spans"], probe=False, **options)
    return corpus, case_id, folder


# What the shadow engine reads off SP-1's printed lines: its rows (Bottled Water 3.95 twice, Coffee 14.95, Georgia Peach Stack 18.70, the Biscuits 7.30 and an `Amount:` row). The
# answers below are planted against those rows; the model's rows are what the app's own extraction makes of the scripted replies (an amount the cited line does not print
# is refused, so a model can only be right or wrong in the amounts the page prints).
SHADOW_ANSWERS = [("Bottled Water", 395), ("Coffee", 1495), ("Georgia Peach Stack", 1870), ("Better Than No Y'all Biscuits (3)", 391), ("Bottled Water", 400),
                  ("Pancake Special", 999)]


def shadow_replies():
    """The reasoning replies of SP-1's extraction (classification, receipt starts, summary, seller, items, description, rewards) whose items are Bottled Water 3.95, Coffee
    14.95 and, from the tax line, 3.91 under the Biscuits' name: the model has the answers' 395, 1495 and 391 and not the 1870 and 400."""
    from test_donations import DESCRIBE
    from test_extraction import MISSING, value

    def evidence(number, quote):
        return [{"line_id": f"line-{number}", "quote": quote}]
    date = value("2026-11-12", 5, "Date: 11/12/26, 10:31 AM")
    name = value("Magnolia Breakfast Bar", 1)
    items = [(7, "Bottled Water $3.95", "Bottled Water", "3.95"), (9, "Coffee $14.95", "Coffee", "14.95"), (19, "Total Tax: $3.91", "Better Than No Y'all Biscuits (3)", "3.91")]
    return [{"document_type": "receipt", "evidence": evidence(1, "Magnolia Breakfast Bar"), "issuer": name, "document_date": date}, {"starts": []},
            {"merchant": name, "purchase_date": date, "currency": value("USD", 20, "Total: $52.76"), "subtotal": value("48.85", 18, "Subtotal: $48.85"),
             "tax": value("3.91", 19, "Total Tax: $3.91"), "tip": MISSING, "total": value("52.76", 20, "Total: $52.76")},
            {"seller": name, "seller_basis": "printed", "location": MISSING},
            {"items": [{"description": description, "product_code": None, "quantity": "1", "unit_price": price, "line_total": price, "discount": None, "taxed": None,
                        "evidence": evidence(number, quote)} for number, quote, description, price in items]},
            DESCRIBE, {"rewards": []}]


def test_sc12_2_the_shadow_engine_against_the_model_and_the_answers_counts_exactly_what_was_planted(syn, tmp_path):
    corpus, case_id, folder = spans_capture(syn, tmp_path, rows=SHADOW_ANSWERS, outputs=shadow_replies())
    artifacts = Artifacts(stage_folder(folder, case_id, "synthetic@spans"))
    assert artifacts.index.stages["engine"].status == "ran" and artifacts.index.stages["final"].status == "ran"  # the model answered: its final record is the app's own
    final = json.loads((artifacts.folder / "final" / "final.json").read_text(encoding="utf-8"))
    assert final["status"] == "ok" and sorted(item["line_total_minor"] for item in final["records"][0]["items"]) == [391, 395, 395, 1495]
    found = case_measures(corpus.case(case_id), artifacts.folder, {"status": "ok", "grades": None, "details": {}})["shadow"]
    assert {name: value["n"] for name, value in found.items()} == {"shadow_right": 3, "shadow_wrong": 2, "not_placed": 1, "engine_only_right": 1, "model_only_right": 1,
                                                                   "both_right": 2, "both_wrong": 1}
    assert all(value["of"] == 6 for value in found.values())
    assert set(found) == set(measures_module.SHADOW_MEASURES)
    assert measures_by_case(folder)[case_id]["shadow"] == found  # the run's own measure line says the same


def test_sc12_v1_a_vision_only_capture_reports_the_shadow_against_the_answers_and_every_model_count_as_not_checked(syn, tmp_path):
    corpus, case_id, folder = spans_capture(syn, tmp_path, vision_only=True)
    shadow = measures_by_case(folder)[case_id]["shadow"]
    assert {name: shadow[name]["n"] for name in ("shadow_right", "shadow_wrong", "not_placed")} == {"shadow_right": 3, "shadow_wrong": 2, "not_placed": 1}
    for name in ("engine_only_right", "model_only_right", "both_right", "both_wrong"):
        assert shadow[name] == "not_checked"
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "### Shadow engine on positioned photo pages" in report and "Right in both | not checked 1 case" in report
    eval_report.check_summary(json.loads((folder / "summary.json").read_text(encoding="utf-8")))


def test_sc12_3_a_v7_lines_photo_page_is_counted_under_no_positions_and_never_as_correct_or_wrong(syn, tmp_path):
    corpus = fx.make_sub(syn.root, tmp_path / "one", [fx.sub_ids(syn)[0]])
    folder = vision_only_run(corpus, by_schema={"document_transcription": fx.stub_outputs(corpus)})
    [line] = measure_lines(folder)
    assert set(line["measures"]["engine"].values()) == {"not_applicable"} and "shadow" not in line["measures"]
    index = json.loads((stage_folder(folder, line["case_id"]) / "stages.json").read_text(encoding="utf-8"))
    assert index["stages"]["engine"]["status"] == "not_run" and index["stages"]["engine"]["reason"] == "no_positions"
    assert "not run (no_positions) 1" in (folder / "report.md").read_text(encoding="utf-8")


def test_sc12_4_a_page_the_engine_refuses_is_counted_under_untrusted_positions(syn, tmp_path, monkeypatch):
    real = REAL_PARSERS["spans"]

    class Refused:
        VERSION = real.VERSION

        def __call__(self, *args, **kwargs):
            return real(*args, **kwargs).model_copy(update={"eligibility": "untrusted_positions"})

    monkeypatch.setattr(capture_module, "FORMAT_PARSERS", {**REAL_PARSERS, "spans": Refused()})
    corpus, case_id, folder = spans_capture(syn, tmp_path, vision_only=True)
    index = json.loads((stage_folder(folder, case_id, "synthetic@spans") / "stages.json").read_text(encoding="utf-8"))
    assert index["stages"]["engine"]["status"] == "not_run" and index["stages"]["engine"]["reason"] == "untrusted_positions"
    assert set(measures_by_case(folder)[case_id]["shadow"].values()) == {"not_applicable"}
    assert "not run (untrusted_positions) 1" in (folder / "report.md").read_text(encoding="utf-8")


def test_sc12_5_nothing_from_the_shadow_engine_reaches_a_record(syn, tmp_path, monkeypatch):
    from test_extraction import receipt_summary

    def refuse(page):
        raise ValueError("disabled")

    _, case_id, with_shadow = spans_capture(syn, tmp_path, "with", outputs=fx.reasoning_outputs(receipt_summary()))
    monkeypatch.setattr(capture_module, "shadow_engine_rows", refuse)
    _, _, without = spans_capture(syn, tmp_path, "without", outputs=fx.reasoning_outputs(receipt_summary()))
    assert fx.strip_lines(read_text(with_shadow, "results.jsonl")) == fx.strip_lines(read_text(without, "results.jsonl"))
    for variant_folder in ("final", "reasoning"):
        left, right = stage_folder(with_shadow, case_id, "synthetic@spans") / variant_folder, stage_folder(without, case_id, "synthetic@spans") / variant_folder
        assert sorted(path.name for path in left.glob("*")) == sorted(path.name for path in right.glob("*"))
        for path in left.glob("*"):
            assert path.read_bytes() == (right / path.name).read_bytes(), path.name


def read_text(folder, name):
    return (folder / name).read_text(encoding="utf-8")


# --- SC-14: where to look ----------------------------------------------------------------------------------------------------------------------------------------------

STAGE_TITLES = re.compile(r"(Reader \(photo\)|Reader \(text-PDF extraction\)|Parser|Shared page|Engine|Handoff|Final result):")


def listed_stages(report, case_id):
    section = report.split(f"## {stage_report.WHERE_TO_LOOK}")[1].split("\n## ")[0]
    entries = [line for line in section.splitlines() if f"`{case_id}`" in line]
    assert len(entries) == 1, case_id
    return STAGE_TITLES.findall(entries[0])


def test_sc14_1_to_3_the_two_stage_case_lists_both_stages_the_one_stage_case_one_and_a_passing_case_none(syn, tmp_path, monkeypatch):
    pinned = set(json.loads(PIN.read_text(encoding="utf-8")))
    photo = [case for case in fx.photo_cases(syn) if case.id not in pinned][:3]
    corpus = fx.make_sub(syn.root, tmp_path / "three", [case.id for case in photo])
    two, one, passing = (case.id for case in photo)
    replies = []
    for case in photo:
        lines = list(fx.truth_lines(case.id))
        if case.id in (two, one):
            lines.pop(2)  # the reader drops one (interior) line
        replies.append(fx.vision_reply(case.id, lines))
    others = {text for case in photo if case.id != two for text in fx.truth_lines(case.id)}
    last = next(text for text in reversed(fx.truth_lines(two)) if text not in others and text != fx.truth_lines(two)[2])  # a line only the two-stage case prints
    real = capture_module.evidence_lines
    monkeypatch.setattr(capture_module, "evidence_lines", lambda reading: [line for line in real(reading) if line.text != last])  # the handoff omits another
    folder = vision_only_run(corpus, by_schema={"document_transcription": replies})
    monkeypatch.undo()
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert listed_stages(report, two) == ["Reader (photo)", "Handoff"]
    assert listed_stages(report, one) == ["Reader (photo)"]
    section = report.split(f"## {stage_report.WHERE_TO_LOOK}")[1].split("\n## ")[0]
    assert passing not in section  # SC-14.3
    assert "Stages where this case differs:" in section
    scorecard = report.split(f"## {stage_report.SCORECARD}")[1].split("\n## ")[0]
    assert not CAUSAL.search(section) and not CAUSAL.search(scorecard)  # SC-14.2
    assert not CAUSAL.search(report.split(f"## {stage_report.WHERE_TO_LOOK}")[0].split(f"## {stage_report.SCORECARD}")[1])
    summary = (folder / "summary.json").read_text(encoding="utf-8")
    assert two not in summary and one not in summary and "Stages where" not in summary  # SC-14.5: report.md only
    eval_report.check_summary(json.loads(summary))


def test_sc14_4_on_a_donated_corpus_the_answers_and_the_previous_stage_are_what_it_is_judged_against(tmp_path, local_model, monkeypatch):
    from test_extraction import receipt_summary, value
    corpus = fx.make_donated(tmp_path / "don", tmp_path / "work", local_model)
    local_model["outputs"] = fx.donated_outputs(receipt_summary(total=value("26.00", 7, "Total 25.00")))  # the reasoning output differs from the answers
    real = capture_module.evidence_lines
    monkeypatch.setattr(capture_module, "evidence_lines", lambda reading: list(real(reading))[:-1])  # the handoff differs from its shared page
    folder = eval_run.run(corpus, fx.config_for(local_model), network_guard=False, echo=silent, capture_stages=True)
    monkeypatch.undo()
    [case] = corpus.cases(("admitted",), "test")
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert listed_stages(report, case.id) == ["Handoff", "Final result"]
    assert measures_by_case(folder)[case.id]["reader"]["photo"]["lines_missing"] == "not_checked"  # no truth was used
    assert not CAUSAL.search(report.split(f"## {stage_report.WHERE_TO_LOOK}")[1].split("\n## ")[0])
    summary = (folder / "summary.json").read_text(encoding="utf-8")
    assert case.id not in summary
    eval_report.check_summary(json.loads(summary))


def test_sc14_a_case_that_passed_is_never_listed_and_a_report_without_differences_has_no_section():
    manifest = {"candidates": [{"name": "c"}]}
    clean = [{"candidate": "c", "case_id": "a" * 16, "run_index": 0, "measures": {("outcome", None): {"not_passed": {"n": 0, "of": 1}},
                                                                                  ("handoff", None): {"lines_omitted": {"n": 2, "of": 9}}}}]
    assert stage_report.where_to_look_markdown(manifest, clean) == []  # it passed: whatever its stages show, it is not listed
    clean[0]["measures"][("outcome", None)] = {"not_passed": {"n": 1, "of": 1}}
    assert "Handoff: Lines omitted 2 of 9" in "\n".join(stage_report.where_to_look_markdown(manifest, clean))


# --- SC-11 (replay half): the same defects, planted into one replayed stage -------------------------------------------------------------------------------------------
# The baseline is the unpatched capture of `planted_corpus`; a replay patches only the stage it recomputes and calls no model.

@pytest.fixture
def no_requests(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a replay opened a connection")
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse)


def planted_copy(planted_corpus, tmp_path):
    """A copy of the planted corpus with its results (so a replay changes nothing another test reads) and the unpatched capture in it."""
    corpus = Corpus(shutil.copytree(planted_corpus["corpus"].root, tmp_path / "corpus", symlinks=True))
    return corpus, corpus.root / "results" / planted_corpus["baseline"].name


def replayed_boundaries(corpus, baseline, stage):
    folder = eval_replay.replay(corpus, baseline, stage, network_guard=False, echo=silent)
    return folder, measures_by_case(folder)


def boundary_delta(after, before, case_id):
    """{boundary measure: n after - n before}, with the denominators required equal."""
    found = {}
    for name in BOUNDARIES:
        assert after[case_id]["boundary"][name]["of"] == before[case_id]["boundary"][name]["of"]
        found[name] = after[case_id]["boundary"][name]["n"] - before[case_id]["boundary"][name]["n"]
    return found


def only_at(boundary):
    return {name: int(name == boundary) for name in BOUNDARIES}


def test_sc11_replay_4_a_pdf_replay_with_only_the_extraction_defect_counts_it_at_the_extraction(planted_corpus, tmp_path, monkeypatch, no_requests):
    p = planted_corpus
    corpus, baseline = planted_copy(p, tmp_path)
    before = measures_by_case(baseline)
    donors = [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")]
    broken, whole = corpus.case(p["e"]).original, corpus.case(p["c"]).original
    real = pdf_reader.worker

    def extract(source, folder):  # (E) the extractor of C's statement drops the amount item of the line E's copy lacks (E's copy, stamped with C's hash)
        if Path(source) != whole:
            return real(source, folder)
        real(str(broken), folder)
        manifest = folder / "pages.json"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(digest_file(broken), digest_file(whole)), encoding="utf-8")

    monkeypatch.setattr(pdf_reader, "worker", extract)
    folder, after = replayed_boundaries(corpus, baseline, "pdf")
    monkeypatch.undo()
    assert boundary_delta(after, before, p["c"]) == only_at("at_pdf_extraction")  # one count, at the extraction, with the same denominator
    for other in (p["g"], p["h"], p["e"], p["v1"]):  # the C, G and H patches are off: nothing else changes anywhere
        assert boundary_delta(after, before, other) == {name: 0 for name in BOUNDARIES}, other
    rows = eval_report.abtest.compare(corpus, folder, json.loads((folder / "run.json").read_text()), [json.loads(text) for text in (folder / "results.jsonl").read_text().splitlines()])
    worse = {(row["case_id"], row["stage"], row["measure"]) for row in rows if row["verdict"] == "worse"}
    assert (p["c"], "boundary", "at_pdf_extraction") in worse and {case for case, _, _ in worse} == {p["c"]}
    assert [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")] == donors  # the originals are only read


def test_sc11_replay_5_a_shared_page_replay_with_only_the_converter_defect_counts_it_at_the_converter(planted_corpus, tmp_path, monkeypatch, no_requests):
    p = planted_corpus
    corpus, baseline = planted_copy(p, tmp_path)
    before = measures_by_case(baseline)
    target = placed_lines(baseline, p["c"])[0]
    real = page_converters.convert_layout

    def convert(page, saved_version=None):  # (C) the converter changes the text of one amount line
        shared = real(page, saved_version)
        return shared.model_copy(update={"lines": [line.model_copy(update={"text": line.text + " x"}) if line.text == target else line for line in shared.lines]})

    monkeypatch.setattr(page_converters, "convert_layout", convert)
    folder, after = replayed_boundaries(corpus, baseline, "shared_page")
    monkeypatch.undo()
    assert boundary_delta(after, before, p["c"]) == only_at("at_converter")
    for other in (p["g"], p["h"]):  # the text of C's line is on no other statement
        assert boundary_delta(after, before, other) == {name: 0 for name in BOUNDARIES}, other
    assert boundary_delta(after, before, p["e"]) == {name: 0 for name in BOUNDARIES}  # E's copy lacks the line: the patch does not fire on it
    assert after[p["c"]]["shared_page"]["lines_changed"]["n"] == before[p["c"]]["shared_page"]["lines_changed"]["n"] + 1
    assert "pdf" not in json.dumps(sorted({path.parent.name for path in (folder / "stages").glob("*/*/*/*/*") if path.is_file()}))  # the extraction was not recomputed


def test_sc11_replay_6_a_handoff_replay_with_only_the_handoff_defect_counts_it_at_the_handoff(planted_corpus, tmp_path, monkeypatch, no_requests):
    p = planted_corpus
    corpus, baseline = planted_copy(p, tmp_path)
    before = measures_by_case(baseline)
    target = placed_lines(baseline, p["h"])[0]
    real = layout_context.project_page

    def project(page):  # (H) the handoff omits one line of the shared page
        lines, tables = real(page)
        return [line for line in lines if norm(line.text.replace(" | ", " ")) != norm(target)], tables

    monkeypatch.setattr(layout_context, "project_page", project)
    folder, after = replayed_boundaries(corpus, baseline, "handoff")
    monkeypatch.undo()
    assert boundary_delta(after, before, p["h"]) == only_at("at_handoff_reasoning")
    assert after[p["h"]]["handoff"]["lines_omitted"]["n"] == before[p["h"]]["handoff"]["lines_omitted"]["n"] + 1  # also the FR-16 handoff measure
    for other in (p["g"], p["c"], p["e"]):
        assert boundary_delta(after, before, other) == {name: 0 for name in BOUNDARIES}, other


def test_sc11_replay_8_a_pdf_replay_reads_each_original_read_only_and_a_gone_original_is_not_scored(planted_corpus, tmp_path, no_requests):
    p = planted_corpus
    corpus, baseline = planted_copy(p, tmp_path)
    before = measures_by_case(baseline)
    donors = [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")]
    folder, after = replayed_boundaries(corpus, baseline, "pdf")
    assert [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")] == donors  # C-TREE of the donors: read-only
    assert set(after) == set(before) and all(boundary_delta(after, before, case_id) == {name: 0 for name in BOUNDARIES} for case_id in after)  # unpatched: nothing differs
    corpus.case(p["h"]).original.unlink()
    donors = [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")]
    folder, after = replayed_boundaries(corpus, baseline, "pdf")
    assert [item for item in fx.tree_of(corpus) if not item[0].startswith("results/")] == donors
    status = {line["case_id"]: line["status"] for line in results_of(folder)}
    assert status[p["h"]] == "not_scored" and {status[case_id] for case_id in (p["g"], p["c"], p["e"], p["v1"])} == {"replayed"}
    index = stage_report.stage_index.load(stage_folder(folder, p["h"]) / "stages.json")
    assert {(unit.status, unit.reason) for stage in ("reader", "parser") for unit in index.stages[stage].units} == {("missing", "original_absent")}
    assert after[p["h"]] == {"not_comparable": "original_absent", "at": "reader"}  # a line that says why, and no count
    assert all("boundary" in after[case_id] for case_id in (p["g"], p["c"], p["e"], p["v1"]))  # the rest are scored
    assert "original absent" in (folder / "report.md").read_text(encoding="utf-8")


def test_sc11_replay_8_the_photo_pages_of_a_pdf_replay_are_not_applicable(syn, tmp_path, monkeypatch):
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", [fx.photo_cases(syn)[0].id, aligned_pdf(syn, "bank_statement")])
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        baseline = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, vision_only=True)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", lambda *_: (_ for _ in ()).throw(AssertionError("a replay opened a connection")))
    folder = eval_replay.replay(corpus, baseline, "pdf", network_guard=False, echo=silent)
    photo = fx.photo_cases(corpus)[0].id
    index = stage_report.stage_index.load(stage_folder(folder, photo) / "stages.json")
    assert {(unit.status, unit.reason) for stage in ("reader", "parser", "shared_page", "engine", "handoff") for unit in index.stages[stage].units} == {("not_run", "not_applicable")}
    assert {line["case_id"]: line["status"] for line in results_of(folder)}[photo] == "not_scored"
    assert measures_by_case(folder)[photo] == {"not_comparable": "not_applicable"}  # not scored: a word, no count of any kind


# --- SC-13: known-good inputs (FR-20; plan P9a) -----------------------------------------------------------------------------------------------------------------------

def pinned_mismatches():
    """The pinned text-PDF mismatch set (plan P6): {case id: {page: counts}}. The ids are read from the pin, never written here."""
    return json.loads(PIN.read_text(encoding="utf-8"))


def error_counts(group):
    """The error counts of a measure group: its count-valued measures other than sizes and box overlap."""
    return {name: value["n"] for name, value in group.items() if isinstance(value, dict) and "n" in value and name not in measures_module.SIZE_MEASURES and name != "box_overlap"}


@pytest.fixture(scope="module")
def known(syn, tmp_path_factory):
    """A known-good run (stub reasoning only) over FX-SUB, every case of the pinned mismatch set (today `f2ecd79187d36774`, which FX-SUB does not hold) and the first
    picture whose boxes the generator knows (a `spans` reading)."""
    boxed = next(case.id for case in fx.photo_cases(syn) if truth_module.read_truth(case)["boxes"] == "known")
    ids = list(dict.fromkeys([*fx.sub_ids(syn), *pinned_mismatches(), boxed]))
    corpus = fx.make_sub(syn.root, tmp_path_factory.mktemp("known") / "corpus", ids)
    with fx.recording_model() as server:
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, known_good=True)
        requests, raw = list(server["requests"]), list(server["raw_requests"])
    return {"corpus": corpus, "folder": folder, "ids": ids, "boxed": boxed, "requests": requests, "raw": raw}


def test_sc13_1_a_known_good_photo_is_read_from_its_truth_with_no_vision_request_and_every_reader_and_parser_count_is_zero(known):
    corpus, folder = known["corpus"], known["folder"]
    chat = known["requests"]
    assert chat and not any("image_url" in json.dumps(body) for body in chat) and {body["model"] for body in chat} == {"synthetic-reasoning"}  # C-REQ: no vision request
    assert not any(b"synthetic-vision" in raw for _, raw in known["raw"])
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert manifest["capture"] == {"stages": True, "mode": "known_good"} and [entry["name"] for entry in manifest["candidates"]] == ["synthetic@known-good"]
    assert manifest["candidates"][0]["vision"] == "" and manifest["candidates"][0]["identity"]["vision"] == {}  # no vision model anywhere in the run
    lines = results_of(folder)
    assert sorted(line["case_id"] for line in lines) == sorted(known["ids"]) and {line["candidate"] for line in lines} == {"synthetic@known-good"}
    photos = {case.id for case in fx.photo_cases(corpus)}
    for line in measure_lines(folder):
        measures = line["measures"]
        assert "reader" in measures, line["case_id"]
        group = measures["reader"]["photo"] if line["case_id"] in photos else measures["reader"]["text_pdf"]
        assert error_counts(group) and set(error_counts(group).values()) == {0}, line["case_id"]  # reader: zero errors, with something counted
        if line["case_id"] in photos:
            assert set(error_counts(measures["parser"]).values()) <= {0}, line["case_id"]
    formats = {line["case_id"]: line["reading_format"] for line in lines}
    assert formats[known["boxed"]] == "spans" and {formats[case_id] for case_id in photos if case_id != known["boxed"]} <= {"v7-lines", "spans"}
    shared = json.loads((stage_folder(folder, known["boxed"], "synthetic@known-good") / "shared_page" / "page-1.json").read_text(encoding="utf-8"))
    assert shared["positioned"] is not None and shared["positioned"]["eligibility"] == "eligible"  # the boxes give the shadow engine a positioned page
    assert (stage_folder(folder, known["boxed"], "synthetic@known-good") / "engine" / "page-1.json").is_file()


def test_sc13_2_a_known_good_text_pdf_reads_the_pinned_pages_from_truth_and_every_other_page_from_its_text_layer_with_zero_errors(known, syn):
    folder, corpus = known["folder"], known["corpus"]
    pinned = pinned_mismatches()
    assert pinned and set(pinned) <= set(known["ids"])
    lines = {line["case_id"]: line for line in results_of(folder)}
    for case in corpus.cases(("admitted",), "all"):
        if case.original.suffix != ".pdf":
            continue
        found = lines[case.id]["details"]["known_good"]
        assert found == {"text_pages": case.info.pages, "from_truth": len(pinned.get(case.id, {}))}, case.id  # the pinned pages from truth, the others not
        measures = next(line["measures"] for line in measure_lines(folder) if line["case_id"] == case.id)
        assert set(error_counts(measures["reader"]["text_pdf"]).values()) == {0}, case.id  # extraction errors: none, even on the pinned page
        assert set(error_counts(measures["shared_page"]).values()) == {0}, case.id  # converter errors: none
        truth = truth_module.read_truth(case)
        for number, page in enumerate(truth["pages"], 1):
            kept = json.loads((stage_folder(folder, case.id, "synthetic@known-good") / "reader" / f"page-{number}.json").read_text(encoding="utf-8"))
            assert [line["text"] for line in kept["lines"]] == [line["text"] for line in page["lines"]], (case.id, number)
        assert all(line["status"] != "error" for line in [lines[case.id]]) and "pdf_table_ambiguous" not in json.dumps(lines[case.id]["details"])
    total = sum(entry["text_pages"] for entry in (line["details"].get("known_good", {"text_pages": 0}) for line in lines.values()))
    truthful = sum(len(pages) for pages in pinned.values())
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert f"Text-PDF pages read from truth: {truthful} of {total}." in report
    assert json.loads((folder / "run.json").read_text(encoding="utf-8"))["known_good"] == {"text_pages": total, "from_truth": truthful}


def test_sc13_2_the_same_pages_of_a_normal_capture_still_report_the_real_extraction_error(syn, tmp_path):
    """The substitution is a known-good run's alone: a capture of the pinned case reports the text layer's mismatch as a reader error (plan P6)."""
    pinned = pinned_mismatches()
    corpus = fx.make_sub(syn.root, tmp_path / "corpus", list(pinned))
    with fx.recording_model() as server:
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
    for case_id, pages in pinned.items():
        reader = next(line["measures"] for line in measure_lines(folder) if line["case_id"] == case_id)["reader"]["text_pdf"]
        assert reader["lines_missing"]["n"] >= sum(counts["missing"] for counts in pages.values())
        assert reader["lines_extra"]["n"] >= sum(counts["extra"] for counts in pages.values())


def test_sc13_substitution_replaces_only_a_page_whose_text_layer_is_not_the_truth_and_keeps_the_layout(tmp_path):
    manifest = [{"number": 1, "method": "embedded_text", "text": "A\nB", "regions": [], "layout": {"raw_text": "A\nB", "words": [1, 2]}},
                {"number": 2, "method": "embedded_text", "text": "C1\nC2\nD", "regions": [], "layout": {"raw_text": "C1\nC2\nD", "words": [3]}},
                {"number": 3, "method": "vision_model", "text": "", "regions": [], "layout": {"raw_text": "", "words": []}}]
    (tmp_path / "pages.json").write_text(json.dumps(manifest), encoding="utf-8")
    truth = {"pages": [{"page": number, "lines": [{"text": text, "indent": 0} for text in lines]} for number, lines in ((1, ["A", "B"]), (2, ["C", "D"]), (3, ["E"]))]}
    assert seed_module.stage_truth.substitute_text(tmp_path, truth) == (2, 1)  # two text pages, one read from truth
    found = json.loads((tmp_path / "pages.json").read_text(encoding="utf-8"))
    assert found[0] == manifest[0] and found[2] == manifest[2]
    assert found[1]["text"] == found[1]["layout"]["raw_text"] == "C\nD" and found[1]["layout"]["words"] == [3]  # the layout's words stay the PDF's


def test_sc13_3_the_later_stage_counts_are_reported_in_a_section_of_their_own_and_no_rank_or_decision_input_comes_from_them(known):
    folder = known["folder"]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Known-good input (not ranked): no model is ranked." in report and "## Per-stage scorecard" in report
    for title in ("### Engine", "### Handoff", "### Reasoning and final result"):
        assert title in report
    assert not re.search(r"winner|\bbest\b|\bleader|top-ranked", report, re.IGNORECASE) and "## Decision" in report and "recommend" not in report.lower()
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    from evals.report import aggregate, decision_rows, read_lines
    results = {"synthetic@known-good": aggregate(read_lines(folder))}
    assert decision_rows(manifest, results) == []  # the known-good variant is never a decision row
    mixed = {"candidates": [{"name": "plain"}, {"name": "plain@known-good"}]}
    assert [row["name"] for row in decision_rows(mixed, {"plain": results["synthetic@known-good"], "plain@known-good": results["synthetic@known-good"]})] == ["plain"]
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert eval_report.check_summary(summary) == summary and summary["candidates"]["synthetic@known-good"]["vision"] is None
    assert any("engine" in json.dumps(line["measures"]) and "handoff" in line["measures"] for line in measure_lines(folder))  # the later stages are counted
    assert eval_report.previous_run(known["corpus"], folder, manifest) is None  # a known-good run is never diffed against a normal one


def test_sc13_a_known_good_run_never_becomes_the_previous_run_of_a_normal_run(known, tmp_path):
    corpus = Corpus(shutil.copytree(known["corpus"].root, tmp_path / "corpus", symlinks=True))
    with fx.recording_model() as server:
        server["by_schema"] = {"document_transcription": fx.stub_outputs(corpus)}
        folder = eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent)
    assert eval_report.previous_run(corpus, folder, json.loads((folder / "run.json").read_text(encoding="utf-8"))) is None  # the known-good run before it is skipped
    assert "Compared with" not in (folder / "report.md").read_text(encoding="utf-8")


def test_sc13_4_known_good_inputs_are_refused_on_a_corpus_that_is_not_synthetic_and_nothing_is_written(known, tmp_path, local_model):
    unmarked = fx.make_nomark(known["corpus"].root, tmp_path / "nomark")
    donated = fx.make_donated(tmp_path / "don", tmp_path / "work", local_model)
    for corpus in (unmarked, donated):
        before = fx.tree_of(corpus)
        with fx.recording_model() as server:
            with pytest.raises(ValueError, match="synthetic") as refused:
                eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, known_good=True)
            with pytest.raises(ValueError, match="synthetic"):
                eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, known_good=True, capture_stages=True, dry_run=True)
            assert server["requests"] == []
        assert fx.tree_of(corpus) == before and str(corpus.root) not in str(refused.value)  # C-TREE, and no path in the message


def test_sc13_known_good_is_a_run_of_its_own_and_its_dry_run_writes_nothing(known, tmp_path):
    corpus = Corpus(shutil.copytree(known["corpus"].root, tmp_path / "corpus", symlinks=True))
    before = fx.tree_of(corpus)
    said = []
    with fx.recording_model() as server:
        for options in ({"vision_only": True}, {"formats": ["spans"]}, {"compare_schema": True}):
            with pytest.raises(ValueError, match="run of their own"):
                eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=silent, known_good=True, **options)
        assert eval_run.run(corpus, fx.config_for(server), split="all", network_guard=False, echo=said.append, known_good=True, dry_run=True) is None
        assert server["requests"] == []
    assert fx.tree_of(corpus) == before
    assert any("synthetic@known-good: vision none (known-good input), reasoning synthetic-reasoning" in line for line in said)


# --- SL-14: fixes for code review round 1, part B ------------------------------------------------------------------------------------------------------------------------

def tabled_reply(case_id):
    """The truth lines of a photo case and, after them, a model-read table whose first body cell prints 1.00."""
    lines = [*fx.truth_lines(case_id), "Item | Qty | Price", "Widget | 1.00 | 5.00", "Gadget | 2.00 | 7.00"]
    at = len(lines) - 3
    raw = [{"header_rows": [{"line_index": at, "cells": ["Item", "Qty", "Price"]}],
            "rows": [{"line_index": at + 1, "cells": ["Widget", "1.00", "5.00"]}, {"line_index": at + 2, "cells": ["Gadget", "2.00", "7.00"]}]}]
    return vision_answer(lines, tables=raw)


def test_sl14_r1_8_a_handoff_cell_that_differs_from_the_shared_pages_is_counted_and_listed_where_to_look(syn, tmp_path, monkeypatch):
    case_id = fx.photo_cases(fx.make_sub(syn.root, tmp_path / "probe"))[0].id
    corpus = fx.make_sub(syn.root, tmp_path / "one", [case_id])
    base = vision_only_run(corpus, by_schema={"document_transcription": [tabled_reply(case_id)]})
    clean = measures_by_case(base)[case_id]["handoff"]
    assert clean["cells_omitted"] == {"n": 0, "of": 9} and clean["cells_changed"] == {"n": 0, "of": 9}  # nine cells of the table, none lost or altered
    real = capture_module.context_tables

    def altered(reading):  # the handoff gives 999.00 where the shared page holds 1.00
        tables = [table.model_copy(deep=True) for table in real(reading)]
        for table in tables:
            for row in [*table.header_rows, *table.rows]:
                for cell in row.cells:
                    if cell.quote == "1.00":
                        cell.quote = "999.00"
        return tables
    monkeypatch.setattr(capture_module, "context_tables", altered)
    folder = vision_only_run(corpus, by_schema={"document_transcription": [tabled_reply(case_id)]})
    monkeypatch.undo()
    handoff = measures_by_case(folder)[case_id]["handoff"]
    assert handoff["cells_changed"] == {"n": 1, "of": 9} and handoff["cells_omitted"] == {"n": 0, "of": 9}
    assert {name: value for name, value in handoff.items() if name.startswith("lines_")} == {name: value for name, value in clean.items() if name.startswith("lines_")}  # the lines are as before
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Cells changed | 1 of 9" in report.split("### Handoff")[1] and "Handoff" in listed_stages(report, case_id)  # the reader differs too (the extra table lines)
    assert "Handoff: Cells changed 1 of 9" in report
    assert "Handoff" not in listed_stages((base / "report.md").read_text(encoding="utf-8"), case_id)  # unaltered, the handoff is not listed
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert eval_report.check_summary(summary) == summary and case_id not in json.dumps(summary)


def test_sl14_r1_8_a_handoff_that_drops_a_cell_counts_it_omitted(syn, tmp_path, monkeypatch):
    case_id = fx.photo_cases(fx.make_sub(syn.root, tmp_path / "probe"))[0].id
    corpus = fx.make_sub(syn.root, tmp_path / "one", [case_id])
    real = capture_module.context_tables

    def dropped(reading):
        tables = [table.model_copy(deep=True) for table in real(reading)]
        for table in tables:
            table.rows = table.rows[:-1]
        return tables
    monkeypatch.setattr(capture_module, "context_tables", dropped)
    folder = vision_only_run(corpus, by_schema={"document_transcription": [tabled_reply(case_id)]})
    monkeypatch.undo()
    handoff = measures_by_case(folder)[case_id]["handoff"]
    assert handoff["cells_omitted"] == {"n": 3, "of": 9} and handoff["cells_changed"] == {"n": 0, "of": 9}
