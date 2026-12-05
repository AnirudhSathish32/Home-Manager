"""Where a value came from (docs/ui.md "Every number explained", "Provenance on every input").

provenance_for(db, record_type, record_id, field) answers, for one record (or one of its fields):
- imported: the file and row it was read from, deterministically;
- manual: entered on a page, by whom and when;
- extracted: read by a model: which model and run, the document, the cited lines, the quote and the page (from the line
  id), and whether the independent check doubted it (documents/extraction.py assess);
- override: changed by a person after that: the original, the new value, who, when and why (record_corrections).
Its verification is one of the three states in core/trace.py: confirmed, checked_automatically or needs_review.
"""

import json
import re

from .ledger import RECORD_TABLES

TABLES = {**RECORD_TABLES, "investment_valuation": "investment_valuations", "tax_form": "tax_forms", "holding": "holdings", "confirmation": "investment_confirmations"}
PAGE = re.compile(r"^page-(\d+)-")
TRADE = re.compile(r"^trade-([1-9][0-9]*)$")
# The independent check names a header field by its name and a row by "row N" (documents/extraction.py assess).
CHECK_LABELS = {"merchant": "merchant", "provider": "provider", "payer": "payer"}


def light(record_type, record_id, origin=None, kind=None):
    """A trace input's provenance: its kind and the record (the page fetches the full one with provenance_for). origin is
    a transaction's (import, manual or extraction); kind names it outright (manual, extracted, rate, computed, rule)."""
    return {"kind": kind or {"import": "imported", "manual": "manual"}.get(origin, "extracted"), "record": {"type": record_type, "id": record_id}}


def page_of(line_id):
    """The page a cited line is on: "page-2-line-7" is page 2; a one-page document's lines ("line-7") are page 1."""
    found = PAGE.match(line_id or "")
    return int(found.group(1)) if found else 1


def verification_of(row):
    """The record's state: needs_review until a person or the automatic checks accept it; imported and entered rows
    are confirmed (docs/ui.md: confirmed means a person confirmed it, or it was imported)."""
    keys = row.keys()
    status = row["review_status"] if "review_status" in keys else row["status"] if "status" in keys else "verified"
    if "origin" in keys and row["origin"] in ("import", "manual"):
        return "confirmed"
    if status in ("proposed", "needs_review"):
        return "needs_review"
    if "review_source" in keys and row["review_source"] == "automatic":
        return "checked_automatically"
    return "confirmed"


# An investment statement's evidence fields: a holding's four copied numbers and the account's ending value ("value"; docs/documents.md).
HOLDING_FIELDS = ("value", "quantity", "price", "cost_basis")


def investment_part(run, value):
    """(result part, its holding entries by holding id) of the run that read an investment value: for a file split into accounts, the part whose
    publication entry is this value (an account's value row) or this value's account (a holding's), else the whole result (FR-192, plan P8)."""
    result = json.loads(run["result_json"]) if run is not None and run["result_json"] else {}
    segments = result.get("segments")
    if segments:
        entries = (json.loads(run["publication_json"] or "null") or {}).get("segments") or []
        for entry, part in zip(entries, segments):
            if (entry.get("id") == value["id"]) if value["holding_id"] is None else (entry.get("account_id") == value["account_id"]):
                result = part
                break
    holdings = ((result.get("normalized") or {}).get("holdings")) or []
    return result, {entry["holding_id"]: entry for entry in holdings if entry.get("holding_id") is not None}


def confirmation_part(run, row):
    """The trades (in saved order) of the run that read a confirmation: the whole result, or for a split file the segment whose publication entry is this
    confirmation. That order is the one publish_confirmation inserted the trades' events in, and confirmation_view lists them in (plan P11)."""
    result = json.loads(run["result_json"]) if run is not None and run["result_json"] else {}
    segments = result.get("segments")
    if segments:
        entries = (json.loads(run["publication_json"] or "null") or {}).get("segments") or []
        for entry, part in zip(entries, segments):
            if entry.get("record_type") == "investment_confirmation" and entry.get("id") == row["id"]:
                result = part
                break
    return list((result.get("normalized") or {}).get("trades") or [])


def _cited(document, locators):
    """The lines the saved locators cite (in order, without repeats), the first quote and the page of the first line."""
    lines, quotes = [], []
    for locator in locators:
        lines += [line for line in (locator or {}).get("line_ids") or [] if line not in lines]
        quotes += [quote for quote in (locator or {}).get("quotes") or [] if quote]
    document.update(lines=lines, quote=quotes[0] if quotes else None, page=page_of(lines[0]) if lines else None)


def _tax_box(db, form_id, field):
    """The box of a tax form that `field` names, by its bare number (`2a`) or as printed (`1099-INT box 1`); None for a header field."""
    for box in db.execute("SELECT form,box,locator_json FROM tax_form_boxes WHERE form_id=? ORDER BY id", (form_id,)):
        if field in (box["box"], f"{box['form']} box {box['box']}"):
            return box
    return None


def _saved_locator(db, row, record_type, run, field):
    """The saved locator(s) a field of a confirmation (one trade, or all) or of a tax form (one box) cites, or None when the field is neither
    (a tax form's header field then reads the run's header as before). A trade or box cites what was saved with it, never a printed grid."""
    if record_type == "confirmation":
        if field is not None and not TRADE.match(field):
            raise ValueError("Ask for one trade as trade-N.")
        trades = confirmation_part(run, row)
        chosen = trades if field is None else trades[int(field[6:]) - 1:int(field[6:])]
        return [trade.get("locator") for trade in chosen]
    if record_type == "tax_form" and field:
        box = _tax_box(db, row["id"], field)
        if box is not None:
            return [json.loads(box["locator_json"] or "{}")]
    return None


def statement_value_of(db, holding_id):
    """The newest statement value row of a holding that a reading wrote: where its evidence is (never a hand-entered or quoted value)."""
    return db.execute("SELECT * FROM investment_valuations WHERE holding_id=? AND source='statement' AND extraction_run_id IS NOT NULL "
                      "ORDER BY as_of DESC,id DESC LIMIT 1", (holding_id,)).fetchone()


def _holding_evidence(entry, field, found):
    """A holding's cited lines (its row and joined lines, in order) and the printed cell of one of its numbers."""
    locator = entry.get("locator") or {}
    lines = list(locator.get("line_ids") or [])
    found["document"].update(lines=lines, quote=next((quote for quote in locator.get("quotes") or [] if quote), None), page=page_of(lines[0]) if lines else None)
    cell = (locator.get("cells") or {}).get(field) if field in HOLDING_FIELDS else None
    if cell:
        found["document"]["cells"] = [cell]


def _extraction(db, row, record_type, record_id, field):
    """The model, run, cited lines, quote and the independent check's view of one extracted value."""
    run_id = row["extraction_run_id"] if "extraction_run_id" in row.keys() else None
    run = db.execute("SELECT * FROM extraction_runs WHERE id=?", (run_id,)).fetchone() if run_id else None
    found = {}
    if run is not None:
        model = db.execute("SELECT model_id FROM model_identities WHERE fingerprint=?", (run["model_identity"],)).fetchone() if run["model_identity"] else None
        found["model"] = {"id": model["model_id"] if model else None, "run": run["id"], "at": run["updated_at"]}
    result = json.loads(run["result_json"]) if run is not None and run["result_json"] else {}
    saved = _saved_locator(db, row, record_type, run, field)
    if saved is not None:  # A confirmation's trade or a tax form's box: the lines saved with it, in the record's own document; no cell reference.
        found["document"] = {"id": row["document_id"], "lines": [], "quote": None, "page": None}
        _cited(found["document"], saved)
        found["confidence"] = None
        return found
    holdings, ending = {}, record_type == "investment_valuation" and row["holding_id"] is None
    if record_type == "investment_valuation":  # The part of a split file this value came from; an account's field "value" is that part's ending value (plan P8).
        result, holdings = investment_part(run, row)
        field = field or "value"
    header = (result.get("header") or {}).get("ending_value" if ending and field == "value" else field) if field else None
    cites = header.get("evidence", []) if isinstance(header, dict) else []
    locator, link_document = {}, None
    if not cites:  # The record's own citations (its evidence link), when the field has none of its own.
        link = db.execute("SELECT document_id,locator_json FROM financial_evidence_links WHERE record_type=? AND record_id=? AND source_key LIKE 'extraction:%' "
                          "ORDER BY id DESC LIMIT 1", (record_type, record_id)).fetchone() if record_type in RECORD_TABLES else None
        locator = json.loads(link["locator_json"]) if link else {}
        link_document = link["document_id"] if link else None
        cites = [{"line_id": line, "quote": quote} for line, quote in zip(locator.get("line_ids", []), locator.get("quotes", []) or [None] * 40)]
    lines = [cite["line_id"] for cite in cites if cite.get("line_id")]
    keys = row.keys()
    document_id = row["document_id"] if "document_id" in keys else row["source_document_id"] if "source_document_id" in keys else link_document
    found["document"] = {"id": document_id, "lines": lines, "quote": next((cite["quote"] for cite in cites if cite.get("quote")), None),
                         "page": page_of(lines[0]) if lines else None}
    cells = result.get("summary_cell_evidence", {})
    cell = cells.get(field) or cells.get({"total": "invoice_total", "amount_due": "balance_due", "value": "ending_value"}.get(field))
    if cell:
        found["document"]["cells"] = [cell]
    if record_type == "investment_valuation" and not ending:  # A holding's value row cites its entry in the part's holdings, never the account's ending value.
        found["document"].pop("cells", None)
        if row["holding_id"] in holdings:
            _holding_evidence(holdings[row["holding_id"]], field, found)
    if locator.get("rebuilt"):  # A row rebuilt from a statement's printed columns: its page, and the words (or table cells) to highlight (docs/documents.md "Statement rows from the printed columns").
        found["document"]["page"] = locator.get("page") or found["document"]["page"]
        found["document"]["cells"] = locator.get("word_ids") or locator.get("cell_ids") or []
    check = result.get("decision") or result.get("laya")
    label = CHECK_LABELS.get(field, field)
    doubt = next((item for item in (check or {}).get("checks", []) if item.get("field") == label), None) if field else None
    found["confidence"] = None if doubt is None or doubt.get("supported") is None else {
        "level": "unchallenged" if doubt["supported"] else "doubted", "by": "independent check"}
    return found


def provenance_for(db, record_type, record_id, field=None):
    """The provenance of a record, or of one of its fields, in the trace contract's shape."""
    table = TABLES.get(record_type)
    if table is None:
        raise ValueError(f"No provenance for {record_type} records.")
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
    if row is None:
        raise ValueError("Record not found.")
    keys = row.keys()
    found = {"kind": None, "document": None, "model": None, "confidence": None, "import": None, "actor": None, "override": None}
    origin = row["origin"] if "origin" in keys else None
    source = row["source"] if "source" in keys else None
    if origin == "import":
        link = db.execute("SELECT e.locator_json,o.relative_path FROM financial_evidence_links e JOIN occurrences o ON o.id=e.document_id "
                          "WHERE e.record_type=? AND e.record_id=? ORDER BY e.id LIMIT 1", (record_type, record_id)).fetchone()
        locator = json.loads(link["locator_json"]) if link else {}
        file = link["relative_path"].replace("\\", "/").rsplit("/", 1)[-1] if link else None
        found["kind"] = "imported"
        if "table_id" in locator:  # A PDF row (ledger.import_pdf_transactions): its page, table and row, and the cells or lines it cites (FR-24).
            found["import"] = {"file": file, "row": locator.get("row"), "page": locator.get("page"), "table": locator["table_id"],
                               "continued_from": locator.get("continued_from")}
            # A native row cites its table cells; a rebuilt, continuation or below-table row cites its words and lines instead.
            found["document"] = {"id": locator.get("document_id"), "page": locator.get("page"), "cells": locator.get("cell_ids") or locator.get("word_ids", []),
                                 "lines": locator.get("cell_ids") or locator.get("line_ids", [])}
        else:
            rows = locator.get("rows", [])
            found["import"] = {"file": file, "row": rows[0] if rows else None}
    elif origin == "manual" or source == "manual":
        found.update(kind="manual", actor={"person": row["actor"] if "actor" in keys else None, "at": row["created_at"]})
    elif source == "quote":  # A market price times the units held (finance/prices.py).
        found.update(kind="rate")
    else:
        source_row, source_type, source_id = row, record_type, record_id
        if record_type == "holding":  # A holding's evidence is its newest statement value's (the run that wrote it); a quote or a hand entry has none.
            value = statement_value_of(db, record_id)
            if value is not None:
                source_row, source_type, source_id = value, "investment_valuation", value["id"]
        found.update(kind="extracted", **_extraction(db, source_row, source_type, source_id, field))
    named = _tax_box(db, record_id, field) if record_type == "tax_form" and field else None
    if named is not None:  # A box's correction is kept under its printed name ("1099-INT box 1"), whichever way the box was asked for.
        field = f"{named['form']} box {named['box']}"
    corrections = db.execute("SELECT * FROM record_corrections WHERE record_type=? AND record_id=? AND (? IS NULL OR field=?) ORDER BY id",
                             ("tax_form_box" if record_type == "tax_form" else record_type, record_id, field, field)).fetchall()
    if corrections:
        first, last = corrections[0], corrections[-1]
        found["kind"] = "override"
        found["override"] = {"original": first["previous"], "value": last["value"], "field": last["field"], "reason": last["reason"],
                             "actor": {"person": last["actor"], "at": last["created_at"]}, "count": len(corrections)}
    return {"provenance": found, "verification": verification_of(row)}
