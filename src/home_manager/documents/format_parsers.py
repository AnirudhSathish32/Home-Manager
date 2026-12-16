"""Format parsers: a vision model's raw reply to a shared page (docs/documents.md "Reading documents"; docs/evals.md "Reading formats").

Two layers, both pure (no store, file, clock, network or model):
- `parse_reply(format, attempt, text)` checks a reply's shape exactly as the image reader always has and returns what it holds (`ParsedReply`). The reader in
  `models/vision.py` calls it, so the app and the parsers below never disagree about a reply.
- `FORMAT_PARSERS[format](reply, ...)` turns a reply into a `SharedPage`: lines with the ids, texts and indents the reader saves, the model-claimed tables as grids, and for
  `spans` and `spotting` with a frame the answered boxes as pieces. Only `v7-lines` is read by the app; the other formats and the boxes are for the evals.

A reply that does not fit raises `FormatError`, whose text never holds any part of the reply.
"""

from dataclasses import dataclass, field
import json
import re
from statistics import median

from pydantic import ValidationError

from .page_converters import vision_grids
from .receipt_schema import TextLine
from .shared_page import Block, Piece, PositionedLine, SharedPage, Source
from .vision_layout import NO_POSITION, build_rows
from .vision_tables import validate_tables

BLANK_RESPONSE = "Model response was blank."
SPOTTING_NO_LOCATION = "The model server dropped the location tokens (<|LOC_n|>) from the reply: start llama-server with --special."
TOO_LONG = "Model response is too long."
MAIN, RESCUE = "main", "rescue"


class FormatError(ValueError):
    """A reply that is not in the shape its format asks for. The message is fixed text: no reply text, no validation text."""

    def __init__(self, parser, message="The reply did not fit the format."):
        super().__init__(f"{message} ({parser})")
        self.parser = parser


def check_lines(lines):
    """A transcription's lines must hold some text and stay within the size limit (the same two rules `VisionText` enforces)."""
    if not any(text.strip() for text, _ in lines):
        raise ValueError(BLANK_RESPONSE)
    if sum(len(text) + 1 for text, _ in lines) > 1_000_001:
        raise ValueError(TOO_LONG)
    return lines


def parse_lines(raw):
    """The lines of a vision answer's "lines" value as (text, indent) pairs. Raises ValueError when it is not a usable list.
    An indent that is not an integer from 0 to 2, or is missing, is unknown, never an error (FR-17)."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("Wrong lines")
    lines = []
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
            raise ValueError("Wrong line entry")
        indent = entry.get("indent")
        indent = indent if isinstance(indent, int) and not isinstance(indent, bool) and 0 <= indent <= 2 else None
        # A line break inside a text makes several lines with the same indent.
        lines += [(text, indent) for text in entry["text"].split("\n")]
    return lines


def _text_cells(text):
    return {"cells": [{"text": text, "box": None, "handwritten": False}], "align": None}


def v6_lines(full_text):
    """A v6 answer's full_text as lines with the indent unknown, each without leading whitespace (D4)."""
    lines = [(line.lstrip(), None) for line in full_text.split("\n")]
    return lines, [_text_cells(text) for text, _ in lines]


def parse_layout_text(full_text):
    """(lines, rows) of a layout-text answer: a line's leading tabs are its indent (at most 2); the rest splits on runs of tabs
    into cells (stripped, empty ones dropped); the text is the cells joined by single spaces."""
    lines, rows = [], []
    for line in full_text.split("\n"):
        rest = line.lstrip("\t")
        cells = [cell for cell in (part.strip() for part in re.split(r"\t+", rest)) if cell]
        lines.append((" ".join(cells), min(len(line) - len(rest), 2)))
        rows.append({"cells": [{"text": cell, "box": None, "handwritten": False} for cell in cells], "align": None})
    return lines, rows


def parse_spans(response):
    """The pieces of a spans answer as (text, box as answered, handwritten); blank pieces are dropped. Raises ValueError for a
    wrong shape, or BLANK_RESPONSE when no piece has any text."""
    if not isinstance(response, dict) or set(response) != {"spans"} or not isinstance(response["spans"], list):
        raise ValueError("Wrong spans")
    pieces = []
    for entry in response["spans"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("text_content"), str):
            raise ValueError("Wrong span entry")
        text = entry["text_content"].replace("\r", " ").replace("\n", " ").strip()
        if text:
            pieces.append((text, entry.get("bbox_2d"), entry.get("handwritten") is True))
    if not pieces:
        raise ValueError(BLANK_RESPONSE)
    return pieces


def spans_rows(pieces):
    """(lines, rows as dicts, notes) of a spans reading: its rows built from the boxes alone (`vision_layout.build_rows`)."""
    rows, notes = build_rows(pieces)
    return ([(row.text, row.indent) for row in rows],
            [{"cells": [{"text": cell.text, "box": list(cell.box) if cell.box else None, "handwritten": cell.handwritten} for cell in row.cells], "align": row.align}
             for row in rows], notes)


def validated_tables(lines, raw):
    """v7's check of a reading's tables against its final lines, for the formats that ask for them: (the tables, whether there is a table issue)."""
    if raw is None:
        return [], True
    try:
        local_lines = [TextLine(id=f"line-{index}", text=line, block_ids=[]) for index, (line, _) in enumerate(lines, 1)]
        validate_tables(raw, local_lines)
        return raw, False
    except (ValueError, ValidationError):
        return [], True


@dataclass
class ParsedReply:
    """What a reply holds once its shape is checked: the final lines (text, indent), the model's tables (validated, else none and `table_issue`), and what the
    positioned and text formats add for the evals."""
    format: str
    lines: list
    tables: list = field(default_factory=list)
    table_issue: bool = False
    rows: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def _text_reply(format, attempt, text, parse):
    response = json.loads(text)
    allowed = ({"full_text"},) if attempt == RESCUE else ({"full_text"}, {"full_text", "tables"})
    if not isinstance(response, dict) or set(response) not in allowed or not isinstance(response["full_text"], str):
        raise ValueError("Wrong transcription keys")
    lines, rows = parse(response["full_text"])
    check_lines(lines)
    if attempt == RESCUE:
        return ParsedReply(format, lines, rows=rows, table_issue=True)
    tables, issue = validated_tables(lines, response.get("tables"))
    return ParsedReply(format, lines, tables, issue, rows=rows)


def _v7_reply(format, attempt, text):
    response = json.loads(text)
    allowed = ({"lines"},) if attempt == RESCUE else ({"lines"}, {"lines", "tables"})
    if not isinstance(response, dict) or set(response) not in allowed:
        raise ValueError("Wrong transcription keys")
    lines = check_lines(parse_lines(response["lines"]))
    if attempt == RESCUE:
        return ParsedReply(format, lines, table_issue=True)
    tables, issue = validated_tables(lines, response.get("tables"))
    return ParsedReply(format, lines, tables, issue)


def _spans_reply(format, attempt, text):
    pieces = parse_spans(json.loads(text))
    lines, rows, notes = spans_rows(pieces)
    return ParsedReply(format, check_lines(lines), rows=rows, notes=notes,
                       spans=[{"text": piece, "box": box, "handwritten": handwritten} for piece, box, handwritten in pieces])


# --- spotting (docs/evals.md "Reading formats"; specs/eval-model-servers FR-13, plan P2) ------------------------------------------------------------------------------
# PaddleOCR-VL's `Spotting:` reply: each piece is its text and eight `<|LOC_n|>` tokens (x1, y1, ... x4, y4: four corners, 0 - 1000). `llama-server --special` also emits
# every other control token, so `<|NAME|>` markers and a trailing `</s>` are dropped before the reply is split.

ANNOT_TEXT_RE = re.compile(r"<\|TEXT_START\|>(.*?)<\|TEXT_END\|>", re.DOTALL)
LOC_BLOCK_RE = re.compile(r"<\|LOC_BEGIN\|>(.*?)<\|LOC_END\|>", re.DOTALL)
LOC_VALUE = re.compile(r"<\|LOC_(?!BEGIN\|>|END\|>)([^<>|]*)\|>")  # `<|LOC_BEGIN|>` and `<|LOC_END|>` are markers, never values.
CONTROL_MARKER = re.compile(r"<\|(?:LOC_BEGIN|LOC_END|(?!LOC_)[A-Za-z_][A-Za-z0-9_]*)\|>")
LOC_RUN = re.compile(r"(?:%s)+" % LOC_VALUE.pattern)  # Tokens that touch: a gap, even a blank one, ends a piece's tokens.
END_OF_TEXT = "</s>"
GRID = 1000


def _spotting_box(values):
    """The enclosing `[left, top, right, bottom]` of exactly eight integer values of 0 - 1000, else None (an unusable piece, never an error)."""
    if len(values) != 8 or not all(re.fullmatch(r"[0-9]+", value) for value in values):
        return None
    # Leading zeros are dropped first, so a token of more than four digits is out of range and `int` never sees a long one (it raises ValueError past 4300 digits).
    numbers = [value.lstrip("0") or "0" for value in values]
    if any(len(number) > len(str(GRID)) or int(number) > GRID for number in numbers):
        return None
    xs, ys = [int(value) for value in numbers[0::2]], [int(value) for value in numbers[1::2]]
    return [min(xs), min(ys), max(xs), max(ys)]


def _spotting_text(text):
    return CONTROL_MARKER.sub("", text).replace("\r", " ").replace("\n", " ").strip()


def _without_end(text):
    stripped = text.rstrip()
    return stripped[:-len(END_OF_TEXT)] if stripped.endswith(END_OF_TEXT) else text


def spotting_pieces(text):
    """The pieces of a spotting reply as (text, box in 0 - 1000 or None, False), in the reply's order. Raises ValueError(BLANK_RESPONSE) for a blank reply or one
    with no piece text, ValueError(SPOTTING_NO_LOCATION) for text without any `<|LOC_n|>` token. Pure; the messages quote nothing."""
    if not text.strip():
        raise ValueError(BLANK_RESPONSE)
    if not LOC_VALUE.search(text):
        raise ValueError(SPOTTING_NO_LOCATION)
    body = _without_end(text)
    texts = ANNOT_TEXT_RE.findall(body)
    rest = CONTROL_MARKER.sub("", LOC_BLOCK_RE.sub("", ANNOT_TEXT_RE.sub("", body)))
    if texts and not rest.strip():
        # PaddleX's annotated layout: the texts and the location blocks pair by index; extra texts have no tokens, extra blocks go.
        blocks = LOC_BLOCK_RE.findall(body)
        found = [(piece, LOC_VALUE.findall(blocks[index]) if index < len(blocks) else []) for index, piece in enumerate(texts)]
    else:
        # The plain layout: a piece is the text before a run of tokens, and the run; text after the last run is a piece with no tokens.
        body, found, last = CONTROL_MARKER.sub("", body), [], 0
        for run in LOC_RUN.finditer(body):
            found.append((body[last:run.start()], LOC_VALUE.findall(run.group())))
            last = run.end()
        found.append((body[last:], []))
    pieces = [(clean, _spotting_box(values), False) for clean, values in ((_spotting_text(piece), values) for piece, values in found) if clean]
    if not pieces:
        raise ValueError(BLANK_RESPONSE)
    return pieces


def _spotting_reply(format, attempt, text):
    pieces = spotting_pieces(text)  # Spotting has no rescue shape: "rescue" parses exactly as "main".
    lines, rows, notes = spans_rows(pieces)
    return ParsedReply(format, check_lines(lines), rows=rows, notes=notes,
                       spans=[{"text": piece, "box": box, "handwritten": handwritten} for piece, box, handwritten in pieces])


READERS = {"v7-lines": _v7_reply, "spans": _spans_reply, "spotting": _spotting_reply,
           "v6-text": lambda format, attempt, text: _text_reply(format, attempt, text, v6_lines),
           "layout-text": lambda format, attempt, text: _text_reply(format, attempt, text, parse_layout_text)}


def parse_reply(format, attempt, text):
    """A reply's shape checked as the reader always has: `ParsedReply`. `attempt` is "main" (the format's own shape) or "rescue" (the text-only shape the second call asks
    for). Raises ValueError, KeyError, JSONDecodeError or ValidationError for a reply that does not fit, so the reader's rescue logic is unchanged."""
    if attempt not in (MAIN, RESCUE):
        raise ValueError("Unknown attempt.")
    return READERS[format](format, attempt, text)


# --- Shared pages -----------------------------------------------------------------------------------------------------------------------------------------------

ROTATIONS = (0, 90, 180, 270)


@dataclass(frozen=True)
class ImageFrame:
    """Where a reply's boxes are and how they map onto the saved preview: the answered image's size in pixels and the six numbers of the affine (`pdf_layout.point`'s
    convention) that carries a point of the answered image to the preview."""
    width: float
    height: float
    to_preview: tuple

    @classmethod
    def of(cls, size, clockwise_rotation=0, scale=1.0, offset=(0.0, 0.0)):
        """The frame of an image of `size` (width, height) shown on the preview turned `clockwise_rotation` degrees clockwise (0, 90, 180 or 270), then scaled, then moved by `offset`."""
        width, height = size
        if clockwise_rotation not in ROTATIONS or not width > 0 or not height > 0 or not scale > 0:
            raise ValueError("Not a frame.")
        a, b, c, d, e, f = {0: (1, 0, 0, 1, 0, 0), 90: (0, 1, -1, 0, height, 0), 180: (-1, 0, 0, -1, width, height), 270: (0, -1, 1, 0, 0, width)}[clockwise_rotation]
        return cls(width, height, (a * scale, b * scale, c * scale, d * scale, e * scale + offset[0], f * scale + offset[1]))


class FormatParser:
    """A reply of one format as a shared page. Pure: the same reply gives the same page."""

    def __init__(self, format, name, version):
        self.format, self.NAME, self.VERSION = format, name, version

    def __call__(self, reply, *, attempt=MAIN, line_prefix="line-", start=0, page=1, frame=None, table_start=1):
        """`reply` is the exact string the model returned for `attempt`. Lines are numbered `<line_prefix><start + n>`; model tables take their ids' prefix from `line_prefix`
        (`page-N-line-` gives `page-N-table-`). `frame` (an `ImageFrame`) gives a `spans` page its pieces and boxes."""
        try:
            parsed = parse_reply(self.format, attempt, reply)
            return self.page(parsed, attempt, line_prefix, start, page, frame, table_start)
        except Exception as exc:  # noqa: BLE001 - every failure is one fixed message: a reply's text is never quoted
            message = BLANK_RESPONSE if BLANK_RESPONSE in str(exc) else SPOTTING_NO_LOCATION if SPOTTING_NO_LOCATION in str(exc) else "The reply did not fit the format."
            raise FormatError(self.NAME, message) from None

    def page(self, parsed, attempt, line_prefix, start, number, frame, table_start):
        prefix = line_prefix[:-len("line-")] if line_prefix.endswith("line-") else ""
        lines = [TextLine(id=f"{line_prefix}{start + index}", text=text, block_ids=[], indent=indent) for index, (text, indent) in enumerate(parsed.lines, 1)]
        grids = []
        if parsed.tables:
            grids = vision_grids(validate_tables(parsed.tables, lines, prefix=prefix, table_start=table_start))
        source = Source(reader="vision_model", path="photo", producer=self.NAME, producer_version=self.VERSION)
        text = "\n".join(line.text for line in lines)
        if self.format in POSITIONED_FORMATS and frame is not None:
            # A spotting reply's boxes are 0 - 1000 of the image sent, so a piece lands in that image's pixels (the frame's size); a spans reply's are pixels already.
            unit = (frame.width / GRID, frame.height / GRID) if self.format == "spotting" else 1.0
            positioned = positions(parsed, lines, prefix, frame, unit)
            if positioned:
                return SharedPage(number=number, source=source, text=text, lines=lines, tables=grids, **positioned)
        return SharedPage(number=number, source=source, text=text, lines=lines, tables=grids, eligibility="no_positions")


def usable(box):
    return isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in box) and box[2] > box[0] and box[3] > box[1]


POSITIONED_FORMATS = ("spans", "spotting")  # The formats that answer boxes.


def positions(parsed, lines, prefix, frame, unit=1.0):
    """The position fields of a `spans` or `spotting` page (None when no piece has a usable box): one piece per answered piece with a box, one positioned line per built row
    (the id of the saved line of the same row), one text block. A reading whose pieces mostly have no usable box keeps the model's order, so its boxes are untrusted.
    `unit` is what one answered unit is in the frame's pixels, a number or one per axis: rows and owners are found in the answered units, then each box and the text size
    are multiplied by it (1.0, every answer of `spans`, changes nothing)."""
    unit_x, unit_y = unit if isinstance(unit, tuple) else (unit, unit)
    cells = [(index, cell) for index, row in enumerate(parsed.rows) for cell in row["cells"] if cell["box"]]
    pieces, owner = [], {}
    for number, span in enumerate(parsed.spans, 1):
        if not usable(span["box"]):
            continue
        box = tuple(float(value) for value in span["box"])
        # A cell's box is the union of its pieces' boxes, so the row of a piece is the row whose cell holds its box and its words (the smallest such cell when several do).
        holders = [(((cell["box"][2] - cell["box"][0]) * (cell["box"][3] - cell["box"][1])), index) for index, cell in cells
                   if cell["handwritten"] == span["handwritten"] and cell["box"][0] <= box[0] and cell["box"][1] <= box[1] and box[2] <= cell["box"][2]
                   and box[3] <= cell["box"][3] and span["text"] in cell["text"]]
        piece = Piece(id=f"{prefix}piece-{number}", text=span["text"], box=(box[0] * unit_x, box[1] * unit_y, box[2] * unit_x, box[3] * unit_y))
        pieces.append(piece)
        if holders:
            owner[piece.id] = min(holders)[1]
    if not pieces:
        return None
    layout_lines = [PositionedLine(id=line.id, text=line.text, piece_ids=[piece.id for piece in pieces if owner.get(piece.id) == index]) for index, line in enumerate(lines)]
    block = Block(id=f"{prefix}block-1", kind="text", line_ids=[line.id for line in layout_lines])
    untrusted = NO_POSITION in parsed.notes
    return dict(pieces=pieces, layout_lines=layout_lines, blocks=[block], coordinate_system="image_pixels", to_preview=tuple(frame.to_preview),
                text_size=float(median(piece.box[3] - piece.box[1] for piece in pieces)), position_review="other" if untrusted else "none",
                eligibility="untrusted_positions" if untrusted else "eligible")


FORMAT_PARSERS = {"v7-lines": FormatParser("v7-lines", "v7-lines-parser", "v7-lines-parser-1"),
                  "spans": FormatParser("spans", "spans-parser", "spans-parser-1"),
                  "v6-text": FormatParser("v6-text", "v6-text-parser", "v6-text-parser-1"),
                  "layout-text": FormatParser("layout-text", "layout-text-parser", "layout-text-parser-1"),
                  "spotting": FormatParser("spotting", "spotting-parser", "spotting-parser-1")}
