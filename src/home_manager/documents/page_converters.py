"""Converters from saved readings to the shared page (docs/documents.md "Reading documents").

Two pure, versioned converters, each with its own stage name `converter` and version string:
- the PDF converter, `convert_layout`, for an `embedded_text` page (with a layout, or without one for the oldest readings), and
- the saved-image converter, `convert_saved_image` / `convert_saved_image_page`, for a saved image reading (every vision, image-group and
  OCR version) and for an image page inside a saved PDF reading.

Pure: they touch only the attributes of what they are given (so a `SimpleNamespace` page works), with no store, file, clock, network or
model. This module is one of the few allowed to read a `PDFLayout` (tests/test_reading_stages_static.py). Any version string or issue code
it does not know raises `ConversionError`: a saved reading is never converted by guessing (docs/documents.md "Reading documents").
"""

import logging
from statistics import median
import weakref

from .receipt_schema import TextLine
from .shared_page import Block, Grid, GridCell, Piece, PositionedLine, SharedPage, Source

log = logging.getLogger(__name__)

PDF_CONVERTER = "pdf-converter"
PDF_CONVERTER_VERSION = "pdf-converter-1"
SAVED_IMAGE_CONVERTER = "saved-image-converter"
SAVED_IMAGE_CONVERTER_VERSION = "saved-image-converter-1"

# The layout issue codes the PDF reader has ever written (documents/pdf_layout.py): a code outside this list is not converted.
LAYOUT_ISSUES = frozenset({"unicode_mapping", "degenerate_glyph", "glyph_outside_page", "unsupported_text_rotation", "possible_image_content",
                           "insufficient_native_text", "overlapping_text", "unresolved_columns"})
# What makes a page's positions untrusted: its boxes are not where the printed text is.
UNTRUSTED_ISSUES = frozenset({"overlapping_text", "unicode_mapping", "degenerate_glyph"})

# Every version string a saved reading has carried (git history of the version constants; docs/documents.md "Reading documents").
SAVED_IMAGE_VERSIONS = frozenset({
    "receipt-ocr-v1", "receipt-vision-v4", "receipt-vision-v5-text", "receipt-vision-v6-tables", "receipt-vision-v7-indent",
    "receipt-images-v1", "receipt-images-v2-tables", "receipt-images-v3-indent",
    "pdf-pages-v1", "pdf-pages-v2-tables", "pdf-pages-v3-layout", "pdf-pages-v4-indent"})

# The origin a saved table carries (`VisionTables.origin`) to the origin of its grid. Saved data is never retagged.
GRID_ORIGINS = {"reported": "vision_model", "text_separators": "text_separators"}


class ConversionError(ValueError):
    """A saved reading cannot be converted. The message is fixed text: no page text, no validation text."""

    def __init__(self, converter, version):
        super().__init__(f"The reading could not be converted by {converter} {version}.")
        self.converter = converter
        self.version = version


def vision_grids(vision_tables):
    """A page's saved model-claimed or pipe-rebuilt tables as grids: header rows first, one cell per saved cell."""
    grids = []
    for table in (vision_tables.tables if vision_tables else []):
        rows = [*table.header_rows, *table.rows]
        grids.append(Grid(
            id=table.id, origin=GRID_ORIGINS[vision_tables.origin], row_count=len(rows), column_count=max(len(row.cells) for row in rows),
            header_rows=list(range(len(table.header_rows))), row_ids=[row.id for row in rows],
            cells=[GridCell(id=cell.id, text=cell.quote, row=index, column=column, line_ids=[row.line_id], piece_ids=[])
                   for index, row in enumerate(rows) for column, cell in enumerate(row.cells)]))
    return grids


def printed_layout_grids(layout):
    return [Grid(
        id=table.id, origin="pdf_text", row_count=table.rows, column_count=table.columns, header_rows=list(table.header_rows),
        row_ids=[f"{table.id}-row-{index}" for index in range(table.rows)],
        cells=[GridCell(id=cell.id, text=cell.text, row=cell.row, column=cell.column, row_span=cell.row_span, column_span=cell.column_span,
                        line_ids=list(cell.line_ids), piece_ids=list(cell.word_ids)) for cell in table.cells])
        for table in layout.tables]


def lines_of(lines):
    return [TextLine(id=line.id, text=line.text, block_ids=list(line.block_ids), indent=getattr(line, "indent", None)) for line in lines]


def convert_layout(page, saved_version=None):
    """An `embedded_text` page as a shared page. With a layout the words, lines, blocks and printed tables carry over verbatim (a word's id is its
    piece's id); without one (`pdf-pages-v1`, `-v2-tables`, or a page saved with none) only the saved lines and tables do and the verdict is
    `no_positions`. A `vision_model` page is not this converter's (the saved-image converter reads it)."""
    try:
        if page.method != "embedded_text":
            raise ValueError("Not a text page.")
        layout = page.layout
        source = Source(reader="pdf_text", path="pdf", producer=PDF_CONVERTER, producer_version=PDF_CONVERTER_VERSION, saved_version=saved_version)
        lines, models = lines_of(page.lines), vision_grids(page.vision_tables)
        if layout is None:
            return SharedPage(number=page.number, source=source, text="\n".join(line.text for line in lines), lines=lines, tables=models,
                              eligibility="no_positions")
        issues = list(layout.issues)
        if not LAYOUT_ISSUES.issuperset(issues):
            raise ValueError("An issue code the converter does not know.")
        pieces = []
        for word in layout.words:
            first = layout.characters[word.character_indexes[0]]
            boxes = [layout.characters[index].bbox for index in word.character_indexes]
            # A word with fewer characters than letters (a hand-built layout, never a read one) has no boxes to split at; the engines never split a word whose character count
            # differs from its text, so leaving the boxes out changes nothing they read.
            pieces.append(Piece(id=word.id, text=word.text, box=word.bbox, baseline=first.origin, size=first.font_size,
                                glyph_boxes=boxes if len(boxes) >= len(word.text) else None))
        glyphs = [char.font_size for char in layout.characters if char.bbox and not char.generated and char.text and not char.text.isspace()]
        if UNTRUSTED_ISSUES.intersection(issues):
            verdict = "untrusted_positions"
        elif not layout.tables and models:
            verdict = "model_tables_preferred"
        else:
            verdict = "eligible"
        return SharedPage(
            number=page.number, source=source, text=layout.raw_text, lines=lines,
            layout_lines=[PositionedLine(id=line.id, text=line.text, piece_ids=list(line.word_ids)) for line in layout.lines],
            pieces=pieces,
            blocks=[Block(id=block.id, kind="table" if block.kind == "table" else "text", line_ids=list(block.line_ids), table_id=block.table_id)
                    for block in layout.blocks],
            tables=[*printed_layout_grids(layout), *models],
            coordinate_system="pdf_canvas", to_preview=layout.page_to_preview, text_size=median(glyphs) if glyphs else None,
            position_review="none" if not issues else "columns_only" if issues == ["unresolved_columns"] else "other",
            eligibility=verdict)
    except Exception:
        raise ConversionError(PDF_CONVERTER, PDF_CONVERTER_VERSION) from None


def saved_image_page(number, lines, vision_tables, reader, saved_version):
    return SharedPage(number=number, source=Source(reader=reader, path="photo", producer=SAVED_IMAGE_CONVERTER, producer_version=SAVED_IMAGE_CONVERTER_VERSION,
                                                   saved_version=saved_version),
                      text="\n".join(line.text for line in lines), lines=lines, tables=vision_grids(vision_tables), eligibility="no_positions")


def convert_saved_image_page(page, saved_version=None):
    """An image page (`vision_model`) of a saved PDF reading as a shared page: its saved lines and tables, no boxes, `no_positions`."""
    try:
        if page.method != "vision_model" or (saved_version is not None and saved_version not in SAVED_IMAGE_VERSIONS):
            raise ValueError("Not a saved image page.")
        return saved_image_page(page.number, lines_of(page.lines), page.vision_tables, "vision_model", saved_version)
    except Exception:
        raise ConversionError(SAVED_IMAGE_CONVERTER, SAVED_IMAGE_CONVERTER_VERSION) from None


def convert_saved_image(reading):
    """A saved image reading (`ReceiptResult`, every vision or OCR version) as its shared pages: one, number 1. An OCR reading converts from its
    saved lines alone (source `ocr`); its text blocks, boxes and scores are never read."""
    try:
        if reading.parser_version not in SAVED_IMAGE_VERSIONS:
            raise ValueError("A version the converter does not know.")
        reader = "ocr" if reading.transcription_method == "ocr" else "vision_model"
        return [saved_image_page(1, lines_of(reading.lines), reading.vision_tables, reader, reading.parser_version)]
    except Exception:
        raise ConversionError(SAVED_IMAGE_CONVERTER, SAVED_IMAGE_CONVERTER_VERSION) from None


# --- Load-time conversion and its cache (plan P4) -----------------------------------------------------------------------------------------

CACHE = {}  # id(page) -> (the parts of the page it was converted from, {saved version: shared page})


def shared_of(page, saved_version=None):
    """A page as a shared page: a `SharedPage` as it is, an `embedded_text` page through the PDF converter, an image page through the saved-image
    converter. Converting is linear in the layout and engines ask often, so the result is kept by the identity of the page's parts (its layout, lines,
    tables and method), never by the page: reassigning any of them converts again, and a collected page leaves no entry."""
    if isinstance(page, SharedPage):
        return page
    parts = (page.layout, page.lines, page.vision_tables, page.method)
    entry = CACHE.get(id(page))
    if entry is not None and not all(kept is part for kept, part in zip(entry[0], parts)):
        entry = CACHE[id(page)] = (parts, {})  # a part was reassigned: the finalizer registered below stays, the old conversions go
    elif entry is not None and saved_version in entry[1]:
        return entry[1][saved_version]
    shared = (convert_layout if page.method == "embedded_text" else convert_saved_image_page)(page, saved_version)
    if entry is None:
        try:
            weakref.finalize(page, CACHE.pop, id(page), None)
        except TypeError:  # a page that cannot be weakly referenced (a plain namespace) is simply not kept
            return shared
        entry = CACHE[id(page)] = (parts, {})
    entry[1][saved_version] = shared
    return shared


def pages_of(evidence):
    """A saved reading's shared pages, one per page: a `PDFResult` page by page, a `ReceiptResult` through the saved-image converter."""
    if hasattr(evidence, "pages"):
        return [shared_of(page, evidence.parser_version) for page in evidence.pages]
    return convert_saved_image(evidence)


def reading_unavailable(run_id, exc):
    """What a reading that cannot be converted is refused with (docs/documents.md "Reading documents"): the log line names the run, the stage and the converter
    with its version; the error names the reading and the stage and holds no page text (a `ConversionError` carries none)."""
    log.warning("reading conversion failed run=%s stage=converter converter=%s version=%s", run_id, exc.converter, exc.version)
    return ValueError(f"This reading can't be shown: stage converter failed for reading {run_id}.")
