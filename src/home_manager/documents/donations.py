"""Donation checks and bundles (docs/evals.md).

A person checks an extracted record field by field against its original, then exports the checked documents as one
zip for the person collecting them for the private eval corpus. A check is an evaluation label: it never changes the
ledger, review status, corrections or filing. Nothing is sent anywhere; the person hands over the zip themselves.
"""

from datetime import datetime, timezone
import json
import logging
import os
import re
import shutil
import sqlite3
import time
import uuid
import zipfile

from PIL import Image
from pydantic import ValidationError

from ..core.answers import CHOICES, CRITICAL, FORMATS, LABELS, ROWS, TAX_FORMAT, Answers, check_value, empty_answers, kind_of
from ..core.formats import extension
from ..core.jobs import Work
from ..core.logs import log_failure
from ..core.money import MoneyError, format_minor, to_minor
from ..core.paths import safe_path, write_atomic
from ..library.storage import digest_file, now
from . import donation_answers, donation_tax, reading_stages
from .donation_worker import MAX_PAGES
from .grouping import Groups
from .pdf_reader import PDF_VERSIONS
from .receipt_service import ReceiptService

log = logging.getLogger(__name__)

BUNDLE_FORMAT = "home-manager-donation/1"
# A bill is a receipt record (docs/money.md "Bills and their lines").
RECORD_DOCUMENT_TYPES = {"receipt": ("receipt", "bill"), "statement": ("bank_statement", "credit_card_statement"), "income_record": ("paystub",)}
RECORD_TABLES = {"receipt": "receipts", "statement": "statements", "income_record": "income_records"}
SOURCE_KINDS = ("phone_photo", "scan", "screenshot", "native_pdf", "image_pdf")
ORIGINAL_EXTENSIONS = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".pdf": "pdf"}
DONOR = re.compile(r"[a-z0-9-]{1,16}")
MAX_BOXES, MAX_BUNDLE_CASES = 50, 200
WORKER_SECONDS = 120
BULK_LIMIT, BULK_SECONDS = 25, 20  # A bulk request tries this many records or stops after about this many seconds, whichever comes first.


def utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CAMERA_TAGS = (271, 272)  # EXIF Make and Model.
EXIF_IFD, USER_COMMENT = 0x8769, 37510


def image_source(path):
    """How an image was captured, from the preserved original's header (docs/evals.md "Donating from the document page"): phone_photo when its EXIF
    names the camera (Make or Model); screenshot when it says it is one (macOS and iOS write "Screenshot" in its EXIF comment or XMP) or it is a
    PNG with no camera (Windows' Snipping Tool and Print Screen); otherwise scan, as a scanning app such as Genius Scan writes a JPEG with only an
    orientation. An unreadable image is a scan."""
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            if any(str(exif.get(tag) or "").strip(" \x00") for tag in CAMERA_TAGS):
                return "phone_photo"
            comment = exif.get_ifd(EXIF_IFD).get(USER_COMMENT) or b""
            marks = (comment.decode("latin-1") if isinstance(comment, bytes) else str(comment)) + str(image.info.get("XML:com.adobe.xmp", ""))
            if "screenshot" in marks.lower() or image.format == "PNG":
                return "screenshot"
            return "scan"
    except Exception as exc:
        log_failure(log, "donation image source", exc)
        return "scan"


def source_kind(is_pdf, methods, image):
    """How a document was captured, the eval report's file-type stratum: a PDF whose pages all came from embedded text is native_pdf, any other PDF
    image_pdf, an image as image_source says (`image`: its kind, or None for a scan). One rule for start(), donate() and the bulk counts."""
    if is_pdf:
        return "native_pdf" if methods and all(method == "embedded_text" for method in methods) else "image_pdf"
    return image or "scan"


def accepted(db, record_type, record_id):
    """Whether the record is accepted into the ledger (verified), by your Confirm or by the app's own checks: the person vouches for every accepted
    record, so its values are donated as reviewed (docs/evals.md "Donating documents"). A record waiting for review or rejected isn't."""
    row = db.execute(f"SELECT review_status FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
    return row is not None and row["review_status"] == "verified"


class Donations:
    def __init__(self, store, receipts: ReceiptService, ledger):
        self.store, self.receipts, self.ledger = store, receipts, ledger
        self.root = safe_path(store.root / "Donations")

    def names(self, db, document_ids):
        """{document id: the name the Documents list shows}: the library title, else the file name as the library names it now (the organized
        copy's once filed in a folder, else the name it was added with), as library.js documentName()."""
        ids = sorted(set(document_ids))
        if not ids:
            return {}
        rows = db.execute(self.store.library_query() + f"SELECT id,title,managed_path,folder,relative_path FROM library WHERE id IN ({','.join('?' * len(ids))})", ids)
        return {row["id"]: row["title"] or (row["managed_path"] if row["managed_path"] and row["folder"] not in ("Inbox", "Unfiled") else row["relative_path"])
                .replace("\\", "/").rsplit("/", 1)[-1] for row in rows}

    # Which records can be checked ------------------------------------------------

    def candidates(self, limit=200):
        """Extracted receipts, statements and pay stubs with their check, newest first."""
        rows = []
        with self.store.connection() as db:
            for record_type, table in RECORD_TABLES.items():
                date_column = {"receipt": "purchase_date", "statement": "period_end", "income_record": "pay_date"}[record_type]
                for row in db.execute(f"SELECT r.id,r.document_id,r.blob_hash,{date_column} AS document_date,o.relative_path,c.id AS check_id,"
                                      f"c.status AS check_status FROM {table} r JOIN occurrences o ON o.id=r.document_id "
                                      "LEFT JOIN donation_checks c ON c.record_type=? AND c.record_id=r.id AND c.blob_hash=r.blob_hash "
                                      "WHERE r.extraction_run_id IS NOT NULL AND o.deleted_at IS NULL"
                                      + (" AND r.segment=0" if record_type in ("receipt", "income_record") else "") + " ORDER BY r.id DESC LIMIT ?",
                                      (record_type, limit)):
                    if extension(row["relative_path"]) in ORIGINAL_EXTENSIONS:
                        rows.append({**dict(row), "record_type": record_type})
            rows.sort(key=lambda row: row["document_date"] or "", reverse=True)
            rows = rows[:limit]
            names = self.names(db, [row["document_id"] for row in rows])
        return [{**row, "name": names[row["document_id"]]} for row in rows]

    def proposal(self, record_type, record_id):
        """(record row, extraction run, normalized proposal) for a record that can be donated, else ValueError."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Only receipts, statements and pay stubs can be donated.")
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            row = dict(row)
            if not row.get("extraction_run_id"):
                raise ValueError("Only records read from a document can be donated; imported rows have no document to check.")
            run = db.execute("SELECT * FROM extraction_runs WHERE id=?", (row["extraction_run_id"],)).fetchone()
            document = db.execute("SELECT * FROM occurrences WHERE id=?", (row["document_id"],)).fetchone()
        if run is None or run["status"] != "succeeded" or not run["result_json"]:
            raise ValueError("This record's reading is no longer available. Extract the document again first.")
        if document is None or document["deleted_at"]:
            raise ValueError("Restore the document from Trash before donating it.")
        if extension(document["relative_path"]) not in ORIGINAL_EXTENSIONS:
            raise ValueError("Only PNG, JPEG and PDF documents can be donated.")
        if Groups(self.store).of(row["document_id"], ("confirmed",)):
            raise ValueError("Documents combined from several images can't be donated yet.")
        result = json.loads(run["result_json"])
        if result.get("segments") or row.get("segment"):
            raise ValueError("A file holding several receipts can't be donated yet.")
        normalized = result.get("normalized") or {}
        if normalized.get("document_type") not in RECORD_DOCUMENT_TYPES[record_type]:
            raise ValueError("This record's reading is not a receipt, statement or pay stub.")
        if record_type == "receipt" and row.get("document_kind") != normalized["document_type"]:
            raise ValueError("Its type was changed after it was read, so it can't be donated.")
        return row, dict(run), dict(document), normalized

    def tax_review(self, record_id, observed=None):
        """Read or confirm one snapshot. The document viewer must show this same source."""
        with self.store.transaction() as db:
            row, run, document, _ = self.proposal("receipt", record_id)
            parsed = db.execute("SELECT blob_hash FROM parse_runs WHERE id=?", (run["parse_run_id"],)).fetchone()
            if (row["document_kind"] != "receipt" or run["document_id"] != document["id"]
                    or not parsed or parsed[0] != row["blob_hash"] or document["current_hash"] != row["blob_hash"]):
                raise ValueError("Open the latest receipt and reload its tax evidence.")
            version = {"document_id": document["id"], "blob_hash": row["blob_hash"], "run_id": run["id"],
                       "revision": row["tax_revision"]}
            if observed is not None:
                if version != observed:
                    raise ValueError("The receipt changed. Reload and check the current tax evidence.")
                db.execute("UPDATE receipts SET tax_confirmed_revision=tax_revision "
                           "WHERE id=? AND tax_revision=? AND tax_confirmed_revision IS NULL", (record_id, version["revision"]))
            items = [dict(item) for item in db.execute(
                "SELECT position,description,line_total_minor,tax_code FROM receipt_items WHERE receipt_id=? ORDER BY position,id", (record_id,))]
            lines = [dict(line) for line in db.execute(
                "SELECT code,rate_text,taxable_minor,amount_minor FROM receipt_tax_lines "
                "WHERE receipt_id=? AND removed=0 ORDER BY position,id", (record_id,))]
            for entry in items + lines:
                entry["display"] = {key: format_minor(value, row["currency"]) for key, value in entry.items()
                                    if key.endswith("_minor") and value is not None}
            return {"version": version, "confirmed": observed is not None or row["tax_confirmed_revision"] == version["revision"],
                    "items": items, "lines": lines}

    def buildable(self, record_type, record_id):
        """(record row, extraction run, document, normalized proposal) for a record Donate can build a check from, else a ValueError the page shows."""
        if record_type == "statement":
            raise ValueError("Statements are donated by checking them on the Donate page.")
        row, run, document, normalized = self.proposal(record_type, record_id)
        if row["review_status"] == "rejected":
            raise ValueError("A rejected record can't be donated.")
        if row["blob_hash"] != document["current_hash"]:
            raise ValueError("Open the latest version of this document to donate it.")
        if extension(document["relative_path"]) == ".pdf":
            with self.store.connection() as db:
                pages = db.execute("SELECT json_array_length(result_json,'$.pages') FROM parse_runs WHERE id=?", (run["parse_run_id"],)).fetchone()
            if pages and (pages[0] or 0) > MAX_PAGES:
                raise ValueError(f"Only documents of 1 to {MAX_PAGES} pages can be donated.")
        return row, run, document, normalized

    # Checks ----------------------------------------------------------------------

    def start(self, record_type, record_id):
        """The check for this record, created with the model's proposal and the record's current corrections."""
        row, run, document, normalized = self.proposal(record_type, record_id)
        with self.store.connection() as db:
            existing = db.execute("SELECT id FROM donation_checks WHERE record_type=? AND record_id=? AND blob_hash=?",
                                  (record_type, record_id, row["blob_hash"])).fetchone()
        if existing:
            return self.get(existing["id"])
        kind = normalized["document_type"]
        prefill = dict(normalized)
        current = self.ledger.record(record_type, record_id)
        # Corrections the person already made in the app (merchant, date, employer) are the starting values.
        overlay = {"receipt": {"merchant": "merchant", "purchase_date": "purchase_date"},
                   "bill": {"provider": "merchant", "issue_date": "issue_date", "due_date": "due_date"},
                   "income_record": {"payer_or_employer": "merchant", "pay_date": "pay_date"}}.get("bill" if kind == "bill" else record_type, {})
        for field, column in overlay.items():
            if current.get(column):
                prefill[field] = current[column]
        answers = empty_answers(kind, prefill)
        if kind == "receipt":
            answers.tax = donation_tax.context(len(answers.rows), items=prefill.get("items") or [], lines=prefill.get("tax_lines") or [])
            answers.format = TAX_FORMAT
        parse = self.receipts.get(run["parse_run_id"])
        is_pdf = extension(document["relative_path"]) == ".pdf"
        pages = (parse["result"] or {}).get("pages") or []
        kind_of_source = source_kind(is_pdf, [page.get("method") for page in pages], None if is_pdf else image_source(self.store.blob_path(row["blob_hash"])))
        options = json.loads(run["config_json"])
        stamp = now()
        with self.store.connection() as db:
            cursor = db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,extraction_version,"
                                "proposal_json,answers_json,source_kind,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,'draft',?,?)",
                                (row["document_id"], row["blob_hash"], record_type, record_id, kind, run["id"], run["prompt_version"],
                                 json.dumps({"normalized": self.model_proposal(record_type, record_id, kind, normalized), "home_currency": options.get("home_currency")}),
                                 answers.model_dump_json(), kind_of_source, stamp, stamp))
            check_id = cursor.lastrowid
        try:
            self.prepare_pages(check_id, row["blob_hash"], parse, is_pdf)
        except Exception:
            self.abandon(check_id, (record_type, record_id, row["blob_hash"], stamp))
            raise
        return self.get(check_id)

    @staticmethod
    def project(kind, record):
        """Only the checked fields and row columns of a normalized record: no quotes, locators or notes."""
        key, columns = ROWS[kind]
        fields = {}
        for name in CRITICAL[kind]:
            try:
                fields[name] = check_value(name, record.get(name))
            except ValueError:
                fields[name] = None
        rows = []
        for row in record.get(key) or []:
            clean = {}
            for name in columns:
                try:
                    clean[name] = check_value(name, row.get(name))
                except ValueError:
                    clean[name] = None
            rows.append(clean)
        return {"document_type": kind, "fields": fields, "rows": rows}

    def model_proposal(self, record_type, record_id, kind, normalized):
        """project() of the reading, less what the model didn't choose: a receipt's kind you chose (Change kind…, a standing receipt_kind
        correction) was read as yours, so the proposal holds no kind and the answer's kind is fixed, never correct."""
        proposal = self.project(kind, normalized)
        if kind == "receipt":
            with self.store.connection() as db:
                changes = [dict(row) for row in db.execute("SELECT value,previous,reason FROM record_corrections WHERE record_type=? AND record_id=? "
                                                          "AND field='receipt_kind' ORDER BY id", (record_type, record_id))]
            if donation_answers.standing(changes):
                proposal["fields"]["receipt_kind"] = None
        return proposal

    # Donate: a finished check built from the record's review (docs/evals.md "Donating documents") ------

    def current_record(self, record_type, record_id, kind, run):
        """What the record holds now, in the plain terms donation_answers.build takes: its current critical values (None where the app worked a value out
        or can't name the document's own text), its rows, whether it is accepted into the ledger, which fields your hand corrections stand on, and the fields the app
        worked out. Read only."""
        table = RECORD_TABLES[record_type]
        name_field = {"receipt": "merchant", "bill": "provider", "paystub": "payer_or_employer"}[kind]
        with self.store.connection() as db:
            row = db.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise ValueError("Financial record not found.")
            merchant = db.execute("SELECT canonical_name FROM merchants WHERE id=?",
                                  (row["payer_merchant_id"] if record_type == "income_record" else row["merchant_id"],)).fetchone()
            if record_type == "income_record":
                rows = [dict(line) for line in db.execute("SELECT description,line_group,current_minor,ytd_minor FROM income_lines "
                                                          "WHERE income_record_id=? ORDER BY position,id", (record_id,))]
            else:
                rows = [dict(item) for item in db.execute("SELECT position,added_key,tax_code,description,line_total_minor,line_holder FROM receipt_items WHERE receipt_id=? "
                                                          "ORDER BY position,id", (record_id,))]
            corrections = {}
            for change in db.execute("SELECT id,field,value,previous,reason FROM record_corrections WHERE record_type=? AND record_id=? ORDER BY id",
                                     (record_type, record_id)):
                corrections.setdefault(change["field"], []).append(dict(change))
            tax = None
            if kind == "receipt":
                for change in db.execute("SELECT id,field,value,previous,reason FROM record_corrections WHERE record_type='receipt_item' "
                                         "AND record_id=? AND field GLOB 'tax_code:*' ORDER BY id", (record_id,)):
                    corrections.setdefault(change["field"], []).append(dict(change))
                lines = db.execute("SELECT * FROM receipt_tax_lines WHERE receipt_id=? AND removed=0 ORDER BY position,id", (record_id,)).fetchall()
                tax = donation_answers.receipt_tax(rows, lines, json.loads(run["result_json"])["normalized"],
                                                   row["tax_confirmed_revision"] == row["tax_revision"], corrections,
                                                   self.ledger.line_state(db, record_id), self.ledger.tax_state(row)[1])
            reviewed = accepted(db, record_type, record_id)
            tip = record_type == "receipt" and self.ledger.worked_out_tip(db, row) is not None
            details = self.ledger.current_details(row) if record_type == "receipt" else {}
        header = (json.loads(run["result_json"]) or {}).get("header") or {}
        currency = row["currency"]
        flags = {}
        if kind == "receipt":
            flags = {"tip_worked_out": tip, "subtotal_unprinted": row["subtotal_minor"] is not None
                     and not donation_answers.printed(header, ("subtotal",), row["subtotal_minor"], currency)}
        elif kind == "bill":
            flags = {"new_charges_unprinted": row["total_minor"] is not None
                     and not donation_answers.printed(header, ("new_charges", "invoice_total"), row["total_minor"], currency),
                     "amount_due_worked_out": donation_answers.amount_due_worked_out(header, details, row["amount_due_minor"], currency)}
        else:
            shown = self.ledger.record(record_type, record_id)["worked_out"]
            flags = {"taxes_worked_out": "taxes_minor" in shown, "deductions_worked_out": "deductions_minor" in shown}
        corrected = donation_answers.standing_fields(kind, corrections)
        worked_out = donation_answers.worked_out_fields(kind, flags, corrected)
        columns = {name: row[name] for name in CRITICAL[kind] if name not in donation_answers.NAME_FIELDS and name in row.keys()}
        if kind != "paystub":  # The printed total of a sale paid partly by gift card, not what was paid (a magnitude, kept only for such a sale).
            columns["total_minor"] = row["printed_total_minor"] if row["printed_total_minor"] is not None else row["total_minor"]
        texts = {name_field: corrections[donation_answers.CORRECTED_BY[kind][name_field]][-1]["value"]} if corrected.get(name_field) else {}
        return {"names": {name_field: merchant[0] if merchant else None}, "columns": columns, "texts": texts, "rows": rows, "reviewed": reviewed,
                "corrected": corrected, "worked_out": worked_out, "tax": tax}

    def answers_for(self, record_type, record_id, kind, run, normalized):
        """(answers, accepted into the ledger, worked-out fields) for the record as it is now; ValueError when nothing on it is graded."""
        proposal = self.model_proposal(record_type, record_id, kind, normalized)
        now_ = self.current_record(record_type, record_id, kind, run)
        fields = donation_answers.current_fields(kind, proposal["fields"], now_["columns"], now_["names"], now_["texts"], now_["worked_out"])
        answers = donation_answers.build(kind, proposal, fields, now_["rows"], now_["reviewed"], now_["corrected"], now_["worked_out"], now_["tax"])
        return answers, now_["reviewed"], now_["worked_out"]

    def donate(self, record_type, record_id):
        """The finished check built from the record's review: an accepted record's values (FR-03, FR-04) or only your hand corrections (FR-05). A
        check already there, made by hand or built, is returned untouched. Writes only its donation check and the check's page images."""
        if record_type in ("receipt", "income_record"):
            with self.store.connection() as db:
                found = db.execute(f"SELECT c.id FROM donation_checks c JOIN {RECORD_TABLES[record_type]} r ON r.id=c.record_id AND r.blob_hash=c.blob_hash "
                                   "WHERE c.record_type=? AND c.record_id=?", (record_type, record_id)).fetchone()
            if found:
                return self.get(found["id"])
        with self.store.transaction():
            row, run, document, normalized = self.buildable(record_type, record_id)
            kind = normalized["document_type"]
            answers, reviewed, _ = self.answers_for(record_type, record_id, kind, run, normalized)
        parse = self.receipts.get(run["parse_run_id"])
        is_pdf = extension(document["relative_path"]) == ".pdf"
        pages = (parse["result"] or {}).get("pages") or []
        found_kind = source_kind(is_pdf, [page.get("method") for page in pages], None if is_pdf else image_source(self.store.blob_path(row["blob_hash"])))
        options = json.loads(run["config_json"])
        stamp = now()
        try:
            with self.store.connection() as db:
                check_id = db.execute("INSERT INTO donation_checks(document_id,blob_hash,record_type,record_id,document_type,extraction_run_id,"
                                      "extraction_version,proposal_json,answers_json,source_kind,status,built_from,created_at,updated_at) "
                                      "VALUES(?,?,?,?,?,?,?,?,?,?,'checked',?,?,?)",
                                      (row["document_id"], row["blob_hash"], record_type, record_id, kind, run["id"], run["prompt_version"],
                                       json.dumps({"normalized": self.model_proposal(record_type, record_id, kind, normalized), "home_currency": options.get("home_currency")}),
                                       answers.model_dump_json(), found_kind, "review" if reviewed else "corrections", stamp, stamp)).lastrowid
        except sqlite3.IntegrityError:
            with self.store.connection() as db:
                winner = db.execute("SELECT id FROM donation_checks WHERE record_type=? AND record_id=? AND blob_hash=?",
                                    (record_type, record_id, row["blob_hash"])).fetchone()
            if winner is None:  # Not the unique key: a constraint on the row itself failed.
                raise
            return self.get(winner["id"])
        trashed = "It was moved to Trash while it was being donated."
        made = (record_type, record_id, row["blob_hash"], stamp)  # What this call inserted: its row is only ever touched while it still reads this.
        try:
            self.prepare_pages(check_id, row["blob_hash"], parse, is_pdf)
        except Exception as exc:
            if self.abandon(check_id, made) != "ours":
                raise ValueError(trashed) from None
            if isinstance(exc, ValueError):
                raise
            log_failure(log, "donation page images", exc, check=check_id)
            raise ValueError("Its pages couldn't be prepared for donation. Try again.") from None
        if self.standing(check_id, made) != "ours":  # Moving the document to Trash deleted the check meanwhile; any folder the worker just made is left over.
            self.abandon(check_id, made)
            raise ValueError(trashed)
        return self.get(check_id)

    def standing(self, check_id, made):
        """Whether the row with this id is still the check a call inserted: 'ours' (same record, document version and creation stamp), 'gone' (no row,
        as when Trash deleted it) or 'foreign' (another check holds the id; nothing of it is this call's to touch)."""
        with self.store.connection() as db:
            row = db.execute("SELECT record_type,record_id,blob_hash,created_at FROM donation_checks WHERE id=?", (check_id,)).fetchone()
        if row is None:
            return "gone"
        return "ours" if tuple(row) == tuple(made) else "foreign"

    def abandon(self, check_id, made):
        """Clean up after a failed or trashed call: delete its row and folder if the id is still its own, only the folder if the row is gone (ids are
        never reused, so that folder is its own), and nothing at all if another check holds the id. Returns the standing it found."""
        found = self.standing(check_id, made)
        if found == "ours":
            with self.store.connection() as db:
                db.execute("DELETE FROM donation_checks WHERE id=? AND record_type=? AND record_id=? AND blob_hash=? AND created_at=?", (check_id, *made))
        if found != "foreign":
            folder = self.folder(check_id)
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
        return found

    def record_state(self, record_type, record_id):
        """What the document page offers for this record (docs/evals.md "Donating documents"): its name, whether it is accepted into the ledger, the check it has (if
        any) and one action: donate, check_and_donate, open_check, in_donation, or None with the reason. Read only: it never makes a check, saves a rebuild
        or marks a check opened. A built check's `stale` is the reason its rebuild refuses (docs/evals.md "Donating documents"), else None."""
        if record_type not in RECORD_TABLES:
            raise ValueError("Only receipts, statements and pay stubs can be donated.")
        with self.store.transaction():
            with self.store.connection() as db:
                row = db.execute(f"SELECT document_id,blob_hash FROM {RECORD_TABLES[record_type]} WHERE id=?", (record_id,)).fetchone()
                if row is None:
                    raise ValueError("Financial record not found.")
                document = db.execute("SELECT relative_path FROM occurrences WHERE id=?", (row["document_id"],)).fetchone()
                found = db.execute("SELECT id,status,built_from,source_kind,exported_in,opened_at FROM donation_checks WHERE record_type=? AND record_id=? "
                                   "AND blob_hash=?", (record_type, record_id, row["blob_hash"])).fetchone()
                reviewed = accepted(db, record_type, record_id)
                name = self.names(db, [row["document_id"]]).get(row["document_id"]) if document else None
            state = {"record_type": record_type, "record_id": record_id, "document_id": row["document_id"], "reviewed": reviewed, "reason": None,
                     "name": name,
                     "check": {**dict(found), "stale": self.rebuild(self.row(found["id"]))[1] if found["built_from"] else None} if found else None}
            try:
                if record_type == "statement":
                    self.buildable(record_type, record_id)  # Says why: statements are checked on the Donate page.
                elif found:
                    return {**state, "action": "in_donation" if found["built_from"] else "open_check"}
                else:
                    row, run, _, normalized = self.buildable(record_type, record_id)
                    try:
                        self.answers_for(record_type, record_id, normalized["document_type"], run, normalized)
                    except ValueError:  # Nothing on it is reviewed or corrected by you, so only checking it field by field can donate it.
                        return {**state, "action": "check_and_donate"}
                    return {**state, "action": "donate"}
            except ValueError as exc:
                return {**state, "action": None, "reason": str(exc)}

    # Bulk by file type (docs/evals.md "Donating documents") --------------------------------------

    BULK_TYPES = ("income_record", "receipt")  # In cursor order: the cursor "receipt:123" sorts by (record type, id).

    @staticmethod
    def cursor(after):
        """(record type, id) of a bulk cursor such as "receipt:123", or None."""
        if after is None:
            return None
        record_type, _, number = str(after).partition(":")
        if record_type not in Donations.BULK_TYPES or not number.isdigit():
            raise ValueError("That isn't a place in the donation list.")
        return record_type, int(number)

    def reviewed_candidates(self, after=None):
        """The accepted records Donate could build a check for right now, after the cursor, in (record type, id) order: each {record_type, id,
        name, kind}. One SQL per table that restates proposal() and buildable() (segment 0, not in Trash, the latest version, a succeeded reading
        with one receipt, its type unchanged, no confirmed image group, no check yet, verified, PDF within the page limit) so counting stays cheap;
        a mismatch only shows a record here that donate() then refuses, which add_reviewed reports in skipped."""
        cursor = self.cursor(after)
        found = []
        with self.store.connection() as db:
            grouped = {row[0] for row in db.execute("SELECT p.occurrence_id FROM document_group_pages p JOIN document_groups g ON g.id=p.group_id "
                                                    "WHERE g.status='confirmed'")}
            for record_type in self.BULK_TYPES:
                if cursor and record_type < cursor[0]:
                    continue
                kinds = RECORD_DOCUMENT_TYPES[record_type]
                matching = "json_extract(e.result_json,'$.normalized.document_type')=r.document_kind AND " if record_type == "receipt" else ""
                for row in db.execute(
                        "SELECT r.id,r.document_id,r.blob_hash,o.relative_path,"
                        "CASE WHEN lower(o.relative_path) LIKE '%.pdf' THEN (SELECT json_group_array(json_extract(g.value,'$.method')) "
                        "FROM json_each(p.result_json,'$.pages') g) END AS methods "
                        f"FROM {RECORD_TABLES[record_type]} r JOIN occurrences o ON o.id=r.document_id JOIN extraction_runs e ON e.id=r.extraction_run_id "
                        "LEFT JOIN parse_runs p ON p.id=e.parse_run_id "
                        f"WHERE COALESCE(r.segment,0)=0 AND o.deleted_at IS NULL AND r.blob_hash=o.current_hash AND r.review_status='verified' "
                        f"AND e.status='succeeded' AND e.result_json IS NOT NULL AND COALESCE(json_array_length(e.result_json,'$.segments'),0)=0 AND {matching}"
                        f"json_extract(e.result_json,'$.normalized.document_type') IN ({','.join('?' * len(kinds))}) "
                        "AND (lower(o.relative_path) NOT LIKE '%.pdf' OR COALESCE(json_array_length(p.result_json,'$.pages'),0)<=?) "
                        "AND NOT EXISTS(SELECT 1 FROM donation_checks c WHERE c.record_type=? AND c.record_id=r.id AND c.blob_hash=r.blob_hash)"
                        + (" AND r.id>?" if cursor and cursor[0] == record_type else "") + " ORDER BY r.id",
                        (*kinds, MAX_PAGES, record_type, *([cursor[1]] if cursor and cursor[0] == record_type else []))):
                    suffix = extension(row["relative_path"])
                    if suffix not in ORIGINAL_EXTENSIONS or row["document_id"] in grouped:
                        continue
                    found.append({"record_type": record_type, "id": row["id"], "document_id": row["document_id"],
                                  "kind": source_kind(suffix == ".pdf", json.loads(row["methods"] or "[]"),
                                                      None if suffix == ".pdf" else image_source(self.store.blob_path(row["blob_hash"])))})
            names = self.names(db, [record["document_id"] for record in found])
        return [{**record, "name": names[record.pop("document_id")]} for record in found]

    def reviewed_counts(self):
        """{"kinds": {each of SOURCE_KINDS: accepted records}}."""
        kinds = dict.fromkeys(SOURCE_KINDS, 0)
        for record in self.reviewed_candidates():
            kinds[record["kind"]] += 1
        return {"kinds": kinds}

    def add_reviewed(self, source_kind=None, after=None, limit=BULK_LIMIT):
        """Donate the accepted records of one file type (all types when None), in (record type, id) order after the cursor `after`, until `limit`
        were tried or about BULK_SECONDS passed (each record's page worker may run 120 s, so the page hears back often; the cursor makes stopping early
        safe). A record that fails goes to skipped with its document's name and a plain reason, and the batch goes on. Returns {added, skipped, next
        (the last record tried, or None), remaining (eligible records after it)}."""
        if source_kind is not None and source_kind not in SOURCE_KINDS:
            raise ValueError("Choose phone photo, scan, screenshot, PDF with text or scanned PDF.")
        started = time.monotonic()
        added, skipped, last = 0, [], None
        for record in self.reviewed_candidates(after):
            if source_kind not in (None, record["kind"]):
                continue
            last = f"{record['record_type']}:{record['id']}"
            try:
                self.donate(record["record_type"], record["id"])
                added += 1
            except ValueError as exc:
                skipped.append({"name": record["name"], "reason": str(exc)})
            except Exception as exc:  # One record's trouble never stops the batch.
                log_failure(log, "bulk donation", exc, record=last)
                skipped.append({"name": record["name"], "reason": "It couldn't be donated. Try again."})
            if added + len(skipped) >= limit or time.monotonic() - started >= BULK_SECONDS:
                break
        remaining = sum(1 for record in self.reviewed_candidates(last or after) if source_kind in (None, record["kind"])) if last else 0
        return {"added": added, "skipped": skipped, "next": last, "remaining": remaining}

    def donated(self, record_type, record_id):
        """Donate, then the record's state, and whether this call made the check (a check already there is returned untouched)."""
        before = self.record_state(record_type, record_id)["check"]
        self.donate(record_type, record_id)
        return {**self.record_state(record_type, record_id), "created": before is None}

    def folder(self, check_id):
        return safe_path(self.root / "checks" / str(int(check_id)))

    def prepare_pages(self, check_id, blob_hash, parse, is_pdf):
        folder = self.folder(check_id)
        if folder.exists():
            shutil.rmtree(folder)
        (folder / "pages").mkdir(parents=True)
        if is_pdf:
            source = self.store.blob_path(blob_hash)
            if digest_file(source) != blob_hash:
                raise ValueError("The preserved document failed its integrity check.")
        else:
            source = self.receipts.preview(parse["id"])  # The image as it was read: oriented and rotated.
        self.child(source, folder / "pages", "pages-pdf" if is_pdf else "pages-image")

    @staticmethod
    def child(source, folder, mode):
        env = {key: value for key, value in os.environ.items() if key.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC")}
        env.update({"TEMP": str(folder), "TMP": str(folder)})
        ReceiptService.child("home_manager.documents.donation_worker", source, folder, mode, env, Work.detached(), WORKER_SECONDS)

    def row(self, check_id):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM donation_checks WHERE id=?", (check_id,)).fetchone()
        if row is None:
            raise ValueError("Donation check not found.")
        return dict(row)

    def stale_reason(self, row):
        """Why a built check can no longer follow its record, else None (P7). Read only."""
        try:
            record, run, _, _ = self.buildable(row["record_type"], row["record_id"])
        except ValueError as exc:
            return str(exc)
        if run["id"] != row["extraction_run_id"]:
            return "It was read again after you donated it. Remove it and donate it again."
        if not any((self.folder(row["id"]) / "pages").glob("page-*.png")):
            return "Its page images are missing. Remove it and donate it again."
        if row["built_from"] == "review":
            with self.store.connection() as db:
                if not accepted(db, row["record_type"], row["record_id"]):
                    return "It is no longer accepted into your ledger."
        return None

    def advised(self, row):
        """The fields the app worked out for this check's record now, as advice for a check by hand or a stale one; [] when they can't be told."""
        if row["record_type"] not in ("receipt", "income_record"):
            return []
        try:
            with self.store.connection() as db:
                record = db.execute(f"SELECT extraction_run_id FROM {RECORD_TABLES[row['record_type']]} WHERE id=?", (row["record_id"],)).fetchone()
                run = db.execute("SELECT * FROM extraction_runs WHERE id=?", (record["extraction_run_id"] or row["extraction_run_id"],)).fetchone()
            return self.current_record(row["record_type"], row["record_id"], row["document_type"], dict(run))["worked_out"]
        except Exception as exc:
            log_failure(log, "donation worked-out fields", exc, check=row["id"])
            return []

    def rebuild(self, row):
        """(answers, stale reason or None, worked-out fields) for a check as the record stands now. A built check follows its record (FR-08): while
        it can, its answers are built again from the record (the rules depend only on the record now, so what a rebuild saved in between never
        matters); once it can't (stale), its stored answers are returned unchanged. A check by hand is returned as stored. Read only: saving the
        rebuilt answers is for get() and export()."""
        stored = Answers.model_validate_json(row["answers_json"])
        if not row["built_from"]:
            return stored, None, self.advised(row)
        stale = self.stale_reason(row)
        if stale:
            return stored, stale, []
        _, run, _, normalized = self.buildable(row["record_type"], row["record_id"])
        try:
            answers, _, worked_out = self.answers_for(row["record_type"], row["record_id"], row["document_type"], run, normalized)
        except ValueError as exc:
            return stored, str(exc), self.advised(row)
        return answers, None, worked_out

    def tax_context(self, row, answers, stale):
        if row["document_type"] != "receipt":
            return None
        live = self.tax_review(row["record_id"]) if row["built_from"] and not stale else {}
        return donation_tax.context(len(answers.rows or []), answers.tax, live.get("items"), live.get("lines") or [])

    def get(self, check_id, opened=False):
        """A check for display: each field with its proposal, value and state, and its rows; money also as display text. A built check is rebuilt
        from its record first and the new answers saved when they changed. Only the check view's own request passes opened=True, which marks the
        check opened once (OD-7)."""
        with self.store.transaction():
            row = self.row(check_id)
            answers, stale, worked_out = self.rebuild(row)
            tax = self.tax_context(row, answers, stale)
            with self.store.connection() as db:
                if row["built_from"] and not stale and answers != Answers.model_validate_json(row["answers_json"]):
                    if self.row(check_id) != row:
                        raise ValueError("The donation check changed. Reopen it.")
                    db.execute("UPDATE donation_checks SET answers_json=?,updated_at=? WHERE id=?", (answers.model_dump_json(), now(), check_id))
                    row["answers_json"] = answers.model_dump_json()
                    row["updated_at"] = db.execute("SELECT updated_at FROM donation_checks WHERE id=?", (check_id,)).fetchone()[0]
                if opened and row["opened_at"] is None:
                    db.execute("UPDATE donation_checks SET opened_at=? WHERE id=? AND opened_at IS NULL", (now(), check_id))
                    row["opened_at"] = db.execute("SELECT opened_at FROM donation_checks WHERE id=?", (check_id,)).fetchone()[0]
        proposal = json.loads(row["proposal_json"])["normalized"]
        currency = self.currency(answers, proposal)
        kind = row["document_type"]

        def shown(name, value):
            if value is None:
                return ""
            return format_minor(value, currency) if kind_of(name) == "money" and currency else str(value)

        _, columns = ROWS[kind]
        return {"id": row["id"], "document_id": row["document_id"], "blob_hash": row["blob_hash"], "record_type": row["record_type"], "record_id": row["record_id"],
                "document_type": kind, "status": row["status"], "source_kind": row["source_kind"], "currency": currency,
                "built_from": row["built_from"], "answers_from": "review" if row["built_from"] else "check", "stale": stale,
                "opened_at": row["opened_at"], "worked_out": worked_out,
                "redactions": json.loads(row["redactions_json"]), "pages": len(list((self.folder(row["id"]) / "pages").glob("page-*.png"))),
                "fields": [{"name": name, "label": LABELS[name], "kind": kind_of(name), "value": answer.value, "display": shown(name, answer.value),
                            "input": self.input_text(name, answer.value, currency), "state": answer.state,
                            "proposed": shown(name, proposal["fields"].get(name)),
                            **({"options": list(CHOICES[name])} if name in CHOICES else {})}
                           for name, answer in answers.fields.items()],
                "columns": [{"name": name, "label": LABELS[name], "kind": kind_of(name)} for name in columns],
                "rows": [{name: {"value": item[name], "display": shown(name, item[name]), "input": self.input_text(name, item[name], currency)}
                          for name in columns} for item in answers.rows or []],
                **({"tax_edit": donation_tax.form(row, answers, tax, lambda k, v: self.input_text(k, v, currency)),
                    "tax_context": tax.model_dump(),
                    "tax_money": [{name: shown(name, value.value) for name, value in line if name.endswith("_minor")}
                                  for line in tax.lines]} if tax else {}),
                **({"tax": answers.tax.model_dump()} if answers.tax else {}),
                "proposed_rows": len(proposal["rows"]), "rows_state": answers.rows_state, "rows_complete": answers.rows_complete,
                "updated_at": row["updated_at"]}

    @staticmethod
    def currency(answers, proposal):
        value = answers.fields["currency"].value or proposal["fields"].get("currency")
        return value if isinstance(value, str) else None

    @staticmethod
    def input_text(name, value, currency):
        """What an edit box starts with: money as plain decimal text such as -12.30."""
        if value is None:
            return ""
        if kind_of(name) == "money" and currency:
            return format_minor(value, currency).rsplit(" ", 1)[0].replace(",", "")
        return str(value)

    def save(self, check_id, fields, rows=None, rows_state=None, rows_complete=None, source_kind=None, redactions=None, finish=False, tax=...):
        with self.store.transaction():
            return self._save(check_id, fields, rows, rows_state, rows_complete, source_kind, redactions, finish, tax)

    def _save(self, check_id, fields, rows, rows_state, rows_complete, source_kind, redactions, finish, tax):
        """Save typed answers. fields: {name: {"text": what the person typed, "state": correct|fixed|unchecked}}; rows: [{column: text}].
        Money is typed as text and converted exactly; finish marks the check ready to donate. A built check keeps following its record, so it takes
        only a source kind and redaction boxes (P8)."""
        row = self.row(check_id)
        kind = row["document_type"]
        if row["built_from"]:
            if tax is not ... or fields or rows is not None or rows_state is not None or rows_complete is not None:
                raise ValueError("This check follows your review. Choose Edit answers here to check it field by field.")
            if source_kind is not None and source_kind not in SOURCE_KINDS:
                raise ValueError("Choose phone photo, scan, screenshot, PDF with text or scanned PDF.")
            boxes = self.boxes(redactions, check_id) if redactions is not None else json.loads(row["redactions_json"])
            with self.store.connection() as db:
                db.execute("UPDATE donation_checks SET source_kind=?,redactions_json=?,updated_at=? WHERE id=?",
                           (source_kind or row["source_kind"], json.dumps(boxes), now(), check_id))
            return self.get(check_id)
        answers = Answers.model_validate_json(row["answers_json"])
        proposal = json.loads(row["proposal_json"])["normalized"]
        unknown = set(fields) - set(CRITICAL[kind])
        if unknown:
            raise ValueError("Unknown fields for this document.")
        typed_currency = fields.get("currency", {}).get("text")
        currency = (typed_currency or "").strip().upper() or self.currency(answers, proposal)
        updated = answers.model_dump()
        for name, change in fields.items():
            state = change.get("state", "unchecked")
            if state not in ("correct", "fixed", "unchecked"):
                raise ValueError("A field's state must be correct, fixed or unchecked.")
            updated["fields"][name] = {"value": self.parse(name, change.get("text"), currency), "state": state}
        if rows is not None:
            _, columns = ROWS[kind]
            parsed = []
            for index, item in enumerate(rows, 1):
                if set(item) != set(columns):
                    raise ValueError(f"Row {index} must have exactly these columns: " + ", ".join(columns) + ".")
                try:
                    parsed.append({name: self.parse(name, item[name], currency) for name in columns})
                except ValueError as exc:
                    raise ValueError(f"Row {index}: {exc}") from None
            updated["rows"] = parsed
        if rows_state is not None:
            updated["rows_state"] = rows_state
        if rows_complete is not None or rows_state is not None:
            updated["rows_complete"] = rows_complete
        if tax is not ...:
            if kind != "receipt" or tax is None or rows is None:
                raise ValueError("Tax edits require a receipt and its rows.")
            old_currency = self.currency(answers, proposal)
            updated["tax"] = donation_tax.resolve(tax, row, answers, rows, currency, lambda k, v: self.input_text(k, v, old_currency))
            updated["format"] = TAX_FORMAT
        elif answers.tax and updated["rows"] != answers.rows:
            raise ValueError("Save changed rows together with their tax marks.")
        checked = Answers.model_validate(updated)
        if (finish or row["status"] == "checked") and not self.has_content(checked):
            raise ValueError("Mark at least one field correct or fixed before finishing the check.")
        if source_kind is not None and source_kind not in SOURCE_KINDS:
            raise ValueError("Choose phone photo, scan, screenshot, PDF with text or scanned PDF.")
        boxes = self.boxes(redactions, check_id) if redactions is not None else json.loads(row["redactions_json"])
        status = "checked" if finish else row["status"]
        with self.store.connection() as db:
            db.execute("UPDATE donation_checks SET answers_json=?,source_kind=?,redactions_json=?,status=?,updated_at=? WHERE id=?",
                       (checked.model_dump_json(), source_kind or row["source_kind"], json.dumps(boxes), status, now(), check_id))
        return self.get(check_id)

    @staticmethod
    def has_content(answers):
        return bool(answers.checked_fields() or answers.rows_state != "unchecked" or answers.has_checked_tax())

    def reopen(self, check_id):
        """Back to a draft. A built check ("Edit answers here") becomes one by hand: it stops following its record and keeps what it holds now, with
        every field you confirmed reset to not checked (values kept) and its rows kept as an unchecked list, because a check by hand tells the collector
        each field was checked one by one (P8)."""
        with self.store.transaction():
            row = self.row(check_id)
            if row["built_from"]:
                rebuilt, stale, _ = self.rebuild(row)
                if stale:
                    raise ValueError("This check is stale. Start a new donation check.")
                answers = rebuilt.model_dump()
                tax = self.tax_context(row, rebuilt, stale)
                if tax:
                    for component in [*tax.marks, *(cell for line in tax.lines for _, cell in line)]:
                        if component.state == "correct":
                            component.state = "unchecked"
                    tax.lines_complete = False
                    tax.coverage = []
                    answers.update(format=TAX_FORMAT, tax=tax.model_dump())
                for answer in answers["fields"].values():
                    if answer["state"] == "correct":
                        answer["state"] = "unchecked"
                answers["rows_state"] = "unchecked"
                with self.store.connection() as db:
                    db.execute("UPDATE donation_checks SET built_from=NULL,answers_json=?,status='draft',updated_at=? WHERE id=?",
                               (Answers.model_validate(answers).model_dump_json(), now(), check_id))
                return self.get(check_id)
            with self.store.connection() as db:
                db.execute("UPDATE donation_checks SET status='draft',updated_at=? WHERE id=?", (now(), check_id))
            return self.get(check_id)

    @staticmethod
    def parse(name, text, currency):
        """A typed value as stored: None when blank (the document does not print it), money in exact minor units."""
        if text is None or (isinstance(text, str) and not text.strip()):
            return None
        if not isinstance(text, str):
            raise ValueError(f"{LABELS.get(name, name)}: type the value as text.")
        text = text.strip()
        if kind_of(name) == "money":
            if not currency:
                raise ValueError("Set the currency before typing amounts.")
            try:
                return to_minor(text, currency)
            except MoneyError as exc:
                raise ValueError(f"{LABELS.get(name, name)}: {exc}") from None
        if kind_of(name) == "currency":
            text = text.upper()
        return check_value(name, text)

    def boxes(self, redactions, check_id):
        pages = len(list((self.folder(check_id) / "pages").glob("page-*.png")))
        if not isinstance(redactions, list) or len(redactions) > MAX_BOXES:
            raise ValueError(f"Use at most {MAX_BOXES} redaction boxes.")
        boxes = []
        for box in redactions:
            try:
                page, x, y, w, h = int(box["page"]), float(box["x"]), float(box["y"]), float(box["w"]), float(box["h"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("Each redaction box needs a page and a position.") from None
            if not 1 <= page <= pages or not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 - x + 1e-9 and 0 < h <= 1 - y + 1e-9):
                raise ValueError("A redaction box lies outside its page.")
            boxes.append({"page": page, "x": round(x, 5), "y": round(y, 5), "w": round(w, 5), "h": round(h, 5)})
        return boxes

    def page(self, check_id, number):
        self.row(check_id)
        path = safe_path(self.folder(check_id) / "pages" / f"page-{int(number)}.png")
        if not path.is_file():
            raise ValueError("No such page.")
        return path

    def delete(self, check_id):
        with self.store.connection() as db:
            db.execute("DELETE FROM donation_checks WHERE id=?", (check_id,))
        folder = self.folder(check_id)
        if folder.exists():
            shutil.rmtree(folder)

    def checks(self):
        """Every check, built or by hand, newest first, with its document's file name and the marks the list shows (opened, the file it last went into)."""
        with self.store.connection() as db:
            rows = [dict(row) for row in db.execute("SELECT c.id,c.document_id,c.record_type,c.record_id,c.document_type,c.status,c.source_kind,c.updated_at,"
                                                    "c.built_from,c.exported_in,c.exported_at,c.opened_at FROM donation_checks c "
                                                    "JOIN occurrences o ON o.id=c.document_id ORDER BY c.updated_at DESC, c.id DESC")]
            names = self.names(db, [row["document_id"] for row in rows])
        return [{**row, "name": names[row["document_id"]]} for row in rows]

    # Bundles ---------------------------------------------------------------------

    def export_snapshot(self, db, check_ids):
        rows = [self.row(check_id) for check_id in dict.fromkeys(check_ids)]
        if any(row["status"] != "checked" for row in rows):
            raise ValueError("Finish checking every chosen document before donating it.")
        answers_now, revisions, refused = {}, {}, []
        for row in rows:  # Every check is validated, and each built one rebuilt, before anything is written.
            document = db.execute("SELECT deleted_at FROM occurrences WHERE id=?", (row["document_id"],)).fetchone()
            name = self.names(db, [row["document_id"]]).get(row["document_id"], f"check {row['id']}")
            if document is None or document["deleted_at"]:
                refused.append(f"{name}: Its document is in Trash.")
                continue
            try:
                answers, stale, _ = self.rebuild(row)
                if answers.document_type != row["document_type"] or json.loads(row["answers_json"]).get("format") not in FORMATS:
                    raise ValueError
            except ValidationError as exc:
                error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
                field = ".".join(map(str, donation_tax.location(error)))
                raise ValueError(f"Check {row['id']}: invalid {field}.") from None
            except ValueError:
                raise ValueError(f"Check {row['id']}: invalid answers.json or format.") from None
            if not stale and not self.has_content(answers):
                raise ValueError(f"Check {row['id']}: no checked answers.")
            answers_now[row["id"]] = answers
            if row["built_from"] and row["document_type"] == "receipt":
                revisions[row["id"]] = tuple(db.execute("SELECT tax_revision,tax_confirmed_revision FROM receipts WHERE id=?",
                                                       (row["record_id"],)).fetchone() or ())
            if stale:
                refused.append(f"{name}: {stale}")
        if refused:
            reasons = "; ".join(reason.rstrip(" .") for reason in refused)  # Each reason ends in its own full stop; this adds the only one.
            raise ValueError(f"These can't be donated now: {reasons}. Remove them from your donation, or check them on the Donate page.")
        return rows, answers_now, revisions

    def export(self, check_ids, donor=None):
        """One zip of finished checks: each original (or its redacted copy), its answers and the model's proposal, and, for a document nothing was blacked out
        on, the model's reading of its text (docs/evals.md "Donating documents"). Nothing about the reading is stored: it is decided and read while the zip is written."""
        if not check_ids or len(check_ids) > MAX_BUNDLE_CASES:
            raise ValueError(f"Choose 1 to {MAX_BUNDLE_CASES} checked documents to donate.")
        if donor is not None and not DONOR.fullmatch(donor):
            raise ValueError("The donor ID uses lowercase letters, digits and dashes, at most 16 characters.")
        with self.store.transaction() as db:
            snapshot = self.export_snapshot(db, check_ids)
        rows, answers_now, _ = snapshot
        payloads = {row["id"]: answers_now[row["id"]].model_dump_json() if row["built_from"] else row["answers_json"] for row in rows}
        bundle_id = uuid.uuid4().hex
        exports = safe_path(self.root / "exports")
        exports.mkdir(parents=True, exist_ok=True)
        path = safe_path(exports / f"donation-{bundle_id[:12]}.zip")
        cases = []
        pending = exports / f".donation-{bundle_id}.tmp"
        published = False
        stream = pending.open("xb")
        try:
            with stream:
                with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                    for row in rows:
                        case_id = uuid.uuid4().hex[:16]
                        data, suffix, redacted = self.original(row)
                        proposal = json.loads(row["proposal_json"])
                        bundle.writestr(f"cases/{case_id}/original.{suffix}", data)
                        answers_json = payloads[row["id"]]
                        bundle.writestr(f"cases/{case_id}/answers.json", answers_json)
                        bundle.writestr(f"cases/{case_id}/proposal.json", json.dumps(proposal["normalized"], indent=2))
                        reading, replies = self.donated_reading(row, case_id, redacted)
                        for member, reply in replies:
                            bundle.writestr(member, reply)
                        cases.append({"case_id": case_id, "document_type": row["document_type"], "source_kind": row["source_kind"],
                                      "redacted": redacted, "pages": len(list((self.folder(row["id"]) / "pages").glob("page-*.png"))),
                                      "original": f"cases/{case_id}/original.{suffix}", "extraction_version": row["extraction_version"],
                                      "home_currency": proposal.get("home_currency"), "answers_format": json.loads(answers_json)["format"],
                                      "answers_from": "review" if row["built_from"] else "check", "raw_replies": reading})
                    manifest = {"format": BUNDLE_FORMAT, "bundle_id": bundle_id, "donor": donor, "created_at": utc_stamp(), "cases": cases}
                    bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
                stream.flush()
                os.fsync(stream.fileno())
            with self.store.transaction() as db:
                if self.export_snapshot(db, check_ids) != snapshot:
                    raise ValueError("The donation changed. Reopen the checks and try again.")
                if path.exists():
                    raise ValueError("Donation file already exists. Try again.")
                pending.replace(path)
                published = True
                for row in rows:
                    if row["built_from"] and answers_now[row["id"]] != Answers.model_validate_json(row["answers_json"]):
                        db.execute("UPDATE donation_checks SET answers_json=?,updated_at=? WHERE id=?", (payloads[row["id"]], now(), row["id"]))
                    db.execute("UPDATE donation_checks SET exported_in=?,exported_at=? WHERE id=?", (path.name, now(), row["id"]))
        except BaseException:
            if published:
                path.unlink(missing_ok=True)
            raise
        finally:
            pending.unlink(missing_ok=True)
        return {"bundle_id": bundle_id, "name": path.name, "cases": len(cases), "bytes": path.stat().st_size,
                "with_reading": sum(case["raw_replies"]["status"] == "included" for case in cases)}

    def donated_reading(self, row, case_id, redacted):
        """(the case's manifest entry, [(zip member, bytes)]): the model's reading of the document's text, or why it is left out. A redacted case never asks for it (redaction
        wins, decided on the same boxes as the redacted original); a failure to find or read it leaves the reading out and never fails the export. The bytes come only from
        `reading_stages.donation_replies` and live in memory until the caller writes them into the zip."""
        if redacted:
            return {"status": "left_out", "reason": "redacted"}, []
        try:
            with self.store.connection() as db:
                run = db.execute("SELECT p.id,p.parser_version,p.result_json,p.options_json FROM extraction_runs e JOIN parse_runs p ON p.id=e.parse_run_id WHERE e.id=?",
                                 (row["extraction_run_id"],)).fetchone()
            found = reading_stages.donation_replies(self.store, run["id"], json.loads(run["result_json"]))
            if found.replies is None:
                return {"status": "left_out", "reason": found.reason}, []
            # A PDF is read from its pages, never turned, so its rotation is 0 whatever the option says.
            rotation = 0 if run["parser_version"] in PDF_VERSIONS else json.loads(run["options_json"])["clockwise_rotation"]
            if rotation not in (0, 90, 180, 270):
                raise ValueError("unknown rotation")
        except Exception as exc:
            log_failure(log, "Looking up the reading to donate", exc, check=row["id"])
            return {"status": "left_out", "reason": "unreadable"}, []
        folder = f"cases/{case_id}/raw-replies/"
        entries = [{"file": folder + reply.name, "page": reply.page, "region": reply.region, "attempt": reply.attempt, "prompt_version": reply.prompt_version,
                    "bytes": len(reply.data)} for reply in found.replies]
        return ({"status": "included", "clockwise_rotation": rotation, "replies": entries}, [(folder + reply.name, reply.data) for reply in found.replies])

    def original(self, row):
        """(bytes, extension, redacted): the preserved original, or a copy with the boxes blacked out."""
        boxes = json.loads(row["redactions_json"])
        with self.store.connection() as db:
            document = db.execute("SELECT relative_path FROM occurrences WHERE id=?", (row["document_id"],)).fetchone()
        if not boxes:
            source = self.store.blob_path(row["blob_hash"])
            if digest_file(source) != row["blob_hash"]:
                raise ValueError("A preserved document failed its integrity check; it was not donated.")
            return source.read_bytes(), ORIGINAL_EXTENSIONS[extension(document["relative_path"])], False
        folder = self.folder(row["id"]) / "pages"
        write_atomic(folder / "boxes.json", json.dumps(boxes))
        for name in ("redacted.png", "redacted.pdf"):
            (folder / name).unlink(missing_ok=True)
        self.child(folder / "boxes.json", folder, "redact")
        for name, suffix in (("redacted.png", "png"), ("redacted.pdf", "pdf")):
            if (folder / name).is_file():
                return (folder / name).read_bytes(), suffix, True
        raise ValueError("The redacted copy could not be made.")

    def bundle_file(self, name):
        if not re.fullmatch(r"donation-[0-9a-f]{12}\.zip", name or ""):
            raise ValueError("Unknown donation file.")
        path = safe_path(self.root / "exports" / name)
        if not path.is_file():
            raise ValueError("Unknown donation file.")
        return path
