"""Per-stage measures of a captured case: the reader against truth, the parser against the reply it was given, and the final result (specs/stage-replay-evals
FR-13, FR-14, FR-22; plan P7). Counts and enums only, never text: the values go to `stage-measures.jsonl` and, as shares of counts, to the report and the summary.

Every measure is `{"n": errors, "of": denominator}`, or one of three words that are never a wrong answer:
  `not_checked`     there is nothing to check it against (no truth file, a stage that did not run, a missing artifact)
  `unsupported`     the reading format does not report it (v7-lines has no cells, v6-text no indent, only spans and spotting have boxes)
  `not_applicable`  the stage does not exist for this case (vision-only has no final result)
`n` counts the stage's own errors, so a smaller `n` is better, except for `RIGHT_MEASURES` (box overlap and correct tax answers).

A case's measures: {"reader": {"photo": {...}, "text_pdf": {...}}, "parser": {...fidelity...}, "shared_page": {...}, "engine": {...}, "handoff": {...}, "shadow": {...},
"boundary": {...}, "final": {...}, "outcome": {...}}. A group a case has no pages for is left out. The photo and text-PDF readers stay apart because the text layer of a PDF
is not the vision model (docs/evals.md "Stage capture and replay"). A few measures are sizes, `{"size": n}` (characters, tokens, rows found): they describe, they do not
count errors.

`fidelity` measures a parser against the reply it was given (FR-13): it never looks at the source document, so a reply that misreads the source and is parsed
faithfully has zero errors. The reader measures use `evals.layout_grading.grade_reading` and `evals.tasks.transcription.grade` against the truth file (FR-14).
"""

from bisect import bisect_left
from collections import Counter
import json
from math import isclose
from pathlib import Path
import re

from home_manager.core.answers import kind_of
from home_manager.documents.format_parsers import POSITIONED_FORMATS, spotting_pieces
from home_manager.documents.shared_page import SharedPage, model_grids
from home_manager.documents.vision_layout import usable

from ..layout_grading import grade_reading
from . import index as stage_index
from .truth import known_boxes, read_truth

NOT_CHECKED, UNSUPPORTED, NOT_APPLICABLE = "not_checked", "unsupported", "not_applicable"
WORDS = (NOT_CHECKED, UNSUPPORTED, NOT_APPLICABLE)
READER_MEASURES = ("lines_missing", "lines_extra", "out_of_order", "rows_split", "rows_merged", "money_off_row", "money_wrong", "money_missing",
                   "text_characters_wrong", "key_lines_wrong", "indent_wrong", "cells_wrong", "boxes_unusable", "box_overlap")
TEXT_PDF_MEASURES = READER_MEASURES[:9]
FIDELITY_MEASURES = ("text_missing", "text_added", "order", "boxes_unusable", "boxes_transformed", "rows_split", "rows_merged")
FINAL_MEASURES = ("fields_wrong", "rows_missing", "rows_extra", "wrong_money_values", "wrong_column_values", "citation_failures", "review_flags",
                  "processing_failures", "latency")
SHARED_PAGE_MEASURES = ("lines_omitted", "lines_changed", "lines_added", "indent_changed", "cells_changed", "characters")
HANDOFF_MEASURES = ("lines_omitted", "lines_changed", "lines_added", "cells_omitted", "cells_changed", "citations_unresolved", "characters", "tokens")
ENGINE_MEASURES = ("lines_unplaced", "amounts_misplaced", "answer_amounts_unplaced", "rows_found")
SHADOW_MEASURES = ("shadow_right", "shadow_wrong", "not_placed", "engine_only_right", "model_only_right", "both_right", "both_wrong")
BOUNDARY_MEASURES = ("at_pdf_extraction", "at_converter", "at_engine", "at_handoff_reasoning")
OUTCOME_MEASURES = ("not_passed",)
TAX_COMPONENTS = ("code", "rate_text", "taxable_minor", "amount_minor")
TAX_RIGHT = ("tax_marks", *("tax_" + field for field in TAX_COMPONENTS), "tax_coverage_accuracy")
TAX_TOTALS = ("tax_lines_expected", "tax_lines_predicted", "tax_coverage_predicted")
TAX_MEASURES = (*TAX_RIGHT, *TAX_TOTALS, "tax_lines_missing", "tax_lines_extra", "tax_coverage_missing")
SIZE_MEASURES = (*TAX_TOTALS, "characters", "tokens", "rows_found")  # `{"size": n}`: how much, never how wrong.
DESCRIPTIVE_MEASURES = SHADOW_MEASURES  # Counts of rows by who got them right: no side of them is "better" (an A/B leaves them out).
MEASURE_NAMES = (frozenset(READER_MEASURES) | frozenset(FIDELITY_MEASURES) | frozenset(FINAL_MEASURES) | frozenset(TAX_MEASURES) | frozenset(SHARED_PAGE_MEASURES) | frozenset(HANDOFF_MEASURES)
                 | frozenset(ENGINE_MEASURES) | frozenset(SHADOW_MEASURES) | frozenset(BOUNDARY_MEASURES) | frozenset(OUTCOME_MEASURES))
RIGHT_MEASURES = ("box_overlap", *TAX_RIGHT)  # Where a larger `n` is better; every other measure counts errors (sizes and DESCRIPTIVE_MEASURES have no side).
LISTED_TYPES = ("paystub", "bill", "investment_statement")  # A file of several records: the final records are a list.
PIXEL = 1e-6


def count(n, of):
    return {"n": int(n), "of": int(of)}


def merged(measures):
    """One measure dict from several of the same names (one per page or unit). Counts are added; a measure that any unit could not check is `not_checked` for the
    whole (a partial total would read as a full one); otherwise a count beats a word, and the first word is kept."""
    seen = {}
    for found in measures:
        for name, value in found.items():
            seen.setdefault(name, []).append(value)
    out = {}
    for name, values in seen.items():
        counts = [value for value in values if isinstance(value, dict) and "n" in value]
        sizes = [value for value in values if isinstance(value, dict) and "size" in value]
        if NOT_CHECKED in values:
            out[name] = NOT_CHECKED
        elif counts:
            out[name] = count(sum(value["n"] for value in counts), sum(value["of"] for value in counts))
        elif sizes:
            out[name] = {"size": sum(value["size"] for value in sizes)}
        else:
            out[name] = values[0]
    return out


# --- Parser fidelity (FR-13): the parse against the reply -----------------------------------------------------------------------------------------------------

def tokens_of(text):
    return str(text or "").split()


def affine(frame):
    """The six numbers that carry a point of the answered image to the preview: an `ImageFrame`, six numbers, or None."""
    if frame is None:
        return None
    to_preview = getattr(frame, "to_preview", frame)
    return tuple(float(number) for number in to_preview)


def mapped(box, matrix):
    """The bounding box of `box`'s four corners carried by `matrix` (a, b, c, d, e, f: x' = a x + c y + e, y' = b x + d y + f)."""
    a, b, c, d, e, f = matrix
    corners = [(a * x + c * y + e, b * x + d * y + f) for x in (box[0], box[2]) for y in (box[1], box[3])]
    return (min(x for x, _ in corners), min(y for _, y in corners), max(x for x, _ in corners), max(y for _, y in corners))


def reply_rows(format, reply):
    """The rows the reply itself holds: (rows, pieces). Each row is the list of its units' texts (a line, or the cells of a layout-text line); `pieces` are a
    spans or spotting reply's (text, box) pairs, whose rows are made here from their boxes (a spotting box is in 0 - 1000, as answered). Raises ValueError for a reply
    that is not JSON of its format, or a spotting reply the parser refuses (its fixed messages)."""
    if format == "spotting":
        return [], [(text, box) for text, box, _ in spotting_pieces(reply)]
    try:
        data = json.loads(reply)
    except ValueError as exc:
        raise ValueError("The reply is not JSON.") from exc
    if format == "v7-lines":
        entries = data["lines"]
        return [[part for part in str(entry["text"]).split("\n") if tokens_of(part)] for entry in entries], []
    if format == "v6-text":
        return [[line.strip()] if tokens_of(line) else [] for line in str(data["full_text"]).split("\n")], []
    if format == "layout-text":
        rows = []
        for line in str(data["full_text"]).split("\n"):
            rows.append([cell.strip() for cell in re.split(r"\t+", line.lstrip("\t")) if tokens_of(cell)])
        return rows, []
    if format == "spans":
        pieces = []
        for entry in data["spans"]:
            text = str(entry["text_content"]).replace("\r", " ").replace("\n", " ").strip()
            if text:
                pieces.append((text, entry.get("bbox_2d")))
        return [], pieces
    raise ValueError("Unknown reading format.")


def box_rows(pieces):
    """A spans reply's own rows, as lists of piece numbers: the pieces with a usable box, taken top to bottom, each joining the row whose first piece's vertical
    extent holds its centre."""
    ordered = sorted((number for number, piece in enumerate(pieces) if usable(piece[1])), key=lambda number: (pieces[number][1][1], pieces[number][1][0]))
    rows, anchors = [], []
    for number in ordered:
        box = pieces[number][1]
        middle = (box[1] + box[3]) / 2
        for at, anchor in enumerate(anchors):
            if anchor[0] <= middle <= anchor[1]:
                rows[at].append(number)
                break
        else:
            rows.append([number])
            anchors.append((box[1], box[3]))
    return rows


def locate(units, lines):
    """For each unit's text (in order) where it sits in `lines`, the parsed lines as token lists: (line, token offset) of its first occurrence that no earlier unit
    took, or None when it is not there."""
    first = {}
    for number, line in enumerate(lines):
        for at, token in enumerate(line):
            first.setdefault(token, []).append((number, at))
    taken, found = set(), []
    for text in units:
        words = tokens_of(text)
        where = None
        for number, at in first.get(words[0], []) if words else []:
            span = [(number, offset) for offset in range(at, at + len(words))]
            if lines[number][at:at + len(words)] == words and not taken.intersection(span):
                taken.update(span)
                where = (number, at)
                break
        found.append(where)
    return found


def longest_increasing(values):
    tails = []
    for value in values:
        at = bisect_left(tails, value)
        if at == len(tails):
            tails.append(value)
        else:
            tails[at] = value
    return len(tails)


def fidelity(reply, attempt, format, parsed, frame=None, expected_frame=None):
    """What the parse kept of the reply, as {measure: {"n", "of"} | word} over FIDELITY_MEASURES. `parsed` is a `ParsedReply` or its dict. The reply is the
    reader's exact text for `attempt`; the source document is never consulted. `frame` is the frame the shared page's boxes were mapped with and `expected_frame`
    the one the capture states (an `ImageFrame` or six numbers); both are needed for `boxes_transformed`."""
    parsed = parsed if isinstance(parsed, dict) else {"lines": parsed.lines, "spans": parsed.spans, "rows": parsed.rows}
    rows, pieces = reply_rows(format, reply)
    lines = [tokens_of(entry[0]) for entry in parsed["lines"]]
    if format in POSITIONED_FORMATS:
        units, row_numbers = [text for text, _ in pieces], box_rows(pieces)
    else:
        units, row_numbers = [], []
        for row in rows:
            if row:
                row_numbers.append(list(range(len(units), len(units) + len(row))))
                units.extend(row)
    reply_tokens = Counter(token for unit in units for token in tokens_of(unit))
    parsed_tokens = Counter(token for line in lines for token in line)
    out = {"text_missing": count(sum((reply_tokens - parsed_tokens).values()), sum(reply_tokens.values())),
           "text_added": count(sum((parsed_tokens - reply_tokens).values()), sum(parsed_tokens.values()))}
    where = locate(units, lines)
    placed = [position for position in where if position is not None]
    out["order"] = count(len(placed) - longest_increasing(placed), len(placed))
    split, owners = 0, {}  # A row of the reply on several parsed lines is split; a parsed line holding several rows of the reply merges them.
    for number, row in enumerate(row_numbers):
        distinct = {where[unit][0] for unit in row if where[unit] is not None}
        split += len(distinct) > 1
        for line in distinct:
            owners.setdefault(line, set()).add(number)
    out["rows_split"] = count(split, len(row_numbers))
    out["rows_merged"] = count(sum(len(rows_on) - 1 for rows_on in owners.values()), len(row_numbers))
    if format not in POSITIONED_FORMATS:
        out["boxes_unusable"] = out["boxes_transformed"] = UNSUPPORTED
        return out
    boxes = [piece["box"] for piece in parsed.get("spans") or []]
    out["boxes_unusable"] = count(sum(not usable(box) for box in boxes), len(boxes))
    good = [box for box in boxes if usable(box)]
    used, wanted = affine(frame), affine(expected_frame)
    if used is None or wanted is None:
        out["boxes_transformed"] = NOT_CHECKED
    else:
        out["boxes_transformed"] = count(sum(not all(isclose(a, b, rel_tol=0, abs_tol=PIXEL) for a, b in zip(mapped(box, used), mapped(box, wanted)))
                                             for box in good), len(good))
    return out


# --- Reader against truth (FR-14) -----------------------------------------------------------------------------------------------------------------------------

def reader_rows(page, boxes=False):
    """The rows `grade_reading` expects of one truth page: one single-cell row per printed line, with its drawn box when `boxes` (none of them handwritten)."""
    rows = []
    for line in page["lines"]:
        cell = {"text": line["text"], "box": line["box"] if boxes else None, "handwritten": False}
        rows.append({"cells": [cell], "indent": line["indent"], "align": None, "amounts": line["amounts"]})
    return rows


def reading_counts(graded, text=True):
    """The reader measures of one `grade_reading` result (summed over pages by `merged`)."""
    out = {"lines_missing": count(graded["missing"], graded["rows"]), "lines_extra": count(graded["extra"], graded["lines"]),
           "out_of_order": count(graded["out_of_order"], graded["rows"]), "rows_split": count(graded["split"], graded["rows"]),
           "rows_merged": count(graded["merged"], graded["rows"]),
           "money_off_row": count(graded["amounts_read"] - graded["amounts_on_row"], graded["amounts"]),
           "money_wrong": count(graded["amounts_wrong"], graded["amounts"]), "money_missing": count(graded["amounts_missing"], graded["amounts"]),
           "text_characters_wrong": count(graded["distance"], graded["characters"])}
    return out


def key_lines(expected_lines, read_lines):
    """The transcription grader's count of key lines (merchant, date, total, balance) read exactly: (wrong, of)."""
    from ..tasks import transcription  # Imported here: the tasks package imports the report, which imports this module.
    case = {"expected": {"text": "\n".join(expected_lines)}, "input": {"lines": expected_lines, "faded": False}}
    key = [expected_lines[0]] + [line for line in expected_lines[1:] if transcription.KEY_LINE.search(line)]
    found = transcription.grade(case, {"text": "\n".join(read_lines)})["checks"]["key_lines"]
    return len(key) - round(found * len(key)), len(key)


def photo_page(truth_page, boxes_known, format, lines, rows, spans):
    """The reader measures of one photo page against its truth page: {measure: {"n","of"} | word}."""
    rows_known = format == "spans" and boxes_known
    graded = grade_reading({"rows": reader_rows(truth_page, boxes=rows_known)},
                           {"format": format, "lines": [[text, indent] for text, indent in lines], "rows": rows, "spans": spans})
    out = reading_counts(graded)
    try:
        wrong, of = key_lines([line["text"] for line in truth_page["lines"]], [text for text, _ in lines])
        out["key_lines_wrong"] = count(wrong, of)
    except IndexError:
        out["key_lines_wrong"] = NOT_CHECKED
    if graded["indent_reported"]:
        rows_with_indent = graded["edge_rows"] + graded["indented_rows"]
        out["indent_wrong"] = count(rows_with_indent - graded["edge_right"] - graded["indented_right"], rows_with_indent)
    else:
        out["indent_wrong"] = UNSUPPORTED
    out["cells_wrong"] = count(graded["cell_rows"] - graded["cell_rows_match"], graded["cell_rows"]) if graded["cells_reported"] else UNSUPPORTED
    if not graded["position_reported"]:
        out["boxes_unusable"] = out["box_overlap"] = UNSUPPORTED
    else:
        out["boxes_unusable"] = count(sum(not usable(span.get("box")) for span in spans), len(spans))
        out["box_overlap"] = count(round(graded["overlap"] * 100), 100) if graded["overlap"] is not None and rows_known else NOT_CHECKED
    return out


def unchecked(names):
    return {name: NOT_CHECKED for name in names}


# --- Reading a case's artifacts -----------------------------------------------------------------------------------------------------------------------------

class Artifacts:
    """The files of one variant x case x repeat folder, found through its `stages.json`."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.index = stage_index.load(self.folder / "stages.json")

    def units_of(self, stage):
        """{unit number: relative file} of the stage's units that ran with a file."""
        return {unit.unit: unit.file for unit in self.index.stages[stage].units if unit.status == "ran" and unit.file and unit.unit is not None}

    def document_file(self, stage):
        """The relative file of the stage's one per-document unit (`final`), or None."""
        return next((unit.file for unit in self.index.stages[stage].units if unit.status == "ran" and unit.file and unit.unit is None), None)

    def read(self, rel):
        return (self.folder / rel).read_bytes()

    def json(self, rel):
        return json.loads(self.read(rel))


def reader_measures(artifacts, truth):
    """{"photo": {...}, "text_pdf": {...}} for the units the case has; each group's measures are unchecked without a truth page or an artifact."""
    index = artifacts.index
    out = {}
    reader, parser = artifacts.units_of("reader"), artifacts.units_of("parser")
    for kind, path, names in (("photo", "photo", READER_MEASURES), ("text_pdf", "pdf", TEXT_PDF_MEASURES)):
        numbers = [at for at, unit in enumerate(index.units) if unit.path == path]
        if not numbers:
            continue
        pages = {}
        for at in numbers:
            pages.setdefault(index.units[at].page, []).append(at)
        results = []
        for page, ats in sorted(pages.items()):
            truth_page = truth["pages"][page - 1] if truth and page <= len(truth["pages"]) else None
            try:
                if truth_page is None or any(at not in reader for at in ats) or (path == "photo" and any(at not in parser for at in ats)):
                    raise KeyError
                if path == "pdf":
                    lines = [[line["text"], None] for at in ats for line in artifacts.json(reader[at])["lines"]]
                    graded = grade_reading({"rows": reader_rows(truth_page)}, {"format": "v7-lines", "lines": lines})
                    results.append(reading_counts(graded))
                    continue
                parsed = [artifacts.json(parser[at]) for at in ats]
                lines = [(entry[0], entry[1]) for one in parsed for entry in one["lines"]]
                rows = [row for one in parsed for row in one["rows"]]
                spans = [span for one in parsed for span in one["spans"]]
                aligned = len(ats) == 1 and index.units[ats[0]].transform is not None and not (index.units[ats[0]].transform[1] or index.units[ats[0]].transform[2])
                results.append(photo_page(truth_page, bool(known_boxes(truth_page)) and aligned, parsed[0]["format"], lines, rows, spans))
            except (KeyError, ValueError, OSError, IndexError):
                results.append(unchecked(names))
        out[kind] = merged(results)
        for name in names:
            out[kind].setdefault(name, NOT_CHECKED)
    return out


def parser_measures(artifacts):
    """The fidelity of every photo unit's parse, added up over the case; None when the case has no photo unit."""
    index = artifacts.index
    photo = [at for at, unit in enumerate(index.units) if unit.path == "photo"]
    if not photo:
        return None
    reader, parser, shared = artifacts.units_of("reader"), artifacts.units_of("parser"), artifacts.units_of("shared_page")
    results = []
    for at in photo:
        try:
            parsed = artifacts.json(parser[at])
            reply = artifacts.read(reader[at]).decode("utf-8")
            positioned = artifacts.json(shared[at])["positioned"] if at in shared else None
            used = positioned["to_preview"] if positioned else None
            found = fidelity(reply, index.units[at].attempt or "main", parsed["format"], parsed, used, index.units[at].transform if positioned else None)
            if positioned is None and parsed["format"] in POSITIONED_FORMATS:
                found["boxes_transformed"] = NOT_CHECKED
            results.append(found)
        except (KeyError, ValueError, OSError, IndexError, TypeError):
            results.append(unchecked(FIDELITY_MEASURES))
    return merged(results)


# --- Final (FR-22) ----------------------------------------------------------------------------------------------------------------------------------------------

def tax_measures(tax):
    out = {}
    for field, pair in {"marks": tax["marks"], **tax["components"]}.items():
        out["tax_" + field] = count(pair["right"], pair["checked"]) if pair["checked"] else NOT_CHECKED
    if "lines" in tax:
        lines = tax["lines"]
        for key in ("expected", "predicted"):
            out["tax_lines_" + key] = {"size": lines[key]}
        out["tax_lines_missing"] = count(lines["missing"], lines["expected"])
        out["tax_lines_extra"] = count(lines["extra"], lines["predicted"])
    coverage = tax["coverage"]
    out["tax_coverage_missing"] = count(coverage["missing"], coverage["checked"])
    out["tax_coverage_predicted"] = {"size": coverage["predicted"]}
    if coverage["predicted"]:
        out["tax_coverage_accuracy"] = count(coverage["right"], coverage["predicted"])
    return out


def final_measures(case, line, artifacts=None):
    """The final measures of one result line (`grades`, `status`, `details`) and the case's `final/final.json` when it was captured."""
    status = line.get("status")
    final = artifacts.index.stages["final"] if artifacts is not None else None
    if final is not None and final.status == "not_run":
        return {name: NOT_APPLICABLE for name in FINAL_MEASURES}
    grades = line.get("grades")
    out = {"processing_failures": count(status not in ("ok", "split"), 1)}
    wall = (line.get("details") or {}).get("wall_seconds")
    out["latency"] = {"seconds": wall} if isinstance(wall, (int, float)) and not isinstance(wall, bool) else NOT_CHECKED
    saved = None
    try:
        saved = artifacts.json(artifacts.document_file("final")) if artifacts is not None and artifacts.document_file("final") else None
    except (ValueError, OSError):
        saved = None
    if grades is None:
        out.update({name: NOT_CHECKED for name in FINAL_MEASURES if name not in out})
    else:
        fields = grades["fields"]
        checked = [name for name, field in fields.items() if field["checked"]]
        out["fields_wrong"] = count(sum(not fields[name]["correct"] for name in checked), len(checked)) if checked else NOT_CHECKED
        rows = grades["rows"]
        out["rows_missing"] = count(rows["missing"], rows["expected"]) if rows["scored"] else NOT_CHECKED
        out["rows_extra"] = count(rows["extra"], rows["predicted"]) if rows["scored"] else NOT_CHECKED
        money = [name for name in checked if kind_of(name) == "money"]
        out["wrong_money_values"] = count(sum(not fields[name]["correct"] for name in money), len(money)) if money else NOT_CHECKED
        out["wrong_column_values"] = wrong_column(case, fields, money, saved)
    out["citation_failures"] = NOT_CHECKED
    out["review_flags"] = NOT_CHECKED
    if saved is not None:
        reasons = saved.get("review_reasons") or []
        out["citation_failures"] = count(any("citation" in str(reason) for reason in reasons), 1)
        review = saved.get("review_status")
        statuses = review if isinstance(review, list) else [review] if review is not None else []
        if statuses:
            out["review_flags"] = count(sum(state not in ("verified", "rejected") for state in statuses), len(statuses))
    tax = (line.get("details") or {}).get("receipt_tax")
    if status in ("ok", "split") and grades is not None and tax:
        out.update(tax_measures(tax))
    return out


def wrong_column(case, fields, money, saved):
    """Money fields whose wrong value is the right value of another money field (a number read from the wrong column or place), of the checked money fields."""
    if not money:
        return NOT_CHECKED
    if saved is None or case.info.document_type in LISTED_TYPES or not saved.get("records"):
        return NOT_CHECKED
    try:
        answers = case.answers()
        record = saved["records"][0]
        wanted = {name: answers.fields[name].value for name in money}
        wrong = [name for name in money if not fields[name]["correct"] and isinstance(record.get(name), int)
                 and any(other != name and record[name] == value for other, value in wanted.items())]
    except (KeyError, ValueError, OSError, AttributeError):
        return NOT_CHECKED
    return count(len(wrong), len(money))


# --- Shared page and handoff against their input (FR-16) -----------------------------------------------------------------------------------------------------

def norm(text):
    return " ".join(str(text or "").split())


def align(before, after):
    """(omitted, changed, added, kept): how the lines `after` hold the lines `before` (both lists of text), by `difflib` opcodes. A replaced run is `changed` for as many
    lines as both sides hold and `omitted` or `added` for the rest."""
    from difflib import SequenceMatcher
    omitted = changed = added = kept = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            kept += i2 - i1
        elif tag == "delete":
            omitted += i2 - i1
        elif tag == "insert":
            added += j2 - j1
        else:
            both = min(i2 - i1, j2 - j1)
            changed += both
            omitted += (i2 - i1) - both
            added += (j2 - j1) - both
    return omitted, changed, added, kept


def line_counts(before, after):
    """The three line measures of `after` against `before` (lists of text): omitted and changed over the input lines, added over the output lines."""
    omitted, changed, added, _ = align([norm(text) for text in before], [norm(text) for text in after])
    return {"lines_omitted": count(omitted, len(before)), "lines_changed": count(changed, len(before)), "lines_added": count(added, len(after))}


def table_cells(tables):
    """The texts of every cell of a parsed reply's tables (dicts of the saved model: header rows and rows of cells with a `quote`)."""
    return [norm(cell.get("quote")) for table in tables or [] for row in [*table.get("header_rows", []), *table.get("rows", [])] for cell in row.get("cells", [])]


def grid_cells(page):
    """The cell texts of the page's model grids (not the printed ones, which no parser claimed)."""
    return [norm(cell.text) for grid in model_grids(SharedPage.model_validate(page)) for cell in grid.cells]


def shared_unit(artifacts, at, reader, parser, shared):
    """The shared-page measures of one unit against the stage before it: the parser's lines for a photo, the extraction's for a text-PDF page."""
    page = artifacts.json(shared[at])["app"]
    out_lines = [line["text"] for line in page["lines"]]
    path = artifacts.index.units[at].path
    if path == "pdf":
        before = artifacts.json(reader[at])
        before_lines, before_indent, cells_in = [line["text"] for line in before["lines"]], None, before.get("vision_tables") or {"tables": []}
        cells_in = table_cells(cells_in.get("tables"))
    else:
        before = artifacts.json(parser[at])
        before_lines, before_indent, cells_in = [entry[0] for entry in before["lines"]], [entry[1] for entry in before["lines"]], table_cells(before.get("tables"))
    out = line_counts(before_lines, out_lines)
    if before_indent is None or all(indent is None for indent in before_indent):
        out["indent_changed"] = UNSUPPORTED
    else:
        after_indent = [line.get("indent") for line in page["lines"]]
        pairs = [(a, b) for a, b, text_a, text_b in zip(before_indent, after_indent, before_lines, out_lines) if norm(text_a) == norm(text_b) and a is not None]
        out["indent_changed"] = count(sum(a != b for a, b in pairs), len(pairs)) if len(before_lines) == len(out_lines) else count(0, 0)
    if not cells_in and not grid_cells(page):
        out["cells_changed"] = UNSUPPORTED
    else:
        after = Counter(grid_cells(page))
        out["cells_changed"] = count(sum((Counter(cells_in) - after).values()), len(cells_in))
    out["characters"] = {"size": len("\n".join(out_lines))}
    return out


def shared_page_measures(artifacts):
    """Per unit, then added up: what the converter or parser's shared page kept of the stage before it. None when the case has no shared page unit at all."""
    index = artifacts.index
    if not index.units:
        return None
    reader, parser, shared = artifacts.units_of("reader"), artifacts.units_of("parser"), artifacts.units_of("shared_page")
    results = []
    for at in range(len(index.units)):
        try:
            if at not in shared:
                raise KeyError(at)
            results.append(shared_unit(artifacts, at, reader, parser, shared))
        except (KeyError, ValueError, OSError, IndexError, TypeError):
            results.append(unchecked(SHARED_PAGE_MEASURES))
    return merged(results)


def handed_over(page):
    """{shared line id: the id the handoff gives it} and the handoff's expected lines [(id, text)] for one shared page, mirroring `layout_context.project_page` without calling
    it (a measure must not run through the code a test or a change replaces): an eligible page gives its blocks, a table's rows as `cell | cell`; any other, its lines."""
    if page["eligibility"] != "eligible":
        return {line["id"]: line["id"] for line in page["lines"]}, [(line["id"], line["text"]) for line in page["lines"]]
    texts = {line["id"]: line["text"] for line in page["layout_lines"]}
    grids = {grid["id"]: grid for grid in page["tables"]}
    given, expected = {}, []
    for block in page["blocks"]:
        if block["kind"] != "table":
            for line_id in block["line_ids"]:
                given[line_id] = line_id
                expected.append((line_id, texts[line_id]))
            continue
        grid = grids[block["table_id"]]
        for row in range(grid["row_count"]):
            cells = sorted((cell for cell in grid["cells"] if cell["row"] == row), key=lambda cell: cell["column"])
            expected.append((grid["row_ids"][row], " | ".join(cell["text"] for cell in cells)))
            for cell in cells:
                for line_id in cell["line_ids"]:
                    given.setdefault(line_id, grid["row_ids"][row])
    return given, expected


def handed_cells(page):
    """The texts of the cells the handoff should carry from one shared page, in the order it carries them: the model grids' cells (rows in order, a row's cells by column) of
    a page no engine reads; an eligible page's tables go to the handoff as rows of lines, not cells. Mirrors `layout_context.vision_tables_of` without calling it."""
    if page["eligibility"] == "eligible":
        return []
    return [norm(cell.text) for grid in model_grids(SharedPage.model_validate(page))
            for row in range(grid.row_count) for cell in sorted((cell for cell in grid.cells if cell.row == row), key=lambda cell: cell.column)]


def shared_pages(artifacts):
    """Every unit's shared page (the `app` page the later stages read), in unit order."""
    return [artifacts.json(rel)["app"] for _, rel in sorted(artifacts.units_of("shared_page").items())]


def known_line_ids(pages):
    """Every id a handoff citation may resolve to: a shared page's lines, positioned lines and table rows."""
    ids = set()
    for page in pages:
        ids |= {line["id"] for line in page["lines"]} | {line["id"] for line in page.get("layout_lines", [])}
        ids |= {row for grid in page.get("tables", []) for row in grid["row_ids"]}
    return ids


def handoff_measures(artifacts):
    """The handoff against the shared pages it was made from (omitted, changed and added lines, citations that resolve to no shared-page line, sizes). Every measure
    `not_checked` when the stage has no artifact (a document that was not read), `not_checked`."""
    rel = artifacts.document_file("handoff")
    if rel is None:
        return unchecked(HANDOFF_MEASURES)
    handoff = artifacts.json(rel)
    pages = shared_pages(artifacts)
    expected = [pair for page in pages for pair in handed_over(page)[1]]
    given = [(line["id"], line["text"]) for line in handoff["lines"]]
    by_id = dict(expected)
    omitted = sum(1 for line_id, _ in expected if line_id not in {given_id for given_id, _ in given})
    changed = sum(1 for line_id, text in given if line_id in by_id and norm(by_id[line_id]) != norm(text))
    added = sum(1 for line_id, _ in given if line_id not in by_id)
    known_pages = known_line_ids(pages)
    known = known_pages | {line_id for line_id, _ in given}
    cells = [cell for table in handoff.get("tables") or [] for row in [*table.get("header_rows", []), *table.get("rows", [])] for cell in row.get("cells", [])]
    offered = len(given) + len(cells)
    unresolved = sum(1 for line_id, _ in given if line_id not in known_pages) + sum(1 for cell in cells if cell.get("line_id") not in known)
    tokens = handoff.get("prompt_tokens")
    cells_expected = [text for page in pages for text in handed_cells(page)]
    if cells_expected or cells:
        cell_omitted, cell_changed, _, _ = align(cells_expected, [norm(cell.get("quote")) for cell in cells])
        cell_counts = {"cells_omitted": count(cell_omitted, len(cells_expected)), "cells_changed": count(cell_changed, len(cells_expected))}
    else:
        cell_counts = {"cells_omitted": UNSUPPORTED, "cells_changed": UNSUPPORTED}
    return {"lines_omitted": count(omitted, len(expected)), "lines_changed": count(changed, len(given)), "lines_added": count(added, len(given)), **cell_counts,
            "citations_unresolved": count(unresolved, offered), "characters": {"size": int(handoff["characters"])},
            "tokens": {"size": tokens} if isinstance(tokens, int) and not isinstance(tokens, bool) else NOT_CHECKED}


# --- Engine (FR-17), shadow engine (FR-18) ------------------------------------------------------------------------------------------------------------------

def magnitude(token):
    """An engine token's amount as a Decimal magnitude, or None (a date, a word, an unreadable amount)."""
    from decimal import Decimal, InvalidOperation
    value = token.get("value") if isinstance(token, dict) else None
    value = value[0] if isinstance(value, list) and value else value
    if isinstance(value, bool) or token.get("kind") not in ("amount", "integer") or value is None:
        return None
    try:
        return abs(Decimal(str(value)))
    except InvalidOperation:
        return None


def minor_forms(number):
    """The minor-unit values a printed magnitude may stand for: x 100 for a two-decimal currency, as printed for one with none."""
    return {int(number * 100), int(number)}


def engine_rows(artifacts, at):
    """The engine rows of one unit (table-engine and item-engine rows together)."""
    rows = artifacts.json(artifacts.units_of("engine")[at])["rows"]
    return [*rows.get("table_engine", []), *rows.get("item_tables", [])]


def row_minors(row):
    """The set of minor-unit values the row's amounts could be."""
    found = set()
    for token in (row.get("amounts") or {}).values():
        number = magnitude(token)
        if number is not None:
            found |= minor_forms(number)
    return found


def shared_ids(page, text):
    """The ids of the shared-page lines whose text is `text`: the positioned lines' when the page has them (the engines and the handoff cite those), else the page's lines."""
    return [line["id"] for line in (page.get("layout_lines") or page["lines"]) if norm(line["text"]) == norm(text)]


def amount_column(document_type):
    """The answers-row column that holds a row's amount."""
    from home_manager.core.answers import ROWS
    key, columns = ROWS[document_type]
    return key, next(name for name in columns if name.endswith("_minor"))


def answer_amounts(case):
    """The amounts (absolute, minor units) of the answers' rows that have one, or None when the answers have no row list."""
    answers = case.answers()
    if answers.rows is None:
        return None
    _, column = amount_column(answers.document_type)
    return [(row["description"], abs(row[column])) for row in answers.rows if isinstance(row.get(column), int) and not isinstance(row.get(column), bool)]


def engine_measures(case, artifacts, truth):
    """The engines on the case's pages: lines with an amount they left unplaced or placed wrongly (text-PDF pages, against the truth's lines), answers' amounts no engine row
    holds, and how many rows were found. A case no engine ran for is `not_applicable`."""
    index = artifacts.index
    shadow = shadow_units(artifacts)
    ran = [at for at in artifacts.units_of("engine") if at not in shadow]
    if not ran:
        status = index.stages["engine"].status
        return {name: (NOT_APPLICABLE if status == "not_run" else NOT_CHECKED) for name in ENGINE_MEASURES}
    out = {}
    pages = {at: artifacts.json(rel)["app"] for at, rel in artifacts.units_of("shared_page").items()}
    unplaced = misplaced = of = 0
    found = 0
    checked = True
    for at in ran:
        rows = engine_rows(artifacts, at)
        found += len(rows)
        unit = index.units[at]
        if unit.path != "pdf":
            continue
        truth_page = truth["pages"][unit.page - 1] if truth and unit.page <= len(truth["pages"]) else None
        if truth_page is None or at not in pages:
            checked = False
            continue
        taken = set()
        for line in truth_page["lines"]:
            if not line["amounts"]:
                continue
            ids = [line_id for line_id in shared_ids(pages[at], line["text"]) if line_id not in taken]
            if not ids:
                continue  # Not on the shared page: counted before the engine.
            taken.add(ids[0])
            of += 1
            mine = [row for row in rows if ids[0] in row["line_ids"]]
            if not mine:
                unplaced += 1
            elif not all(any(amount_abs in row_minors(row) for row in mine) for amount_abs in {abs(amount) for amount in line["amounts"]}):
                misplaced += 1
    has_pdf = any(index.units[at].path == "pdf" for at in ran)
    out["lines_unplaced"] = count(unplaced, of) if has_pdf and checked else NOT_CHECKED if has_pdf else NOT_APPLICABLE
    out["amounts_misplaced"] = count(misplaced, of) if has_pdf and checked else NOT_CHECKED if has_pdf else NOT_APPLICABLE
    try:
        wanted = answer_amounts(case)
    except (OSError, ValueError, KeyError):
        wanted = None
    if wanted is None:
        out["answer_amounts_unplaced"] = NOT_CHECKED
    else:
        placed = Counter(amount for at in ran for row in engine_rows(artifacts, at) for amount in row_minors(row))
        missing = 0
        for _, amount in wanted:
            if placed[amount] > 0:
                placed[amount] -= 1
            else:
                missing += 1
        out["answer_amounts_unplaced"] = count(missing, len(wanted))
    out["rows_found"] = {"size": found}
    return out


def shadow_units(artifacts):
    """The units whose shared page has boxes a `spans` reply gave (`positioned`) and that have an engine artifact: the units the shadow engine ran on."""
    out = set()
    for at, rel in artifacts.units_of("shared_page").items():
        try:
            if artifacts.json(rel)["positioned"] is not None and at in artifacts.units_of("engine"):
                out.add(at)
        except (KeyError, ValueError, OSError):
            continue
    return out


def final_state(artifacts):
    """(status, records) of the captured final result, or (None, None) when there is none."""
    rel = artifacts.document_file("final")
    if rel is None:
        return None, None
    saved = artifacts.json(rel)
    return saved.get("status"), saved.get("records")


def model_amounts(case, records):
    """The amounts (absolute, minor units) of the rows in the final records."""
    key, column = amount_column(case.info.document_type)
    out = []
    for record in records or []:
        for row in (record or {}).get(key) or []:
            value = row.get(column) if isinstance(row, dict) else None
            if isinstance(value, int) and not isinstance(value, bool):
                out.append(abs(value))
    return out


def words_of(text):
    return {word for word in re.findall(r"[a-z]{3,}", str(text or "").lower())}


def shadow_measures(case, artifacts):
    """The shadow engine's rows on positioned photo pages against the answers' rows, and against the final record's rows (FR-18). None when the case has no such page."""
    units = shadow_units(artifacts)
    positioned = [at for at, rel in artifacts.units_of("shared_page").items() if artifacts.json(rel).get("positioned") is not None]
    if not positioned:
        return None
    if not units:
        return {name: NOT_APPLICABLE for name in SHADOW_MEASURES}
    try:
        wanted = answer_amounts(case)
    except (OSError, ValueError, KeyError):
        wanted = None
    if wanted is None:
        return unchecked(SHADOW_MEASURES)
    rows = [row for at in sorted(units) for row in engine_rows(artifacts, at)]
    status, records = final_state(artifacts)
    model = Counter(model_amounts(case, records)) if status in ("ok", "split") and records else None
    free = list(rows)
    tally = Counter()
    for description, amount in wanted:
        match = next((row for row in free if amount in row_minors(row)), None)
        if match is None:
            match = next((row for row in free if words_of(description) & words_of(row.get("label") or row.get("description"))), None)
            state = "wrong" if match is not None else "not_placed"
        else:
            state = "right"
        if match is not None:
            free.remove(match)
        tally[state] += 1
        if model is None or state == "not_placed":
            continue
        model_right = model[amount] > 0
        if model_right:
            model[amount] -= 1
        tally["both_right" if state == "right" and model_right else "engine_only_right" if state == "right" else "model_only_right" if model_right else "both_wrong"] += 1
    total = len(wanted)
    out = {"shadow_right": count(tally["right"], total), "shadow_wrong": count(tally["wrong"], total), "not_placed": count(tally["not_placed"], total)}
    for name in ("engine_only_right", "model_only_right", "both_right", "both_wrong"):
        out[name] = count(tally[name], total) if model is not None else NOT_CHECKED
    return out


# --- Boundaries (FR-19) -------------------------------------------------------------------------------------------------------------------------------------

def final_integers(records):
    """Every integer held in the final records (the minor-unit amounts among them), absolute."""
    found = set()

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, int):
            found.add(abs(value))
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(records)
    return found


def boundary_measures(case, artifacts, truth):
    """Per truth line with an amount on a text-PDF page, where the amount first fails to reach the next stage, counted at each boundary it fails at (a line the extraction
    lacks is counted there and not again later: the later stages never saw it). `at_converter`: in the extraction but not on the shared page unchanged; `at_engine`: on it but
    not placed, or placed with other amounts; `at_handoff_reasoning`: on it but not in the handoff, or in it and absent from the final record. None without a text-PDF page."""
    index = artifacts.index
    units = [at for at, unit in enumerate(index.units) if unit.path == "pdf"]
    if not units:
        return None
    if truth is None:
        return unchecked(BOUNDARY_MEASURES)
    reader, shared = artifacts.units_of("reader"), artifacts.units_of("shared_page")
    engine = artifacts.units_of("engine")
    handoff = artifacts.document_file("handoff")
    handed = {line["id"] for line in artifacts.json(handoff)["lines"]} if handoff else None
    status, records = final_state(artifacts)
    final = final_integers(records) if status in ("ok", "split") and records else None
    tally = Counter()
    of = 0
    for at in units:
        unit = index.units[at]
        if unit.page > len(truth["pages"]):
            return unchecked(BOUNDARY_MEASURES)
        truth_lines = [line for line in truth["pages"][unit.page - 1]["lines"] if line["amounts"]]
        of += len(truth_lines)
        if at not in reader or at not in shared:
            return unchecked(BOUNDARY_MEASURES)
        extracted = Counter(norm(line["text"]) for line in artifacts.json(reader[at])["lines"])
        page = artifacts.json(shared[at])["app"]
        on_page = Counter(norm(line["text"]) for line in page["lines"])
        positioned = Counter(norm(line["text"]) for line in page.get("layout_lines", []))
        rows = engine_rows(artifacts, at) if at in engine else None
        given, _ = handed_over(page)
        taken = set()
        for line in truth_lines:
            text = norm(line["text"])
            if extracted[text] <= 0:
                tally["at_pdf_extraction"] += 1
                continue
            extracted[text] -= 1
            if on_page[text] <= 0 or (page["layout_lines"] and positioned[text] <= 0):
                tally["at_converter"] += 1
                continue
            on_page[text] -= 1
            positioned[text] = max(0, positioned[text] - 1)
            ids = [line_id for line_id in shared_ids(page, text) if line_id not in taken]
            taken.add(ids[0])
            if rows is not None:
                mine = [row for row in rows if ids[0] in row["line_ids"]]
                if not mine or not all(any(amount in row_minors(row) for row in mine) for amount in {abs(value) for value in line["amounts"]}):
                    tally["at_engine"] += 1
            omitted = handed is not None and given.get(ids[0]) not in handed
            wrong = final is not None and not all(abs(value) in final for value in line["amounts"])
            tally["at_handoff_reasoning"] += bool(omitted or wrong)
    return {name: count(tally[name], of) for name in BOUNDARY_MEASURES}


# --- A case ---------------------------------------------------------------------------------------------------------------------------------------------------

def passed(line):
    """Whether the case passed, as the report counts it: `{"n": 1|0, "of": 1}` for not passed; a word where the case was not graded at all (a vision-only capture)."""
    from ..report import case_pass  # Imported here: the report imports this package's report, which imports this module.
    if (line.get("details") or {}).get("vision_only"):
        return {"not_passed": NOT_APPLICABLE}
    if line.get("grades") is None and line.get("status") in ("ok", "split"):
        return {"not_passed": NOT_CHECKED}
    return {"not_passed": count(not case_pass(line), 1)}


def case_measures(case, stage_folder, line):
    """The measures of one variant x case x repeat, from the files its index lists and its result line. Never raises: a group that cannot be made is `not_checked`.

    `stage_folder` is `stages/<enc(variant)>/<case_id>/<run_index>` of the run; `line` is the result line (`status`, `grades`, `details`)."""
    try:
        artifacts = Artifacts(stage_folder)
    except (OSError, ValueError):
        artifacts = None
    out = {}
    if artifacts is not None:
        try:
            truth = read_truth(case)
        except (OSError, ValueError, KeyError):
            truth = None
        for name, names, make in (("reader", (), lambda: reader_measures(artifacts, truth)), ("parser", FIDELITY_MEASURES, lambda: parser_measures(artifacts)),
                                  ("shared_page", SHARED_PAGE_MEASURES, lambda: shared_page_measures(artifacts)),
                                  ("engine", ENGINE_MEASURES, lambda: engine_measures(case, artifacts, truth)),
                                  ("handoff", HANDOFF_MEASURES, lambda: handoff_measures(artifacts)),
                                  ("shadow", SHADOW_MEASURES, lambda: shadow_measures(case, artifacts)),
                                  ("boundary", BOUNDARY_MEASURES, lambda: boundary_measures(case, artifacts, truth))):
            try:
                found = make()
            except Exception:  # noqa: BLE001 - measuring never changes a result
                found = {} if name == "reader" else unchecked(names)
            if found is not None:
                out[name] = found
    try:
        out["final"] = final_measures(case, line, artifacts)
    except Exception:  # noqa: BLE001
        out["final"] = unchecked(FINAL_MEASURES)
    try:
        out["outcome"] = passed(line)
    except Exception:  # noqa: BLE001
        out["outcome"] = unchecked(OUTCOME_MEASURES)
    return out


def tidy(value):
    """`value` kept only where it is a measure: a count pair of integers, a latency, or one of the three words (used by the report on a file it did not write)."""
    if isinstance(value, str) and value in WORDS:
        return value
    if isinstance(value, dict) and set(value) == {"n", "of"} and all(isinstance(value[key], int) and not isinstance(value[key], bool) and value[key] >= 0
                                                                      for key in value):
        return value
    for key in ("seconds", "size"):
        if isinstance(value, dict) and set(value) == {key} and isinstance(value[key], (int, float)) and not isinstance(value[key], bool) and value[key] >= 0:
            return value
    return None
