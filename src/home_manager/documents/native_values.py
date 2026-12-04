"""The cell reference an engine's table gives a recorded value (`reference`), and two shims.

A printed grid of the reader (`pdf_text`) no longer decides a value: the model's cited values stand (docs/documents.md "PDFs").
`anchor_rows` and `anchor_summary` are kept only because `tests/test_investment_engine_record.py` wraps them by name; they take nothing from the tables
they are given. docs/open-work.md records deleting them with the old statement path.
"""


def anchor_summary(header, tables, notes):
    return header, {}


def reference(cell):
    return {"cell_id": cell.id, "line_id": cell.line_id, "quote": cell.quote, "source": "pdf_text",
            "source_line_ids": cell.source_line_ids, "word_ids": cell.word_ids}


def anchor_rows(kind, rows, tables, notes):
    return list(rows), [{} for _ in rows]
