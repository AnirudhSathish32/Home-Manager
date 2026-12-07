"""Per-stage measures of a captured case: the reader against truth, the parser against the reply it was given, and the final result (specs/stage-replay-evals
FR-13, FR-14, FR-22; plan P7). Counts and enums only, never text: the values go to `stage-measures.jsonl` and, as shares of counts, to the report and the summary.

Every measure is `{"n": errors, "of": denominator}`, or one of three words that are never a wrong answer:
  `not_checked`     there is nothing to check it against (no truth file, a stage that did not run, a missing artifact)
  `unsupported`     the reading format does not report it (v7-lines has no cells, v6-text no indent, only spans has boxes)
  `not_applicable`  the stage does not exist for this case (vision-only has no final result)
`n` counts the stage's own errors, so a smaller `n` is better, except `box_overlap`, whose `n` is the median overlap in percent of 100 (`RIGHT_MEASURES`).

A case's measures: {"reader": {"photo": {...}, "text_pdf": {...}}, "parser": {...fidelity...}, "final": {...}}. A group a case has no pages for is left out. The photo and
text-PDF readers stay apart because the text layer of a PDF is not the vision model (docs/evals.md "Stage capture and replay").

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
MEASURE_NAMES = frozenset(READER_MEASURES) | frozenset(FIDELITY_MEASURES) | frozenset(FINAL_MEASURES)
RIGHT_MEASURES = ("box_overlap",)  # Where a larger `n` is better; every other measure counts errors.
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
        counts = [value for value in values if isinstance(value, dict)]
        if NOT_CHECKED in values:
            out[name] = NOT_CHECKED
        elif counts:
            out[name] = count(sum(value["n"] for value in counts), sum(value["of"] for value in counts))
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
    spans reply's (text, box) pairs, whose rows are made here from their boxes. Raises ValueError for a reply that is not JSON of its format."""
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
    if format == "spans":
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
    if format != "spans":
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
            if positioned is None and parsed["format"] == "spans":
                found["boxes_transformed"] = NOT_CHECKED
            results.append(found)
        except (KeyError, ValueError, OSError, IndexError, TypeError):
            results.append(unchecked(FIDELITY_MEASURES))
    return merged(results)


# --- Final (FR-22) ----------------------------------------------------------------------------------------------------------------------------------------------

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
    return {name: out[name] for name in FINAL_MEASURES}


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


# --- A case ---------------------------------------------------------------------------------------------------------------------------------------------------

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
        try:
            out["reader"] = reader_measures(artifacts, truth)
        except Exception:  # noqa: BLE001 - measuring never changes a result
            out["reader"] = {}
        try:
            parser = parser_measures(artifacts)
        except Exception:  # noqa: BLE001
            parser = unchecked(FIDELITY_MEASURES)
        if parser is not None:
            out["parser"] = parser
    try:
        out["final"] = final_measures(case, line, artifacts)
    except Exception:  # noqa: BLE001
        out["final"] = unchecked(FINAL_MEASURES)
    return out


def tidy(value):
    """`value` kept only where it is a measure: a count pair of integers, a latency, or one of the three words (used by the report on a file it did not write)."""
    if isinstance(value, str) and value in WORDS:
        return value
    if isinstance(value, dict) and set(value) == {"n", "of"} and all(isinstance(value[key], int) and not isinstance(value[key], bool) and value[key] >= 0
                                                                      for key in value):
        return value
    if isinstance(value, dict) and set(value) == {"seconds"} and isinstance(value["seconds"], (int, float)) and not isinstance(value["seconds"], bool):
        return value
    return None
