"""Synthetic records for the donation tests (specs/donate-from-viewer): receipts, bills and pay stubs read by the fake
models and recorded the way tests/seed_documents.py does, the person's decisions on them, and a snapshot of everything
a donation must leave alone. Nothing here touches a live library."""

import json

from PIL import Image

from home_manager.core.answers import Answers
from model_server import vision_answer
from seed_documents import _models, _read_and_record, _record_id
from test_extraction import MISSING, cite, value
from test_pdf import make_pdf
from test_receipts import make_receipt

# Printed on the default receipt: its lines add up to the subtotal and the subtotal and tax to the total, so it is verified by the app.
ITEMS = (("LATTE", "3.50"), ("LATTE", "3.50"), ("SANDWICH", "4.50"))


# How each file type is drawn and read: (file name extension, who reads it). A phone photo is a JPEG whose EXIF names its camera (Make and Model,
# with an orientation), a scan a JPEG without EXIF, an app scan a JPEG with only an orientation (as Genius Scan writes: still a scan), a screenshot
# a PNG, a PDF with text is read from its text layer, a scanned PDF by the fake vision model (donations.image_source).
FORMS = {"scan": ".jpg", "phone_photo": ".jpg", "app_scan": ".jpg", "screenshot": ".png", "native_pdf": ".pdf", "image_pdf": ".pdf"}


def draw(path, lines, form):
    """Write the receipt's file for one of FORMS and say whether the fake vision model reads it (a text PDF is read without one)."""
    if form == "native_pdf":
        make_pdf(path, ["\n".join(lines)])
        return False
    if form == "image_pdf":
        make_pdf(path, [None])
        return True
    make_receipt(path, lines)
    if form in ("phone_photo", "app_scan"):
        exif = Image.Exif()
        exif[274] = 1  # Upright.
        if form == "phone_photo":
            exif[271], exif[272] = "Synthetic", "Phone 1"  # Make and Model: a camera took it.
        with Image.open(path) as image:
            image.convert("RGB").save(path, format="JPEG", exif=exif)
    return True


def record_receipt(manager, model, name="corner-deli.png", merchant="CORNER DELI", items=ITEMS, subtotal="11.50", tax="0.99", total="12.49", form="scan", rewritten=False):
    """A receipt printing a subtotal, a tax and a total, read and recorded: {doc_id, record_id}. Its lines add up, so the app verifies it
    automatically (review_source 'automatic') and it needs no review. Pass another total to make it wait for review. `form` is one of FORMS; the
    file's extension is the form's. With rewritten the document stays in the Inbox (automatic filing off, as tests/test_pdf.py does) and is read, then
    its Inbox file is rewritten and scanned again, and only then recorded: the document has two versions and the record belongs to the first, so its
    page at that version is an earlier one (recording files only the version that was read; the document stays in the Inbox)"""
    _models(manager, model)
    lines = [merchant, "2026-09-22", "USD", f"Subtotal {subtotal}", f"Tax {tax}", f"Total {total}",
             *[f"{description} 1 @ {price} {price}" for description, price in items]]
    shown = merchant.title()
    prefix = {"native_pdf": "page-1-layout-line-", "image_pdf": "page-1-line-"}.get(form, "line-")  # A text PDF is cited by its layout lines.

    def cited(number, quote):
        return [{"line_id": f"{prefix}{number}", "quote": quote}]

    def valued(text, number, quote=None):
        return {"value": text, "status": "proposed", "evidence": cited(number, quote or text)}

    summary = {"merchant": valued(shown, 1, merchant), "purchase_date": valued("2026-09-22", 2), "currency": valued("USD", 3),
               "subtotal": valued(subtotal, 4, lines[3]), "tax": valued(tax, 5, lines[4]), "tip": MISSING, "total": valued(total, 6, lines[5])}
    outputs = [{"document_type": "receipt", "evidence": cited(1, merchant), "issuer": valued(shown, 1, merchant), "document_date": valued("2026-09-22", 2)},
               summary, {"seller": valued(shown, 1, merchant), "seller_basis": "printed", "location": MISSING},
               {"items": [{"description": description, "product_code": None, "quantity": "1", "unit_price": price, "line_total": price, "discount": None,
                           "taxed": None, "evidence": cited(number, lines[number - 1])} for number, (description, price) in enumerate(items, 7)]},
               {"description": "lunch", "category": "dining", "recurrence": None, "item_categories": ["dining"] * len(items)},
               {"rewards": []}]
    if not name.endswith(FORMS[form]):
        name = name.rsplit(".", 1)[0] + FORMS[form]
    doc_id = _record_rewritten(manager, model, name, lines, outputs, form) if rewritten else _record_file(manager, model, name, lines, outputs, form)
    return {"doc_id": doc_id, "record_id": _record_id(manager, "receipts", doc_id), "outputs": outputs}  # outputs: the stubbed answers, to read it again


def _record_file(manager, model, name, lines, outputs, form):
    """seed_documents._read_and_record for any FORMS file: draw it into the Inbox, capture it, and give the fake models their answers."""
    read_by_vision = draw(manager.store.library.inbox / name, lines, form)
    model["outputs"] = [*([vision_answer("\n".join(lines))] if read_by_vision else []), *outputs]
    manager.start_inbox()
    manager.future.result(timeout=60)
    return next(doc["id"] for doc in manager.store.documents()["items"] if doc["relative_path"].replace("\\", "/").rsplit("/", 1)[-1] == name)


def _record_rewritten(manager, model, name, lines, outputs, form):
    """_record_file without Inbox's automatic reading and filing: capture, read, rewrite the Inbox file and scan it again (a second version of the
    same document, which stays in the Inbox), then record the version that was read."""
    assert form in ("scan", "phone_photo", "app_scan", "screenshot"), "the fake vision model reads an image; a text PDF would be read without it"
    original = model["config"]
    model["config"] = original.model_copy(update={"organize_after_scan": False})
    manager.configure_vision(model["config"])
    path = manager.store.library.inbox / name
    draw(path, lines, form)
    manager.start_inbox()
    manager.future.result(timeout=60)
    doc_id = next(doc["id"] for doc in manager.store.documents()["items"] if doc["relative_path"].replace("\\", "/").rsplit("/", 1)[-1] == name)
    model["outputs"] = [vision_answer("\n".join(lines))]
    parse = manager.start_receipt(doc_id)
    manager.future.result(timeout=60)
    first = manager.store.documents()["items"]
    path.write_bytes(path.read_bytes() + b"rewritten")
    manager.start_inbox()
    manager.future.result(timeout=60)
    doc = next(doc for doc in manager.store.documents()["items"] if doc["id"] == doc_id)
    assert doc["folder"] == "Inbox" and doc["version_count"] == 2 and doc["current_hash"] != next(d for d in first if d["id"] == doc_id)["current_hash"]
    model["outputs"] = outputs
    manager.start_extraction(doc_id, parse["run_id"])
    manager.future.result(timeout=60)
    model["config"] = original  # Later records are filed again, as everywhere else.
    manager.configure_vision(original)
    return doc_id


def record_paystub(manager, model, tax_line=False, name="stub-with-tax.png"):
    """seed_paystub's pay stub, with a federal tax line when asked (so its taxes are worked out from the lines, not printed): {doc_id, record_id}."""
    _models(manager, model)
    lines = ["ACME PAY", "Pay date 2026-09-15", "USD", "Description | This period | Year to date", "Regular pay | 52000.00 | 52000.00",
             *(["Federal tax | 12000.00 | 12000.00"] if tax_line else []), "Gross pay | 52000.00 | 52000.00", "Net pay | 40000.00 | 40000.00"]
    gross, net = lines[-2], lines[-1]
    summary = {"payer_or_employer": value("Acme", 1, lines[0]), "pay_date": value("2026-09-15", 2, lines[1]), "period_start": MISSING,
               "period_end": MISSING, "pay_frequency": MISSING, "work_state": MISSING,
               "gross_pay": value("52000.00", len(lines) - 1, gross), "gross_pay_ytd": value("52000.00", len(lines) - 1, gross),
               "net_pay": value("40000.00", len(lines), net), "net_pay_ytd": value("40000.00", len(lines), net), "taxes": MISSING,
               "deductions": MISSING, "currency": value("USD", 3)}
    rows = [{"description": "Regular pay", "group": "earnings", "category": "regular_pay", "evidence": cite(5, lines[4])}]
    if tax_line:
        rows.append({"description": "Federal tax", "group": "tax", "category": "federal_income_tax", "evidence": cite(6, lines[5])})
    outputs = [{"document_type": "paystub", "evidence": cite(1, lines[0]), "issuer": value("Acme", 1, lines[0]), "document_date": value("2026-09-15", 2, lines[1])},
               summary, {"lines": []}, {"lines": rows}]
    doc_id = _read_and_record(manager, model, name, lines, outputs)
    return {"doc_id": doc_id, "record_id": _record_id(manager, "income_records", doc_id)}


def confirm(manager, record_type, record_id):
    """Confirm as the person does on a record waiting for review: needs review (or proposed), then verified. A record the app already verified
    goes back to needs review first, so the latest review event is a Confirm."""
    if manager.ledger.record(record_type, record_id)["review_status"] == "verified":
        manager.ledger.review(record_type, record_id, "needs_review")
    manager.ledger.review(record_type, record_id, "verified")


def wait_for_review(manager, record_type, record_id):
    """Put a record back to waiting for review, as Undo of a Confirm does: not accepted into the ledger, so donating it grades only your corrections.
    (Its source is then the person's, so a later correction that leaves no issue doesn't verify it again.)"""
    manager.ledger.review(record_type, record_id, "needs_review")
    return record_id


def reject_and_undo(manager, record_type, record_id):
    """Reject an automatically verified record, then Undo the rejection as the page does (it posts verified): verified by 'user', never confirmed."""
    manager.ledger.review(record_type, record_id, "rejected")
    manager.ledger.review(record_type, record_id, "verified")


def correct(manager, record_type, record_id, **changes):
    return manager.ledger.correct(record_type, record_id, changes)


def trash(manager, doc_id):
    """Move a document to Trash as the app does (Manager.library_action, which also deletes its donation checks)."""
    manager.library_action(doc_id, manager.store.document_version(doc_id)[1]["hash"], "trash")


def row_of(manager, check_id):
    with manager.store.connection() as db:
        return dict(db.execute("SELECT * FROM donation_checks WHERE id=?", (check_id,)).fetchone())


def answers_of(manager, check_id):
    return Answers.model_validate_json(row_of(manager, check_id)["answers_json"])


def states(answers):
    """{field: (value, state)} of an answer, for short assertions."""
    return {name: (answer.value, answer.state) for name, answer in answers.fields.items()}


def snapshot(store):
    """Every table except donation_checks, its rows in rowid order: what a donation must leave identical (FR-06, SC-14)."""
    with store.connection() as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        found = {}
        for table in tables:
            if table == "donation_checks":
                continue
            try:
                found[table] = [tuple(row) for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
            except Exception:  # A WITHOUT ROWID table has no rowid.
                found[table] = sorted(tuple(row) for row in db.execute(f'SELECT * FROM "{table}"'))
    return json.loads(json.dumps(found, default=repr))
