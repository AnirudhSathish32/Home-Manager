"""The `spotting` reading format through capture, replay, grading and the summary (specs/eval-model-servers FR-14 - FR-17; SC-15.3 and .5 as capture builds the frame, SC-16 with V1, SC-17,
SC-18; plan P3 and P6).

Synthetic data and loopback doubles only: the receipts are the drawn layouts of `evals/receipt_layouts`, the corpus is a synthetic one in `tmp_path`, and B (the fake `openai` server)
answers every spotting request from a script. The process-wide network guard is not installed (`network_guard=False`, as tests/test_eval_model_servers_run.py).
"""

import base64
import io
import json
from pathlib import Path
import re
import types

from PIL import Image
import pytest

from evals import receipt_layouts
from evals import report as eval_report
from evals.layout_grading import HANDWRITING_FORMATS, grade_reading
from evals.replay import replay
from evals.run import load_config, run
from evals.stages import capture as stage_capture
from evals.stages import index as stage_index
from evals.stages import measures
from evals.stages.paths import enc
from evals.tasks import TASKS
from evals.tasks import receipt_layout as layout_task
from evals.tasks.transcription import NOT_PRODUCED
from home_manager.documents.format_parsers import FORMAT_PARSERS, POSITIONED_FORMATS, parse_reply
from home_manager.documents.shared_page import SharedPage
from home_manager.models import vision
from home_manager.models.vision import READING_FORMATS, reading_format, spotting_sent_size

import eval_server_fixtures as esf
from model_server import spans_answer
import stage_replay_fixtures as fx
from test_eval_model_servers_run import write_config

RECEIPT = ("grocery", "clean", 0)
SENT_BELOW = 1500
VISION_VERSION = "receipt-vision-spotting-1"
PARSER_VERSION = "spotting-parser-1"


def silent(_):
    pass


# --- SC-15.3 and .5 as capture builds the frame: `unit_entry` and `shared_pages` on a unit of a drawn receipt ------------------------------------------------------------------

def receipt_image(long_side=None):
    """FX-RL (or FX-RL-BIG when `long_side` is given): the drawn receipt and the boxes of its cells (rows of [left, top, right, bottom] in its pixels)."""
    image, boxes = receipt_layouts.draw(receipt_layouts.make(*RECEIPT))
    if long_side:
        scale = long_side / max(image.size)
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
        boxes = [[[value * scale for value in box] for box in row] for row in boxes]
    return image, boxes


def tokens_of(box, size):
    """The eight `x1 y1 ... x4 y4` values of a drawn box on the 0 - 1000 grid of an image of `size`: `round(px * 1000 / side)`."""
    left, top, right, bottom = box
    xs, ys = [round(value * 1000 / size[0]) for value in (left, right)], [round(value * 1000 / size[1]) for value in (top, bottom)]
    return [xs[0], ys[0], xs[1], ys[0], xs[1], ys[1], xs[0], ys[1]]


def reply_of(boxes, size, texts=None):
    """A spotting reply built from the drawn boxes, one piece for each (text `n<k>` unless given)."""
    flat = [box for row in boxes for box in row]
    return esf.spotting_answer([((texts or {}).get(index, f"n{index}"), tokens_of(box, size)) for index, box in enumerate(flat)]), flat


def through_capture(tmp_path, image, boxes, offset=None):
    """What capture records and saves for one photo unit of `image`: (the index entry, the positioned page, the unit, the reply, the flat drawn boxes). `offset` makes it region 2 of a
    page, placed at that point."""
    path = tmp_path / "preview.png"
    image.save(path)
    reply, flat = reply_of(boxes, image.size)
    region = types.SimpleNamespace(bbox=[offset[0], offset[1], offset[0] + image.width, offset[1] + image.height]) if offset else None
    unit = stage_capture.Unit(1, 2 if offset else None, "photo", region_box=region, image=path, image_size=(image.width, image.height) if offset else None, attempt="main", reply=reply)
    stub = types.SimpleNamespace(reading_format="spotting", units=[], apps={}, positioned={}, stages={"shared_page": []},
                                 save=lambda rel, value: stage_capture.Written("ran", None, 1, rel))
    stage_capture.CaseCapture.unit_entry(stub, unit)
    entry = stub.units[0]
    stage_capture.CaseCapture.shared_pages(stub, [unit], None, {0: object()})
    return entry, stub.positioned[0], unit, reply, flat


def to_preview(point, matrix):
    a, b, c, d, e, f = matrix
    return a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f


def preview_boxes(page):
    """Each piece's box carried to the preview by the page's own `to_preview`."""
    out = []
    for piece in page.pieces:
        (left, top), (right, bottom) = to_preview(piece.box[:2], page.to_preview), to_preview(piece.box[2:], page.to_preview)
        out.append([left, top, right, bottom])
    return out


def direct_box(tokens, size, offset=(0, 0)):
    """The box straight on the preview from a piece's tokens: `[min x / 1000 * W, min y / 1000 * H, max x ..., max y ...] + offset` (SC-15.2)."""
    xs, ys = tokens[0::2], tokens[1::2]
    return [min(xs) / 1000 * size[0] + offset[0], min(ys) / 1000 * size[1] + offset[1], max(xs) / 1000 * size[0] + offset[0], max(ys) / 1000 * size[1] + offset[1]]


def within(one, other, tolerance=1.0):
    return all(abs(a - b) <= tolerance for a, b in zip(one, other))


def check_frame(tmp_path, image, boxes, offset=None, drawn=True):
    entry, page, unit, reply, flat = through_capture(tmp_path, image, boxes, offset)
    where = tuple(offset or (0, 0))
    assert page is not None and page.eligibility == "eligible" and len(page.pieces) == len(flat)
    sent = spotting_sent_size(*image.size)
    assert entry["preprocessing"]["image_size"] == list(sent) and unit.image_size == sent  # The size actually sent, not the preview's (C-IDX).
    assert entry["preprocessing"]["scale"] == image.width / sent[0] and entry["transform"] == list(page.to_preview)
    assert page.to_preview == (image.width / sent[0], 0, 0, image.height / sent[1], where[0], where[1])
    for got, box in zip(preview_boxes(page), flat):
        assert within(got, direct_box(tokens_of(box, image.size), image.size, where))  # SC-15.2
        if drawn:
            assert within(got, [box[0] + where[0], box[1] + where[1], box[2] + where[0], box[3] + where[1]])  # SC-15.3
    return entry, page, sent


def test_sc15_capture_a_whole_image_has_each_piece_within_1_px_of_the_direct_box_and_of_the_drawn_box_though_the_sent_image_is_not_the_preview(tmp_path):
    image, boxes = receipt_image()
    assert max(image.size) < 1800
    entry, page, sent = check_frame(tmp_path, image, boxes)
    assert sent != image.size and all(side < SENT_BELOW for side in image.size)  # Doubled before the resize: the preview and the sent image differ (SC-15.5).


def test_sc15_capture_a_region_with_an_offset_lands_within_1_px_of_the_direct_box_plus_the_offset_and_of_the_drawn_box_plus_the_offset(tmp_path):
    image, boxes = receipt_image()
    entry, page, sent = check_frame(tmp_path, image, boxes, offset=(37, 412))
    assert entry["region"] == 2 and entry["transform"][4:] == [37.0, 412.0]


def test_sc15_capture_a_large_preview_keeps_the_direct_box_within_1_px_and_asserts_no_drawn_box(tmp_path):
    image, boxes = receipt_image(long_side=3000)
    entry, page, sent = check_frame(tmp_path, image, boxes, drawn=False)
    assert max(image.size) == 3000 and sent != image.size


def test_sc15_capture_a_frame_that_took_the_sent_images_pixels_for_the_previews_would_miss_the_direct_box(tmp_path):
    """The mutation SC-15.5 guards against: the same reply read through a frame with no scale between the sent image and the preview lands elsewhere."""
    image, boxes = receipt_image()
    entry, page, unit, reply, flat = through_capture(tmp_path, image, boxes)
    sent = spotting_sent_size(*image.size)
    wrong = FORMAT_PARSERS["spotting"](reply, frame=stage_capture.ImageFrame(sent[0], sent[1], (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)))
    direct = [direct_box(tokens_of(box, image.size), image.size) for box in flat]
    assert not all(within(got, want) for got, want in zip(preview_boxes(wrong), direct))
    assert all(within(got, want) for got, want in zip(preview_boxes(page), direct))


def test_sc15_capture_a_spans_unit_keeps_the_previews_size_and_a_scale_of_1(tmp_path):
    image, boxes = receipt_image()
    path = tmp_path / "preview.png"
    image.save(path)
    unit = stage_capture.Unit(1, None, "photo", image=path, attempt="main")
    stub = types.SimpleNamespace(reading_format="spans", units=[])
    stage_capture.CaseCapture.unit_entry(stub, unit)
    entry = stub.units[0]
    assert entry["preprocessing"] == {"clockwise_rotation": 0, "scale": 1.0, "image_size": list(image.size)} and entry["transform"] == [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    assert unit.transform is None


def test_sc15_capture_positioned_formats_are_spans_and_spotting_once():
    assert POSITIONED_FORMATS == ("spans", "spotting") and stage_capture.POSITIONED_FORMATS is POSITIONED_FORMATS


# --- SC-16: capture and replay of a spotting case ----------------------------------------------------------------------------------------------------------------------------

MODEL_B = "paddle-ocr-vl/../" + fx.marker("B", "model")  # Not a plain label: a summary must not copy it (FR-35).


def good_pieces(case):
    return [(fx.marker(case, "reader", number) + " " + text, box) for number, (text, box) in enumerate(esf.TWO_ROWS, 1)]


def no_loc_reply(case):
    return f"{fx.marker(case, 'noloc')} Bottled Water 2.50"


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return esf.make_synthetic(tmp_path_factory.mktemp("sl09-syn") / "synthetic")


@pytest.fixture(scope="module")
def spotted(syn, tmp_path_factory):
    """FX-SUB captured with `P` (vision on B `openai` in spotting, reasoning on A): the first case read with a marked spotting reply, the second answered with `no-loc`; then a parser
    replay, a shared_page replay and an engine replay of it, with the order of every request."""
    work = tmp_path_factory.mktemp("sl09-run")
    corpus = esf.make_sub(syn.root, work / esf.MARK_DIRECTORY)
    good, bad = [case.id for case in corpus.cases(("admitted",), "all")]
    said = []
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        s.B.state["models"] = [MODEL_B]
        replies = {"good": esf.spotting_answer(good_pieces(good)), "bad": no_loc_reply(bad)}
        s.B.state["raw_outputs"] = [replies["good"], replies["bad"]]
        path = write_config(work / "p.toml", s.A.url, {"name": "P", "vision": MODEL_B, "vision_url": s.B.url, "vision_provider": "openai", "reading_format": "spotting",
                                                       "reasoning": "synthetic-reasoner"}, sampling="temperature = 0.1")
        folder = run(corpus, load_config(path), split="all", network_guard=False, echo=said.append)
        sent = [json.loads(entry[4]) for entry in s.order.posts(0, "B")]
        mark = s.order.mark()
        parser = replay(corpus, folder.name, "parser", network_guard=False, echo=silent)
        shared = replay(corpus, folder.name, "shared_page", network_guard=False, echo=silent)
        engine = replay(corpus, shared.name, "engine", network_guard=False, echo=silent)
        yield {"corpus": corpus, "folder": folder, "good": good, "bad": bad, "replies": replies, "said": said, "sent": sent, "parser": parser, "shared": shared, "engine": engine,
               "new_requests": s.order.since(mark)}


def case_folder(folder, case_id, run_index=0):
    return Path(folder) / "stages" / enc("P") / case_id / str(run_index)


def index_of(folder, case_id):
    return stage_index.load(case_folder(folder, case_id) / "stages.json")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def lines_of(folder):
    return [json.loads(text) for text in (Path(folder) / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def sent_size(body):
    """The size of the image a vision request carried."""
    url = next(part["image_url"]["url"] for message in body["messages"] for part in message["content"] if part.get("type") == "image_url")
    return Image.open(io.BytesIO(base64.b64decode(url.partition(",")[2]))).size


def test_sc16_1_the_stage_index_has_the_spotting_versions_the_size_actually_sent_a_transform_and_the_runs_identity(spotted):
    found = index_of(spotted["folder"], spotted["good"])
    assert found.versions.reader == VISION_VERSION == READING_FORMATS["spotting"] and found.versions.parser == PARSER_VERSION
    (unit,) = found.units
    assert tuple(unit.preprocessing.image_size) == sent_size(spotted["sent"][0])
    preview = Image.open(spotted["corpus"].case(spotted["good"]).original).size  # A synthetic scan's preview is its original.
    assert unit.preprocessing.scale == preview[0] / unit.preprocessing.image_size[0]
    assert unit.transform[0] == unit.preprocessing.scale and unit.transform[3] == preview[1] / unit.preprocessing.image_size[1] and unit.transform[4:] == (0.0, 0.0)
    entry = read_json(Path(spotted["folder"]) / "run.json")["candidates"][0]
    assert found.identity.model_dump(mode="json") == entry["identity"]


def test_sc16_2_the_reader_artifact_is_the_raw_reply_b_sent_tokens_and_all(spotted):
    raw = (case_folder(spotted["folder"], spotted["good"]) / "reader" / "page-1-main.txt").read_bytes()
    assert raw == spotted["replies"]["good"].encode("utf-8") and b"<|LOC_" in raw


def test_sc16_3_the_parser_artifact_is_the_spotting_parse_of_that_reply(spotted):
    got = read_json(case_folder(spotted["folder"], spotted["good"]) / "parser" / "page-1.json")
    assert got == stage_capture.plain(parse_reply("spotting", "main", spotted["replies"]["good"]))


def test_sc16_4_the_shared_page_holds_the_positioned_page_whose_boxes_are_within_1_px_of_the_direct_boxes(spotted):
    found = index_of(spotted["folder"], spotted["good"])
    saved = read_json(case_folder(spotted["folder"], spotted["good"]) / "shared_page" / "page-1.json")
    page = SharedPage.model_validate(saved["positioned"])
    assert page.eligibility == "eligible" and tuple(page.to_preview) == tuple(found.units[0].transform) and len(page.pieces) == 4
    size = Image.open(spotted["corpus"].case(spotted["good"]).original).size
    for got, (_, box) in zip(preview_boxes(page), esf.TWO_ROWS):
        assert within(got, direct_box(box, size))


def test_sc16_5_a_parser_replay_has_the_captured_positioned_page_no_new_request_and_both_versions(spotted):
    for case in (spotted["good"],):
        replayed = read_json(case_folder(spotted["parser"], case) / "shared_page" / "page-1.json")
        assert replayed == read_json(case_folder(spotted["folder"], case) / "shared_page" / "page-1.json") and replayed["positioned"] is not None
        found = index_of(spotted["parser"], case)
        assert found.versions.reader == VISION_VERSION and found.versions.parser == PARSER_VERSION
    assert spotted["new_requests"] == []  # The replays sent nothing to any server.


def test_sc16_6_a_later_stage_replay_runs_and_the_engine_is_not_no_positions_for_a_page_with_usable_boxes(spotted):
    for folder in (spotted["shared"], spotted["engine"]):
        found = index_of(folder, spotted["good"])
        statuses = {name: [(unit.status, unit.reason) for unit in entry.units] for name, entry in found.stages.items() if name in ("shared_page", "engine")}
        assert statuses["engine"] == [("ran", None)]
    again = read_json(case_folder(spotted["shared"], spotted["good"]) / "shared_page" / "page-1.json")
    assert again == read_json(case_folder(spotted["folder"], spotted["good"]) / "shared_page" / "page-1.json")


def measure_lines(folder):
    return {line["case_id"]: line for line in (json.loads(text) for text in (Path(folder) / "stage-measures.jsonl").read_text(encoding="utf-8").splitlines())}


def test_sc16_7_the_measures_count_boxes_rows_and_indent_and_report_no_handwriting(spotted):
    found = measure_lines(spotted["folder"])[spotted["good"]]["measures"]
    photo, parsed = found["reader"]["photo"], found["parser"]
    for key in ("boxes_unusable", "indent_wrong", "cells_wrong", "rows_split", "rows_merged"):
        assert isinstance(photo[key], dict), key  # A count, not `unsupported` and not `not_checked`.
    assert photo["boxes_unusable"] == {"n": 0, "of": 4} and photo["box_overlap"] == measures.NOT_CHECKED  # Spotting boxes are 0 - 1000, not preview pixels (P6).
    assert isinstance(parsed["boxes_unusable"], dict) and isinstance(parsed["boxes_transformed"], dict) and parsed["boxes_transformed"] == {"n": 0, "of": 4}
    assert not [key for key in {**photo, **parsed} if "handwrit" in key]
    reply = spotted["replies"]["good"]
    assert measures.reply_rows("spotting", reply)[1] == [(text, box) for text, box, _ in measures.spotting_pieces(reply)]
    assert "spotting" not in HANDWRITING_FORMATS and "spans" in HANDWRITING_FORMATS


def test_sc16_8_the_version_labels_in_report_md_and_summary_json_are_the_spotting_ones_never_unlabelled(spotted):
    capture_report = (Path(spotted["folder"]) / "report.md").read_text(encoding="utf-8")
    assert f"Reading format: spotting ({VISION_VERSION})." in capture_report
    replayed = (Path(spotted["parser"]) / "report.md").read_text(encoding="utf-8")
    assert f"parser {PARSER_VERSION} then {PARSER_VERSION}" in replayed and eval_report.UNLABELLED not in replayed.split("Stage versions", 1)[1].splitlines()[0]
    assert read_json(Path(spotted["parser"]) / "summary.json")["stage_versions"]["parser"] == PARSER_VERSION
    assert eval_report.version_label(VISION_VERSION) == VISION_VERSION and eval_report.version_label(PARSER_VERSION) == PARSER_VERSION


def test_sc16_v1_a_no_loc_reply_leaves_no_positioned_page_and_the_line_is_parse_fail_without_quoting_the_reply(spotted):
    """The contract also asks for the `reader` artifact of this case. The app saves a reading only when its reader parsed the reply, so a reply that fails to parse leaves capture no
    saved reading and no raw reply to copy: every stage of the case is `missing` (`not_produced`), as it is today for any format whose reply fails to parse. See the SL-09 handoff."""
    where = case_folder(spotted["folder"], spotted["bad"])
    found = index_of(spotted["folder"], spotted["bad"])
    assert found.units == [] and all(entry.status == "missing" and entry.reason == "not_produced" for entry in found.stages.values())
    assert sorted(path.name for path in where.iterdir()) == ["stages.json"]  # No positioned page, no shared_page folder.
    line = next(line for line in lines_of(spotted["folder"]) if line["case_id"] == spotted["bad"])
    assert line["status"] == "read_failed" and line["details"]["failure"] == "parse_fail" and "location" in line["details"]["error"].lower()
    assert fx.marker(spotted["bad"], "noloc") not in json.dumps(line)


# --- SC-17: grading a spotting output --------------------------------------------------------------------------------------------------------------------------------------

DINING = next(case for case in layout_task.cases() if case["input"] == {"family": "dining", "condition": "clean", "index": 0})
GRADED_KEYS = ("rows", "lines", "whole", "split", "merged", "missing", "extra", "out_of_order", "amounts", "amounts_read", "amounts_on_row", "amounts_wrong", "amounts_missing",
               "indent_reported", "indented_rows", "indented_right", "indented_wrong", "indented_unknown", "edge_rows", "edge_right", "edge_wrong", "edge_unknown",
               "cells_reported", "cell_rows", "cell_rows_match", "position_reported", "align_rows", "align_right", "usable_share", "overlap")


def spotting_output(case, monkeypatch):
    """What `receipt_layout.run` returns for `case` when the model answers with a spotting reply built from the case's drawn boxes (0 - 1000 of the drawn image)."""
    receipt = receipt_layouts.make(case["input"]["family"], case["input"]["condition"], case["input"]["index"])
    image, boxes = receipt_layouts.draw(receipt)
    reply, flat = reply_of(boxes, image.size, {index: cell["text"] for index, cell in enumerate(cell for row in case["expected"]["rows"] for cell in row["cells"])})
    monkeypatch.setattr(layout_task, "transcribe", lambda config, path, work: vision._reading(parse_reply("spotting", "main", reply), reply, "main"))
    with reading_format("spotting"):
        return layout_task.run(case, None, None), image.size


def line_of(case, graded, output):
    return {"status": "ok", "grades": graded, "output": output, "tags": case["tags"], "failure": None}


def positions_row(table):
    """The cells of the candidate's row of the "Positions the model reported" table, by their header."""
    head = next(line for line in table if line.startswith("| Candidate | Indented"))
    names = [cell.strip() for cell in head[1:-1].split("|")]
    row = next(line for line in table if line.startswith("| P |") and line.count("|") == head.count("|"))
    return dict(zip(names, [cell.strip() for cell in row[1:-1].split("|")]))


def test_sc17_1_a_spotting_output_is_graded_for_rows_money_indent_cells_alignment_and_positions(monkeypatch):
    output, size = spotting_output(DINING, monkeypatch)
    assert output["format"] == "spotting" and all(0 <= value <= size[0] for piece in output["spans"] for value in (piece["box"][0], piece["box"][2]))
    checks = layout_task.grade(DINING, output)["checks"]
    for key in GRADED_KEYS:
        assert checks[key] is not None, key
    assert checks["indent_reported"] and checks["cells_reported"] and checks["position_reported"] and checks["align_rows"] > 0 and checks["cell_rows"] > 0
    assert checks["usable_share"] == 1.0 and checks["overlap"] > 0.8  # Boxes in the drawn image's pixels compare with the drawn boxes.
    assert checks["amounts_on_row"] == checks["amounts"] > 0 and checks["whole"] == checks["rows"]
    assert (checks["handwritten_expected"], checks["handwritten_reported"], checks["handwritten_correct"]) == (0, 0, 0)  # Never counted for a format with no such field.


def test_sc17_1_the_report_shows_handwriting_not_reported_for_spotting_and_a_count_for_spans_and_numbers_for_everything_else(monkeypatch):
    output, _ = spotting_output(DINING, monkeypatch)
    graded = layout_task.grade(DINING, output)
    spotting = positions_row(layout_task.reading_table("spotting", {"P": [line_of(DINING, graded, output)]}))
    spans = positions_row(layout_task.reading_table("spans", {"P": [line_of(DINING, graded, output)]}))
    assert spotting["Handwriting precision / recall"] == "not reported" and spans["Handwriting precision / recall"] != "not reported"
    for column in ("Indented rows right", "Edge rows right", "Rows with cells right", "Alignment right", "Usable boxes", "Median overlap"):
        assert spotting[column] != "not reported" and spotting[column] == spans[column], column


def test_sc17_2_the_same_boxes_as_a_spans_page_give_equal_counts_for_every_kind_but_handwriting(monkeypatch):
    output, size = spotting_output(DINING, monkeypatch)
    pieces = [(piece["text"], piece["box"], False) for piece in output["spans"]]
    parsed = parse_reply("spans", "main", json.dumps(spans_answer(pieces)))
    as_spans = {"format": "spans", "lines": [[text, indent] for text, indent in parsed.lines], "rows": parsed.rows, "spans": parsed.spans, "text": output["text"]}
    got, want = grade_reading(DINING["expected"], output), grade_reading(DINING["expected"], as_spans)
    for key in GRADED_KEYS:
        assert got[key] == want[key], key
    assert got["handwritten_expected"] == 0


def test_sc17_3_a_table_case_read_in_spotting_is_graded_on_its_text_with_the_tables_not_produced():
    module = TASKS["transcription"]
    case = next(case for case in module.cases() if "tables" in case["expected"])
    output = {"format": "spotting", "text": case["expected"]["text"], "lines": [], "tables": []}
    checks = module.grade(case, output)["checks"]
    assert checks["tables"] == NOT_PRODUCED and "all_table_cells" not in checks and "no_wrong_column_values" not in checks
    assert checks["tables"] == module.grade(case, {**output, "format": "spans"})["checks"]["tables"]
    assert module.grade(case, {**output, "format": "v7-lines"})["checks"].get("tables") != NOT_PRODUCED  # A format that asks for tables is graded on them.


# --- SC-18: summary.json gains only the label -----------------------------------------------------------------------------------------------------------------------------

def private_markers(spotted):
    return [fx.marker(spotted["good"], "reader", number) for number in range(1, 5)] + [fx.marker(spotted["bad"], "noloc"), fx.marker("B", "model"), esf.MARK_DIRECTORY]


def four_numbers(value):
    """True when `value` holds a list of exactly four numbers (a box) anywhere inside."""
    if isinstance(value, list):
        return (len(value) == 4 and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)) or any(four_numbers(item) for item in value)
    return isinstance(value, dict) and any(four_numbers(item) for item in value.values())


def test_sc18_1_the_summary_passes_its_check_and_labels_p_as_spotting(spotted):
    data = read_json(Path(spotted["folder"]) / "summary.json")
    eval_report.check_summary(data)
    assert data["candidates"]["P"]["reading_format"] == "spotting"
    eval_report.rebuild(spotted["corpus"], Path(spotted["folder"]))
    eval_report.check_summary(read_json(Path(spotted["folder"]) / "summary.json"))


def test_sc18_2_no_private_string_reaches_the_summary_or_the_terminal_and_the_allowlist_is_chs(spotted):
    markers = private_markers(spotted)
    summary = (Path(spotted["folder"]) / "summary.json").read_bytes()
    assert esf.no_markers(summary, markers) and b"PRIVATE" not in summary
    terminal = "\n".join(spotted["said"]).encode("utf-8")
    assert esf.no_markers(terminal, markers) and b"PRIVATE" not in terminal
    ch6 = json.loads((Path(__file__).parent / "eval_model_servers_data" / "ch" / "ch6.json").read_text(encoding="utf-8"))
    assert set(eval_report.allowed_keys()) == {*ch6["allowed_keys"], "no_donated_reading"}  # No provider, thinking or per-candidate temperature (OD-6); donate-raw-replies HD-3/E3: plus exactly this one


def test_sc18_3_no_box_is_in_the_summary(spotted):
    assert not four_numbers(read_json(Path(spotted["folder"]) / "summary.json"))
    assert four_numbers({"a": [[1, 2, 3, 4]]}) and not four_numbers({"a": [1, 2, 3]})


def test_sc18_4_a_reading_format_that_is_not_a_known_one_is_still_refused(spotted):
    data = read_json(Path(spotted["folder"]) / "summary.json")
    data["candidates"]["P"]["reading_format"] = "nope"
    with pytest.raises(ValueError):
        eval_report.check_summary(data)
