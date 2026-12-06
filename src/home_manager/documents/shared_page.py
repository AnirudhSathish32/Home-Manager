"""The shared page: what every reader of a document page leaves behind, in names no one reader owns.

A reader (the PDF reader, the vision model's saved text, a format parser) is turned into a `SharedPage` by a converter or parser
(`page_converters.py`, `format_parsers.py`); the engines, the reasoning handoff, the viewer and search read the shared page and never a
reader's own model (docs/documents.md "Reading documents"). Nothing here is PDF-only: there is no per-character list, no PDF coverage
word and no PDF issue code.

Boxes stay in the coordinate system the reader gave them (`coordinate_system`) with the affine that maps them to the saved preview
(`to_preview`, `pdf_layout.point` / `visual_box` convention), so a consumer computes the same float by the same expression as it did
from the reader's own geometry.
"""

from typing import Literal

from pydantic import Field, model_validator

from .receipt_schema import StrictModel, TextLine

SHARED_PAGE_VERSION = 1

Box = tuple[float, float, float, float]
Matrix = tuple[float, float, float, float, float, float]
GridOrigin = Literal["pdf_text", "vision_model", "text_separators"]
Verdict = Literal["eligible", "no_positions", "untrusted_positions", "model_tables_preferred"]


class Source(StrictModel):
    """Which reader and path made the page, and which converter or parser (with its version) turned it into this."""
    reader: Literal["pdf_text", "vision_model", "ocr"]
    path: Literal["pdf", "photo"]
    producer: str = Field(min_length=1)
    producer_version: str = Field(min_length=1)
    saved_version: str | None = None  # the saved reading's own version string, when it came from a saved reading


class Piece(StrictModel):
    """A run of text with a place on the page. `glyph_boxes` holds one box per source character of the piece (a PDF word's characters),
    so a piece can be split at a character; it is None for a reader with no per-character boxes."""
    id: str
    text: str
    box: Box
    baseline: tuple[float, float] | None = None
    size: float | None = None
    glyph_boxes: list[Box | None] | None = None

    @model_validator(mode="after")
    def glyphs_cover_text(self):
        # One entry per source character; a UTF-16 pair is two source characters and one character of `text`, so never fewer than the text.
        if self.glyph_boxes is not None and len(self.glyph_boxes) < len(self.text):
            raise ValueError("A piece needs a glyph box for each character of its text.")
        return self


class PositionedLine(StrictModel):
    id: str
    text: str
    piece_ids: list[str]


class Block(StrictModel):
    id: str
    kind: Literal["text", "table"]
    line_ids: list[str] = Field(min_length=1)
    table_id: str | None = None


class GridCell(StrictModel):
    id: str
    text: str
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    row_span: int = Field(default=1, ge=1)
    column_span: int = Field(default=1, ge=1)
    line_ids: list[str]
    piece_ids: list[str]


class Grid(StrictModel):
    """One table in one neutral form, whoever found it. `origin` says who: the PDF reader's printed grid (`pdf_text`), cells a model claimed
    (`vision_model`), or rows rebuilt from pipe-separated saved text (`text_separators`)."""
    id: str
    origin: GridOrigin
    row_count: int = Field(ge=1)
    column_count: int = Field(ge=1)
    header_rows: list[int]
    row_ids: list[str]
    cells: list[GridCell]

    @model_validator(mode="after")
    def cells_fit(self):
        if len(self.row_ids) != self.row_count or len(set(self.row_ids)) != len(self.row_ids):
            raise ValueError("A grid needs one distinct id for each row.")
        if len(set(self.header_rows)) != len(self.header_rows) or any(not 0 <= row < self.row_count for row in self.header_rows):
            raise ValueError("A grid's header rows must be rows of the grid.")
        taken = set()
        for cell in self.cells:
            slots = {(row, column) for row in range(cell.row, cell.row + cell.row_span) for column in range(cell.column, cell.column + cell.column_span)}
            if any(row >= self.row_count or column >= self.column_count for row, column in slots) or taken & slots:
                raise ValueError("A grid's cells must lie inside it and not overlap.")
            taken |= slots
        return self


class SharedPage(StrictModel):
    version: Literal[1] = SHARED_PAGE_VERSION
    number: int = Field(ge=1)
    source: Source
    text: str
    lines: list[TextLine]
    layout_lines: list[PositionedLine] = Field(default_factory=list)
    pieces: list[Piece] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)
    tables: list[Grid] = Field(default_factory=list)
    coordinate_system: Literal["pdf_canvas", "image_pixels"] | None = None
    to_preview: Matrix | None = None
    text_size: float | None = None
    position_review: Literal["none", "columns_only", "other"] = "none"
    eligibility: Verdict

    @model_validator(mode="after")
    def validate_page(self):
        positioned = self.coordinate_system is not None
        if positioned != (self.to_preview is not None):
            raise ValueError("A page names its coordinate system and its mapping to the preview together.")
        if not positioned:
            if self.pieces or self.layout_lines or self.blocks or any(grid.origin == "pdf_text" for grid in self.tables):
                raise ValueError("A page without positions has no pieces, positioned lines, blocks or printed grids.")
            if self.text_size is not None or self.position_review != "none" or self.eligibility != "no_positions":
                raise ValueError("A page without positions has no text size, no position review and the verdict no_positions.")
        elif self.eligibility == "no_positions":
            raise ValueError("A page with positions cannot have the verdict no_positions.")
        pieces = [piece.id for piece in self.pieces]
        layout_lines = [line.id for line in self.layout_lines]
        grids = [grid.id for grid in self.tables]
        blocks = [block.id for block in self.blocks]
        for ids in (pieces, layout_lines, grids, blocks, [line.id for line in self.lines]):
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate ids on a page.")
        known_pieces, known_lines, saved_lines = set(pieces), set(layout_lines), {line.id for line in self.lines}
        if any(not set(line.piece_ids) <= known_pieces for line in self.layout_lines):
            raise ValueError("A positioned line cites an unknown piece.")
        for block in self.blocks:
            if not set(block.line_ids) <= known_lines:
                raise ValueError("A block cites an unknown line.")
            if (block.kind == "table") != (block.table_id is not None) or (block.table_id is not None and block.table_id not in grids):
                raise ValueError("A table block cites its table, and only a table block does.")
        for grid in self.tables:
            reachable = known_lines if grid.origin == "pdf_text" else saved_lines
            if any(not set(cell.line_ids) <= reachable or not set(cell.piece_ids) <= known_pieces for cell in grid.cells):
                raise ValueError("A grid cell cites an unknown line or piece.")
        return self


def printed_grids(page):
    """The page's printed grids (origin `pdf_text`): the one way code outside the converters reaches them (docs/documents.md "PDFs";
    tests/test_table_finder_sites.py)."""
    return [grid for grid in page.tables if grid.origin == "pdf_text"]


def model_grids(page):
    """The page's other grids (origin `vision_model` or `text_separators`), in page order."""
    return [grid for grid in page.tables if grid.origin != "pdf_text"]
