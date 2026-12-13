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
KNOWN_GOOD_SUFFIX = "@known-good"  # A known-good variant is `<candidate>@known-good`: reported, never ranked (FR-20).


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


def known_format(truth):
    """The reading format a known-good picture is read in: `spans` when the generator knows every printed line's box (the positioned page and the shadow engine
    then have positions to read), else `v7-lines` (plan P9a)."""
    return "spans" if truth["boxes"] == "known" and known_boxes(truth["pages"][0]) else "v7-lines"


def truth_replies(truth, fmt):
    """{page: (format, reply text)}: the known-good reply of each truth page, a `v7-lines` reply of its printed lines, or for page 1 a `spans` reply from the drawn boxes."""
    out = {}
    for page in truth["pages"]:
        boxes = known_boxes(page) if fmt == "spans" and page["page"] == 1 else None
        if boxes:
            out[page["page"]] = ("spans", json.dumps({"spans": [{"bbox_2d": box, "text_content": line["text"], "handwritten": False}
                                                                for line, box in zip(page["lines"], boxes)]}))
        else:
            out[page["page"]] = ("v7-lines", json.dumps({"lines": [{"text": line["text"], "indent": line["indent"]} for line in page["lines"]]}))
    return out


def substitute_text(folder, truth):
    """Known-good text-PDF pages (plan P9a, R-4): in the `pages.json` the PDF worker wrote into `folder`, an embedded-text page whose `text.splitlines()` is not its
    truth lines gets the truth lines, joined by newlines, as its `text` and its layout's `raw_text` (the converter's shared-page text), so the lines and the
    printed tables come from the truth and the layout's words and positions stay the PDF's. A page that already equals truth is left as it is.
    Returns (embedded-text pages, pages read from truth)."""
    path = Path(folder) / "pages.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    pages = changed = 0
    for entry, page in zip(manifest, truth["pages"]):
        if entry["method"] != "embedded_text":
            continue
        pages += 1
        lines = [line["text"] for line in page["lines"]]
        if entry["text"].splitlines() == lines:
            continue
        joined = "\n".join(lines)
        entry["text"] = joined
        if entry.get("layout"):
            entry["layout"]["raw_text"] = joined
        changed += 1
    if changed:
        path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return pages, changed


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
