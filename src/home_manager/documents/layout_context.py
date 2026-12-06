"""Shared readable native evidence, without changing historical transcription IDs.

Rows get their own IDs: a PDF stream line is not a visual row. Geometry stays
in the saved layout; consumers use this small, deterministic projection.
"""

from types import SimpleNamespace

from .page_converters import pages_of, shared_of
from .receipt_schema import TextLine, VisionCell, VisionRow, VisionTable
from .shared_page import model_grids

HANDOFF_VERSION = "handoff-1"


def native_page(page):
    """Whether the page's printed positions and tables are what the engines and the handoff read: the shared page's verdict."""
    return shared_of(page).eligibility == "eligible"


def project_page(page):
    shared = shared_of(page)
    lines, tables = [], []
    source_lines = {line.id: line for line in shared.layout_lines}
    source_tables = {table.id: table for table in shared.tables}
    for block in shared.blocks:
        if block.kind != "table":
            lines.extend(TextLine(id=id, text=source_lines[id].text, block_ids=[block.id]) for id in block.line_ids)
            continue
        table = source_tables[block.table_id]
        headers, rows = [], []
        for index in range(table.row_count):
            row_id = table.row_ids[index]
            cells = sorted((cell for cell in table.cells if cell.row == index), key=lambda cell: cell.column)
            # Spans remain explicit. Do not flatten a merged heading into made-up cells.
            adapted = [SimpleNamespace(id=cell.id, line_id=row_id, quote=cell.text,
                                       source_line_ids=cell.line_ids, word_ids=cell.piece_ids,
                                       row_span=cell.row_span, column_span=cell.column_span) for cell in cells]
            lines.append(TextLine(id=row_id, text=" | ".join(cell.text for cell in cells), block_ids=[block.id]))
            (headers if index in table.header_rows else rows).append(SimpleNamespace(id=row_id, line_id=row_id, cells=adapted))
        tables.append(SimpleNamespace(id=table.id, header_rows=headers, rows=rows, source="pdf_text", page=shared.number))
    return lines, tables


def vision_tables_of(shared):
    """The tables a model claimed or saved pipe rows made, as the saved models they came from (the inverse of the converters' grid mapping)."""
    tables = []
    for grid in model_grids(shared):
        rows = {}
        for cell in grid.cells:
            rows.setdefault(cell.row, []).append(cell)
        built = [VisionRow(id=grid.row_ids[index], line_id=rows[index][0].line_ids[0],
                           cells=[VisionCell(id=cell.id, line_id=cell.line_ids[0], quote=cell.text) for cell in sorted(rows[index], key=lambda cell: cell.column)])
                 for index in range(grid.row_count)]
        tables.append(VisionTable(id=grid.id, header_rows=built[:len(grid.header_rows)], rows=built[len(grid.header_rows):]))
    return tables


def evidence_lines(evidence):
    """The lines the handoff gives: every page's, read from its shared page (an unknown saved version is refused by the converter, never passed on as it was saved).
    Only an object that is no saved reading at all (no `pages` and no `parser_version`: a bare namespace of lines, as the evals and the PDF chunks pass) gives its `lines`."""
    if not hasattr(evidence, "pages") and not hasattr(evidence, "parser_version"):
        return evidence.lines
    return [line for shared in pages_of(evidence)
            for line in (project_page(shared)[0] if shared.eligibility == "eligible" else shared.lines)]


def evidence_tables(evidence):
    result = []
    for shared in pages_of(evidence):
        if shared.eligibility == "eligible":
            result.extend(project_page(shared)[1])
        else:
            result.extend(vision_tables_of(shared))
    return result


def context_tables(evidence):
    """The tables a model or Record may be given: a page no engine reads keeps its vision tables, and a native page none.

    A printed grid (`pdf_text`) is never one of them (docs/documents.md "PDFs": it is cited as a line, not read as a table).
    """
    result = []
    for shared in pages_of(evidence):
        if shared.eligibility != "eligible":
            result.extend(vision_tables_of(shared))
    return result


def citation_lines(evidence):
    """Both namespaces remain resolvable for older extraction runs and saved corrections."""
    return list({line.id: line for line in [*evidence.lines, *evidence_lines(evidence)]}.values())


def viewer_context(evidence):
    def cell_value(cell):
        return {"id": cell.id, "line_id": cell.line_id, "quote": cell.quote,
                "word_ids": cell.word_ids, "source_line_ids": cell.source_line_ids,
                "row_span": cell.row_span, "column_span": cell.column_span}

    return {"lines": [line.model_dump() for line in evidence_lines(evidence)],
            "tables": [{"id": table.id, "page": table.page, "source": table.source,
                        **{key: [{"id": row.id, "line_id": row.line_id, "cells": [cell_value(cell) for cell in row.cells]}
                                 for row in getattr(table, key)] for key in ("header_rows", "rows")}}
                       for table in evidence_tables(evidence) if getattr(table, "source", None) == "pdf_text"]}


def saved_lines(value):
    """Index old minimal payloads as before; validate native evidence before using it."""
    if any(page.get("layout") for page in value.get("pages", [])):
        from .pdf_reader import read_result
        return [line.model_dump() for line in evidence_lines(read_result(value))]
    return value.get("lines") or []
