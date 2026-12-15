"""The shared page type, the converters that make it from saved readings, and the version pins (specs/reading-stages: CK-TYPE.1 – .5 and .7, SC-09.5 – .6, SC-18).

Unit level: no store, no model. Inputs are synthetic: the PDF generators' case 0 read by the real reader, the saved readings of
tests/reading_stages_fixtures.py (`saved_readings`), and the issue codes added to a copy of a layout (the plan's TP-U doubles).
Run: `pytest tests/test_shared_page.py -k "type or converter or pins or parser"`. The parser tests (SC-03-P, SC-18's parser pairs) read tests/reading_stages_data/parsers.json, what today's reader built from
each row's reply at b98b017 (never regenerated).
"""

import builtins
import gc
import json
from pathlib import Path
import random
import shutil
import socket
import time
from types import SimpleNamespace

from PIL import Image, ImageDraw
from pydantic import ValidationError
import pytest

from home_manager.documents import format_parsers, page_converters
from home_manager.documents.format_parsers import FORMAT_PARSERS, FormatError, ImageFrame, parse_reply
from home_manager.documents.layout_context import native_page
from home_manager.documents.page_converters import (
    CACHE,
    ConversionError,
    convert_layout,
    convert_saved_image,
    convert_saved_image_page,
    pages_of,
    shared_of,
    vision_grids,
)
from home_manager.documents.pdf_layout import visual_box
from home_manager.documents.pdf_reader import GROUP_VERSIONS, PDF_VERSIONS, read_result
from home_manager.documents.receipt_schema import PARSER_VERSION, VisionTables
from home_manager.documents.shared_page import Grid, GridCell, Piece, PositionedLine, SharedPage, Source, model_grids, printed_grids
from home_manager.models.vision import VISION_VERSION, VisionText
import reading_stages_fixtures as rsf

TEXT_GENERATORS = rsf.PIN_GENERATORS


@pytest.fixture(scope="module")
def sources():
    return rsf.pin_sources()


def pdf_pages(sources, kinds=TEXT_GENERATORS):
    return [(kind, page) for kind in kinds for page in sources[f"generator-{kind}"].pages]


def with_issues(page, issues):
    """A copy of a text page whose layout carries exactly `issues` (the plan's issue-injection double for TP-U, applied to the loaded page)."""
    layout = page.layout.model_copy(update={"issues": list(issues), "coverage": "needs_review" if issues else page.layout.coverage})
    return page.model_copy(update={"layout": layout})


def printed_table_page(sources):
    return next(page for kind, page in pdf_pages(sources) if page.layout.tables)


def minimal_page(**changes):
    values = dict(number=1, source=Source(reader="vision_model", path="photo", producer="test", producer_version="test-1"), text="", lines=[], eligibility="no_positions")
    values.update(changes)
    return SharedPage(**values)


def spans_like_page():
    """A page with boxes of the kind a spans reply gives (image pixels, mapped to the preview), built by hand: the parser that makes one is SL-05's."""
    return minimal_page(
        text="Total 3.00", pieces=[Piece(id="piece-1", text="Total", box=(0.0, 0.0, 40.0, 12.0)), Piece(id="piece-2", text="3.00", box=(50.0, 0.0, 90.0, 12.0))],
        layout_lines=[PositionedLine(id="row-1", text="Total 3.00", piece_ids=["piece-1", "piece-2"])], coordinate_system="image_pixels", to_preview=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0),
        text_size=12.0, eligibility="eligible")


# --- CK-TYPE.1 – .4: the type -------------------------------------------------------------------------------------------------------------------------------


def test_type_validates_with_and_without_boxes_and_a_page_with_boxes_names_its_coordinate_system(sources):
    without = pages_of(sources["receipt-vision-v7-indent"])[0]
    assert without.coordinate_system is None and not without.pieces
    with_boxes = spans_like_page()
    assert with_boxes.coordinate_system == "image_pixels" and with_boxes.to_preview is not None
    assert SharedPage.model_validate(with_boxes.model_dump(mode="json")) == with_boxes
    boxes = with_boxes.model_dump()
    with pytest.raises(ValidationError):
        SharedPage.model_validate({**boxes, "coordinate_system": None, "to_preview": None, "eligibility": "no_positions"})
    with pytest.raises(ValidationError):
        SharedPage.model_validate({**boxes, "coordinate_system": None})
    with pytest.raises(ValidationError):
        SharedPage.model_validate({**boxes, "to_preview": None})
    with pytest.raises(ValidationError):
        SharedPage.model_validate({**boxes, "eligibility": "no_positions"})
    with pytest.raises(ValidationError):
        minimal_page(coordinate_system="pdf_canvas", eligibility="eligible")  # a coordinate system with no mapping to the preview
    with pytest.raises(ValidationError):
        SharedPage.model_validate({**boxes, "layout_lines": [{"id": "row-1", "text": "x", "piece_ids": ["piece-404"]}]})


def schema_names(schema, found=None):
    """Every property name, definition name, enum value and const in a JSON schema, recursively."""
    found = set() if found is None else found
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in ("properties", "$defs"):
                found.update(value)
            if key == "enum":
                found.update(map(str, value))
            if key == "const":
                found.add(str(value))
            schema_names(value, found)
    elif isinstance(schema, list):
        for item in schema:
            schema_names(item, found)
    return found


def test_type_schema_has_a_version_and_nothing_only_the_pdf_reader_understands():
    schema = SharedPage.model_json_schema()
    names = schema_names(schema)
    assert not names & {"characters", "coverage", "overlapping_text", "unicode_mapping", "degenerate_glyph", "glyph_outside_page", "unresolved_columns"}
    assert not {name for name in names if name in ("PDFTable", "PDFCell", "PDFLayout", "PDFWord", "PDFCharacter")}
    text = json.dumps(schema)
    assert not any(word in text for word in ("PDFTable", "PDFCell", "PDFLayout"))
    assert schema["properties"]["version"]["const"] == 1 and SharedPage(**minimal_page().model_dump()).version == 1


def test_type_grid_origin_is_exactly_the_three_origins():
    assert Grid.model_json_schema()["properties"]["origin"]["enum"] == ["pdf_text", "vision_model", "text_separators"]
    assert SharedPage.model_json_schema()["properties"]["eligibility"]["enum"] == ["eligible", "no_positions", "untrusted_positions", "model_tables_preferred"]


def grid_of(origin="vision_model", **changes):
    values = dict(id="t", origin=origin, row_count=2, column_count=2, header_rows=[0], row_ids=["t-r0", "t-r1"],
                  cells=[GridCell(id=f"c{row}{column}", text="x", row=row, column=column, line_ids=[], piece_ids=[]) for row in range(2) for column in range(2)])
    values.update(changes)
    return Grid(**values)


def test_type_a_grid_must_fit_and_a_page_without_positions_has_no_printed_grid():
    with pytest.raises(ValidationError):
        grid_of(row_ids=["only-one"])
    with pytest.raises(ValidationError):
        grid_of(header_rows=[5])
    with pytest.raises(ValidationError):
        grid_of(cells=[GridCell(id="a", text="x", row=0, column=0, column_span=3, line_ids=[], piece_ids=[])])
    with pytest.raises(ValidationError):
        grid_of(cells=[GridCell(id="a", text="x", row=0, column=0, line_ids=[], piece_ids=[]), GridCell(id="b", text="y", row=0, column=0, line_ids=[], piece_ids=[])])
    with pytest.raises(ValidationError):
        minimal_page(tables=[grid_of("pdf_text")])
    assert minimal_page(tables=[grid_of("text_separators")]).tables[0].origin == "text_separators"
    assert [grid.origin for grid in printed_grids(minimal_page(tables=[grid_of("vision_model")]))] == []
    assert [grid.origin for grid in model_grids(minimal_page(tables=[grid_of("vision_model")]))] == ["vision_model"]


def vision_cells(table):
    return [(cell.id, cell.quote, cell.line_id) for row in (*table.header_rows, *table.rows) for cell in row.cells]


def test_type_every_table_is_one_neutral_grid_tagged_with_its_origin(sources):
    # A printed table: pdf_text, with the layout's own ids and the `{table.id}-row-{n}` row ids.
    page = printed_table_page(sources)
    shared = convert_layout(page)
    assert [(grid.id, grid.origin) for grid in printed_grids(shared)] == [(table.id, "pdf_text") for table in page.layout.tables]
    for table, grid in zip(page.layout.tables, printed_grids(shared)):
        assert (grid.row_count, grid.column_count, grid.header_rows) == (table.rows, table.columns, table.header_rows)
        assert grid.row_ids == [f"{table.id}-row-{index}" for index in range(table.rows)]
        assert [(c.id, c.text, c.row, c.column, c.row_span, c.column_span, c.line_ids, c.piece_ids) for c in grid.cells] == [
            (c.id, c.text, c.row, c.column, c.row_span, c.column_span, c.line_ids, c.word_ids) for c in table.cells]
    # A page whose loaded vision tables are origin `reported`: vision_model grids equal to them; pipe-rebuilt ones (`text_separators`) keep their tag.
    v1, v2 = sources["pdf-pages-v1"], sources["pdf-pages-v2-tables"]
    claimed = v2.pages[1]
    assert claimed.vision_tables.origin == "reported"
    claimed_grids = convert_layout(claimed).tables
    assert [grid.origin for grid in claimed_grids] == ["vision_model"] * len(claimed.vision_tables.tables) and claimed_grids
    for table, grid in zip(claimed.vision_tables.tables, claimed_grids):
        assert (grid.id, grid.header_rows, grid.row_ids) == (table.id, list(range(len(table.header_rows))), [row.id for row in (*table.header_rows, *table.rows)])
        assert [(c.id, c.text, c.line_ids) for c in grid.cells] == [(i, q, [line]) for i, q, line in vision_cells(table)]
    for source in (v1.pages[0], v2.pages[0]):
        assert source.vision_tables.origin == "text_separators"
        shared = convert_layout(source)
        assert [grid.origin for grid in shared.tables] == ["text_separators"] * len(source.vision_tables.tables) and shared.tables
        assert not printed_grids(shared)
    # A saved image reading without tables whose lines carry a pipe table: rebuilt on load, `text_separators`.
    body = sources["receipt-vision-v5-text"].model_dump(mode="json")
    texts = ["Itemised statement", "Description | Amount", "Coffee beans | 14.50", "Filter papers | 3.20"]
    body.update(lines=[{"id": f"line-{n}", "text": text, "block_ids": []} for n, text in enumerate(texts, 1)], model_text="\n".join(texts), extracted_text="\n".join(texts),
                vision_tables=None)
    loaded = read_result(body)
    assert loaded.vision_tables is not None and loaded.vision_tables.origin == "text_separators"
    image = convert_saved_image(loaded)[0]
    assert [grid.origin for grid in image.tables] == ["text_separators"] and image.eligibility == "no_positions"


def test_type_pieces_copy_the_words_and_carry_a_box_baseline_and_size(sources):
    for kind, page in pdf_pages(sources):
        shared = convert_layout(page)
        assert [piece.id for piece in shared.pieces] == [word.id for word in page.layout.words]
        for piece, word in zip(shared.pieces, page.layout.words):
            assert (piece.text, piece.box) == (word.text, word.bbox)
            assert piece.baseline is not None and piece.size is not None, kind
            assert piece.glyph_boxes == [page.layout.characters[index].bbox for index in word.character_indexes]
        assert [(line.id, line.text, line.piece_ids) for line in shared.layout_lines] == [(line.id, line.text, line.word_ids) for line in page.layout.lines]
        assert [(block.id, block.line_ids, block.table_id) for block in shared.blocks] == [(block.id, block.line_ids, block.table_id) for block in page.layout.blocks]
        assert [block.kind == "table" for block in shared.blocks] == [block.kind == "table" for block in page.layout.blocks]
        assert shared.coordinate_system == "pdf_canvas" and shared.to_preview == page.layout.page_to_preview and shared.text == page.layout.raw_text
        assert shared.lines == page.lines
    for name in ("pdf-pages-v1", "pdf-pages-v2-tables"):
        assert all(not convert_layout(page).pieces for page in sources[name].pages)
    for name in ("receipt-vision-v7-indent", "receipt-images-v3-indent", "receipt-ocr-v1"):
        assert all(not page.pieces for page in pages_of(sources[name]))


def test_type_text_size_is_the_median_glyph_size_or_none(sources):
    page = printed_table_page(sources)
    sizes = sorted(c.font_size for c in page.layout.characters if c.bbox and not c.generated and c.text and not c.text.isspace())
    expected = (sizes[len(sizes) // 2] if len(sizes) % 2 else (sizes[len(sizes) // 2 - 1] + sizes[len(sizes) // 2]) / 2)
    assert convert_layout(page).text_size == expected
    assert convert_layout(page.model_copy(update={"layout": page.layout.model_copy(update={"characters": [], "words": [], "lines": [], "blocks": [], "tables": []})})).text_size is None


# --- CK-TYPE.5: the verdict -----------------------------------------------------------------------------------------------------------------------------------


def test_type_verdict_is_eligible_exactly_when_the_page_is_a_native_page(sources):
    verdicts = {"eligible": 0, "other": 0}
    for kind, page in pdf_pages(sources):
        shared = convert_layout(page)
        assert (shared.eligibility == "eligible") == bool(native_page(page)), kind
        verdicts["eligible" if shared.eligibility == "eligible" else "other"] += 1
    assert verdicts["eligible"] and shared.source.reader == "pdf_text"


@pytest.mark.parametrize("code", ["overlapping_text", "unicode_mapping", "degenerate_glyph"])
def test_type_verdict_names_untrusted_positions_for_each_untrusted_issue_code(sources, code):
    page = with_issues(printed_table_page(sources), [code])
    assert not native_page(page)
    assert convert_layout(page).eligibility == "untrusted_positions"


def test_type_verdict_for_a_real_overlapping_pdf_and_a_page_with_only_model_tables():
    overlapped = rsf.read_pdf_pages([{"items": [item for _ in range(2) for item in rsf.statement_gen.layout(0).pages[0]["items"]]}]).pages[0]
    assert "overlapping_text" in overlapped.layout.issues and not native_page(overlapped)
    assert convert_layout(overlapped).eligibility == "untrusted_positions"
    piped = rsf.read_pdf_pages([rsf.PIPE_PAGE]).pages[0]
    assert not piped.layout.tables and piped.vision_tables and piped.vision_tables.tables and not native_page(piped)
    shared = convert_layout(piped)
    assert shared.eligibility == "model_tables_preferred" and shared.coordinate_system == "pdf_canvas"
    # N8: `complete_pdf` saves a pipe-rebuilt table of a v3/v4 page with the tag `reported`; the loaded tag is mapped, never retagged.
    assert piped.vision_tables.origin == "reported" and [grid.origin for grid in shared.tables] == ["vision_model"]


def test_type_verdict_is_no_positions_without_a_layout_and_for_every_saved_image_reading(sources):
    for name in ("pdf-pages-v1", "pdf-pages-v2-tables"):
        for page in sources[name].pages:
            assert not native_page(page) and convert_layout(page).eligibility == "no_positions"
    for name in rsf.PIN_IMAGE_VERSIONS:
        assert {page.eligibility for page in rsf.saved_image_pages(sources[name])} == {"no_positions"}
    assert {page.eligibility for page in rsf.saved_image_pages(sources["pdf-v4-vision-page"])} == {"no_positions"}


def test_type_position_review_separates_unresolved_columns_from_every_other_issue(sources):
    page = printed_table_page(sources)
    assert convert_layout(with_issues(page, [])).position_review == "none"
    assert convert_layout(with_issues(page, ["unresolved_columns"])).position_review == "columns_only"
    assert convert_layout(with_issues(page, ["unresolved_columns", "glyph_outside_page"])).position_review == "other"
    assert convert_layout(with_issues(page, ["possible_image_content"])).position_review == "other"
    assert not [shared for shared in (convert_layout(p) for _, p in pdf_pages(sources)) if shared.position_review == "columns_only" and shared.eligibility == "no_positions"]


# --- CK-TYPE.7, FR-02, FR-22: the converters -----------------------------------------------------------------------------------------------------------


def test_converter_is_pure_equal_twice_and_has_its_own_version(sources):
    assert page_converters.PDF_CONVERTER_VERSION != page_converters.SAVED_IMAGE_CONVERTER_VERSION
    assert page_converters.PDF_CONVERTER != page_converters.SAVED_IMAGE_CONVERTER
    pages = [page for _, page in pdf_pages(sources)] + list(sources["pdf-pages-v1"].pages)

    def refuse(*args, **kwargs):
        raise AssertionError("a converter must not touch a file, socket, clock or random source")

    first = [convert_layout(page) for page in pages]
    saved = [convert_saved_image(sources["receipt-vision-v7-indent"]), convert_saved_image(sources["receipt-ocr-v1"])]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket, "socket", refuse)
        patch.setattr(builtins, "open", refuse)
        patch.setattr(time, "time", refuse)
        patch.setattr(time, "monotonic", refuse)
        patch.setattr(random, "random", refuse)
        second = [convert_layout(page) for page in pages]
        assert [convert_saved_image(sources["receipt-vision-v7-indent"]), convert_saved_image(sources["receipt-ocr-v1"])] == saved
    assert first == second
    assert {shared.source.producer for shared in first} == {"pdf-converter"}
    assert {shared.source.producer_version for shared in first} == {page_converters.PDF_CONVERTER_VERSION}
    assert {page.source.producer_version for pair in saved for page in pair} == {page_converters.SAVED_IMAGE_CONVERTER_VERSION}


def test_converter_never_gives_pdf_converter_output_for_an_image_page(sources):
    vision_page = next(page for page in sources["pdf-v4-vision-page"].pages if page.method == "vision_model")
    with pytest.raises(ConversionError) as raised:
        convert_layout(vision_page)
    assert (raised.value.converter, raised.value.version) == ("pdf-converter", page_converters.PDF_CONVERTER_VERSION)
    routed = shared_of(vision_page)
    assert routed.source.producer == "saved-image-converter" and routed.eligibility == "no_positions"
    text_page = sources["pdf-pages-v1"].pages[0]
    with pytest.raises(ConversionError):
        convert_saved_image_page(text_page)


def test_converter_rejects_what_it_does_not_know_with_a_message_that_quotes_nothing(sources):
    marker = "ZQX-LINE-CONVERTER"
    page = printed_table_page(sources)
    marked = page.model_copy(update={"lines": [page.lines[0].model_copy(update={"text": marker}), *page.lines[1:]]})
    for bad in (with_issues(marked, ["a_code_from_a_later_reader"]), marked.model_copy(update={"layout": marked.layout.model_copy(update={"words": [*marked.layout.words, SimpleNamespace(bad=marker)]})})):
        with pytest.raises(ConversionError) as raised:
            convert_layout(bad)
        assert marker not in str(raised.value) and marker not in repr(raised.value) and raised.value.__cause__ is None and raised.value.__suppress_context__
    image = sources["receipt-vision-v7-indent"]
    for version in ("receipt-vision-v99", "pdf-pages-v9", ""):
        with pytest.raises(ConversionError) as raised:
            convert_saved_image(image.model_copy(update={"parser_version": version}))
        assert (raised.value.converter, raised.value.version) == ("saved-image-converter", page_converters.SAVED_IMAGE_CONVERTER_VERSION)
    with pytest.raises(ConversionError):
        convert_saved_image_page(sources["pdf-v4-vision-page"].pages[1], "receipt-vision-v99")
    assert isinstance(ConversionError("c", "v"), ValueError)


def test_converter_without_a_layout_carries_the_saved_lines_and_tables_only(sources):
    for name in ("pdf-pages-v1", "pdf-pages-v2-tables"):
        reading = sources[name]
        for page in pages_of(reading):
            saved = reading.pages[page.number - 1]
            assert [(line.id, line.text) for line in page.lines] == [(line.id, line.text) for line in saved.lines]
            assert page.text == "\n".join(line.text for line in saved.lines)
            assert (page.source.reader, page.source.path, page.source.producer, page.source.saved_version) == ("pdf_text", "pdf", "pdf-converter", name)
            assert not (page.pieces or page.layout_lines or page.blocks or printed_grids(page)) and page.coordinate_system is None and page.text_size is None
            assert page.eligibility == "no_positions" and page.position_review == "none"
            assert [grid.id for grid in page.tables] == [table.id for table in (saved.vision_tables.tables if saved.vision_tables else [])]


@pytest.mark.parametrize("name", rsf.PIN_IMAGE_VERSIONS)
def test_converter_saved_image_readings_keep_their_lines_ids_and_tables(sources, name):
    reading = sources[name]
    pages = rsf.saved_image_pages(reading)
    assert pages and [page.source.saved_version for page in pages] == [name] * len(pages)
    saved_pages = reading.pages if hasattr(reading, "pages") else [reading]
    assert [page.number for page in pages] == ([page.number for page in saved_pages] if hasattr(reading, "pages") else [1])
    for page, saved in zip(pages, saved_pages):
        assert [(line.id, line.text, line.block_ids, line.indent) for line in page.lines] == [(line.id, line.text, line.block_ids, line.indent) for line in saved.lines]
        assert page.text == "\n".join(line.text for line in saved.lines) and page.eligibility == "no_positions" and page.coordinate_system is None
        assert page.source.producer == "saved-image-converter" and page.source.path == "photo" and not page.pieces
        assert [(grid.id, grid.origin) for grid in page.tables] == [(table.id, page_converters.GRID_ORIGINS[saved.vision_tables.origin]) for table in
                                                                      (saved.vision_tables.tables if saved.vision_tables else [])]
        for table, grid in zip(saved.vision_tables.tables if saved.vision_tables else [], page.tables):
            assert [(c.id, c.text, c.line_ids) for c in grid.cells] == [(i, q, [line]) for i, q, line in vision_cells(table)]


def test_converter_an_ocr_reading_converts_from_its_lines_and_never_reads_the_ocr_blocks(sources):
    reading = sources["receipt-ocr-v1"]
    assert reading.blocks and reading.transcription_method == "ocr"
    page = convert_saved_image(reading)[0]
    assert (page.source.reader, page.source.saved_version, page.eligibility) == ("ocr", "receipt-ocr-v1", "no_positions")
    assert not page.pieces and page.coordinate_system is None and page.to_preview is None
    dumped = json.dumps(page.model_dump(mode="json"))
    assert "polygon" not in dumped and "confidence" not in dumped and page.blocks == [] and page.layout_lines == []
    broken = reading.model_copy(update={"blocks": []})
    assert convert_saved_image(broken)[0] == page  # the blocks are not an input


def test_converter_origin_follows_the_loaded_tag_and_saved_data_is_not_retagged(sources):
    claimed = sources["pdf-pages-v2-tables"].pages[1]
    before = claimed.vision_tables.model_dump()
    assert {grid.origin for grid in convert_layout(claimed).tables} == {"vision_model"}
    flipped = claimed.model_copy(update={"vision_tables": claimed.vision_tables.model_copy(update={"origin": "text_separators"})})
    assert {grid.origin for grid in convert_layout(flipped).tables} == {"text_separators"}
    assert claimed.vision_tables.model_dump() == before


def test_converter_versions_of_a_saved_reading_are_all_known():
    twelve = {"receipt-ocr-v1", "receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent",
              "receipt-images-v1", "receipt-images-v2-tables", "receipt-images-v3-indent", "pdf-pages-v1", "pdf-pages-v2-tables", "pdf-pages-v3-layout", "pdf-pages-v4-indent"}
    assert page_converters.SAVED_IMAGE_VERSIONS == twelve
    assert {PARSER_VERSION, VISION_VERSION, *PDF_VERSIONS, *GROUP_VERSIONS} <= twelve


# --- The load-time cache (plan P4) ---------------------------------------------------------------------------------------------------------------------------


def test_converter_cache_keeps_a_conversion_by_identity_and_follows_a_reassigned_part(sources):
    reading = sources["generator-paystub"].model_copy(deep=True)
    page = reading.pages[0]
    first = shared_of(page)
    assert shared_of(page) is first and shared_of(page, "pdf-pages-v4-indent") is not first
    assert shared_of(page, "pdf-pages-v4-indent") is shared_of(page, "pdf-pages-v4-indent")
    assert shared_of(first) is first
    page.layout = None
    again = shared_of(page)
    assert again is not first and again.eligibility == "no_positions" and again.pieces == []
    page.method = "vision_model"
    assert shared_of(page).source.producer == "saved-image-converter"


def test_converter_cache_never_keeps_a_page_alive(sources):
    gc.collect()
    before = len(CACHE)
    reading = sources["generator-statement"].model_copy(deep=True)
    pages = pages_of(reading)
    assert len(CACHE) == before + len(reading.pages) and all(page.eligibility for page in pages)
    del reading, pages
    gc.collect()
    assert len(CACHE) == before


def test_converter_pages_of_covers_both_kinds_and_a_duck_typed_page(sources):
    assert [page.number for page in pages_of(sources["generator-investment"])] == [1, 2, 3, 4]
    assert [page.number for page in pages_of(sources["receipt-vision-v7-indent"])] == [1]
    assert all(page.source.saved_version == "pdf-pages-v4-indent" for page in pages_of(sources["generator-investment"]))
    duck = SimpleNamespace(number=3, method="embedded_text", lines=[SimpleNamespace(id="page-3-line-1", text="x", block_ids=[])], vision_tables=None, layout=None)
    shared = shared_of(duck)
    assert (shared.number, shared.eligibility, [line.id for line in shared.lines]) == (3, "no_positions", ["page-3-line-1"])
    assert id(duck) not in CACHE


# --- SC-18: the pins -----------------------------------------------------------------------------------------------------------------------------------------


def pin_files(directory):
    return {path.relative_to(directory).as_posix() for path in directory.rglob("*.json")}


def test_pins_hold_for_the_real_producers_and_every_golden_names_its_producers_version():
    rsf.check_pins()
    current = {producer: version() for producer, version in rsf.PIN_PRODUCERS.items()}
    files = sorted(rsf.PINS.rglob("*.json"))
    assert files and {path.relative_to(rsf.PINS).as_posix() for path in files} == {f"{producer}/{saved}.json" for producer, saved, _ in rsf.pin_cases()}
    for path in files:
        golden = json.loads(path.read_text(encoding="utf-8"))
        assert golden["producer"] == path.parent.name and golden["version"] == current[golden["producer"]] and golden["pages"]


def test_pins_cover_every_pair_the_contract_names():
    saved = {(producer, shape) for producer, shape, _ in rsf.pin_cases()}
    for version in rsf.PIN_PDF_VERSIONS:
        assert {("pdf-converter", f"{version}.{kind}") for kind in rsf.PIN_GENERATORS} <= saved  # one per PDF generator, v3 and v4
    assert {("pdf-converter", "pdf-pages-v1"), ("pdf-converter", "pdf-pages-v2-tables"), ("saved-image-converter", "receipt-ocr-v1"),
            ("saved-image-converter", "pdf-pages-v4-indent.vision-page")} <= saved
    for version in ("receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent", "receipt-images-v1", "receipt-images-v2-tables",
                    "receipt-images-v3-indent"):
        assert ("saved-image-converter", version) in saved


def test_pins_a_changed_output_under_the_same_version_string_fails_naming_the_pair(monkeypatch):
    real = page_converters.lines_of
    monkeypatch.setattr(page_converters, "lines_of", lambda lines: [line.model_copy(update={"text": line.text + "!"}) for line in real(lines)])
    with pytest.raises(AssertionError) as raised:
        rsf.check_pins()
    message = str(raised.value)
    assert "pdf-converter x pdf-pages-v1:" in message and "the version string (pdf-converter-1) did not" in message
    assert "saved-image-converter x receipt-vision-v7-indent:" in message and "(saved-image-converter-1) did not" in message


def test_pins_a_new_version_string_with_a_regenerated_golden_passes_and_without_one_fails(monkeypatch, tmp_path):
    shutil.copytree(rsf.PINS, tmp_path / "pins")
    real = page_converters.lines_of
    monkeypatch.setattr(page_converters, "lines_of", lambda lines: [line.model_copy(update={"text": line.text + "!"}) for line in real(lines)])
    monkeypatch.setattr(page_converters, "PDF_CONVERTER_VERSION", "pdf-converter-2")
    monkeypatch.setattr(page_converters, "SAVED_IMAGE_CONVERTER_VERSION", "saved-image-converter-2")
    with pytest.raises(AssertionError) as raised:  # the version string changed, the golden did not: it names the old one
        rsf.check_pins(tmp_path / "pins")
    assert "the golden names pdf-converter-1, the producer is pdf-converter-2" in str(raised.value)
    assert "saved-image-converter x receipt-ocr-v1: the golden names saved-image-converter-1" in str(raised.value)
    rsf.write_pins(tmp_path / "pins")
    rsf.check_pins(tmp_path / "pins")  # the new string and a regenerated golden naming it
    assert json.loads((tmp_path / "pins" / "pdf-converter" / "pdf-pages-v1.json").read_text(encoding="utf-8"))["version"] == "pdf-converter-2"
    assert pin_files(tmp_path / "pins") == pin_files(rsf.PINS)
    monkeypatch.undo()
    rsf.check_pins()  # the committed goldens were never touched


def test_pins_a_missing_golden_fails_naming_the_pair(tmp_path):
    shutil.copytree(rsf.PINS, tmp_path / "pins")
    (tmp_path / "pins" / "pdf-converter" / "pdf-pages-v2-tables.json").unlink()
    with pytest.raises(AssertionError, match=r"pdf-converter x pdf-pages-v2-tables: no golden file"):
        rsf.check_pins(tmp_path / "pins")


# --- SC-03-P: the format parsers (FR-03) ---------------------------------------------------------------------------------------------------------------------------

PARSER_ROWS = json.loads((Path(__file__).resolve().parent / "reading_stages_data" / "parsers.json").read_text(encoding="utf-8"))["rows"]


def row_attempts(row):
    """[(attempt, reply)] of a parser row: the main reply, then, when a first reply failed, the rescue reply that was kept."""
    replies = PARSER_ROWS[row]["replies"]
    return [("main", replies[0])] if len(replies) == 1 else [("main", replies[0]), ("rescue", replies[1])]


def parsed_row(row):
    """The page a parser gives for a row: its last reply, the attempt that parsed. A first reply that failed must raise under the main shape."""
    golden = PARSER_ROWS[row]
    parser = FORMAT_PARSERS[golden["format"]]
    attempts = row_attempts(row)
    for attempt, reply in attempts[:-1]:
        with pytest.raises(FormatError):
            parser(reply, attempt=attempt)
    attempt, reply = attempts[-1]
    return parser, attempt, reply


@pytest.mark.parametrize("row", sorted(PARSER_ROWS))
def test_parser_lines_and_tables_equal_what_the_reader_saved_for_the_reply(row):
    """SC-03-P: the shared page's lines (id, text, indent) and model-claimed tables equal what `transcribe_preview` (`line-N`) and `complete_pdf` (`page-1-line-N`) saved."""
    golden = PARSER_ROWS[row]
    parser, attempt, reply = parsed_row(row)
    for kind, prefix in (("image", "line-"), ("pdf", "page-1-line-")):
        page = parser(reply, attempt=attempt, line_prefix=prefix)
        assert [[line.id, line.text, line.indent] for line in page.lines] == golden[kind]["lines"]
        assert page.text == "\n".join(line[1] for line in golden[kind]["lines"])
        assert page.tables == vision_grids(VisionTables.model_validate(golden[kind]["tables"]))
        assert page.number == 1 and page.source.path == "photo" and page.source.reader == "vision_model"
        assert (page.source.producer, page.source.producer_version) == (parser.NAME, parser.VERSION)


@pytest.mark.parametrize("row", sorted(PARSER_ROWS))
def test_parser_parse_layer_equals_what_transcribe_built_from_the_reply(row):
    """The layer the reader calls gives exactly the lines, tables, table issue, rows, spans and notes `transcribe` built at b98b017 for the same reply."""
    golden = PARSER_ROWS[row]
    _, attempt, reply = parsed_row(row)
    parsed = parse_reply(golden["format"], attempt, reply)
    now = {"lines": [list(line) for line in parsed.lines], "tables": parsed.tables, "table_issue": parsed.table_issue, "rows": parsed.rows, "spans": parsed.spans, "notes": parsed.notes,
           "format": parsed.format}
    assert now == golden["transcribe"]


def test_parser_boxes_only_a_spans_page_with_a_frame_has_them():
    for name, parser in FORMAT_PARSERS.items():
        for attempt in ("main", "rescue"):
            page = parser(rsf.PIN_REPLIES[(name, attempt)], attempt=attempt)
            assert page.coordinate_system is None and page.pieces == [] and page.eligibility == "no_positions"
    frame = ImageFrame.of(rsf.PIN_FRAME_SIZE)
    for name in ("v7-lines", "v6-text", "layout-text"):
        assert FORMAT_PARSERS[name](rsf.PIN_REPLIES[(name, "main")], frame=frame).coordinate_system is None  # a frame gives only `spans` boxes
    page = FORMAT_PARSERS["spans"](rsf.PIN_REPLIES[("spans", "main")], frame=frame)
    assert page.coordinate_system == "image_pixels" and page.eligibility == "eligible" and page.pieces and len(page.layout_lines) == len(page.lines)
    assert [piece.id for line in page.layout_lines for piece in [p for p in page.pieces if p.id in line.piece_ids]] == [p.id for p in page.pieces]


def test_parser_numbering_follows_the_reader_start_prefix_page_and_table_start():
    """A region after the first continues the numbering (`start`); a scanned page's lines and tables are `page-N-...` (the prefix of `line_prefix`)."""
    reply = rsf.PIN_REPLIES[("v7-lines", "main")]
    page = FORMAT_PARSERS["v7-lines"](reply, line_prefix="page-3-line-", start=4, page=3, table_start=2)
    assert page.number == 3 and [line.id for line in page.lines][:2] == ["page-3-line-5", "page-3-line-6"]
    assert [table.id for table in page.tables] == ["page-3-table-2"]
    assert all(cell.line_ids[0].startswith("page-3-line-") for table in page.tables for cell in table.cells)


@pytest.mark.parametrize("row", ["P-V7c", "P-V7d"])
def test_parser_line_breaks_and_unknown_indents(row):
    """P-V7c: a text "A\nB" with indent 1 is two lines of indent 1. P-V7d: indent 3, true and missing are unknown, never an error."""
    parser, attempt, reply = parsed_row(row)
    lines = [(line.text, line.indent) for line in parser(reply, attempt=attempt).lines]
    assert lines == ([("A", 1), ("B", 1)] if row == "P-V7c" else [("x", None), ("y", None), ("z", None)])


def test_parser_the_old_full_text_shape_is_not_the_v7_main_shape_and_a_duplicate_lines_key_keeps_the_last():
    old = json.dumps({"full_text": "Old shape\nsecond"})
    with pytest.raises(FormatError):
        FORMAT_PARSERS["v7-lines"](old)  # P-V7e: today it triggers the rescue call
    page = FORMAT_PARSERS["v7-lines"](rsf.replies()["R-MAIN"])  # P-V7f
    assert "ZQX-RAW-" not in page.model_dump_json() and page.lines[0].text == rsf.line_marker("PH1")


@pytest.mark.parametrize("name", sorted(FORMAT_PARSERS))
def test_parser_rescue_shape_is_accepted_by_its_own_parser_and_not_taken_for_a_main_one(name):
    """Each parser accepts its own rescue shape under attempt "rescue" (G7); a rescue page is a table issue for the text formats."""
    parser = FORMAT_PARSERS[name]
    rescue = rsf.PIN_REPLIES[(name, "rescue")]
    page = parser(rescue, attempt="rescue", frame=ImageFrame.of(rsf.PIN_FRAME_SIZE))
    assert page.lines and page.tables == []
    parsed = parse_reply(name, "rescue", rescue)
    assert parsed.table_issue is (name not in ("spans", "spotting"))  # the formats that ask for no tables


@pytest.mark.parametrize("name", sorted(FORMAT_PARSERS))
def test_parser_err_a_reply_that_does_not_fit_raises_an_error_that_quotes_nothing(name):
    """P-ERR: invalid shapes holding ZQX-RAW-ERR raise a validation error whose message and repr hold no reply text."""
    parser = FORMAT_PARSERS[name]
    marker = rsf.raw_marker("ERR")
    replies = [json.dumps({"unexpected": marker}), '{"lines": [{"text": "' + marker, json.dumps({"lines": [{"text": marker, "indent": 1}], "extra": marker}),
               json.dumps({"full_text": [marker]}), json.dumps({"spans": [{"text_content": marker}], "extra": marker}), json.dumps([marker])]
    for reply in replies:
        for attempt in ("main", "rescue"):
            with pytest.raises(ValueError) as raised:
                parser(reply, attempt=attempt)
            assert isinstance(raised.value, FormatError) and "ZQX" not in str(raised.value) and "ZQX" not in repr(raised.value) and raised.value.__cause__ is None
            assert raised.value.__suppress_context__


def test_parser_err_a_blank_reply_is_named_blank_and_quotes_nothing():
    with pytest.raises(FormatError, match="blank"):
        FORMAT_PARSERS["v7-lines"](json.dumps({"lines": [{"text": "   ", "indent": 0}]}))
    with pytest.raises(FormatError, match="blank"):
        FORMAT_PARSERS["spans"](json.dumps({"spans": [{"bbox_2d": [0, 0, 1, 1], "text_content": " ", "handwritten": False}]}))


@pytest.mark.parametrize("name", sorted(FORMAT_PARSERS))
def test_parser_pure_the_same_reply_twice_is_equal_and_needs_no_socket_file_or_clock(name, monkeypatch):
    parser = FORMAT_PARSERS[name]
    reply = rsf.PIN_REPLIES[(name, "main")]
    frame = ImageFrame.of(rsf.PIN_FRAME_SIZE, 270, 2.0, (5.0, 7.0))
    first = parser(reply, frame=frame)

    def refuse(*args, **kwargs):
        raise AssertionError("a parser touched the outside world")
    for owner, attribute in ((socket, "socket"), (builtins, "open"), (time, "time"), (time, "monotonic"), (random, "random")):
        monkeypatch.setattr(owner, attribute, refuse)
    assert parser(reply, frame=frame) == first
    assert parser(reply, frame=frame).model_dump_json() == first.model_dump_json()


def test_parser_versions_are_the_pinned_strings():
    assert {name: (parser.NAME, parser.VERSION) for name, parser in FORMAT_PARSERS.items()} == {
        "v7-lines": ("v7-lines-parser", "v7-lines-parser-1"), "spans": ("spans-parser", "spans-parser-1"), "v6-text": ("v6-text-parser", "v6-text-parser-1"),
        "layout-text": ("layout-text-parser", "layout-text-parser-1"), "spotting": ("spotting-parser", "spotting-parser-1")}
    assert set(format_parsers.FORMAT_PARSERS) == {"v7-lines", "spans", "v6-text", "layout-text", "spotting"}


def test_parser_the_reader_keeps_the_exact_reply_and_the_attempt_that_parsed_and_never_dumps_them():
    reading = VisionText(lines=[("a", None)], reply="exact reply", attempt="rescue")
    assert (reading.reply, reading.attempt) == ("exact reply", "rescue")
    assert reading.model_dump() == {"lines": [("a", None)]} and "exact reply" not in repr(reading)


# SP-1's boxes through every turn of the preview (P-SP) ----------------------------------------------------------------------------------------------------------------

def expected_box(box, size, rotation, scale):
    """Where a pixel box of an image of `size` lies after the image is turned clockwise by `rotation` and scaled, found with Pillow (a different route than the frame's matrix):
    the box is filled in a blank picture of the image's size, the picture is turned and resized, and the bounds of what is filled are read back."""
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rectangle([box[0], box[1], box[2] - 1, box[3] - 1], fill=255)
    turned = {0: mask, 90: mask.transpose(Image.Transpose.ROTATE_270), 180: mask.transpose(Image.Transpose.ROTATE_180), 270: mask.transpose(Image.Transpose.ROTATE_90)}[rotation]
    resized = turned.resize((round(turned.width * scale), round(turned.height * scale)), Image.Resampling.NEAREST)
    return resized.getbbox()


@pytest.mark.parametrize("scale", [1.0, 0.5])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_parser_sp1_every_box_maps_onto_the_preview_within_one_pixel(rotation, scale):
    """P-SP: lines equal `_spans_reading`'s rows; every piece has a box and the page names its coordinate system; each box mapped to the preview lies within 1 px of SP-1's drawn box."""
    sp1 = rsf.sp1()
    size = sp1["image"].size
    page = FORMAT_PARSERS["spans"](json.dumps(sp1["answer"]), frame=ImageFrame.of(size, rotation, scale))
    golden = PARSER_ROWS["P-SP"]
    assert [[line.id, line.text, line.indent] for line in page.lines] == golden["image"]["lines"]
    assert page.coordinate_system == "image_pixels" and page.eligibility == "eligible" and len(page.pieces) == len(sp1["answer"]["spans"])
    for piece, answered in zip(page.pieces, sp1["answer"]["spans"]):
        assert piece.text == answered["text_content"] and list(piece.box) == [float(value) for value in answered["bbox_2d"]]
        got = visual_box(page.to_preview, piece.box)
        want = expected_box(answered["bbox_2d"], size, rotation, scale)
        assert all(abs(a - b) <= 1 for a, b in zip(got, want)), (piece.text, got, want)
    assert page.text_size > 0 and {line.id for line in page.layout_lines} == {line.id for line in page.lines}
    assert sorted(piece_id for line in page.layout_lines for piece_id in line.piece_ids) == sorted(piece.id for piece in page.pieces)


def test_parser_sp1_the_rows_are_the_texts_of_the_known_rows():
    sp1 = rsf.sp1()
    page = FORMAT_PARSERS["spans"](json.dumps(sp1["answer"]), frame=ImageFrame.of(sp1["image"].size))
    known = [" ".join(cell["text"] for cell in row["cells"]) for row in sp1["known"]["rows"]]
    assert [line.text for line in page.lines] == known


def test_parser_spans_without_usable_boxes_have_none_and_a_mostly_unusable_page_is_untrusted():
    nothing = json.dumps({"spans": [{"bbox_2d": [0, 0, 0, 0], "text_content": "a", "handwritten": False}, {"bbox_2d": [5, 5, 4, 4], "text_content": "b", "handwritten": False}]})
    page = FORMAT_PARSERS["spans"](nothing, frame=ImageFrame.of((100, 100)))
    assert page.coordinate_system is None and page.eligibility == "no_positions" and [line.text for line in page.lines] == ["a", "b"]
    mostly = json.dumps({"spans": [{"bbox_2d": [0, 0, 50, 10], "text_content": "a", "handwritten": False}, {"text_content": "b", "bbox_2d": None, "handwritten": False},
                                   {"text_content": "c", "bbox_2d": None, "handwritten": False}]})
    page = FORMAT_PARSERS["spans"](mostly, frame=ImageFrame.of((100, 100)))
    assert page.eligibility == "untrusted_positions" and page.position_review == "other" and len(page.pieces) == 1 and len(page.lines) == 3


def test_parser_image_frame_turns_the_corners_clockwise():
    frame = ImageFrame.of((200, 100), 90)
    assert visual_box(frame.to_preview, (0, 0, 20, 10)) == (90.0, 0.0, 100.0, 20.0)  # the top-left corner goes to the top-right
    assert visual_box(ImageFrame.of((200, 100), 180, 0.5, (3, 4)).to_preview, (0, 0, 20, 10)) == (93.0, 49.0, 103.0, 54.0)
    with pytest.raises(ValueError):
        ImageFrame.of((200, 100), 45)


# --- SC-18: the parsers' pins (each format parser x main and rescue shape) -----------------------------------------------------------------------------------------------

def test_pins_cover_each_format_parser_in_its_main_and_rescue_shape():
    saved = {(producer, shape) for producer, shape, _ in rsf.pin_cases()}
    assert {(parser.NAME, shape) for parser in FORMAT_PARSERS.values() for shape in ("main", "rescue")} <= saved
    for parser in FORMAT_PARSERS.values():
        golden = json.loads((rsf.PINS / parser.NAME / "main.json").read_text(encoding="utf-8"))
        assert golden["producer"] == parser.NAME and golden["version"] == parser.VERSION


def test_pins_a_changed_parser_output_under_the_same_version_string_fails_naming_the_pair(monkeypatch):
    real = format_parsers.FormatParser.page
    monkeypatch.setattr(format_parsers.FormatParser, "page", lambda self, *args: (lambda page: page.model_copy(update={"lines": page.lines[:-1]}))(real(self, *args)))
    with pytest.raises(AssertionError) as raised:
        rsf.check_pins()
    message = str(raised.value)
    assert "v7-lines-parser x main: the output changed and the version string (v7-lines-parser-1) did not" in message
    assert "spans-parser x rescue:" in message


def test_pins_a_new_parser_version_with_a_regenerated_golden_passes_and_without_one_names_the_pair(monkeypatch, tmp_path):
    shutil.copytree(rsf.PINS, tmp_path / "pins")
    monkeypatch.setattr(FORMAT_PARSERS["layout-text"], "VERSION", "layout-text-parser-2")
    with pytest.raises(AssertionError, match=r"layout-text-parser x main: the golden names layout-text-parser-1, the producer is layout-text-parser-2"):
        rsf.check_pins(tmp_path / "pins")
    rsf.write_pins(tmp_path / "pins")
    rsf.check_pins(tmp_path / "pins")
    assert json.loads((tmp_path / "pins" / "layout-text-parser" / "rescue.json").read_text(encoding="utf-8"))["version"] == "layout-text-parser-2"
    monkeypatch.undo()
    rsf.check_pins()
