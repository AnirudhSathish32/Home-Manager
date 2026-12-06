"""The shadow engine on a photo page with boxes (specs/reading-stages: SC-11, FR-07, D6).

A `spans` reply of a synthetic receipt (SP-1, evals/receipt_layouts.py) becomes a shared page with boxes, and the shadow entry point runs the two table engines on it. It returns the
rows and changes nothing: no row in a library, no file, no cwd or temp file. That nothing in `src/home_manager` calls it is checked in tests/test_reading_stages_static.py (`-k shadow`).
Synthetic data only.
"""

import hashlib
import json
import os
from pathlib import Path
import tempfile

import pytest

from home_manager.documents.format_parsers import FORMAT_PARSERS, ImageFrame
from home_manager.documents.shadow_engine import shadow_engine_rows
import reading_stages_fixtures as rsf


@pytest.fixture(scope="module")
def sp1():
    return rsf.sp1()


def spans_page(sp1, **options):
    return FORMAT_PARSERS["spans"](json.dumps(sp1["answer"]), frame=ImageFrame.of(sp1["image"].size), **options)


def snapshot(root):
    """A recursive listing of a folder: relative name -> (size, sha256)."""
    root = Path(root)
    return {path.relative_to(root).as_posix(): (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()) for path in sorted(root.rglob("*")) if path.is_file()}


def known_texts(sp1):
    return {cell["text"] for row in sp1["known"]["rows"] for cell in row["cells"]}


def test_shadow_1_the_spans_parser_gives_a_page_with_boxes_and_the_verdict_eligible(sp1):
    page = spans_page(sp1)
    assert page.coordinate_system == "image_pixels" and page.eligibility == "eligible" and page.pieces


def test_shadow_2_the_engines_find_rows_whose_cell_texts_are_texts_of_the_known_rows(sp1):
    page = spans_page(sp1)
    found = shadow_engine_rows(page)
    assert set(found) == {"table_engine", "item_tables"}
    rows = [row for rows in found.values() for row in rows]
    assert rows, "SC-11: the engines found no row on a photo page with model-given boxes (D6's premise)"
    pieces = {piece.id: piece.text for piece in page.pieces}
    known = known_texts(sp1)
    for row in rows:
        cited = [pieces[word_id] for word_id in row.word_ids]
        assert cited and all(text in known for text in cited), cited
        assert all(line_id in {line.id for line in page.lines} for line_id in row.line_ids)
    assert found["item_tables"], "the item engine reads a receipt's rows"
    assert all(any(row.label in text for text in known) for row in found["item_tables"])  # a row's label is part of the text of one of the known cells


def test_shadow_2_the_same_page_gives_the_same_rows_again(sp1):
    first, second = shadow_engine_rows(spans_page(sp1)), shadow_engine_rows(spans_page(sp1))
    assert first == second


def test_shadow_2_a_page_without_boxes_is_refused_and_so_is_anything_else(sp1):
    flat = FORMAT_PARSERS["v7-lines"](json.dumps({"lines": [{"text": "Coffee $3.00", "indent": 0}], "tables": []}))
    with pytest.raises(ValueError):
        shadow_engine_rows(flat)
    with pytest.raises(ValueError):
        shadow_engine_rows(sp1)


def test_shadow_3_nothing_changes_in_a_library_the_cwd_or_the_temp_dir(sp1, tmp_path, monkeypatch):
    base = rsf.baseline()
    page = spans_page(sp1)
    cwd, temporary = tmp_path / "cwd", tmp_path / "temp"
    cwd.mkdir(), temporary.mkdir()
    with base.library() as (store, root):
        before = snapshot(root)
        assert any(path.endswith("inventory.sqlite3") for path in before), "the library has its database file"
        monkeypatch.chdir(cwd)
        monkeypatch.setattr(tempfile, "tempdir", str(temporary))
        rows = shadow_engine_rows(page)
        assert rows["item_tables"]
        assert snapshot(root) == before  # the database file and every other file: same names, sizes and hashes
        assert store.documents()["items"] == []
    assert os.listdir(cwd) == [] and os.listdir(temporary) == []
