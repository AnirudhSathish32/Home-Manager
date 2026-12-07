"""specs/stage-replay-evals measures against truth, on synthetic data only (test-contract.md SC-09, SC-10, CK-TRUTH). Tests: `truth`, `sc09` (parser fidelity on committed
fixtures), `sc10` (the per-stage scorecard of a capture run), `vision_candidates` (SC-06-V3)."""

import hashlib
import json
from pathlib import Path
import re
import shutil

import pytest

from evals import report as eval_report
from evals import run as eval_run
from evals import synthetic
from evals.corpus import Corpus
from evals.layout_grading import grade_reading
from evals.stages import measures as measures_module
from evals.stages import report as stage_report
from evals.stages import truth as truth_module
from home_manager.documents.format_parsers import FORMAT_PARSERS, ImageFrame, parse_reply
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
    assert set(card) <= {"reader", "parser", "final"} and set(card["reader"]) == {"photo", "text_pdf"}
    # The planted defects are single counts, so they are suppressed rather than printed; a measure with no error has no `n`.
    assert card["reader"]["photo"]["lines_missing"]["n"] == {"suppressed": True} and card["reader"]["photo"]["lines_missing"]["of"] >= 3
    assert "n" not in card["reader"]["photo"]["money_wrong"] and card["reader"]["photo"]["money_wrong"]["of"] >= 3
    assert not re.search(r"[0-9a-f]{16,}", json.dumps(summary).replace(summary["run_id"], ""))


def test_sc10_the_measures_file_holds_counts_and_words_only(scored):
    _, folder, _, _ = scored
    allowed = set(measures_module.MEASURE_NAMES)

    def walk(value, key=None):
        if isinstance(value, dict):
            for name, item in value.items():
                assert name in allowed | {"reader", "parser", "final", "photo", "text_pdf", "n", "of", "seconds"}, name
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
