"""The synthetic truth file (specs/stage-replay-evals FR-15; plan P6): the printed lines of each page of a synthetic case, in order, with the amounts and
(for a drawn picture, where the generator knows them) the boxes. Written once by `python -m evals.synthetic` beside the case's answers; read by the
measures (reader, parser, boundary) and by the known-good inputs. Pure: no model, no clock, and no use of the generator's random draws.

  donors/synthetic/cases/<id>/truth.json
  {"schema": "home-manager-truth/1", "boxes": "known|unknown",
   "pages": [{"page": n, "lines": [{"text", "indent": 0, "amounts": [minor units, signed], "box": [x0, y0, x1, y1] | null}]}]}

Boxes are the drawn text's own bounding boxes in the picture's pixels, known only for a picture that was not faded (a faded one is tilted) and never for
a PDF.
"""

import json
from pathlib import Path
import shutil
import tempfile

from home_manager.documents.pdf_reader import worker

from ..layout_grading import grade_reading, parse_amounts

TRUTH_SCHEMA = "home-manager-truth/1"
TRUTH_FILE = "truth.json"


def printed_lines(page):
    """The lines a text-PDF page prints: its items grouped by equal y (highest first), each group's texts in x order joined by one space.
    `page` is a layout page, {"items": [(x, y, text), ...]}."""
    rows = {}
    for x, y, text in page["items"]:
        rows.setdefault(y, []).append((x, text))
    return [" ".join(text for _, text in sorted(rows[y], key=lambda item: item[0])) for y in sorted(rows, reverse=True)]


def truth_page(number, lines, boxes=None):
    """One page of the truth file. `boxes` (one per line) only for a drawn picture whose positions are known."""
    boxes = boxes or [None] * len(lines)
    return {"page": number, "lines": [{"text": text, "indent": 0, "amounts": parse_amounts(text), "box": box} for text, box in zip(lines, boxes)]}


def truth_of(pages, boxes=None):
    """The truth file's value for a document's pages (each a list of printed lines). `boxes`: for one page of a picture, one box per line."""
    return {"schema": TRUTH_SCHEMA, "boxes": "known" if boxes else "unknown",
            "pages": [truth_page(number, lines, boxes if number == 1 else None) for number, lines in enumerate(pages, 1)]}


def read_truth(case):
    """A case's truth, validated: the dict of its truth.json. `case` is a corpus.Case or a case folder."""
    folder = Path(getattr(case, "folder", case))
    truth = json.loads((folder / TRUTH_FILE).read_text(encoding="utf-8"))
    if truth.get("schema") != TRUTH_SCHEMA or truth.get("boxes") not in ("known", "unknown"):
        raise ValueError("Unknown truth file format.")
    for number, page in enumerate(truth["pages"], 1):
        if page["page"] != number:
            raise ValueError("Truth pages are out of order.")
    return truth


def expected_rows(page):
    """The `rows` that `layout_grading.grade_reading` expects for one truth page: one single-cell row per printed line, with the line's amounts."""
    return [{"cells": [{"text": line["text"]}], "indent": line["indent"], "align": None, "amounts": line["amounts"]} for line in page["lines"]]


def known_boxes(page):
    """The drawn boxes of a truth page, in line order, or None when the page has none."""
    boxes = [line["box"] for line in page["lines"]]
    return boxes if boxes and all(box is not None for box in boxes) else None


MISMATCH_COUNTS = ("missing", "extra", "out_of_order", "split", "merged")


def text_layer_mismatches(corpus):
    """Where the app's text-layer extraction of a synthetic text-PDF page differs from its printed truth lines (plan P6; a report, not a gate).

    Runs `pdf_reader.worker` on every PDF original of `corpus` in a temporary folder and, for each page whose `text.splitlines()` differs from the truth
    lines (the comparison the known-good inputs substitute on; a page is listed even when every count is 0, e.g. a whitespace-only difference), returns
    {case_id: {page number as text: {"missing", "extra", "out_of_order", "split", "merged"}}}: the counts of `layout_grading.grade_reading` of the
    extraction's lines against the truth rows. No text, so the result is safe to pin."""
    found = {}
    for case in corpus.cases():
        if case.original.suffix != ".pdf":
            continue
        truth = read_truth(case)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            shutil.copyfile(case.original, folder / "fixture.pdf")
            worker(str(folder / "fixture.pdf"), folder)
            pages = json.loads((folder / "pages.json").read_text(encoding="utf-8"))
        for number, (page, truth_page_) in enumerate(zip(pages, truth["pages"]), 1):
            lines = page["text"].splitlines()
            if lines == [line["text"] for line in truth_page_["lines"]]:
                continue
            graded = grade_reading({"rows": expected_rows(truth_page_)}, {"format": "v7-lines", "lines": [[line, None] for line in lines]})
            found.setdefault(case.id, {})[str(number)] = {name: graded[name] for name in MISMATCH_COUNTS}
        if len(pages) != len(truth["pages"]):
            raise ValueError(f"Case {case.id}: the text layer has {len(pages)} pages and the truth {len(truth['pages'])}.")
    return found
